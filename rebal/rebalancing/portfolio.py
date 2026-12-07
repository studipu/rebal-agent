"""정규화된 데이터를 읽어 펀드별 포트폴리오(NAV·비중·drift)를 만든다."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from ..core import paths
from .adapters import admin, vendor
from .adapters.common import AdapterError, normalize_ticker


@dataclass
class MarketData:
    asof: date
    prices: pd.DataFrame  # ticker, name, price_krw, shares_outstanding
    holdings: pd.DataFrame  # fund_id, ticker, quantity
    cash: pd.DataFrame  # fund_id, cash_krw
    targets: pd.DataFrame  # fund_id, ticker, target_weight (CASH 포함)
    input_files: dict[str, Path] = field(default_factory=dict)

    @property
    def fund_ids(self) -> list[str]:
        return sorted(self.cash["fund_id"].unique().tolist())


@dataclass
class Portfolio:
    fund_id: str
    asof: date
    cash_krw: int
    nav_krw: int
    positions: pd.DataFrame  # ticker, name, quantity, price_krw, value_krw, weight, target_weight, drift
    target_cash_weight: float


def input_paths(asof: date) -> dict[str, Path]:
    d, s = paths.data_dir(), paths.ymd(asof)
    return {
        "vendor_prices": d / "vendor" / f"prices_{s}.csv",
        "admin_holdings": d / "admin" / f"holdings_{s}.xlsx",
        "target_weights": d / "model" / f"target_weights_{s}.csv",
    }


def load_targets(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"fund_id": str, "ticker": str, "target_weight": float})
    df["ticker"] = [t if t == "CASH" else normalize_ticker(t) for t in df["ticker"]]
    for fund_id, g in df.groupby("fund_id"):
        total = g["target_weight"].sum()
        if abs(total - 1.0) > 1e-6:
            raise AdapterError(f"{path.name}: {fund_id} 목표 비중 합계 {total:.6f} != 1.0")
        if (g["target_weight"] < 0).any():
            raise AdapterError(f"{path.name}: {fund_id} 음수 목표 비중")
    return df


def load_market_data(asof=None) -> MarketData:
    asof = paths.parse_asof(asof)
    files = input_paths(asof)
    for k, p in files.items():
        if not p.exists():
            raise FileNotFoundError(f"{k} 파일 없음: {p} (scripts/make_data.py 실행 필요)")
    prices = vendor.load_prices(files["vendor_prices"])
    holdings, cash = admin.load_holdings(files["admin_holdings"])
    targets = load_targets(files["target_weights"])

    known = set(prices["ticker"])
    for label, tickers in (
        ("보유내역", set(holdings["ticker"])),
        ("목표비중", set(targets["ticker"]) - {"CASH"}),
    ):
        unknown = tickers - known
        if unknown:
            raise AdapterError(f"{label}에 가격 파일에 없는 종목 {sorted(unknown)}")
    return MarketData(asof, prices, holdings, cash, targets, files)


def build_portfolio(md: MarketData, fund_id: str) -> Portfolio:
    if fund_id not in md.fund_ids:
        raise KeyError(f"알 수 없는 펀드: {fund_id} (가능: {md.fund_ids})")
    cash = int(md.cash.loc[md.cash["fund_id"] == fund_id, "cash_krw"].iloc[0])
    h = md.holdings[md.holdings["fund_id"] == fund_id][["ticker", "quantity"]]
    t = md.targets[md.targets["fund_id"] == fund_id]
    target_cash = float(t.loc[t["ticker"] == "CASH", "target_weight"].sum())
    t = t[t["ticker"] != "CASH"][["ticker", "target_weight"]]

    # 보유 종목 ∪ 목표 종목. 목표에 없는 보유 종목은 목표 0 (전량 매도 후보)
    pos = h.merge(t, on="ticker", how="outer")
    pos["quantity"] = pos["quantity"].fillna(0).astype(int)
    pos["target_weight"] = pos["target_weight"].fillna(0.0)
    pos = pos.merge(md.prices[["ticker", "name", "price_krw"]], on="ticker", how="left")
    pos["value_krw"] = pos["quantity"] * pos["price_krw"]
    nav = int(pos["value_krw"].sum()) + cash
    pos["weight"] = pos["value_krw"] / nav
    pos["drift"] = pos["weight"] - pos["target_weight"]
    pos = pos[["ticker", "name", "quantity", "price_krw", "value_krw", "weight", "target_weight", "drift"]]
    return Portfolio(fund_id, md.asof, cash, nav, pos.sort_values("ticker").reset_index(drop=True), target_cash)


def summary(p: Portfolio, drift_threshold: float) -> dict:
    off = p.positions[p.positions["drift"].abs() >= drift_threshold - 1e-12]
    return {
        "fund_id": p.fund_id,
        "asof": p.asof.isoformat(),
        "nav_krw": p.nav_krw,
        "cash_krw": p.cash_krw,
        "cash_weight": round(p.cash_krw / p.nav_krw, 6),
        "n_positions": int((p.positions["quantity"] > 0).sum()),
        "n_off_target": int(len(off)),
        "off_target": [
            {
                "ticker": r.ticker,
                "name": r.name,
                "weight": round(r.weight, 6),
                "target_weight": round(r.target_weight, 6),
                "drift": round(r.drift, 6),
            }
            for r in off.itertuples()
        ],
    }
