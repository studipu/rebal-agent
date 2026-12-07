"""저장소(repository) 계층: DB 를 읽고 쓰는 함수는 모두 여기 있다.

업무 코드(core.runs, core.approval, core.audit, disclosure.service)는 SQL 이나 ORM 을 모르고
이 함수들만 부른다. 돌려주는 값은 **예전 json 파일과 같은 모양의 dict** 라서,
저장 위치가 파일 → DB 로 바뀌어도 업무 코드와 기존 테스트는 거의 그대로다.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select

from .models import Approval, ApprovalEvent, AuditEvent, DisclosureSeen, Run, RunStep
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
               meta: dict, steps: dict) -> None:
    with session_scope() as s:
        run = Run(run_id=run_id, kind=kind, asof=asof, subject=subject, created_at=created_at,
                  code_version=code_version, meta=meta)
        for i, (k, v) in enumerate(steps.items()):
            run.steps.append(RunStep(step=k, seq=i, value=v, updated_at=created_at))
        s.add(run)


def _run_dict(run: Run) -> dict:
    return {"run_id": run.run_id, "kind": run.kind, "asof": run.asof.isoformat(),
            "created_at": _iso(run.created_at), "code_version": run.code_version, **run.meta,
            "steps": {st.step: st.value for st in run.steps}}


def get_run(run_id: str) -> dict | None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        return _run_dict(run) if run else None


def list_runs() -> list[dict]:
    with session_scope() as s:
        return [_run_dict(r) for r in s.scalars(select(Run).order_by(Run.created_at.desc(), Run.run_id.desc()))]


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

_EVENT_COLS = {"at", "event", "by", "channel"}


def _event_dict(e: ApprovalEvent) -> dict:
    d = {"at": _iso(e.at), "event": e.event}
    if e.actor is not None:
        d["by"] = e.actor
    d.update(e.detail or {})
    if e.channel is not None:
        d["channel"] = e.channel
    return d


def get_approval(run_id: str) -> dict | None:
    with session_scope() as s:
        a = s.get(Approval, run_id)
        if a is None:
            return None
        return {"run_id": a.run_id, "status": a.status, "file_names": a.file_names, "export_file": a.export_file,
                "files": a.file_hashes, "reviewer": a.reviewer, "decided_at": _iso(a.decided_at),
                "comment": a.comment, "history": [_event_dict(e) for e in a.events]}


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
        for h in data.get("history", [])[len(a.events):]:
            a.events.append(ApprovalEvent(at=_dt(h["at"]), event=h["event"], actor=h.get("by"),
                                          channel=h.get("channel"),
                                          detail={k: v for k, v in h.items() if k not in _EVENT_COLS}))


# ---------------- audit ----------------

def add_audit(ts: datetime, asof: date, tool: str, actor: str, inputs: dict, result: dict) -> None:
    run_id = (inputs or {}).get("run_id") or (result or {}).get("run_id")
    with session_scope() as s:
        s.add(AuditEvent(ts=ts, asof=asof, tool=tool, actor=actor, run_id=run_id, inputs=inputs or {},
                         result=result or {}))


def _audit_dict(e: AuditEvent) -> dict:
    return {"ts": _iso(e.ts), "tool": e.tool, "actor": e.actor, "inputs": e.inputs, "result": e.result}


def list_audit(asof: date) -> list[dict]:
    with session_scope() as s:
        return [_audit_dict(e) for e in s.scalars(select(AuditEvent).where(AuditEvent.asof == asof)
                                                  .order_by(AuditEvent.id))]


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
