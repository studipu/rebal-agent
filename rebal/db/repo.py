"""저장소(repository) 계층: DB 를 읽고 쓰는 함수는 모두 여기 있다.

업무 코드(core.runs, core.approval, core.audit, disclosure.service)는 SQL 이나 ORM 을 모르고
이 함수들만 부른다. 돌려주는 값은 **예전 json 파일과 같은 모양의 dict** 라서,
저장 위치가 파일 → DB 로 바뀌어도 업무 코드와 기존 테스트는 거의 그대로다.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import and_, func, or_, select, update

from .models import ApiToken, Approval, ApprovalEvent, Artifact, AuditEvent, DisclosureSeen, Job, Run, RunStep, User, UserSession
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
    """run 을 바로 만든다 (CLI·MCP 처럼 단계를 직접 하나씩 부르는 경로). 상태는 incomplete 로 시작한다."""
    with session_scope() as s:
        run = Run(run_id=run_id, kind=kind, asof=asof, subject=subject, created_at=created_at,
                  code_version=code_version, meta=meta, created_by_id=created_by_id, status="incomplete")
        for i, (k, v) in enumerate(steps.items()):
            run.steps.append(RunStep(step=k, seq=i, value=v, updated_at=created_at, status=_step_status(v),
                                     finished_at=created_at))
        s.add(run)
        s.flush()
        sync_run_status(s, run_id)


def fill_run(run_id: str, meta: dict, steps: dict) -> None:
    """미리 만들어 둔(예약한) run 에 업무 내용을 채운다 (F3: API 가 run_id 를 먼저 주고, 워커가 나중에 채움)."""
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise FileNotFoundError(f"run 없음: {run_id}")
        run.meta = meta
    for k, v in steps.items():
        set_step(run_id, k, v)


def _run_dict(run: Run, users: dict[int, dict]) -> dict:
    """run 한 건. created_by 는 화면에 보여 줄 작성자 요약 (이메일은 빼고 이름·역할·서비스 계정 여부만)."""
    return {"run_id": run.run_id, "kind": run.kind, "asof": run.asof.isoformat(),
            "created_at": _iso(run.created_at), "code_version": run.code_version, **run.meta,
            "created_by_id": run.created_by_id, "created_by": users.get(run.created_by_id),
            "status": run.status, "steps": {st.step: st.value for st in run.steps}, "rerun_of": run.rerun_of}


def rerun_child(run_id: str) -> str | None:
    """이 run 을 "다시 실행"해서 만든 run 의 ID (없으면 None)."""
    with session_scope() as s:
        return s.scalar(select(Run.run_id).where(Run.rerun_of == run_id))


def _step_dict(st: RunStep) -> dict:
    """단계 한 줄 (API·진행 상황 알림에 그대로 쓰는 모양)."""
    return {"step": st.step, "seq": st.seq, "status": st.status, "started_at": _iso(st.started_at),
            "finished_at": _iso(st.finished_at), "result": st.value, "error": st.error}


def list_steps(run_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.seq)).all()
        return [_step_dict(st) for st in rows]


def run_status(run_id: str) -> str | None:
    with session_scope() as s:
        return s.scalar(select(Run.status).where(Run.run_id == run_id))


def run_progress(run_id: str) -> tuple[list[dict], str | None]:
    """진행 알림용: (단계 목록, run 상태) 를 한 세션에서 같은 시점으로 읽는다.

    - PostgreSQL 은 REPEATABLE READ 로 한 트랜잭션 안의 읽기가 같은 스냅샷을 본다 (SQLite 는 읽기 트랜잭션이 원래 그렇다).
    - 그래도 순서를 상태 → 단계로 둔다: 단계를 '끝남'으로 적는 커밋이 작업 종료(→ 결재 대기)보다 먼저라,
      끝난 상태를 읽었다면 그 뒤에 읽는 단계는 반드시 모두 끝나 있다 (격리 수준과 상관없이 안전).
    """
    with session_scope() as s:
        if s.bind.dialect.name == "postgresql":
            s.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        status = s.scalar(select(Run.status).where(Run.run_id == run_id))
        rows = s.scalars(select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.seq)).all()
        return [_step_dict(st) for st in rows], status


def list_runs_page(kind: str | None = None, status: str | None = None, after: tuple[datetime, str] | None = None,
                   limit: int = 50) -> tuple[list[dict], tuple[datetime, str] | None]:
    """run 목록 한 묶음 (최신순). 커서 페이지네이션.

    after = 앞 묶음의 마지막 항목 (created_at, run_id). 그보다 "오래된" 것부터 limit 개를 준다.
    "몇 번째부터(offset)" 대신 "어디 다음부터"로 넘기므로, 그 사이 새 run 이 생겨도 항목이 밀리거나 겹치지 않는다.
    돌려주는 두 번째 값이 다음 묶음의 커서 (더 없으면 None).
    """
    with session_scope() as s:
        q = select(Run)
        if kind:
            q = q.where(Run.kind == kind)
        if status:
            q = q.where(Run.status == status)
        if after is not None:
            ts, rid = after
            q = q.where(or_(Run.created_at < ts, and_(Run.created_at == ts, Run.run_id < rid)))
        rows = s.scalars(q.order_by(Run.created_at.desc(), Run.run_id.desc()).limit(limit + 1)).all()
        more = len(rows) > limit
        rows = rows[:limit]
        users = _names(s, [r.created_by_id for r in rows])
        items = [_run_dict(r, users) for r in rows]
        nxt = (rows[-1].created_at, rows[-1].run_id) if more and rows else None
        return items, nxt


# run 상태값 (API 와 화면이 쓰는 이름). 앞의 둘은 "아직 진행 중", 나머지는 끝난 상태.
ACTIVE_STATUSES = ("queued", "running")
RUN_STATUSES = ACTIVE_STATUSES + ("draft", "refused", "failed", "done", "pending_review", "approved", "rejected", "invalidated",
                                  "exported", "incomplete")


def _step_status(value) -> str:
    """단계를 직접 부르는 경로(CLI·MCP)에서 결과만 기록될 때의 단계 상태: 한도·검증 실패면 refused, 아니면 done."""
    return "refused" if isinstance(value, dict) and value.get("passed") is False else "done"


def compute_run_status(job_status: str | None, approval_status: str | None, exported: bool,
                       step_statuses: list[str]) -> str:
    """run 상태를 한 가지 규칙으로 정한다 (우선순위 순).

    0. 작업(job)이 아직 진행 중(queued / running)이면 그 상태. 결재 기록이 있어도 마찬가지다.
       마지막 단계(초안 만들기)는 함수 안에서 결재 기록을 만들고, 그 단계를 '끝남'으로 적는 것은 함수가 돌아온 뒤다.
       이 순서 때문에 결재 기록을 먼저 보면 "단계는 실행 중인데 run 은 결재 대기"인 틈이 생겨, 진행 알림이 done 을
       보내고 닫아 화면의 마지막 단계가 '실행 중'에 갇혔다 (F7 E2E). 작업이 끝나야(queue.finish) 결재 대기가 된다.
    1. 결재 기록이 있으면 그 상태 (pending_review / approved / rejected / invalidated). 승인 후 내보냈으면 exported.
    2. 작업(job)이 있으면 작업 상태 (refused / failed / done).
       done 은 "작업은 끝났지만 결재할 초안이 없음" (예: 새 공시 0건).
    3. 둘 다 없으면(CLI·MCP 로 단계를 직접 부른 run): 막힌 단계가 있으면 refused, 아니면 incomplete.
    """
    if job_status in ACTIVE_STATUSES:
        return job_status
    if approval_status:
        return "exported" if approval_status == "approved" and exported else approval_status
    if job_status:
        return job_status
    if "refused" in step_statuses:
        return "refused"
    return "incomplete"


def sync_run_status(s, run_id: str) -> str | None:
    """작업·결재·단계 기록을 보고 runs.status 를 다시 계산해 저장한다. 상태를 바꾸는 곳마다 같은 세션 안에서 부른다."""
    run = s.get(Run, run_id)
    if run is None:
        return None
    s.flush()
    job_status = s.scalar(select(Job.status).where(Job.run_id == run_id).order_by(Job.id.desc()).limit(1))
    appr = s.get(Approval, run_id)
    exported = appr is not None and s.scalar(select(func.count()).select_from(ApprovalEvent).where(
        ApprovalEvent.run_id == run_id, ApprovalEvent.event == "exported")) > 0
    step_statuses = list(s.scalars(select(RunStep.status).where(RunStep.run_id == run_id)))
    run.status = compute_run_status(job_status, appr.status if appr else None, exported, step_statuses)
    return run.status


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
    """단계 결과를 기록한다 (업무 함수가 부름).

    워커가 실행 중인 단계(status=running)는 상태를 건드리지 않는다: 시작·끝·성공 여부는 워커가 정한다.
    그 밖의 경우(CLI·MCP 로 직접 부른 단계)는 결과를 보고 done / refused 로 적는다.
    """
    with session_scope() as s:
        if s.get(Run, run_id) is None:
            raise FileNotFoundError(f"run 없음: {run_id}")
        now = _now()
        st = s.scalar(select(RunStep).where(RunStep.run_id == run_id, RunStep.step == step))
        if st is None:
            seq = s.scalar(select(func.coalesce(func.max(RunStep.seq), -1)).where(RunStep.run_id == run_id)) + 1
            s.add(RunStep(run_id=run_id, step=step, seq=seq, value=value, updated_at=now, status=_step_status(value),
                          finished_at=now))
        else:
            st.value, st.updated_at = value, now
            if st.status != "running":
                st.status, st.finished_at, st.error = _step_status(value), now, None
        sync_run_status(s, run_id)


def update_step_state(run_id: str, step: str, status: str, *, result=None, error: str | None = None,
                      started: bool = False, finished: bool = False,
                      job_id: int | None = None, worker_id: str | None = None) -> dict | None:
    """워커가 단계의 진행 상태를 기록한다. result 가 dict 면 업무 함수가 남긴 결과에 합쳐 넣는다.

    job_id·worker_id 를 주면 "그 작업이 아직 running 이고 내가 잠근 것"일 때만 기록한다.
    그 사이 작업이 되살려져 다른 워커에게 넘어갔으면(옛 워커) 아무것도 바꾸지 않고 None 을 돌려준다.
    """
    with session_scope() as s:
        if job_id is not None:
            q = select(Job.id).where(Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
            if s.bind.dialect.name == "postgresql":
                q = q.with_for_update()  # 되살리기(reclaim)와 동시에 일어나도 둘 중 하나만 이기게
            if s.scalar(q) is None:
                return None
        st = s.scalar(select(RunStep).where(RunStep.run_id == run_id, RunStep.step == step))
        now = _now()
        if st is None:
            seq = s.scalar(select(func.coalesce(func.max(RunStep.seq), -1)).where(RunStep.run_id == run_id)) + 1
            st = RunStep(run_id=run_id, step=step, seq=seq, value=None, updated_at=now, status=status)
            s.add(st)
        st.status, st.updated_at = status, now
        if started:
            st.started_at, st.finished_at, st.error = now, None, None
        if finished:
            st.finished_at = now
        if error is not None:
            st.error = error
        if result is not None:
            st.value = {**st.value, **result} if isinstance(st.value, dict) and isinstance(result, dict) else result
        s.flush()
        sync_run_status(s, run_id)
        return _step_dict(st)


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
        sync_run_status(s, data["run_id"])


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
        sync_run_status(s, run_id)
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
    예약 실행(scheduler)은 뺀다: 사람이 시킨 일이 아니라 정해진 일정이라 "누가 시켰는지"를 물을 대상이 없다.
    """
    with session_scope() as s:
        actor_ids = {a for a, obo in _editing_calls(s, run_id, not_editing) if a is not None and obo is None}
        if not actor_ids:
            return False
        return s.scalar(select(func.count()).select_from(User)
                        .where(User.id.in_(actor_ids), User.is_service.is_(True), User.role != "scheduler")) > 0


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


