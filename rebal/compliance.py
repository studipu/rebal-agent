"""주문 전 한도 점검 (SPEC 6장). 계산 후, 검증 전에 실행한다.

규칙 수치와 심각도(block / warn)는 config/constraints.yaml 에 있다. 모두 가정한 규칙이다.
- C1 주문 후 단일 종목 비중 ≤ limit
- C2 매매금액 합계 / NAV ≤ limit
- C3 매매 금지 종목 거래 없음
"""

from __future__ import annotations

from .engine import Plan


def _result(rule, desc, severity, passed, details):
    return {"rule": rule, "desc": desc, "severity": severity, "passed": passed, "details": details}


def check(plan: Plan, compliance_cfg: dict) -> dict:
    results = []
    nav = plan.portfolio.nav_krw

    c = compliance_cfg.get("C1_single_stock_max")
    if c:
        lim = c["limit"]
        over = plan.after[plan.after["weight_after"] > lim + 1e-12]
        results.append(_result(
            "C1", f"주문 후 단일 종목 비중 ≤ {lim:.0%}", c["severity"], over.empty,
            [{"ticker": r.ticker, "name": r.name, "value": round(float(r.weight_after), 6), "limit": lim}
             for r in over.itertuples()],
        ))

    c = compliance_cfg.get("C2_max_turnover")
    if c:
        lim = c["limit"]
        traded = int(plan.orders["est_amount"].sum()) if not plan.orders.empty else 0
        ratio = traded / nav
        results.append(_result(
            "C2", f"매매금액 / NAV ≤ {lim:.0%}", c["severity"], ratio <= lim + 1e-12,
            [{"value": round(ratio, 6), "limit": lim, "traded_krw": traded}] if ratio > lim else [],
        ))

    c = compliance_cfg.get("C3_restricted_tickers")
    if c:
        restricted = {str(x).zfill(6) for x in (c.get("list") or [])}
        hit = plan.orders[plan.orders["ticker"].isin(restricted)] if not plan.orders.empty else plan.orders
        results.append(_result(
            "C3", "매매 금지 종목 거래 없음", c["severity"], hit.empty,
            [{"ticker": r.ticker, "name": r.name, "side": r.side} for r in hit.itertuples()],
        ))

    blocked = [r["rule"] for r in results if not r["passed"] and r["severity"] == "block"]
    warned = [r["rule"] for r in results if not r["passed"] and r["severity"] == "warn"]
    return {"passed": not blocked, "blocked_by": blocked, "warnings": warned, "results": results}


def report_rows(fund_id: str, asof: str, result: dict) -> list[dict]:
    """보고용 형식 (펀드·규칙·값·한도·판정). 공고 ④ '보고 데이터 작성·검증'과 연결되는 산출물."""
    rows = []
    for r in result["results"]:
        if r["details"]:
            for d in r["details"]:
                rows.append({"asof": asof, "fund_id": fund_id, "rule": r["rule"], "desc": r["desc"],
                             "ticker": d.get("ticker", ""), "value": d.get("value", ""),
                             "limit": d.get("limit", ""), "severity": r["severity"],
                             "result": "PASS" if r["passed"] else "FAIL"})
        else:
            rows.append({"asof": asof, "fund_id": fund_id, "rule": r["rule"], "desc": r["desc"], "ticker": "",
                         "value": "", "limit": "", "severity": r["severity"],
                         "result": "PASS" if r["passed"] else "FAIL"})
    return rows
