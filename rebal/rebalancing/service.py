"""리밸런싱 업무 기능. MCP 서버와 CLI가 모두 이 함수들을 부른다.

각 함수는 JSON으로 바꿀 수 있는 dict를 돌려주고, 호출을 audit.jsonl 에 남긴다 (core.service_base.audited).
주문 데이터는 run 폴더에 있고, 함수 사이에서는 run_id만 오간다.
run 상태 조회·승인본 내보내기·실행 로그는 기능 공통이라 core.tools 에 있다.
"""

from __future__ import annotations

import json

from ..core import approval, calendar_kr, paths, runs
from ..core.service_base import Refused, audited
from . import compliance, email_draft, engine, orders, portfolio, store
from . import validate as val

# ---------------- 1단계 도구 ----------------

@audited("read_portfolio", action="view")
def read_portfolio(fund_id: str = "all", asof: str | None = None) -> dict:
    md = portfolio.load_market_data(asof)
    thr = paths.load_constraints()["trading"]["drift_threshold"]
    ids = md.fund_ids if fund_id in ("all", "", None) else [fund_id]
    return {"asof": md.asof.isoformat(), "drift_threshold": thr,
            "funds": [portfolio.summary(portfolio.build_portfolio(md, f), thr) for f in ids]}


@audited("compute_rebalance", action="run:rebalancing")
def compute_rebalance(fund_id: str, asof: str | None = None, run_id: str | None = None) -> dict:
    """run_id: 워커가 실행할 때 API 가 미리 만들어 둔 run (없으면 새로 만든다)."""
    md = portfolio.load_market_data(asof)
    cons = paths.load_constraints()
    p = portfolio.build_portfolio(md, fund_id)
    plan = engine.compute(p, cons["trading"])
    run_id = store.save_plan(plan, md, cons, run_id=run_id)
    o = plan.orders
    return {
        "run_id": run_id,
        "fund_id": fund_id,
        "asof": p.asof.isoformat(),
        "nav_krw": p.nav_krw,
        "n_orders": len(o),
        "n_buy": int((o["side"] == "BUY").sum()),
        "n_sell": int((o["side"] == "SELL").sum()),
        "total_buy_krw": int(o.loc[o["side"] == "BUY", "est_amount"].sum()),
        "total_sell_krw": int(o.loc[o["side"] == "SELL", "est_amount"].sum()),
        "est_cost_krw": plan.total_cost_krw,
        "cash_after_krw": plan.cash_after_krw,
        "scaled": plan.scaled,
        "notes": plan.notes,
        "orders": o[["ticker", "name", "side", "quantity", "est_amount", "weight_before", "weight_after",
                     "target_weight", "scaled"]].to_dict(orient="records"),
        "next": "check_compliance(run_id)",
    }


def _compliance(run_id: str) -> dict:
    plan, meta = store.load_plan(run_id)
    res = compliance.check(plan, store.constraints_of(meta)["compliance"])
    runs.update_step(run_id, "compliance", {"passed": res["passed"], "blocked_by": res["blocked_by"],
                                            "warnings": res["warnings"]})
    (runs.run_dir(run_id) / "compliance.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")
    return res


def _validation(run_id: str) -> dict:
    plan, meta = store.load_plan(run_id)
    res = val.validate(plan, store.constraints_of(meta)["trading"])
    runs.update_step(run_id, "validation", {"passed": res["passed"], "failed": res["failed"]})
    (runs.run_dir(run_id) / "validation.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")
    return res


@audited("check_compliance", action="run:rebalancing")
def check_compliance(run_id: str) -> dict:
    res = _compliance(run_id)
    return {"run_id": run_id, **res,
            "next": "validate_orders(run_id)" if res["passed"]
            else "중단: 한도 위반. 주문지를 만들 수 없음. 담당자에게 보고할 것"}


@audited("validate_orders", action="run:rebalancing")
def validate_orders(run_id: str) -> dict:
    res = _validation(run_id)
    return {"run_id": run_id, **res,
            "next": "write_order_sheet(run_id)" if res["passed"] else "중단: 검증 실패. 담당자에게 보고할 것"}


