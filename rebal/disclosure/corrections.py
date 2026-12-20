"""정정 공시와 원래 공시 잇기.

DART 공시 목록에는 "어느 공시를 고쳤는지"가 없다. 정정 공시의 원문 첫머리에는 이렇게 적혀 있다.
    1. 정정대상 공시서류 : 임원ㆍ주요주주 특정증권등 소유상황보고서
    2. 정정대상 공시서류의 최초제출일 : 2026년 12월 09일
그래서 원래 공시를 "같은 회사 · 같은 제목 · 같은 제출인 · 그 최초제출일에 낸 앞선 공시"로 찾는다.
그런 공시가 딱 하나일 때만 잇는다. 여러 개면 어느 것인지 알 수 없고, 없으면 저장 기간 밖이다 → 날짜만 알린다.

원문이 있어야 최초제출일을 읽을 수 있으므로 펀드 보유 종목 공시에서만 동작한다 (원문은 그 공시만 저장).
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from ..db.models import Disclosure, DisclosureDocument
from . import document

# 날짜가 옆 칸에 있으면 text_of 가 칸 사이에 " | " 를 넣는다.
# DART 서식은 "정정대상 공시서류의 최초제출일", 거래소 공시는 "정정관련 공시서류제출일" (2026-12-20 실제 정정 공시로 확인)
FIRST_FILED = re.compile(r"(?:최초\s*제출일|공시서류\s*제출일)[\s:|]*(\d{4})\s*[년.\-/]\s*(\d{1,2})\s*[월.\-/]\s*(\d{1,2})")


def first_filed(blocks: list[dict]) -> date | None:
    """정정 공시 원문에서 '정정대상 공시서류의 최초제출일'. 못 찾으면 None."""
    head = "\n".join(document.text_of(b) for b in blocks[:20])
    m = FIRST_FILED.search(head)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _ref(r: Disclosure) -> dict:
    return {"rcept_no": r.rcept_no, "rcept_dt": r.rcept_dt.isoformat(), "title": r.title}


def links(s, stock_code: str | None) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """한 종목의 정정 관계. 반환: ({정정 공시: correction_of}, {원래 공시: [정정 공시 …]})."""
    of: dict[str, dict] = {}
    by: dict[str, list[dict]] = {}
    if not stock_code:
        return of, by
    rows = s.execute(select(Disclosure, DisclosureDocument.blocks)
                     .join(DisclosureDocument, DisclosureDocument.rcept_no == Disclosure.rcept_no)
                     .where(Disclosure.stock_code == stock_code, Disclosure.corrected.is_(True),
                            DisclosureDocument.status == "ok")).all()
    for c, blocks in rows:
        day = first_filed(blocks)
        found = [] if day is None else list(s.scalars(select(Disclosure).where(
            Disclosure.corp_code == c.corp_code, Disclosure.title == c.title, Disclosure.rcept_dt == day,
            Disclosure.rcept_no < c.rcept_no,
            Disclosure.flr_nm.is_(None) if c.flr_nm is None else Disclosure.flr_nm == c.flr_nm)))
        original = found[0] if len(found) == 1 else None
        of[c.rcept_no] = {"first_filed": day.isoformat() if day else None,
                          "original": _ref(original) if original else None, "n_candidates": len(found)}
        if original:
            by.setdefault(original.rcept_no, []).append(_ref(c))
    for v in by.values():
        v.sort(key=lambda x: x["rcept_no"], reverse=True)  # 가장 최근 정정이 먼저
    return of, by
