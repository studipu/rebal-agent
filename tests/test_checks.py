"""한도 점검(SPEC 6장)과 검증(SPEC 7장). 실패하면 주문지가 만들어지지 않아야 한다."""

import pandas as pd
import yaml
from conftest import run_until_sheet

from rebal.core import paths, runs, tools
from rebal.rebalancing import service


def test_fund_c_c1_violation_blocks_order_sheet(home):
    run_id, sheet = run_until_sheet("FUND-C")
    assert sheet["refused"] is True
    assert "C1" in sheet["reason"] and "068440" in sheet["reason"]
    assert not (runs.run_dir(run_id) / "order_sheet.xlsx").exists()
    # 위반은 잘못 입력된 068440 한 종목뿐이어야 한다 (한도 경계 종목이 비용 때문에 같이 걸리지 않게)
    c = service.check_compliance(run_id)
    c1 = next(r for r in c["results"] if r["rule"] == "C1")
    assert [d["ticker"] for d in c1["details"]] == ["068440"]


def test_fund_a_and_b_pass(home):
    for f in ("FUND-A", "FUND-B"):
        run_id, sheet = run_until_sheet(f)
        assert "path" in sheet, sheet
        v = service.validate_orders(run_id)
        assert v["passed"]
        assert v["metrics"]["M1_off_target_after"] <= v["metrics"]["M1_off_target_before"]


def test_restricted_ticker_c3(home):
    f = paths.config_dir() / "constraints.yaml"
    cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
    cfg["compliance"]["C3_restricted_tickers"]["list"] = ["047120"]  # FUND-A 매수 종목
    f.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    run_id, sheet = run_until_sheet("FUND-A")
    assert sheet["refused"] and "C3" in sheet["reason"]


def test_turnover_c2_is_warning_only(home):
    f = paths.config_dir() / "constraints.yaml"
    cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
    cfg["compliance"]["C2_max_turnover"]["limit"] = 0.01
    f.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    run_id, sheet = run_until_sheet("FUND-A")
    assert "path" in sheet and sheet["warnings"] == ["C2"]


def _tamper(run_id, ticker, **changes):
    f = runs.run_dir(run_id) / "orders.csv"
    df = pd.read_csv(f, dtype={"ticker": str})
    for k, v in changes.items():
        df.loc[df["ticker"] == ticker, k] = v
    df.to_csv(f, index=False)


def test_oversell_fails_v1_and_no_sheet(home):
    r = service.compute_rebalance("FUND-A")
    run_id = r["run_id"]
    # 011470 매도 수량을 보유보다 많게 조작
    _tamper(run_id, "011470", quantity=10_000_000, est_amount=10_000_000 * 210_000)
    sheet = service.write_order_sheet(run_id)
    assert sheet["refused"] and "V1" in sheet["reason"]
    assert not (runs.run_dir(run_id) / "order_sheet.xlsx").exists()


def test_amount_mismatch_fails_v4(home):
    r = service.compute_rebalance("FUND-A")
    _tamper(r["run_id"], "047120", est_amount=1)
    v = service.validate_orders(r["run_id"])
    assert not v["passed"] and "V4" in v["failed"]


def test_agent_cannot_skip_checks(home):
    """에이전트가 check/validate를 부르지 않고 바로 write_order_sheet를 불러도 내부에서 다시 점검한다."""
    r = service.compute_rebalance("FUND-C")
    sheet = service.write_order_sheet(r["run_id"])
    assert sheet["refused"]


def test_refusals_are_audited(home):
    run_until_sheet("FUND-C")
    log = tools.get_audit_log()
    assert any(b["tool"] == "write_order_sheet" for b in log["blocked_or_failed"])
