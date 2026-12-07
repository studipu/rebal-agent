"""주문지 xlsx와 주문 메일 .eml 생성 (SPEC 8장)."""

from __future__ import annotations

import csv
from datetime import datetime, time
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from ..core import paths
from . import compliance as comp
from .engine import Plan

KST = ZoneInfo("Asia/Seoul")
SIDE_KR = {"BUY": "매수", "SELL": "매도"}


def brokers_cfg() -> dict:
    return paths.load_yaml("brokers.yaml")


def broker(cfg: dict | None = None) -> dict:
    cfg = cfg or brokers_cfg()
    return cfg["brokers"][cfg["default_broker"]]


def order_table(plan: Plan, trading: dict, bk: dict) -> pd.DataFrame:
    o = plan.orders.copy()
    o["side_kr"] = o["side"].map(SIDE_KR)
    o["order_instruction"] = trading.get("order_instruction", "")
    mapping = bk["order_columns"]
    return o[list(mapping)].rename(columns=mapping)


def write_order_sheet(run_dir: Path, plan: Plan, comp_result: dict, val_result: dict, trading: dict) -> Path:
    bk = broker()
    out = run_dir / "order_sheet.xlsx"
    p = plan.portfolio

    comp_df = pd.DataFrame(comp.report_rows(p.fund_id, p.asof.isoformat(), comp_result))
    val_rows = [{"규칙": r["rule"], "내용": r["desc"], "결과": "PASS" if r["passed"] else "FAIL",
                 "상세": str(r["details"]) if r["details"] else ""} for r in val_result["results"]]
    val_rows += [{"규칙": k, "내용": "효과 지표", "결과": v, "상세": ""} for k, v in val_result["metrics"].items()]
    weights = plan.after.copy()
    for c in ("weight_before", "weight_after", "target_weight", "drift_before", "drift_after"):
        weights[c] = weights[c].round(6)

    summary = pd.DataFrame([
        {"항목": "펀드", "값": p.fund_id},
        {"항목": "기준일", "값": p.asof.isoformat()},
        {"항목": "NAV(원)", "값": p.nav_krw},
        {"항목": "주문 전 현금(원)", "값": p.cash_krw},
        {"항목": "결제일 예상 현금(원)", "값": plan.cash_after_krw},
        {"항목": "현금 버퍼(원)", "값": plan.buffer_krw},
        {"항목": "예상 비용(원)", "값": plan.total_cost_krw},
        {"항목": "매수 축소 여부", "값": "예" if plan.scaled else "아니오"},
        {"항목": "한도 경고", "값": ", ".join(comp_result["warnings"]) or "없음"},
        {"항목": "상태", "값": "검토 대기 (승인 전 발송 금지)"},
    ])

    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        order_table(plan, trading, bk).to_excel(xw, sheet_name="주문", index=False)
        summary.to_excel(xw, sheet_name="요약", index=False)
        comp_df.to_excel(xw, sheet_name="한도점검", index=False)
        pd.DataFrame(val_rows).to_excel(xw, sheet_name="검증", index=False)
        weights.to_excel(xw, sheet_name="전후비중", index=False)
        # 종목코드가 숫자로 바뀌지 않게 텍스트 서식 지정, 열 너비 조정
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 40)
        ws = xw.book["주문"]
        for cell in ws["B"][1:]:
            cell.number_format = "@"
        xw.book.properties.creator = "rebal-agent"

    # 보고용 한도 점검 csv (보고 데이터 업무)
    with open(run_dir / "compliance_report.csv", "w", encoding="utf-8-sig", newline="") as f:
        rows = comp.report_rows(p.fund_id, p.asof.isoformat(), comp_result)
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return out


def build_eml(run_id: str, plan: Plan, subject: str, body: str, attachment: Path) -> EmailMessage:
    """주문 메일 초안. 발송하지 않는다. Date·Message-ID를 고정해 같은 입력이면 같은 파일이 나온다."""
    bk = broker()
    p = plan.portfolio
    msg = EmailMessage(policy=SMTP)
    msg["From"] = bk["order_email_from"]
    msg["To"] = bk["order_email_to"]
    msg["Subject"] = subject
    msg["Date"] = format_datetime(datetime.combine(p.asof, time(8, 30), tzinfo=KST))
    msg["Message-ID"] = f"<{run_id}@rebal-agent.example>"
    msg["X-Rebal-Run-Id"] = run_id
    msg["X-Rebal-Status"] = "DRAFT"
    msg.set_content(body)
    msg.add_attachment(
        attachment.read_bytes(),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"{p.fund_id}_주문지_{paths.ymd(p.asof)}.xlsx",
    )
    return msg
