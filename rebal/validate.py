"""주문 검증 (SPEC 7장). 하나라도 실패하면 주문지를 만들지 않는다.

V4·V5는 엔진의 함수를 쓰지 않고 이 모듈 안에서 독립적으로 다시 계산한다.
엔진에 버그가 있으면 같은 버그를 공유하지 않는 코드가 잡아내게 하기 위해서다.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .engine import Plan

TOL_WEIGHT = 1e-9


def _fee(amount: int, rate: float) -> int:
    return int((Decimal(amount) * Decimal(str(rate))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _r(rule, desc, passed, details=None):
    return {"rule": rule, "desc": desc, "passed": bool(passed), "details": details or []}


def validate(plan: Plan, trading: dict) -> dict:
    p = plan.portfolio
    orders = plan.orders
    held = dict(zip(p.positions["ticker"], p.positions["quantity"]))
    price = dict(zip(p.positions["ticker"], p.positions["price_krw"]))
    lot = int(trading.get("lot_size_default", 1))
    results = []

    # V1 매도 수량 ≤ 보유 수량
    bad = [
        {"ticker": o.ticker, "sell": int(o.quantity), "held": int(held.get(o.ticker, 0))}
        for o in orders.itertuples() if o.side == "SELL" and o.quantity > held.get(o.ticker, 0)
    ]
    results.append(_r("V1", "매도 수량 ≤ 보유 수량", not bad, bad))

    # V2 수량은 양의 정수, lot 배수
    bad = [{"ticker": o.ticker, "quantity": o.quantity} for o in orders.itertuples()
           if not (isinstance(o.quantity, (int,)) or float(o.quantity).is_integer())
           or o.quantity <= 0 or int(o.quantity) % lot != 0]
    results.append(_r("V2", f"수량은 양의 정수이고 {lot}주 단위", not bad, bad))

    # 독립 재계산: 주문 금액, 비용, 결제일 현금
    sell_in = buy_out = cost = 0
    amount_mismatch = []
    for o in orders.itertuples():
        amt = int(o.quantity) * int(price[o.ticker])
        if amt != o.est_amount or int(o.ref_price) != int(price[o.ticker]):
            amount_mismatch.append({"ticker": o.ticker, "engine": int(o.est_amount), "recalc": amt})
        if o.side == "SELL":
            c = _fee(amt, trading["sell_fee_rate"]) + _fee(amt, trading["sell_tax_rate"])
            sell_in += amt - c
        else:
            c = _fee(amt, trading["buy_fee_rate"])
            buy_out += amt + c
        cost += c
        if c != o.est_cost:
            amount_mismatch.append({"ticker": o.ticker, "engine_cost": int(o.est_cost), "recalc_cost": c})
    cash_after = p.cash_krw + sell_in - buy_out

    # V3 결제일 현금 ≥ 버퍼
    buffer = plan.buffer_krw
    results.append(_r("V3", "결제일(T+2) 예상 현금 ≥ 현금 버퍼", cash_after >= buffer,
                      [] if cash_after >= buffer else [{"cash_after": cash_after, "buffer": buffer}]))

    # V4 금액·비용 독립 재계산 일치
    results.append(_r("V4", "주문 금액·비용 독립 재계산 일치", not amount_mismatch and cash_after == plan.cash_after_krw,
                      amount_mismatch + ([] if cash_after == plan.cash_after_krw
                                         else [{"engine_cash_after": plan.cash_after_krw, "recalc": cash_after}])))

    # V5 NAV 보존: 주문 후 NAV = 주문 전 NAV − 비용 (±1원)
    qty_after = dict(held)
    for o in orders.itertuples():
        qty_after[o.ticker] = qty_after.get(o.ticker, 0) + (o.quantity if o.side == "BUY" else -o.quantity)
    nav_after = sum(q * price[t] for t, q in qty_after.items()) + cash_after
    ok = abs(nav_after - (p.nav_krw - cost)) <= 1
    results.append(_r("V5", "주문 후 NAV = 주문 전 NAV − 비용", ok,
                      [] if ok else [{"nav_before": p.nav_krw, "cost": cost, "nav_after": nav_after}]))

    # V6 거래한 종목의 |drift|가 커지지 않음
    target = dict(zip(p.positions["ticker"], p.positions["target_weight"]))
    worse = []
    for o in orders.itertuples():
        before = abs(held.get(o.ticker, 0) * price[o.ticker] / p.nav_krw - target.get(o.ticker, 0.0))
        after = abs(qty_after[o.ticker] * price[o.ticker] / nav_after - target.get(o.ticker, 0.0))
        if after > before + TOL_WEIGHT:
            worse.append({"ticker": o.ticker, "drift_before": round(before, 6), "drift_after": round(after, 6)})
    results.append(_r("V6", "거래한 종목의 목표 이탈이 커지지 않음", not worse, worse))

    # 효과 지표 (검증이 아니라 기록)
    thr = trading["drift_threshold"]
    a = plan.after
    metrics = {
        "M1_off_target_before": int((a["drift_before"].abs() >= thr - 1e-12).sum()),
        "M1_off_target_after": int((a["drift_after"].abs() >= thr - 1e-12).sum()),
        "M2_abs_drift_sum_before": round(float(a["drift_before"].abs().sum()), 6),
        "M2_abs_drift_sum_after": round(float(a["drift_after"].abs().sum()), 6),
        "M3_est_cost_krw": int(cost),
    }
    return {"passed": all(r["passed"] for r in results), "failed": [r["rule"] for r in results if not r["passed"]],
            "results": results, "metrics": metrics}