@audited("write_order_sheet", action="run:rebalancing")
def write_order_sheet(run_id: str) -> dict:
    # 앞 단계를 에이전트가 불렀는지 믿지 않고 여기서 다시 점검한다 (SPEC 13장)
    c = _compliance(run_id)
    v = _validation(run_id)
    if not c["passed"]:
        details = [r for r in c["results"] if not r["passed"] and r["severity"] == "block"]
        raise Refused(f"한도 위반 {', '.join(c['blocked_by'])}: {json.dumps(details, ensure_ascii=False)}")
    if not v["passed"]:
        details = [r for r in v["results"] if not r["passed"]]
        raise Refused(f"검증 실패 {', '.join(v['failed'])}: {json.dumps(details, ensure_ascii=False)}")
    plan, meta = store.load_plan(run_id)
    if plan.orders.empty:
        raise Refused("주문 0건: 목표 비중과 차이가 기준 미만이라 주문지를 만들지 않음")
    path = orders.write_order_sheet(runs.run_dir(run_id), plan, c, v, store.constraints_of(meta)["trading"])
    runs.update_step(run_id, "order_sheet", path.name)
    runs.register_artifact(run_id, path.name)
    if (runs.run_dir(run_id) / "compliance_report.csv").exists():
        runs.register_artifact(run_id, "compliance_report.csv")
    return {"run_id": run_id, "path": str(path), "warnings": c["warnings"], "metrics": v["metrics"],
            "next": "draft_order_email(run_id)"}


@audited("draft_order_email", action="run:rebalancing")
def draft_order_email(run_id: str, llm_fn=None) -> dict:
    d = runs.run_dir(run_id)
    meta = runs.read_meta(run_id)
    if meta.get("steps", {}).get("order_sheet") is None or not (d / "order_sheet.xlsx").exists():
        raise Refused("주문지가 없음. write_order_sheet(run_id)가 먼저 성공해야 함")
    cur = approval.read(run_id)
    if cur and cur["status"] == "approved":
        raise Refused("이미 승인된 초안은 다시 만들 수 없음. 새로 계산할 것")
    plan, meta = store.load_plan(run_id)
    trading = store.constraints_of(meta)["trading"]
    bk = orders.broker()
    settle = calendar_kr.add_business_days(plan.portfolio.asof, int(trading.get("settlement_days", 2)))
    facts = email_draft.build_facts(plan, run_id, settle, trading, bk["name"])
    sentences, dmeta = email_draft.write_sentences(plan, facts, llm_fn)
    table = email_draft.render_table(plan)
    scaled_note = (f"※ 결제일 현금 부족으로 매수 {facts['n_scaled']}건의 수량을 목표보다 줄였습니다."
                   if plan.scaled else None)
    body = email_draft.compose_body(sentences, facts, table, scaled_note)
    subject = f"[주문요청] {facts['trade_date']} {facts['fund_id']} 리밸런싱 주문 ({facts['n_orders']}건)"

    # 최종 본문 전체를 한 번 더 숫자 대조 (표·합계 포함)
    allowed = email_draft.allowed_numbers(facts, plan)
    leftover = email_draft.drafts.check_numbers(body.replace(run_id, ""), allowed)
    if leftover:
        raise Refused(f"본문에 허용되지 않은 숫자 {leftover}")

    msg = orders.build_eml(run_id, plan, subject, body, d / "order_sheet.xlsx")
    (d / "order_email.eml").write_bytes(msg.as_bytes())
    runs.register_artifact(run_id, "order_email.eml")
    (d / "order_email.md").write_text(f"# {subject}\n\n```\n{body}\n```\n", encoding="utf-8")
    dmeta["number_check"] = "passed"
    (d / "draft_meta.json").write_text(json.dumps(dmeta, ensure_ascii=False, indent=2), encoding="utf-8")
    appr = approval.create_pending(run_id, {"order_sheet": "order_sheet.xlsx", "email": "order_email.eml"},
                                   export_file="order_email.eml")
    runs.update_step(run_id, "email_draft", {"source": dmeta["source"], "rejections": dmeta["rejections"]})
    return {"run_id": run_id, "path": str(d / "order_email.eml"), "preview": str(d / "order_email.md"),
            "source": dmeta["source"], "rejections": dmeta["rejections"], "status": appr["status"],
            "next": f"승인자가 웹 화면에서 결재하거나 터미널에서: "
                    f"uv run python -m rebal.approval approve {run_id} --email <승인자 이메일>"}
