"""워커: 큐에서 작업을 하나씩 가져가 끝까지 실행한다.

    uv run python -m rebal.jobs worker            계속 돈다 (Ctrl+C 로 멈춤)
    uv run python -m rebal.jobs worker --once     할 일 하나만 처리하고 끝 (없으면 바로 끝)

로컬에서는 `python -m rebal.web` 이 같은 프로세스 안에 워커 스레드 하나를 띄운다 (--no-worker 로 끔).
F6 에서 컨테이너 하나로 분리한다.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
from datetime import datetime

from ..core import paths
from . import pipeline, queue, schedule

log = logging.getLogger("rebal.jobs")


def default_worker_id() -> str:
    """워커 이름: 컴퓨터 이름:프로세스 번호:스레드 이름. 어느 워커가 작업을 잡았는지 locked_by 에 남는다."""
    return f"{socket.gethostname()}:{os.getpid()}:{threading.current_thread().name}"


def run_once(worker_id: str | None = None, now: datetime | None = None) -> dict | None:
    """한 번 돌기: 오래 멈춘 작업을 되살리고, 차례가 된 작업 하나를 가져가 실행한다.

    처리했으면 결과 요약 {job_id, run_id, status, error}, 할 일이 없으면 None.
    now 를 주면 그 시각을 '지금'으로 쓴다 (테스트용. 안 주면 queue.now()).
    """
    worker_id = worker_id or default_worker_id()
    clock = (lambda: now) if now is not None else queue.now
    t = clock()
    queue.reclaim_stale(t)
    job = queue.claim(worker_id, t)
    if job is None:
        return None
    return pipeline.execute(job, worker_id, clock)


FINISHED = ("done", "refused", "failed")


RECLAIM_EVERY = 30.0  # run_job 이 기다리는 동안 멈춘 작업 되살리기를 확인하는 간격(초)


def run_job(job_id: int, worker_id: str | None = None, timeout: float = 900.0, poll: float = 1.0) -> dict:
    """정해진 작업 하나를 끝날 때까지 처리한다 (CLI 용: 웹 서버가 없어도 그 자리에서 끝나게).

    queue.claim_job 으로 **그 작업만** 가져가므로 큐의 다른 작업은 건드리지 않는다.
    웹 서버의 워커가 먼저 가져갔으면 그쪽이 끝낼 때까지 기다린다. 외부 오류로 다시 시도 대기(queued + run_after)면
    차례가 될 때 다시 가져간다. 돌려주는 값: 끝난 작업 (status 가 done / refused / failed). timeout 초가 지나면 TimeoutError.
    기다리는 동안 RECLAIM_EVERY 초마다 queue.reclaim_stale() 을 부른다 — 웹 워커가 가져간 채 죽었는데 다른 워커가
    없으면 아무도 되살리지 않으므로, 되살려 queued 로 돌아오면 여기서 이어서 처리한다.
    """
    import time

    worker_id = worker_id or default_worker_id()
    deadline = time.monotonic() + timeout
    next_reclaim = time.monotonic()
    while True:
        if time.monotonic() >= next_reclaim:
            queue.reclaim_stale()
            next_reclaim = time.monotonic() + RECLAIM_EVERY
        job = queue.get_job(job_id)
        if job is None:
            raise FileNotFoundError(f"작업 없음: {job_id}")
        if job["status"] in FINISHED:
            return job
        mine = queue.claim_job(job_id, worker_id) if job["status"] == "queued" else None
        if mine is not None:
            pipeline.execute(mine, worker_id, queue.now)
            continue
        if time.monotonic() >= deadline:
            raise TimeoutError(f"작업 {job_id} 이 {int(timeout)}초 안에 끝나지 않았습니다 (상태 {job['status']})")
        time.sleep(poll)


def db_kind() -> str:
    """시작 기록용 DB 종류(postgresql / sqlite)만. 주소·사용자·비밀번호는 내지 않는다. DB 에 연결하지 않는다."""
    from sqlalchemy.engine import make_url

    from ..db.session import database_url

    try:
        return make_url(database_url()).get_backend_name()
    except Exception:  # noqa: BLE001 — 주소 형식이 이상해도 기록 한 줄 때문에 워커가 멈추지 않게
        return "unknown"


def serve(worker_id: str | None = None, poll: float = 1.0, with_schedule: bool = True,
          stop: threading.Event | None = None, once: bool = False) -> int:
    """워커 반복. 할 일이 없으면 poll 초 쉬었다 다시 본다. 처리한 작업 수를 돌려준다.

    stop 이벤트가 켜지면 지금 작업을 끝낸 뒤 멈춘다. 한 작업에서 오류가 나도 워커는 계속 돈다.
    """
    stop = stop or threading.Event()
    worker_id = worker_id or default_worker_id()
    log.info("워커 시작: id=%s 예약=%s DB=%s 코드=%s", worker_id, "켜짐" if with_schedule else "꺼짐",
             db_kind(), paths.code_version())
    n = 0
    while not stop.is_set():
        try:
            if with_schedule:
                made = schedule.tick()
                if made:
                    log.info("예약 브리핑 요청: %s", made["run_id"])
            r = run_once(worker_id)
        except Exception:
            log.exception("워커 반복 중 오류 (계속 돕니다)")
            r = None
        if r:
            n += 1
            log.info("작업 %s (%s): %s", r.get("job_id"), r.get("run_id"), r.get("status"))
        if once:
            break
        if not r:
            stop.wait(poll)
    return n


def start_thread(poll: float = 1.0, with_schedule: bool = True) -> tuple[threading.Thread, threading.Event]:
    """같은 프로세스 안에 워커 스레드를 띄운다 (python -m rebal.web 기본). (스레드, 멈춤 신호) 를 돌려준다."""
    stop = threading.Event()
    t = threading.Thread(target=serve, kwargs={"poll": poll, "with_schedule": with_schedule, "stop": stop},
                         name="rebal-worker", daemon=True)
    t.start()
    return t, stop
