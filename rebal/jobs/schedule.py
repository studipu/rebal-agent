"""예약 실행: 평일 아침 07:30(한국 시각) 공시 브리핑 (예전 launchd 예시를 워커 안으로 옮김).

워커가 돌 때마다 tick() 을 부른다. 지금이 평일 07:30 이후(정오 전)이고 오늘 것을 아직 안 만들었으면
"예약 실행(scheduler)" 서비스 계정으로 공시 브리핑을 요청한다.
- 하루 한 번: 내부 키를 "sys:morning-brief:<날짜>" 로 둔다 → 워커가 여럿이거나 여러 번 불러도 하나만 생긴다.
  API 로 들어온 키는 "obo:…" 로 저장되므로, 누가 같은 글자의 키를 보내도 예약 브리핑을 막지 못한다.
- 요청이 실패하면 오류 기록(log)은 하루 한 번만 남긴다 (워커가 1초마다 같은 오류를 쌓지 않게).
  - 일시 오류(DB 잠김, 네트워크 등): 정오까지 RETRY_EVERY(5분) 간격으로 다시 시도한다.
  - 다시 해도 같은 결과인 오류(키 충돌·입력 오류·권한 거절): 그날은 더 시도하지 않는다.
- 정오까지만: 워커를 늦게 켠 날도 오전 중이면 만들고, 오후에 켰을 때 뒤늦은 '아침' 브리핑은 만들지 않는다.
- 공휴일은 아직 따지지 않는다 (후속 과제).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

from . import queue

log = logging.getLogger("rebal.jobs")

BRIEF_AT = time(7, 30)
BRIEF_UNTIL = time(12, 0)
LOOKBACK_DAYS = 1
RETRY_EVERY = timedelta(minutes=5)  # 일시 오류 뒤 다시 시도 간격


def new_state() -> dict:
    """예약 상태 (프로세스 안 메모리). logged_day: 오류를 기록한 날, stopped_day: 그날 중단, retry_after: 다음 시도 시각."""
    return {"logged_day": None, "stopped_day": None, "retry_after": None}


_state = new_state()


def _permanent(e: Exception) -> bool:
    """다시 해도 같은 결과인 오류인가 (그날은 중단). 그 밖의 오류는 일시 오류로 보고 다시 시도한다."""
    from ..auth.policy import PermissionDenied

    return isinstance(e, ValueError | PermissionDenied)  # IdempotencyMismatch 는 ValueError 의 하위 종류


def brief_key(day: date) -> str:
    return f"sys:morning-brief:{day.isoformat()}"


def due(now: datetime) -> bool:
    """지금 아침 브리핑을 만들 시각인가 (평일 07:30 ~ 12:00, 한국 시각)."""
    k = now.astimezone(queue.KST) if now.tzinfo else now
    return k.weekday() < 5 and BRIEF_AT <= k.time() < BRIEF_UNTIL


def tick(now: datetime | None = None) -> dict | None:
    """예약 확인 한 번. 새로 만들었으면 {run_id, job_id, status, events_url}, 아니면 None.

    요청이 오류로 실패하면 None. 오류 기록은 하루 한 번만. 일시 오류는 RETRY_EVERY 뒤(정오까지) 다시 시도하고,
    다시 해도 같은 결과인 오류(_permanent)면 그날은 더 시도하지 않는다.
    """
    from ..auth import accounts
    from .service import request_run

    now = now or queue.now()
    if not due(now):
        return None
    day = now.astimezone(queue.KST).date() if now.tzinfo else now.date()
    st = _state
    if st["stopped_day"] == day:
        return None
    if st["retry_after"] is not None and now < st["retry_after"]:
        return None
    try:
        p = accounts.system_principal("scheduler")
        body, created = request_run(p, "disclosure", {"asof": day.isoformat(), "lookback_days": LOOKBACK_DAYS},
                                    at=now, actor="scheduler", system_key=brief_key(day))
    except Exception as e:
        permanent = _permanent(e)
        if permanent:
            st["stopped_day"] = day
        else:
            st["retry_after"] = now + RETRY_EVERY
        if st["logged_day"] != day:
            st["logged_day"] = day
            log.exception("예약 브리핑 요청 실패 (%s). %s", day.isoformat(),
                          "다시 해도 같은 오류라 오늘은 중단합니다" if permanent
                          else f"정오까지 {int(RETRY_EVERY.total_seconds() // 60)}분마다 다시 시도합니다 (기록은 오늘 한 번만)")
        return None
    st["retry_after"] = None
    return body if created else None
