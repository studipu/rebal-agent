"""영업일·결제일 계산 (주말 + config/calendar.yaml 휴장일)."""

from __future__ import annotations

from datetime import date, timedelta

from . import paths


def holidays() -> set[date]:
    cfg = paths.load_yaml("calendar.yaml") or {}
    return {paths.parse_asof(str(d)) for d in cfg.get("holidays", [])}


def is_business_day(d: date, hol: set[date] | None = None) -> bool:
    hol = holidays() if hol is None else hol
    return d.weekday() < 5 and d not in hol


def add_business_days(d: date, n: int) -> date:
    hol = holidays()
    cur = d
    while n > 0:
        cur += timedelta(days=1)
        if is_business_day(cur, hol):
            n -= 1
    return cur
