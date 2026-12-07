"""업무 단위 기능. MCP 서버와 CLI가 모두 이 함수들을 부른다.

각 함수는 JSON으로 바꿀 수 있는 dict를 돌려주고, 호출을 audit.jsonl 에 남긴다.
주문 데이터는 run 폴더에 있고, 함수 사이에서는 run_id만 오간다.
"""

from __future__ import annotations

import functools
import json

from . import approval, audit, calendar_kr, compliance, drafts, engine, orders, paths, portfolio, runs
from . import validate as val


class Refused(Exception):
    """규칙상 진행할 수 없음 (한도 위반, 검증 실패, 순서 위반 등). 에이전트가 우회하면 안 되는 거절."""


def audited(tool: str):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, actor: str = "agent", **kwargs):
            inputs = {**{f"arg{i}": a for i, a in enumerate(args)}, **{k: v for k, v in kwargs.items()
                                                                        if k != "llm_fn"}}
            asof = kwargs.get("asof")
            run_id = kwargs.get("run_id") or (args[0] if args and isinstance(args[0], str)
                                               and runs.RUN_ID_RE.match(args[0]) else None)
            if run_id:
                inputs["run_id"] = run_id
                asof = asof or run_id[:8]
            try:
                result = fn(*args, **kwargs)
            except Refused as e:
                result = {"refused": True, "reason": str(e)}
                if run_id:
                    result["run_id"] = run_id
            audit.log(asof, tool, actor, inputs, _brief(result))
            return result
        return wrapper
    return deco


def _brief(result: dict) -> dict:
    """로그에는 요약만 남긴다 (표 전체는 run 폴더에 있음)."""
    keep = ("run_id", "passed", "blocked_by", "warnings", "failed", "refused", "reason", "path", "source",
            "rejections", "status", "n_orders", "exported", "scaled")
    return {k: result[k] for k in keep if k in result}


# ---------------- 1단계 도구 ----------------

@audited("read_portfolio")
def read_portfolio(fund_id: str = "all", asof: str | None = None) -> dict:
    md = portfolio.load_market_data(asof)
    thr = paths.load_constraints()["trading"]["drift_threshold"]
    ids = md.fund_ids if fund_id in ("all", "", None) else [fund_id]
    return {"asof": md.asof.isoformat(), "drift_threshold": thr,
            "funds": [portfolio.summary(portfolio.build_portfolio(md, f), thr) for f in ids]}


@audited("compute_rebalance")
def compute_rebalance(fund_id: str, asof: str | None = None) -> dict:
    md = portfolio.load_market_data(asof)
    cons = paths.load_constraints()
    p = portfolio.build_portfolio(md, fund_id)
    plan = engine.compute(p, cons["trading"])
    run_id = runs.save_plan(plan, md, cons)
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
    plan, meta = runs.load_plan(run_id)
    res = compliance.check(plan, runs.constraints_of(meta)["compliance"])
    runs.update_step(run_id, "compliance", {"passed": res["passed"], "blocked_by": res["blocked_by"],
                                            "warnings": res["warnings"]})
    (runs.run_dir(run_id) / "compliance.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")
    return res


def _validation(run_id: str) -> dict:
    plan, meta = runs.load_plan(run_id)
    res = val.validate(plan, runs.constraints_of(meta)["trading"])
    runs.update_step(run_id, "validation", {"passed": res["passed"], "failed": res["failed"]})
    (runs.run_dir(run_id) / "validation.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")
    return res


@audited("check_compliance")
def check_compliance(run_id: str) -> dict:
    res = _compliance(run_id)
    return {"run_id": run_id, **res,
            "next": "validate_orders(run_id)" if res["passed"]
            else "중단: 한도 위반. 주문지를 만들 수 없음. 담당자에게 보고할 것"}


@audited("validate_orders")
def validate_orders(run_id: str) -> dict:
    res = _validation(run_id)
    return {"run_id": run_id, **res,
            "next": "write_order_sheet(run_id)" if res["passed"] else "중단: 검증 실패. 담당자에게 보고할 것"}


