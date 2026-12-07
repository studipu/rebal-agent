"""실행(run) 단위 저장소 (SPEC 10장).

MCP 도구들은 주문 데이터를 에이전트를 거쳐 주고받지 않는다. compute 단계가 결과를 run 폴더에 저장하고
run_id만 돌려준다. 이후 도구는 run_id로 저장된 결과를 다시 읽는다 (SPEC 0-2 원칙 2).

outputs/<asof>/<run_id>/
  run.json            입력 파일 해시, 설정 해시, 코드 버전, 단계별 상태
  orders.csv          주문 후보 (정본)
  positions_after.csv 주문 전후 종목별 상태
  positions_before.csv
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict  # noqa: F401  (확장용)
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import yaml

from . import paths
from .engine import Plan
from .portfolio import MarketData, Portfolio

RUN_ID_RE = re.compile(r"^(\d{8})_([A-Z0-9-]+)_(\d{2})$")


def run_dir(run_id: str) -> Path:
    m = RUN_ID_RE.match(run_id)
    if not m:
        raise ValueError(f"run_id 형식 오류: {run_id} (예: 20261210_FUND-B_01)")
    asof = datetime.strptime(m.group(1), "%Y%m%d").date()
    d = paths.outputs_dir() / asof.isoformat() / run_id
    return d


def new_run_id(asof: date, fund_id: str) -> str:
    base = paths.outputs_dir() / asof.isoformat()
    prefix = f"{paths.ymd(asof)}_{fund_id}_"
    seq = 1
    if base.exists():
        seqs = [int(p.name[len(prefix):]) for p in base.iterdir() if p.is_dir() and p.name.startswith(prefix)
                and p.name[len(prefix):].isdigit()]
        seq = max(seqs, default=0) + 1
    return f"{prefix}{seq:02d}"


def save_plan(plan: Plan, md: MarketData, constraints: dict) -> str:
    p = plan.portfolio
    run_id = new_run_id(p.asof, p.fund_id)
    d = run_dir(run_id)
    d.mkdir(parents=True, exist_ok=False)
    plan.orders.to_csv(d / "orders.csv", index=False)
    plan.after.to_csv(d / "positions_after.csv", index=False)
    p.positions.to_csv(d / "positions_before.csv", index=False)
    meta = {
        "run_id": run_id,
        "fund_id": p.fund_id,
        "asof": p.asof.isoformat(),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "code_version": paths.code_version(),
        "inputs": {k: {"path": str(v.relative_to(paths.root())), "sha256": paths.sha256_file(v)}
                   for k, v in md.input_files.items()},
        "constraints_sha256": paths.sha256_file(paths.config_dir() / "constraints.yaml"),
        "constraints_snapshot": constraints,
        "portfolio": {"nav_krw": p.nav_krw, "cash_krw": p.cash_krw, "target_cash_weight": p.target_cash_weight},
        "plan": {"cash_after_krw": plan.cash_after_krw, "nav_after_krw": plan.nav_after_krw,
                 "buffer_krw": plan.buffer_krw, "total_cost_krw": plan.total_cost_krw,
                 "scaled": plan.scaled, "notes": plan.notes},
        "steps": {"computed": True},
    }
    write_meta(run_id, meta)
    return run_id


def read_meta(run_id: str) -> dict:
    f = run_dir(run_id) / "run.json"
    if not f.exists():
        raise FileNotFoundError(f"run 없음: {run_id}")
    return json.loads(f.read_text(encoding="utf-8"))


def write_meta(run_id: str, meta: dict) -> None:
    (run_dir(run_id) / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def update_step(run_id: str, step: str, value) -> dict:
    meta = read_meta(run_id)
    meta.setdefault("steps", {})[step] = value
    write_meta(run_id, meta)
    return meta


def load_plan(run_id: str) -> tuple[Plan, dict]:
    """저장된 run에서 Plan을 복원한다. 설정은 계산 당시 스냅숏을 쓴다 (나중에 설정이 바뀌어도 같은 판단)."""
    d = run_dir(run_id)
    meta = read_meta(run_id)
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


def dump_yaml(obj) -> str:
    return yaml.safe_dump(obj, allow_unicode=True, sort_keys=False)
