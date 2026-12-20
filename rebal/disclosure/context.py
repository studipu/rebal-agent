"""공시의 맥락: 정정·후속·연속 보고·정기·새 사건 중 무엇인가, 앞선 관련 공시는 무엇인가 (에이전트 A 단계).

코드가 단서로 **후보**를 정한다. 다음 단계(B)의 에이전트는 이 후보와 근거를 보고 최종 판단·설명을 쓴다.
- 정정(변경): 정정 공시. 원래 공시는 corrections, 바뀐 값은 changes 가 찾는다.
- 후속: 앞선 결정의 결과·확정 (아래 FOLLOW_UPS 표 + [발행조건확정] 접두어). 같은 회사의 앞선 공시 중 표에 맞는 것.
- 연속 보고: 같은 제출인이 같은 제목으로 이어서 내는 보고 (임원·주요주주 소유, 대량보유, 최대주주 등 지분 변동).
- 정기·일상: 정기보고서·IR·주주총회 등 분류 규칙상 일상 공시.
- 관련 가능: 위에 해당하지 않지만 같은 분류의 앞선 공시가 있음 (후속인지 사람이·에이전트가 확인).
- 새 사건: 과거 이력(받아 둔 기간) 안에 같은 분류의 공시가 없음. 받아 둔 기간이 짧으면 "판단 근거 부족"으로.
찾아본 범위(이력 시작일)를 늘 함께 돌려준다 — "1년 안에 없음"과 "2주 안에 없음"은 다른 말이다.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from ..db.models import Company, Disclosure

# (뒤 공시 제목에 들어 있는 말, 앞선 공시 제목에 들어 있을 말들) — 공백을 빼고 비교
FOLLOW_UPS = [
    ("자기주식취득결과보고서", ["자기주식취득결정", "자기주식취득신탁계약체결결정"]),
    ("자기주식처분결과보고서", ["자기주식처분결정"]),
    ("신탁계약해지결과보고서", ["신탁계약해지결정", "자기주식취득신탁계약체결결정"]),
    ("증권발행실적보고서", ["증권신고서", "유상증자결정"]),
    ("증권발행결과", ["유상증자결정", "증권신고서"]),
    # 거래소의 조회공시 요구(질문)에 대한 회사의 답변 → 앞선 요구. 요구 자체는 후속이 아니다 (실데이터로 오판 확인 후 고침)
    ("에대한답변", ["조회공시요구"]),
    ("풍문또는보도에대한해명", ["조회공시요구"]),
    ("주주총회결과", ["주주총회소집"]),
    ("감자완료", ["감자결정"]),
    ("합병등종료보고서", ["합병결정", "분할결정", "주식교환"]),
]
SERIES = ["임원ㆍ주요주주특정증권등소유상황보고서", "임원·주요주주특정증권등소유상황보고서", "주식등의대량보유상황보고서",
          "최대주주등소유주식변동신고서"]
ROUTINE = {"periodic_report", "insider_holding", "ir", "shareholders_meeting", "group_disclosure"}
FULL_HISTORY_DAYS = 330  # 이력이 이만큼 이상이면 "1년 안에 관련 공시 없음"이라고 말할 수 있다
LABEL = {"correction": "정정 (이미 발표한 내용 변경)", "follow_up": "후속 (앞선 결정의 결과·확정)",
         "series": "연속 보고", "related": "같은 분류의 앞선 공시가 있음 (후속인지 확인 필요)",
         "routine": "정기·일상 공시", "new": "새 사건 (받아 둔 기간 안에 관련 공시 없음)",
         "unknown": "판단 근거 부족 (과거 이력이 짧음)"}


def _n(s: str) -> str:
    return re.sub(r"\s", "", s)


def _ref(r: Disclosure, relation: str) -> dict:
    return {"rcept_no": r.rcept_no, "rcept_dt": r.rcept_dt.isoformat(), "title": r.title, "relation": relation}


def _earlier(s, r: Disclosure, since: date | None):
    q = (select(Disclosure).where(Disclosure.corp_code == r.corp_code, Disclosure.rcept_no != r.rcept_no,
                                  Disclosure.rcept_dt <= r.rcept_dt)
         .order_by(Disclosure.rcept_dt.desc(), Disclosure.rcept_no.desc()))
    if since:
        q = q.where(Disclosure.rcept_dt >= since)
    return [x for x in s.scalars(q) if x.rcept_dt < r.rcept_dt or x.rcept_no < r.rcept_no]


def history_since(s, r: Disclosure) -> date | None:
    """이 회사의 공시를 언제부터 받아 두었나: 과거 이력을 받았으면 그날, 아니면 저장된 가장 이른 공시일."""
    c = s.get(Company, r.corp_code)
    first = s.scalar(select(Disclosure.rcept_dt).where(Disclosure.corp_code == r.corp_code)
                     .order_by(Disclosure.rcept_dt).limit(1))
    if c is not None and c.history_since and (first is None or c.history_since <= first):
        return c.history_since
    return first


def context(s, r: Disclosure, correction_of: dict | None) -> dict:
    """{kind, label, history_since, history_days, prior: [{rcept_no, rcept_dt, title, relation}]}"""
    since = history_since(s, r)
    days = (r.rcept_dt - since).days if since else 0
    earlier = _earlier(s, r, since)
    title = _n(r.title)
    prior: list[dict] = []
    kind = None

    if r.corrected:
        kind = "correction"
        if correction_of and correction_of.get("original"):
            o = correction_of["original"]
            prior.append({**o, "relation": "정정 대상 (원래 공시)"})
    if kind is None and r.report_nm.startswith("[발행조건확정]"):
        found = [x for x in earlier if _n(x.title) == title][:1]
        if found:
            kind, prior = "follow_up", [_ref(found[0], "발행조건 확정 전 공시")]
    if kind is None:
        for after, befores in FOLLOW_UPS:
            if after in title:
                found = [x for x in earlier if any(b in _n(x.title) for b in befores) and after not in _n(x.title)][:3]
                if found:
                    kind, prior = "follow_up", [_ref(x, "앞선 결정·요구") for x in found]
                break
    if kind is None and any(_n(t) in title for t in SERIES):
        found = [x for x in earlier if _n(x.title) == title and (x.flr_nm or "") == (r.flr_nm or "")][:1]
        kind = "series"
        prior = [_ref(found[0], "같은 제출인의 직전 보고")] if found else []
    if kind is None and r.category in ROUTINE:
        kind = "routine"
    if kind is None:
        same = [x for x in earlier if x.category == r.category and r.category != "other"][:3]
        if same:
            kind, prior = "related", [_ref(x, "같은 분류의 앞선 공시 (관련 여부 확인 필요)") for x in same]
        else:
            kind = "new" if days >= FULL_HISTORY_DAYS else "unknown"
    return {"kind": kind, "label": LABEL[kind], "history_since": since.isoformat() if since else None,
            "history_days": days, "prior": prior}

