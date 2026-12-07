"""리밸런싱 계산 (SPEC 5장)."""

from conftest import make_portfolio

from rebal.core import paths, runs
from rebal.rebalancing import engine, portfolio, service


def test_fund_on_target_makes_no_orders(trading):
    p = make_portfolio([("000001", 1000, 10_000, 0.5), ("000002", 500, 20_000, 0.5)], cash=0)
    plan = engine.compute(p, trading)
    assert plan.orders.empty


def test_small_drift_below_threshold_is_ignored(trading):
    # 0.5%p 이탈은 drift_threshold(1%p) 미만이라 거래하지 않는다
    p = make_portfolio([("000001", 1010, 10_000, 0.5), ("000002", 495, 20_000, 0.5)], cash=0)
    assert engine.compute(p, trading).orders.empty


def test_fund_a_normal_flow(home, trading):
    md = portfolio.load_market_data()
    plan = engine.compute(portfolio.build_portfolio(md, "FUND-A"), trading)
    assert not plan.scaled
    assert list(plan.orders["side"]) == ["SELL", "BUY", "BUY"]  # 매도 먼저
    assert set(plan.orders["ticker"]) == {"011470", "047120", "079260"}


def test_fund_b_tight_cash_scales_buys(home, trading):
    md = portfolio.load_market_data()
    plan = engine.compute(portfolio.build_portfolio(md, "FUND-B"), trading)
    assert plan.scaled
    buys = plan.orders[plan.orders["side"] == "BUY"]
    assert buys["scaled"].all()
    assert (buys["weight_after"] < buys["target_weight"]).all()  # 목표까지 못 샀음
    assert plan.cash_after_krw >= plan.buffer_krw  # 그래도 버퍼는 지킨다
    # 남은 현금으로는 어떤 매수 종목도 1주 더 살 수 없어야 한다 (잉여 배정이 끝까지 됨)
    left = plan.cash_after_krw - plan.buffer_krw
    assert all(engine.buy_cost(int(r.ref_price), trading) > left for r in buys.itertuples())


def test_leftover_cash_tie_broken_by_ticker(trading):
    """현금 부족 → 비율 축소(60→59, 40→39) 후 남은 돈으로 1주를 더 살 수 있다.
    두 종목의 부족 비중이 같으면(0.1%p) ticker 오름차순으로 000001이 받는다."""
    p = make_portfolio([("000001", 0, 10_000, 0.06), ("000002", 0, 10_000, 0.04), ("000003", 900, 10_000, 0.90)],
                       cash=1_000_000)
    plan = engine.compute(p, {**trading, "min_trade_krw": 0, "cash_buffer_ratio": 0.0})
    assert plan.scaled
    q = dict(zip(plan.orders["ticker"], plan.orders["quantity"]))
    assert q == {"000001": 60, "000002": 39}
    assert plan.cash_after_krw >= 0


def test_no_buys_and_negative_available_does_not_crash(trading):
    # 현금 0, 매수할 것도 없음 → 축소 단계에 들어가지 않아야 한다 (예전 0으로 나누기 버그)
    p = make_portfolio([("000001", 1000, 10_000, 0.5), ("000002", 500, 20_000, 0.5)], cash=0)
    assert engine.compute(p, trading).orders.empty


def test_same_input_same_orders(home):
    r1 = service.compute_rebalance("FUND-B")
    r2 = service.compute_rebalance("FUND-B")
    assert r1["run_id"] != r2["run_id"]
    f1 = runs.run_dir(r1["run_id"]) / "orders.csv"
    f2 = runs.run_dir(r2["run_id"]) / "orders.csv"
    assert paths.sha256_file(f1) == paths.sha256_file(f2)


def test_run_records_input_hashes(home):
    r = service.compute_rebalance("FUND-A")
    meta = runs.read_meta(r["run_id"])
    assert set(meta["inputs"]) == {"vendor_prices", "admin_holdings", "target_weights"}
    assert all(len(v["sha256"]) == 64 for v in meta["inputs"].values())