def get_token(token_id: int) -> dict | None:
    with session_scope() as s:
        t = s.get(ApiToken, token_id)
        return _token_dict(t) if t else None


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


# ---------------- artifacts (F3) ----------------

def _artifact_dict(a: Artifact) -> dict:
    return {"name": a.name, "path": a.path, "sha256": a.sha256, "size": a.size, "created_at": _iso(a.created_at)}


def register_artifact(run_id: str, name: str, path: str, sha256: str, size: int) -> dict:
    """산출 파일을 목록에 올린다. 같은 이름을 다시 쓰면(초안 재작성) 지문·크기를 새로 고친다."""
    with session_scope() as s:
        a = s.scalar(select(Artifact).where(Artifact.run_id == run_id, Artifact.name == name))
        if a is None:
            a = Artifact(run_id=run_id, name=name)
            s.add(a)
        a.path, a.sha256, a.size, a.created_at = path, sha256, size, _now()
        s.flush()
        return _artifact_dict(a)


def list_artifacts(run_id: str) -> list[dict]:
    with session_scope() as s:
        return [_artifact_dict(a) for a in
                s.scalars(select(Artifact).where(Artifact.run_id == run_id).order_by(Artifact.name))]


def get_artifact(run_id: str, name: str) -> dict | None:
    with session_scope() as s:
        a = s.scalar(select(Artifact).where(Artifact.run_id == run_id, Artifact.name == name))
        return _artifact_dict(a) if a else None


def submit_draft(run_id: str, files: dict, event: dict) -> bool:
    """동시 제출도 한 번만 처리하며, 확인한 파일 지문의 초안만 제출한다."""
    with session_scope() as s:
        res = s.execute(update(Approval)
                        .where(Approval.run_id == run_id, Approval.status == "draft",
                               Approval.file_hashes == files)
                        .values(status="pending_review"))
        if res.rowcount != 1:
            return False
        ev = _event_row(event)
        ev.run_id = run_id
        s.add(ev)
        sync_run_status(s, run_id)
        return True


def review_events(run_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(AuditEvent).where(AuditEvent.run_id == run_id,
                                                AuditEvent.tool == "review_disclosure")
                         .order_by(AuditEvent.id)).all()
        users = _names(s, [e.actor_id for e in rows])
        return [_audit_dict(e, users) for e in rows if not (e.result or {}).get("refused")]