@audited("write_order_sheet")
def write_order_sheet(run_id: str) -> dict:
    # 앞 단계를 에이전트가 불렀는지 믿지 않고 여기서 다시 점검한다 (SPEC 13장)
    c = _compliance(run_id)
    v = _validation(run_id)
    if not c["passed"]:
        details = [r for r in c["results"] if not r["passed"] and r["severity"] == "block"]
        raise Refused(f"한도 위반 {c['blocked_by']}: {json.dumps(details, ensure_ascii=False)}")
    if not v["passed"]:
        details = [r for r in v["results"] if not r["passed"]]
        raise Refused(f"검증 실패 {v['failed']}: {json.dumps(details, ensure_ascii=False)}")
    plan, meta = runs.load_plan(run_id)
    if plan.orders.empty:
        raise Refused("주문 0건: 목표 비중과 차이가 기준 미만이라 주문지를 만들지 않음")
    path = orders.write_order_sheet(runs.run_dir(run_id), plan, c, v, runs.constraints_of(meta)["trading"])
    runs.update_step(run_id, "order_sheet", path.name)
    return {"run_id": run_id, "path": str(path), "warnings": c["warnings"], "metrics": v["metrics"],
            "next": "draft_order_email(run_id)"}


@audited("draft_order_email")
def draft_order_email(run_id: str, llm_fn=None) -> dict:
    d = runs.run_dir(run_id)
    meta = runs.read_meta(run_id)
    if meta.get("steps", {}).get("order_sheet") is None or not (d / "order_sheet.xlsx").exists():
        raise Refused("주문지가 없음. write_order_sheet(run_id)가 먼저 성공해야 함")
    cur = approval.read(run_id)
    if cur and cur["status"] == "approved":
        raise Refused("이미 승인된 초안은 다시 만들 수 없음. 새로 계산할 것")
    plan, meta = runs.load_plan(run_id)
    trading = runs.constraints_of(meta)["trading"]
    bk = orders.broker()
    settle = calendar_kr.add_business_days(plan.portfolio.asof, int(trading.get("settlement_days", 2)))
    facts = drafts.build_facts(plan, run_id, settle, trading, bk["name"])
    sentences, dmeta = drafts.write_sentences(plan, facts, llm_fn)
    table = drafts.render_table(plan)
    scaled_note = (f"※ 결제일 현금 부족으로 매수 {facts['n_scaled']}건의 수량을 목표보다 줄였습니다."
                   if plan.scaled else None)
    body = drafts.compose_body(sentences, facts, table, scaled_note)
    subject = f"[주문요청] {facts['trade_date']} {facts['fund_id']} 리밸런싱 주문 ({facts['n_orders']}건)"

    # 최종 본문 전체를 한 번 더 숫자 대조 (표·합계 포함)
    allowed = drafts.allowed_numbers(facts, plan)
    leftover = drafts.check_numbers(body.replace(run_id, ""), allowed)
    if leftover:
        raise Refused(f"본문에 허용되지 않은 숫자 {leftover}")

    msg = orders.build_eml(run_id, plan, subject, body, d / "order_sheet.xlsx")
    (d / "order_email.eml").write_bytes(msg.as_bytes())
    (d / "order_email.md").write_text(f"# {subject}\n\n```\n{body}\n```\n", encoding="utf-8")
    dmeta["number_check"] = "passed"
    (d / "draft_meta.json").write_text(json.dumps(dmeta, ensure_ascii=False, indent=2), encoding="utf-8")
    appr = approval.create_pending(run_id)
    runs.update_step(run_id, "email_draft", {"source": dmeta["source"], "rejections": dmeta["rejections"]})
    return {"run_id": run_id, "path": str(d / "order_email.eml"), "preview": str(d / "order_email.md"),
            "source": dmeta["source"], "rejections": dmeta["rejections"], "status": appr["status"],
            "next": f"사람이 검토 후 승인: uv run python -m rebal.approval approve {run_id} --by <이름>"}


@audited("get_run_status")
def get_run_status(run_id: str) -> dict:
    meta = runs.read_meta(run_id)
    appr = approval.read(run_id)
    files = sorted(p.name for p in runs.run_dir(run_id).iterdir())
    return {"run_id": run_id, "fund_id": meta["fund_id"], "asof": meta["asof"], "steps": meta.get("steps", {}),
            "status": appr["status"] if appr else "no_draft",
            "reviewer": appr.get("reviewer") if appr else None, "files": files}


@audited("export_approved")
def export_approved(run_id: str) -> dict:
    res = approval.export_approved(run_id)
    return {"run_id": run_id, **res}


@audited("get_audit_log")
def get_audit_log(asof: str | None = None) -> dict:
    return audit.summarize(asof)
