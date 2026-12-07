"""리밸런싱 주문 계산 (SPEC 5장).

규칙 요약
1. NAV = Σ(수량 × 종가) + 현금
2. drift = 현재 비중 − 목표 비중
3. |drift| ≥ drift_threshold 종목만 거래
4. 목표 수량 = floor(목표 비중 × NAV / 종가 / lot) × lot
5. 주문 수량 = 목표 수량 − 현재 수량, 금액 < min_trade_krw 이면 제외
6. 매도 먼저. 매수 총액이 가용 현금을 넘으면 비율 축소 후, 남은 돈을 부족 비중이 큰 종목부터 1 lot씩 배정

금액은 모두 원 단위 정수로 계산한다 (부동소수 오차로 결과가 달라지지 않게).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from .portfolio import Portfolio

EPS = 1e-12


def round_krw(x: float | Decimal) -> int:
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def fee(amount: int, rate: float) -> int:
    return round_krw(Decimal(amount) * Decimal(str(rate)))


def buy_cost(amount: int, t: dict) -> int:
    """매수 시 나가는 돈 = 금액 + 수수료"""
    return amount + fee(amount, t["buy_fee_rate"])


def sell_net(amount: int, t: dict) -> int:
    """매도 시 들어오는 돈 = 금액 − 수수료 − 거래세"""
    return amount - fee(amount, t["sell_fee_rate"]) - fee(amount, t["sell_tax_rate"])


@dataclass
class Plan:
    portfolio: Portfolio
    orders: pd.DataFrame
    after: pd.DataFrame  # 주문 후 종목별 수량·비중
    cash_after_krw: int
    nav_after_krw: int
    buffer_krw: int
    total_cost_krw: int
    scaled: bool
    notes: list[str] = field(default_factory=list)


ORDER_COLUMNS = [
    "fund_id", "ticker", "name", "side", "quantity", "ref_price", "est_amount", "est_cost",
    "weight_before", "weight_after", "target_weight", "drift_before", "drift_after", "scaled",
]


def compute(p: Portfolio, trading: dict) -> Plan:
    t = trading
    lot = int(t.get("lot_size_default", 1))
    nav = p.nav_krw
    thr = t["drift_threshold"]
    min_trade = t["min_trade_krw"]
    buffer = math.ceil(nav * t["cash_buffer_ratio"])
    notes: list[str] = []

    pos = p.positions.copy()
    pos["target_qty"] = [
        (math.floor(tw * nav / price / lot) * lot) for tw, price in zip(pos["target_weight"], pos["price_krw"])
    ]
    pos["delta"] = pos["target_qty"] - pos["quantity"]
    pos["is_candidate"] = pos["drift"].abs() >= thr - EPS
    pos["order_qty"] = 0  # 부호 있는 주문 수량 (+매수 / −매도)

    # 매도: 후보 중 delta < 0, 금액 >= 최소 금액
    sells = pos[pos["is_candidate"] & (pos["delta"] < 0)]
    for i, r in sells.iterrows():
        if -r["delta"] * r["price_krw"] >= min_trade:
            pos.at[i, "order_qty"] = int(r["delta"])
        else:
            notes.append(f"{r['ticker']} 매도 {-r['delta']}주: 최소 주문금액 미만으로 제외")

    # 매수 희망
    want = {}
    for i, r in pos[pos["is_candidate"] & (pos["delta"] > 0)].iterrows():
        if r["delta"] * r["price_krw"] >= min_trade:
            want[i] = int(r["delta"])
        else:
            notes.append(f"{r['ticker']} 매수 {r['delta']}주: 최소 주문금액 미만으로 제외")

    sell_in = sum(sell_net(int(-q * pr), t) for q, pr in zip(pos["order_qty"], pos["price_krw"]) if q < 0)
    available = p.cash_krw + sell_in - buffer

    def need(qmap: dict) -> int:
        return sum(buy_cost(q * int(pos.at[i, "price_krw"]), t) for i, q in qmap.items() if q > 0)

    scaled = False
    buys = dict(want)
    if want and need(want) > available:  # 매수 희망이 있을 때만 (없으면 0으로 나누기)
        scaled = True
        k = max(available, 0) / need(want)
        notes.append(f"매수 필요 {need(want):,}원 > 가용 {available:,}원: 매수를 비율 {k:.4f}로 축소")
        # 1) 비율 축소 후 lot 내림
        buys = {i: (math.floor(q * k / lot) * lot) for i, q in want.items()}
        # 2) 축소 후 최소 금액 미만은 제외 (그 돈은 3단계에서 다시 배정)
        for i, q in list(buys.items()):
            if q * pos.at[i, "price_krw"] < min_trade:
                if q > 0:
                    notes.append(f"{pos.at[i, 'ticker']} 축소 후 최소 주문금액 미만으로 제외")
                buys[i] = 0
        # 3) 남은 돈: 부족 비중이 가장 큰 종목부터 1 lot씩 (동률이면 ticker 오름차순)
        live = [i for i, q in buys.items() if q > 0]
        while True:
            left = available - need(buys)
            best = None
            for i in live:
                if buys[i] + lot > want[i]:
                    continue
                price = int(pos.at[i, "price_krw"])
                inc = buy_cost((buys[i] + lot) * price, t) - buy_cost(buys[i] * price, t)
                if inc > left:
                    continue
                shortfall = pos.at[i, "target_weight"] - (pos.at[i, "quantity"] + buys[i]) * price / nav
                key = (-shortfall, pos.at[i, "ticker"])
                if best is None or key < best[0]:
                    best = (key, i)
            if best is None:
                break
            buys[best[1]] += lot

    for i, q in buys.items():
        pos.at[i, "order_qty"] = q

    # 주문 후 상태
    pos["qty_after"] = pos["quantity"] + pos["order_qty"]
    buy_out = sum(buy_cost(int(q * pr), t) for q, pr in zip(pos["order_qty"], pos["price_krw"]) if q > 0)
    cash_after = p.cash_krw + sell_in - buy_out
    nav_after = int((pos["qty_after"] * pos["price_krw"]).sum()) + cash_after
    total_cost = nav - nav_after
    pos["weight_after"] = pos["qty_after"] * pos["price_krw"] / nav_after
    pos["drift_after"] = pos["weight_after"] - pos["target_weight"]

    rows = []
    for idx, r in pos[pos["order_qty"] != 0].iterrows():
        q = int(abs(r["order_qty"]))
        amount = q * int(r["price_krw"])
        side = "BUY" if r["order_qty"] > 0 else "SELL"
        cost = (fee(amount, t["buy_fee_rate"]) if side == "BUY"
                else fee(amount, t["sell_fee_rate"]) + fee(amount, t["sell_tax_rate"]))
        rows.append(
            {
                "fund_id": p.fund_id,
                "ticker": r["ticker"],
                "name": r["name"],
                "side": side,
                "quantity": q,
                "ref_price": int(r["price_krw"]),
                "est_amount": amount,
                "est_cost": cost,
                "weight_before": round(float(r["weight"]), 6),
                "weight_after": round(float(r["weight_after"]), 6),
                "target_weight": round(float(r["target_weight"]), 6),
                "drift_before": round(float(r["drift"]), 6),
                "drift_after": round(float(r["drift_after"]), 6),
                "scaled": bool(scaled and side == "BUY" and q < want.get(idx, q)),
            }
        )
    orders = pd.DataFrame(rows, columns=ORDER_COLUMNS)
    # 매도 먼저, 그다음 매수. 같은 구분 안에서는 ticker 순 (결정성)
    if not orders.empty:
        orders["_s"] = orders["side"].map({"SELL": 0, "BUY": 1})
        orders = orders.sort_values(["_s", "ticker"]).drop(columns="_s").reset_index(drop=True)

    after = pos[["ticker", "name", "quantity", "order_qty", "qty_after", "price_krw", "weight", "weight_after",
                 "target_weight", "drift", "drift_after"]].rename(columns={"quantity": "qty_before",
                                                                          "weight": "weight_before",
                                                                          "drift": "drift_before"})
    return Plan(p, orders, after.reset_index(drop=True), int(cash_after), int(nav_after), buffer,
                int(total_cost), scaled, notes)
