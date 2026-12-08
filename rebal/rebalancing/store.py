"""리밸런싱 계획(Plan)을 run 폴더에 저장·복원한다 (core.runs 위에 얹는 업무별 저장 형식).

outputs/<asof>/<run_id>/
  run.json              입력 파일 해시, 설정 스냅숏, 포트폴리오·계획 요약, 단계별 상태
  orders.csv            주문 후보 (정본)
  positions_before.csv  주문 전 종목별 상태
  positions_after.csv   주문 전후 종목별 상태
"""

from __future__ import annotations

import pandas as pd

from ..core import paths, runs
from .engine import Plan
from .portfolio import MarketData, Portfolio


def save_plan(plan: Plan, md: MarketData, constraints: dict, run_id: str | None = None) -> str:
    """run_id 를 주면 API 가 미리 만들어 둔 run 에 채운다 (F3, 워커 실행)."""
    p = plan.portfolio
    run_id, d = runs.create(p.asof, p.fund_id, "rebalancing", {
        "fund_id": p.fund_id,
        "inputs": runs.file_hashes(md.input_files),
        "constraints_sha256": paths.sha256_file(paths.config_dir() / "constraints.yaml"),
        "constraints_snapshot": constraints,
        "portfolio": {"nav_krw": p.nav_krw, "cash_krw": p.cash_krw, "target_cash_weight": p.target_cash_weight},
        "plan": {"cash_after_krw": plan.cash_after_krw, "nav_after_krw": plan.nav_after_krw,
                 "buffer_krw": plan.buffer_krw, "total_cost_krw": plan.total_cost_krw,
                 "scaled": plan.scaled, "notes": plan.notes},
        "steps": {"computed": True},
    }, run_id=run_id)
    plan.orders.to_csv(d / "orders.csv", index=False)
    plan.after.to_csv(d / "positions_after.csv", index=False)
    p.positions.to_csv(d / "positions_before.csv", index=False)
    runs.register_artifact(run_id, "orders.csv")  # 내려받을 수 있는 파일로 등록 (F3)
    return run_id


def load_plan(run_id: str) -> tuple[Plan, dict]:
    """저장된 run에서 Plan을 복원한다. 설정은 계산 당시 스냅숏을 쓴다 (나중에 설정이 바뀌어도 같은 판단)."""
    d = runs.run_dir(run_id)
    meta = runs.read_meta(run_id)
    if meta.get("kind") != "rebalancing":
        raise ValueError(f"{run_id}는 리밸런싱 run 이 아님 (kind={meta.get('kind')})")
    dt = {"ticker": str}
    before = pd.read_csv(d / "positions_before.csv", dtype=dt)
    after = pd.read_csv(d / "positions_after.csv", dtype=dt)
    orders = pd.read_csv(d / "orders.csv", dtype=dt)
    for c in ("quantity", "ref_price", "est_amount", "est_cost"):
        if c in orders:
            orders[c] = orders[c].astype(int)
    p = Portfolio(meta["fund_id"], paths.parse_asof(meta["asof"]), meta["portfolio"]["cash_krw"],
                  meta["portfolio"]["nav_krw"], before, meta["portfolio"]["target_cash_weight"])
    pl = meta["plan"]
    plan = Plan(p, orders, after, pl["cash_after_krw"], pl["nav_after_krw"], pl["buffer_krw"],
                pl["total_cost_krw"], pl["scaled"], pl["notes"])
    return plan, meta


def constraints_of(meta: dict) -> dict:
    return meta["constraints_snapshot"]
