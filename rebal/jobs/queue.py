"""작업 큐 (DB 의 jobs 표). 넣기·가져가기·살아 있음 표시·끝내기·다시 시도·되살리기.

왜 DB 로 큐를 만드나: Redis·Celery 같은 구성 요소를 늘리지 않고, 이미 있는 DB 하나로 충분한 규모라서.

가장 중요한 규칙: **한 작업은 한 워커만 가져간다.**
- PostgreSQL: `SELECT … FOR UPDATE SKIP LOCKED` — 다른 워커가 잠근 행은 건너뛰고 다음 행을 잠근다.
  잠금은 트랜잭션이 끝날 때 풀리지만, 그 전에 status 를 running 으로 바꿔 두므로 다시 집히지 않는다.
- SQLite: 행 잠금이 없다. 대신 `UPDATE jobs SET status='running' … WHERE id=? AND status='queued'` 를 보내고
  바뀐 행 수가 1 인지 본다. DB 는 이 문장을 한 번에 하나씩 처리하므로, 늦은 쪽은 0 이 되어 진 것을 안다.

시간
- 모든 시각은 now() 에서 나온다. 테스트는 이 함수를 바꿔 끼워(또는 now= 인자로) 재시도 대기·잠금 만료·예약을
  실제로 기다리지 않는다. DB 에는 한국 시각(KST)을 시간대 표시 없이 저장한다 (다른 표의 시각과 같은 방식).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..db import repo
from ..db.models import Job, Run, RunStep
from ..db.session import session_scope

KST = ZoneInfo("Asia/Seoul")
MAX_ATTEMPTS = 3  # 첫 시도 포함 총 3번 (리드 결정)
BACKOFF_BASE = timedelta(seconds=30)  # 다시 시도 대기: 30초 → 60초 → … (지수 백오프)
LOCK_TIMEOUT = timedelta(minutes=15)  # 이만큼 살아 있다는 표시가 없으면 워커가 죽은 것으로 본다


log = logging.getLogger("rebal.jobs")

def now() -> datetime:
    """지금 시각 (한국 시간, 시간대 포함). 테스트가 바꿔 끼우는 시계."""
    return datetime.now(KST)


def to_db(dt: datetime | None = None) -> datetime:
    """DB 에 넣을 시각: 한국 시각, 시간대 표시 없이, 초 단위."""
    dt = dt or now()
    if dt.tzinfo is not None:
        dt = dt.astimezone(KST).replace(tzinfo=None)
    return dt.replace(microsecond=0)


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


def job_dict(j: Job) -> dict:
    return {"id": j.id, "run_id": j.run_id, "kind": j.kind, "payload": j.payload, "status": j.status,
            "attempts": j.attempts, "max_attempts": j.max_attempts, "locked_by": j.locked_by,
            "locked_at": _iso(j.locked_at), "run_after": _iso(j.run_after), "error": j.error,
            "requested_by_id": j.requested_by_id, "on_behalf_of_id": j.on_behalf_of_id, "token_id": j.token_id,
            "idempotency_key": j.idempotency_key, "created_at": _iso(j.created_at), "finished_at": _iso(j.finished_at)}


# ---------------- 넣기 ----------------

def find_by_key(requested_by_id: int, key: str) -> dict | None:
    """같은 사람이 같은 Idempotency-Key 로 이미 요청한 작업. 키는 사람별로 묶인다 (남의 키와 섞이지 않음)."""
    with session_scope() as s:
        j = s.scalar(select(Job).where(Job.requested_by_id == requested_by_id, Job.idempotency_key == key))
        return job_dict(j) if j else None


def latest_for_run(run_id: str) -> dict | None:
    with session_scope() as s:
        j = s.scalar(select(Job).where(Job.run_id == run_id).order_by(Job.id.desc()).limit(1))
        return job_dict(j) if j else None


def enqueue_run(*, kind: str, asof, subject: str, meta: dict, steps: list[str], payload: dict,
                requested_by_id: int | None, on_behalf_of_id: int | None, idempotency_key: str | None,
                at: datetime | None = None, code_version: str = "", token_id: int | None = None,
                rerun_of: str | None = None) -> tuple[dict, bool]:
    """run 자리를 예약하고(run_id 를 정하고 단계를 '아직'으로 만들어 둠) 작업을 큐에 넣는다. 한 트랜잭션.

    돌려주는 값: (작업, 새로 만들었나). 같은 사람·같은 키의 요청이 이미 있으면 그 작업과 False.
    두 요청이 거의 동시에 와도 (요청자, 키) 유니크 제약 때문에 하나만 들어간다 → 늦은 쪽은 먼저 것을 돌려받는다.
    """
    from ..core import runs

    t = to_db(at)
    for _ in range(5):  # run_id 순번이 동시에 겹치면 다음 순번으로 다시
        run_id = runs.new_run_id(asof, subject)
        try:
            with session_scope() as s:
                run = Run(run_id=run_id, kind=kind, asof=asof, subject=subject, created_at=t,
                          code_version=code_version, meta=meta, created_by_id=requested_by_id, status="queued",
                          rerun_of=rerun_of)
                for i, name in enumerate(steps):
                    run.steps.append(RunStep(step=name, seq=i, value=None, updated_at=t, status="pending"))
                s.add(run)
                s.flush()  # run 을 먼저 넣어야 작업의 외래키(run_id)가 맞는다
                j = Job(run_id=run_id, kind=kind, payload=payload, status="queued", attempts=0,
                        max_attempts=MAX_ATTEMPTS, run_after=t, requested_by_id=requested_by_id,
                        on_behalf_of_id=on_behalf_of_id, token_id=token_id, idempotency_key=idempotency_key,
                        created_at=t)
                s.add(j)
                s.flush()
                out = job_dict(j)
        except IntegrityError:
            if idempotency_key and requested_by_id is not None:
                found = find_by_key(requested_by_id, idempotency_key)
                if found:  # 같은 키의 요청이 한발 먼저 들어갔다 → 그 작업을 돌려준다
                    return found, False
            if repo.run_status(run_id) is None:
                raise  # run_id 가 겹친 게 아니면 다시 해도 같다 → 그대로 오류
            continue
        runs.run_dir(run_id).mkdir(parents=True, exist_ok=True)
        return out, True
    raise RuntimeError("run_id 를 정하지 못했습니다 (동시 요청이 너무 많음). 다시 시도하세요")


# ---------------- 가져가기 ----------------

def claim(worker_id: str, at: datetime | None = None) -> dict | None:
    """실행할 차례가 된 작업 하나를 가져간다 (status queued → running, attempts +1). 없으면 None."""
    t = to_db(at)
    with session_scope() as s:
        due = (select(Job).where(Job.status == "queued", Job.run_after <= t)
               .order_by(Job.run_after, Job.id))
        if s.bind.dialect.name == "postgresql":
            j = s.scalar(due.limit(1).with_for_update(skip_locked=True))
            if j is None:
                return None
            j.status, j.locked_by, j.locked_at, j.attempts = "running", worker_id, t, j.attempts + 1
            repo.sync_run_status(s, j.run_id)
            return job_dict(j)
        # SQLite: 후보를 읽고, "아직 queued 일 때만" 바꾸기. 바뀐 행이 1 이면 내가 가져간 것
        for jid in s.scalars(due.with_only_columns(Job.id).limit(5)).all():
            res = s.execute(update(Job).where(Job.id == jid, Job.status == "queued")
                            .values(status="running", locked_by=worker_id, locked_at=t, attempts=Job.attempts + 1))
            if res.rowcount == 1:
                j = s.get(Job, jid)
                s.refresh(j)
                repo.sync_run_status(s, j.run_id)
                return job_dict(j)
        return None


def claim_job(job_id: int, worker_id: str, at: datetime | None = None) -> dict | None:
    """정해진 작업 하나만 가져간다 (CLI 가 자기가 넣은 작업을 그 자리에서 처리할 때 — 다른 작업은 건드리지 않음).

    아직 queued 이고 차례(run_after)가 됐을 때만. 다른 워커가 먼저 가져갔거나 기다리는 중이면 None.
    """
    t = to_db(at)
    with session_scope() as s:
        res = s.execute(update(Job).where(Job.id == job_id, Job.status == "queued", Job.run_after <= t)
                        .values(status="running", locked_by=worker_id, locked_at=t, attempts=Job.attempts + 1)
                        .execution_options(synchronize_session=False))
        if res.rowcount != 1:
            return None
        j = s.get(Job, job_id)
        s.refresh(j)
        repo.sync_run_status(s, j.run_id)
        return job_dict(j)


def get_job(job_id: int) -> dict | None:
    with session_scope() as s:
        j = s.get(Job, job_id)
        return job_dict(j) if j else None


def heartbeat(job_id: int, worker_id: str, at: datetime | None = None) -> bool:
    """"아직 살아서 일하고 있다" 표시 (locked_at 갱신). 그 사이 다른 워커가 되살려 가져갔으면 False."""
    with session_scope() as s:
        res = s.execute(update(Job).where(Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
                        .values(locked_at=to_db(at)))
        return res.rowcount == 1


# ---------------- 끝내기·다시 시도 ----------------

def finish(job_id: int, worker_id: str, status: str, error: str | None = None, at: datetime | None = None) -> bool:
    """작업을 끝낸다 (done / refused / failed). 내가 잠근 작업일 때만."""
    with session_scope() as s:
        res = s.execute(update(Job).where(Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
                        .values(status=status, error=error, finished_at=to_db(at), locked_by=None, locked_at=None))
        if res.rowcount != 1:
            return False
        repo.sync_run_status(s, s.get(Job, job_id).run_id)
        return True


def backoff(attempts: int) -> timedelta:
    """다시 시도까지 기다릴 시간: 30초, 60초, 120초 … (시도할수록 두 배)."""
    return BACKOFF_BASE * (2 ** max(attempts - 1, 0))


def retry_later(job_id: int, worker_id: str, error: str, at: datetime | None = None) -> dict:
    """외부 호출 오류: 시도 횟수가 남았으면 기다렸다 다시(queued + run_after), 다 썼으면 failed.

    "아직 running 이고 내가 잠근 작업"일 때만 바꾼다 (조건부 UPDATE). 읽은 뒤 그 사이 되살려져
    다른 워커에게 넘어갔으면 {"status": "lost"} 를 돌려주고 아무것도 바꾸지 않는다.
    """
    t = to_db(at)
    mine = (Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
    with session_scope() as s:
        j = s.scalar(select(Job).where(*mine))
        if j is None:
            return {"status": "lost"}
        if j.attempts >= j.max_attempts:
            values = {"status": "failed", "finished_at": t, "error": f"{j.attempts}번 시도했지만 실패: {error}"}
        else:
            values = {"status": "queued", "run_after": t + backoff(j.attempts), "error": error}
        res = s.execute(update(Job).where(*mine).values(locked_by=None, locked_at=None, **values)
                        .execution_options(synchronize_session=False))
        if res.rowcount != 1:
            return {"status": "lost"}
        s.refresh(j)
        repo.sync_run_status(s, j.run_id)
        return job_dict(j)


def reclaim_stale(at: datetime | None = None, timeout: timedelta | None = None) -> list[int]:
    """워커가 죽어 오래 멈춘 running 작업을 되살린다. 되살린 작업 ID 목록.

    살아 있다는 표시(locked_at)가 timeout 보다 오래되면 다시 queued 로 (시도 횟수가 남았을 때),
    다 썼으면 failed. 실행 중이던 단계는 '아직'으로 되돌려 다음 워커가 그 단계부터 다시 한다.
    """
    t = to_db(at)
    limit = t - (timeout or LOCK_TIMEOUT)
    out = []
    with session_scope() as s:
        stale = s.scalars(select(Job).where(Job.status == "running", Job.locked_at < limit)).all()
        for j in stale:
            res = s.execute(update(Job).where(Job.id == j.id, Job.status == "running", Job.locked_at == j.locked_at)
                            .values(status="queued" if j.attempts < j.max_attempts else "failed",
                                    locked_by=None, locked_at=None, run_after=t,
                                    finished_at=None if j.attempts < j.max_attempts else t,
                                    error="작업 처리기가 응답하지 않아 되살림"))
            if res.rowcount != 1:
                continue
            s.execute(update(RunStep).where(RunStep.run_id == j.run_id, RunStep.status == "running")
                      .values(status="pending", started_at=None))
            repo.sync_run_status(s, j.run_id)
            log.warning("작업 %s (%s): 워커 %s 가 응답하지 않아 되살림", j.id, j.run_id, j.locked_by)  # 워커 이름은 로그에만
            out.append(j.id)
    return out
