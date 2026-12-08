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


def serve(worker_id: str | None = None, poll: float = 1.0, with_schedule: bool = True,
          stop: threading.Event | None = None, once: bool = False) -> int:
    """워커 반복. 할 일이 없으면 poll 초 쉬었다 다시 본다. 처리한 작업 수를 돌려준다.

    stop 이벤트가 켜지면 지금 작업을 끝낸 뒤 멈춘다. 한 작업에서 오류가 나도 워커는 계속 돈다.
    """
    stop = stop or threading.Event()
    worker_id = worker_id or default_worker_id()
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
