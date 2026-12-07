"""저장소(repository) 계층: DB 를 읽고 쓰는 함수는 모두 여기 있다.

업무 코드(core.runs, core.approval, core.audit, disclosure.service)는 SQL 이나 ORM 을 모르고
이 함수들만 부른다. 돌려주는 값은 **예전 json 파일과 같은 모양의 dict** 라서,
저장 위치가 파일 → DB 로 바뀌어도 업무 코드와 기존 테스트는 거의 그대로다.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select, update

from .models import ApiToken, Approval, ApprovalEvent, AuditEvent, DisclosureSeen, Run, RunStep, User, UserSession
from .session import session_scope


def _dt(s: str | datetime | None) -> datetime | None:
    if s is None or isinstance(s, datetime):
        return s
    return datetime.fromisoformat(s)


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


# ---------------- runs ----------------

def create_run(run_id: str, kind: str, asof: date, subject: str, created_at: datetime, code_version: str,
               meta: dict, steps: dict, created_by_id: int | None = None) -> None:
    with session_scope() as s:
        run = Run(run_id=run_id, kind=kind, asof=asof, subject=subject, created_at=created_at,
                  code_version=code_version, meta=meta, created_by_id=created_by_id)
        for i, (k, v) in enumerate(steps.items()):
            run.steps.append(RunStep(step=k, seq=i, value=v, updated_at=created_at))
        s.add(run)


def _run_dict(run: Run, users: dict[int, dict]) -> dict:
    """run 한 건. created_by 는 화면에 보여 줄 작성자 요약 (이메일은 빼고 이름·역할·서비스 계정 여부만)."""
    return {"run_id": run.run_id, "kind": run.kind, "asof": run.asof.isoformat(),
            "created_at": _iso(run.created_at), "code_version": run.code_version, **run.meta,
            "created_by_id": run.created_by_id, "created_by": users.get(run.created_by_id),
            "steps": {st.step: st.value for st in run.steps}}


def get_run(run_id: str) -> dict | None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        return _run_dict(run, _names(s, [run.created_by_id])) if run else None


def list_runs() -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(Run).order_by(Run.created_at.desc(), Run.run_id.desc())).all()
        users = _names(s, [r.created_by_id for r in rows])  # 작성자 이름을 한 번에 읽는다 (run 마다 따로 묻지 않게)
        return [_run_dict(r, users) for r in rows]


def max_seq(asof: date, subject: str) -> int:
    """같은 기준일·대상의 run 중 가장 큰 순번 (없으면 0)."""
    prefix = f"{asof.strftime('%Y%m%d')}_{subject}_"
    with session_scope() as s:
        ids = s.scalars(select(Run.run_id).where(Run.run_id.startswith(prefix))).all()
    seqs = [int(i[len(prefix):]) for i in ids if i[len(prefix):].isdigit()]
    return max(seqs, default=0)


def set_step(run_id: str, step: str, value) -> None:
    with session_scope() as s:
        if s.get(Run, run_id) is None:
            raise FileNotFoundError(f"run 없음: {run_id}")
        st = s.scalar(select(RunStep).where(RunStep.run_id == run_id, RunStep.step == step))
        if st is None:
            seq = s.scalar(select(func.coalesce(func.max(RunStep.seq), -1)).where(RunStep.run_id == run_id)) + 1
            s.add(RunStep(run_id=run_id, step=step, seq=seq, value=value, updated_at=_now()))
        else:
            st.value, st.updated_at = value, _now()


# ---------------- approvals ----------------

_EVENT_COLS = {"at", "event", "by", "by_id", "channel"}


def _names(s, ids) -> dict[int, dict]:
    """사용자 ID → 화면에 보여 줄 요약 {id, name, role, is_service}. 이메일은 넣지 않는다 (필요 이상으로 노출하지 않으려고)."""
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {u.id: {"id": u.id, "name": u.name, "role": u.role, "is_service": u.is_service}
            for u in s.scalars(select(User).where(User.id.in_(ids)))}


def _event_dict(e: ApprovalEvent) -> dict:
    d = {"at": _iso(e.at), "event": e.event}
    if e.actor is not None:
        d["by"] = e.actor
    if e.actor_id is not None:
        d["by_id"] = e.actor_id
    d.update(e.detail or {})
    if e.channel is not None:
        d["channel"] = e.channel
    return d


def get_approval(run_id: str) -> dict | None:
    with session_scope() as s:
        a = s.get(Approval, run_id)
        if a is None:
            return None
        users = _names(s, [a.requested_by_id, a.on_behalf_of_id, a.decided_by_id])
        return {"run_id": a.run_id, "status": a.status, "file_names": a.file_names, "export_file": a.export_file,
                "files": a.file_hashes, "reviewer": a.reviewer, "decided_at": _iso(a.decided_at),
                "comment": a.comment, "history": [_event_dict(e) for e in a.events],
                "requested_by_id": a.requested_by_id, "on_behalf_of_id": a.on_behalf_of_id,
                "decided_by_id": a.decided_by_id,
                "requested_by": users.get(a.requested_by_id), "on_behalf_of": users.get(a.on_behalf_of_id)}


def save_approval(data: dict) -> None:
    """결재 상태를 저장한다. history 는 이미 저장된 것 뒤의 새 항목만 추가한다 (이력은 고치지 않는다)."""
    with session_scope() as s:
        a = s.get(Approval, data["run_id"])
        if a is None:
            a = Approval(run_id=data["run_id"])
            s.add(a)
        a.status, a.file_names, a.file_hashes = data["status"], data["file_names"], data["files"]
        a.export_file, a.reviewer, a.comment = data["export_file"], data.get("reviewer"), data.get("comment")
        a.decided_at = _dt(data.get("decided_at"))
        a.requested_by_id, a.on_behalf_of_id = data.get("requested_by_id"), data.get("on_behalf_of_id")
        a.decided_by_id = data.get("decided_by_id")
        for h in data.get("history", [])[len(a.events):]:
            a.events.append(_event_row(h))


def _event_row(h: dict) -> ApprovalEvent:
    return ApprovalEvent(at=_dt(h["at"]), event=h["event"], actor=h.get("by"), actor_id=h.get("by_id"),
                         channel=h.get("channel"), detail={k: v for k, v in h.items() if k not in _EVENT_COLS})


def decide_approval(run_id: str, fields: dict, event: dict) -> bool:
    """결재 대기(pending_review)일 때만 결정을 저장한다. 저장했으면 True, 이미 누가 결정했으면 False.

    "상태를 읽고 → 확인하고 → 저장"을 따로 하면, 두 승인자가 거의 동시에 누를 때 둘 다 통과할 수 있다(경쟁 조건).
    그래서 확인과 저장을 UPDATE 한 문장에 묶는다: `... WHERE status = 'pending_review'`.
    DB 가 이 문장을 한 번에 하나씩 처리하므로, 늦게 온 쪽은 바뀐 행이 0 개가 되어 실패를 알 수 있다.
    """
    with session_scope() as s:
        res = s.execute(update(Approval)
                        .where(Approval.run_id == run_id, Approval.status == "pending_review")
                        .values(status=fields["status"], reviewer=fields["reviewer"],
                                decided_by_id=fields["decided_by_id"], decided_at=_dt(fields["decided_at"]),
                                comment=fields["comment"]))
        if res.rowcount != 1:
            return False
        ev = _event_row(event)
        ev.run_id = run_id
        s.add(ev)
        return True


def run_participants(run_id: str, not_editing: set[str]) -> list[int]:
    """이 run 의 작성·수정에 참여한 **사람** 사용자 ID (4-eyes 판단용).

    - run 을 만든 주체(runs.created_by_id), 결재 요청자·책임자(approvals)
    - 이 run_id 로 남은 실행 기록(audit_events)의 호출자와 그 책임자(on_behalf_of)
      단, 조회·내보내기처럼 문서를 바꾸지 않는 도구(not_editing), 결재 시도(approval.*),
      권한이 없어 거절된 호출(denied)은 빼고 센다.
    - 서비스 계정(에이전트 등)은 사람이 아니므로 뺀다. 에이전트가 한 일은 그 책임자가 한 일로 본다.
    """
    with session_scope() as s:
        ids: set[int | None] = set()
        run = s.get(Run, run_id)
        if run is not None:
            ids.add(run.created_by_id)
        a = s.get(Approval, run_id)
        if a is not None:
            ids.update((a.requested_by_id, a.on_behalf_of_id))
        for actor_id, obo in _editing_calls(s, run_id, not_editing):
            ids.update((actor_id, obo))
        ids.discard(None)
        if not ids:
            return []
        return sorted(s.scalars(select(User.id).where(User.id.in_(ids), User.is_service.is_(False))))


def _editing_calls(s, run_id: str, not_editing: set[str]) -> list[tuple[int | None, int | None]]:
    """이 run 을 작성·수정한 호출들의 (호출자 ID, 책임자 ID). 조회·내보내기·결재 시도·권한 거절은 뺀다."""
    rows = s.execute(select(AuditEvent.actor_id, AuditEvent.on_behalf_of_id, AuditEvent.result)
                     .where(AuditEvent.run_id == run_id, AuditEvent.tool.not_in(sorted(not_editing)),
                            AuditEvent.tool.not_like("approval.%"))).all()
    return [(actor_id, obo) for actor_id, obo, result in rows if not (result or {}).get("denied")]


def has_unattributed_service_call(run_id: str, not_editing: set[str]) -> bool:
    """책임자(on_behalf_of) 없이 서비스 계정(에이전트·스크립트)이 이 run 을 작성·수정한 적이 있나.

    토큰 없는 MCP·CLI 기본 모드가 이렇게 남는다. 그러면 "누가 시켰는지"를 몰라 4-eyes 를 확인할 수 없으므로
    화면에 경고를 띄우는 데 쓴다 (결재를 막지는 않는다. 근본 해결은 토큰 필수화, F4).
    """
    with session_scope() as s:
        actor_ids = {a for a, obo in _editing_calls(s, run_id, not_editing) if a is not None and obo is None}
        if not actor_ids:
            return False
        return s.scalar(select(func.count()).select_from(User)
                        .where(User.id.in_(actor_ids), User.is_service.is_(True))) > 0


# ---------------- audit ----------------

def add_audit(ts: datetime, asof: date, tool: str, actor: str, inputs: dict, result: dict,
              actor_id: int | None = None, on_behalf_of_id: int | None = None) -> None:
    run_id = (inputs or {}).get("run_id") or (result or {}).get("run_id")
    with session_scope() as s:
        s.add(AuditEvent(ts=ts, asof=asof, tool=tool, actor=actor, actor_id=actor_id,
                         on_behalf_of_id=on_behalf_of_id, run_id=run_id, inputs=inputs or {}, result=result or {}))


def _audit_dict(e: AuditEvent, users: dict) -> dict:
    u = users.get(e.actor_id)
    return {"ts": _iso(e.ts), "tool": e.tool, "actor": e.actor, "user": u["name"] if u else None,
            "inputs": e.inputs, "result": e.result}


def list_audit(asof: date) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(AuditEvent).where(AuditEvent.asof == asof).order_by(AuditEvent.id)).all()
        users = _names(s, [e.actor_id for e in rows])
        return [_audit_dict(e, users) for e in rows]


def audit_days() -> list[str]:
    with session_scope() as s:
        return [d.isoformat() for d in s.scalars(select(AuditEvent.asof).distinct().order_by(AuditEvent.asof.desc()))]


# ---------------- disclosure_seen ----------------

def seen_items() -> dict[str, str | None]:
    with session_scope() as s:
        return {r.rcept_no: r.run_id for r in s.scalars(select(DisclosureSeen))}


def mark_seen(items: dict[str, str | None]) -> None:
    with session_scope() as s:
        for no, run_id in items.items():
            row = s.get(DisclosureSeen, no)
            if row is None:
                s.add(DisclosureSeen(rcept_no=no, run_id=run_id))
            else:
                row.run_id = run_id


# ---------------- users ----------------

def _user_dict(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_service": u.is_service,
            "active": u.active, "password_hash": u.password_hash}


def create_user(email: str, name: str, role: str, password_hash: str | None, is_service: bool) -> dict:
    with session_scope() as s:
        u = User(email=email, name=name, role=role, password_hash=password_hash, is_service=is_service,
                 active=True, created_at=_now())
        s.add(u)
        s.flush()  # id 를 받기 위해 DB 에 먼저 보냄
        return _user_dict(u)


def get_user(user_id: int) -> dict | None:
    with session_scope() as s:
        u = s.get(User, user_id)
        return _user_dict(u) if u else None


def get_user_by_email(email: str) -> dict | None:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.email == email))
        return _user_dict(u) if u else None


def list_users() -> list[dict]:
    with session_scope() as s:
        return [_user_dict(u) for u in s.scalars(select(User).order_by(User.id))]


def update_user(user_id: int, **fields) -> None:
    with session_scope() as s:
        u = s.get(User, user_id)
        for k, v in fields.items():
            setattr(u, k, v)


# ---------------- 로그인 세션 ----------------

def create_session(token_hash: str, user_id: int, csrf_token: str, expires_at: datetime) -> None:
    with session_scope() as s:
        s.add(UserSession(token_hash=token_hash, user_id=user_id, csrf_token=csrf_token, created_at=_now(),
                          expires_at=expires_at))


def get_session(token_hash: str) -> dict | None:
    with session_scope() as s:
        r = s.get(UserSession, token_hash)
        if r is None:
            return None
        return {"user_id": r.user_id, "csrf_token": r.csrf_token, "expires_at": r.expires_at,
                "revoked_at": r.revoked_at}


def revoke_user_sessions(user_id: int) -> int:
    """그 사용자의 살아 있는 세션을 모두 끝낸다 (비밀번호 변경·계정 정지 때). 끝낸 개수를 돌려준다."""
    with session_scope() as s:
        res = s.execute(update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
                        .values(revoked_at=_now()))
        return res.rowcount


def revoke_session(token_hash: str) -> None:
    with session_scope() as s:
        r = s.get(UserSession, token_hash)
        if r is not None and r.revoked_at is None:
            r.revoked_at = _now()


# ---------------- API 토큰 ----------------

def create_token(user_id: int, owner_id: int | None, name: str, token_hash: str) -> int:
    with session_scope() as s:
        t = ApiToken(user_id=user_id, owner_id=owner_id, name=name, token_hash=token_hash, created_at=_now())
        s.add(t)
        s.flush()
        return t.id


def _token_dict(t: ApiToken) -> dict:
    return {"id": t.id, "user_id": t.user_id, "owner_id": t.owner_id, "name": t.name,
            "created_at": _iso(t.created_at), "last_used_at": _iso(t.last_used_at), "revoked_at": _iso(t.revoked_at)}


def use_token(token_hash: str) -> dict | None:
    """토큰을 찾고 마지막 사용 시각을 기록한다."""
    with session_scope() as s:
        t = s.scalar(select(ApiToken).where(ApiToken.token_hash == token_hash))
        if t is None:
            return None
        if t.revoked_at is None:
            t.last_used_at = _now()
        return _token_dict(t)


def list_tokens() -> list[dict]:
    with session_scope() as s:
        return [_token_dict(t) for t in s.scalars(select(ApiToken).order_by(ApiToken.id))]


def revoke_token(token_id: int) -> bool:
    with session_scope() as s:
        t = s.get(ApiToken, token_id)
        if t is None:
            return False
        t.revoked_at = t.revoked_at or _now()
        return True
