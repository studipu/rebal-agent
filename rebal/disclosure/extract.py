"""핵심 수치 추출 (SPEC 25장). 구조화 API 응답에서 코드가 꺼내고 계산한다.

- 유상증자(piicDecsn): 신주 수, 증자 전 발행주식 수, 희석률 = 신주 / 증자 전 주식 수, 자금 목적 합계, 증자 방식
- 전환사채(cvbdIsDecsn): 사채 총액, 전환가액, 전환 주식 수, 주식총수 대비 비율, 표면·만기 이자율

API 값은 '1,000,000', '-', '' 같은 문자열로 올 수 있어 to_number 로 정규화한다.
값이 없으면 None 으로 두고 브리핑에는 '-' 로 표시한다. 숫자를 지어내지 않는다.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

FUND_PURPOSE_FIELDS = {
    "fdpp_fclt": "시설자금", "fdpp_bsninh": "영업양수자금", "fdpp_op": "운영자금",
    "fdpp_dtrp": "채무상환자금", "fdpp_ocsa": "타법인증권취득자금", "fdpp_etc": "기타자금",
}


def to_number(v) -> Decimal | None:
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if s in ("", "-", "--"):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _match(rows: list[dict], rcept_no: str) -> dict | None:
    """같은 접수번호를 우선. 정정 공시는 접수번호가 달라 못 찾을 수 있다 → 그때는 None (추측하지 않음)."""
    for r in rows:
        if r.get("rcept_no") == rcept_no:
            return r
    return None


def rights_offering(rows: list[dict], rcept_no: str) -> dict | None:
    r = _match(rows, rcept_no)
    if not r:
        return None
    new = to_number(r.get("nstk_ostk_cnt"))
    before = to_number(r.get("bfic_tisstk_ostk"))
    purposes = {name: to_number(r.get(f)) for f, name in FUND_PURPOSE_FIELDS.items()}
    total = sum((v for v in purposes.values() if v is not None), Decimal(0))
    dilution = (new / before) if (new is not None and before) else None
    return {
        "type": "rights_offering",
        "figures": [
            ("신주 보통주 수(주)", new),
            ("증자 전 발행주식 수(주)", before),
            ("희석률(%)", (dilution * 100).quantize(Decimal("0.01")) if dilution is not None else None),
            ("조달 자금 합계(원)", total if total else None),
        ] + [(f"  {k}(원)", v) for k, v in purposes.items() if v],
        "text": [("증자 방식", r.get("ic_mthn") or "-")],
    }


def convertible_bond(rows: list[dict], rcept_no: str) -> dict | None:
    r = _match(rows, rcept_no)
    if not r:
        return None
    return {
        "type": "convertible_bond",
        "figures": [
            ("사채 총액(원)", to_number(r.get("bd_fta"))),
            ("전환가액(원)", to_number(r.get("cv_prc"))),
            ("전환 시 발행 주식 수(주)", to_number(r.get("cvisstk_cnt"))),
            ("주식총수 대비 비율(%)", to_number(r.get("cvisstk_tisstk_vs"))),
            ("표면이자율(%)", to_number(r.get("bd_intr_ex"))),
            ("만기이자율(%)", to_number(r.get("bd_intr_sf"))),
        ],
        "text": [("사채 만기일", r.get("bd_mtd") or "-")],
    }


EXTRACTORS = {"piicDecsn": rights_offering, "cvbdIsDecsn": convertible_bond}


def fmt(v: Decimal | None) -> str:
    """원본 표기의 소수 자릿수를 그대로 보존한다 ('4.80' → 4.80, '20.00' → 20.00, '2,000,000' → 2,000,000)."""
    if v is None:
        return "-"
    exp = v.as_tuple().exponent
    if isinstance(exp, int) and exp < 0:
        return f"{v:,.{-exp}f}"
    return f"{int(v):,}"
