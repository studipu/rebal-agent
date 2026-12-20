"""예약 실행: 매일 07:30·18:30(한국 시각) 시장 전체 공시를 받아 DB 에 저장한다 (공시 저장 1단계).

예전에는 평일 07:30 에 공시 브리핑 run 을 만들었다. 이제는 공시를 매일 쌓아 두고 화면에서 종목별로 본다.

워커가 켜질 때 함께 시작하고, 1초마다 tick() 으로 확인한다.
- 시각표(SLOTS)마다 하루 한 번. 지금 시각보다 앞선 가장 늦은 시각표가 "지금 차례"다 (워커를 늦게 켜도 그 차례를 한다).
- 수집 범위: 오늘 포함 WINDOW_DAYS 일. 겹쳐 받아도 같은 공시는 한 줄만 저장되므로, 늦게 올라온 공시·주말을 놓치지 않는다.
- 같은 차례를 이미 성공했으면(이 프로세스든 다른 워커든, DB 기록 기준) 다시 하지 않는다.
- 실패하면 RETRY_EVERY(30분) 뒤 다시 시도한다. 오류 기록(log)은 차례마다 한 번만.
- 수집은 몇 분 걸릴 수 있어 워커와 다른 스레드(start_thread)에서 돈다 → 그동안에도 주문 같은 작업은 바로 처리된다.
- "예약 실행(scheduler)" 서비스 계정으로 실행 기록을 남긴다.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, time, timedelta

from . import queue

log = logging.getLogger("rebal.jobs")

SLOTS = (time(7, 30), time(18, 30))
WINDOW_DAYS = 3
RETRY_EVERY = timedelta(minutes=30)


def new_state() -> dict:
    """예약 상태 (프로세스 안 메모리). done: 끝낸 차례, logged: 오류를 기록한 차례, retry_after: 다음 시도 시각."""
    return {"done": set(), "logged": set(), "retry_after": None}


_state = new_state()


def _kst(now: datetime) -> datetime:
    return now.astimezone(queue.KST) if now.tzinfo else now


def slot_of(now: datetime) -> tuple[date, time] | None:
    """지금 차례 (날짜, 시각표). 오늘 첫 시각표 전이면 None."""
    k = _kst(now)
    past = [t for t in SLOTS if t <= k.time()]
    return (k.date(), past[-1]) if past else None


def due(now: datetime) -> bool:
    return slot_of(now) is not None


def tick(now: datetime | None = None) -> dict | None:
    """예약 확인 한 번. 이번 확인에서 수집했으면 그 결과 dict, 아니면 None."""
    from ..auth import accounts
    from ..auth.principal import acting_as
    from ..disclosure import store

    now = now or queue.now()
    slot = slot_of(now)
    if slot is None:
        return None
    st = _state
    if slot in st["done"]:
        return None
    if st["retry_after"] is not None and now < st["retry_after"]:
        return None
    day, at = slot
    if store.succeeded_since(datetime.combine(day, at)):  # 다른 워커가 이미 했거나, 재시작 전에 했음
        st["done"].add(slot)
        return None
    try:
        with acting_as(accounts.system_principal("scheduler")):
            r = store.ingest(*store.window(day, WINDOW_DAYS), actor="scheduler", history=True)
    except Exception as e:  # noqa: BLE001 — 예약이 워커를 멈추게 하지 않는다
        r = {"status": "failed", "error": f"{type(e).__name__}: {e}"}
    if r["status"] in ("ok", "partial"):
        st["done"].add(slot)
        st["retry_after"] = None
        return r
    st["retry_after"] = now + RETRY_EVERY
    if slot not in st["logged"]:
        st["logged"].add(slot)
        log.error("예약 공시 수집 실패 (%s %s): %s. %d분 뒤 다시 시도합니다 (기록은 이번 차례에 한 번만)",
                  day.isoformat(), at.strftime("%H:%M"), r.get("error"), int(RETRY_EVERY.total_seconds() // 60))
    return None


def loop(stop: threading.Event, poll: float = 1.0) -> None:
    """stop 이 켜질 때까지 예약을 확인한다. 오류가 나도 계속 돈다."""
    while not stop.is_set():
        try:
            made = tick()
            if made:
                log.info("예약 공시 수집: %s~%s 새 공시 %s건 (%s)", made["bgn"], made["end"], made["n_new"], made["status"])
        except Exception:
            log.exception("예약 확인 중 오류 (계속 돕니다)")
        stop.wait(poll)


def start_thread(stop: threading.Event, poll: float = 1.0) -> threading.Thread:
    t = threading.Thread(target=loop, args=(stop, poll), name="rebal-schedule", daemon=True)
    t.start()
    return t
