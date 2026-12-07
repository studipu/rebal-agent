"""증권사 주문 메일 초안의 업무별 부분: 허용 사실, 표, 프롬프트, 템플릿, 본문 조립.

문장 생성·검사·재생성 루프는 core.drafts.write_sentences 를 쓴다.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from ..core import drafts
from .engine import Plan


class EmailSentences(BaseModel):
    """주문 메일에서 LLM이 쓰는 세 문장 묶음. 숫자는 반드시 {key} placeholder로만 쓴다."""

    greeting: str = Field(description="인사말 1문장")
    summary: str = Field(description="주문 변경 요약 1~2문장. 숫자는 {key} placeholder로만")
    requests: str = Field(description="증권사에 대한 요청 사항 1~2문장. 숫자는 {key} placeholder로만")


TEMPLATE = {
    "greeting": "안녕하세요, {broker_name} 트레이딩 데스크 담당자님.",
    "summary": "{fund_id} 리밸런싱 주문 {n_orders}건(매도 {n_sell}건, 매수 {n_buy}건)을 요청드립니다.",
    "requests": "첨부 주문지 기준으로 {order_instruction} 방식 집행 부탁드리며, "
                "체결 후 체결내역을 회신해 주시기 바랍니다.",
}

SYSTEM_PROMPT = """당신은 자산운용사 운용지원 담당자입니다. 증권사 트레이딩 데스크에 보내는 주문 요청 메일의 문장 세 개(인사말, 변경 요약, 요청 사항)를 씁니다.

규칙:
- 숫자를 직접 쓰지 마세요. 숫자·금액·수량·날짜가 필요하면 반드시 제공된 placeholder를 중괄호로 쓰세요. 예: {total_buy_krw}원
- 제공되지 않은 placeholder를 만들지 마세요.
- 표에 없는 사실(시장 전망, 매매 이유 추측 등)을 추가하지 마세요.
- 공손하고 간결한 업무 메일 문체로, 각 항목은 1~2문장."""

FACT_DESCRIPTIONS = {
    "fund_id": "펀드 코드",
    "broker_name": "증권사 이름",
    "trade_date": "주문일",
    "settle_date": "결제일",
    "n_orders": "전체 주문 건수",
    "n_buy": "매수 건수",
    "n_sell": "매도 건수",
    "total_buy_krw": "매수 예상금액 합계(원, 콤마 포함)",
    "total_sell_krw": "매도 예상금액 합계(원, 콤마 포함)",
    "est_cost_krw": "예상 비용(수수료+세금, 원)",
    "n_scaled": "현금 부족으로 수량을 줄인 매수 건수",
    "order_instruction": "집행 방식",
}


def fmt_krw(n: int) -> str:
    return f"{int(n):,}"


def build_facts(plan: Plan, run_id: str, settle_date: date, trading: dict, broker_name: str) -> dict:
    o = plan.orders
    buys, sells = o[o["side"] == "BUY"], o[o["side"] == "SELL"]
    return {
        "fund_id": plan.portfolio.fund_id,
        "broker_name": broker_name,
        "trade_date": plan.portfolio.asof.isoformat(),
        "settle_date": settle_date.isoformat(),
        "n_orders": len(o),
        "n_buy": len(buys),
        "n_sell": len(sells),
        "total_buy_krw": fmt_krw(buys["est_amount"].sum()),
        "total_sell_krw": fmt_krw(sells["est_amount"].sum()),
        "est_cost_krw": fmt_krw(plan.total_cost_krw),
        "n_scaled": int(o["scaled"].sum()) if "scaled" in o else 0,
        "order_instruction": trading.get("order_instruction", ""),
        "run_id": run_id,
    }


def render_table(plan: Plan) -> str:
    lines = ["구분 | 종목코드 | 종목명 | 수량 | 기준가 | 예상금액",
             "---|---|---|---|---|---"]
    for r in plan.orders.itertuples():
        side = "매수" if r.side == "BUY" else "매도"
        lines.append(f"{side} | {r.ticker} | {r.name} | {int(r.quantity):,} | {int(r.ref_price):,} | "
                     f"{int(r.est_amount):,}")
    return "\n".join(lines)


def table_numbers(plan: Plan) -> set[Decimal]:
    nums: set[Decimal] = set()
    for r in plan.orders.itertuples():
        for v in (r.quantity, r.ref_price, r.est_amount):
            nums.add(Decimal(int(v)))
        nums.add(Decimal(int(r.ticker)))
    return nums


def allowed_numbers(facts: dict, plan: Plan) -> set[Decimal]:
    return drafts.allowed_from(facts, extra=table_numbers(plan), date_keys=("trade_date", "settle_date"))


def _user_prompt(facts: dict, table: str, notes: list[str], feedback: str | None) -> str:
    keys = "\n".join(f"- {{{k}}}: {desc} (현재 값: {facts[k]})" for k, desc in FACT_DESCRIPTIONS.items())
    s = (f"사용 가능한 placeholder:\n{keys}\n\n주문 표 (참고용, 숫자를 옮겨 적지 말 것):\n{table}\n\n"
         f"계산 메모: {'; '.join(notes) if notes else '없음'}\n\n"
         "인사말(greeting), 변경 요약(summary), 요청 사항(requests)을 작성하세요.")
    if feedback:
        s += f"\n\n이전 답변이 반려되었습니다. 사유: {feedback}\n숫자는 placeholder로만 쓰세요."
    return s


def write_sentences(plan: Plan, facts: dict, llm_fn: drafts.LLMFn | None = None) -> tuple[dict, dict]:
    table = render_table(plan)
    return drafts.write_sentences(
        llm_fn=llm_fn or drafts.llm_for(EmailSentences),
        system=SYSTEM_PROMPT,
        build_user=lambda fb: _user_prompt(facts, table, plan.notes, fb),
        facts=facts,
        allowed=allowed_numbers(facts, plan),
        template=TEMPLATE,
    )


def compose_body(sentences: dict, facts: dict, table: str, scaled_note: str | None) -> str:
    parts = [
        sentences["greeting"],
        "",
        sentences["summary"],
        "",
        f"■ 펀드: {facts['fund_id']}   ■ 주문일: {facts['trade_date']}   ■ 결제일: {facts['settle_date']}",
        f"■ 집행 방식: {facts['order_instruction']}",
        "",
        table,
        "",
        f"합계: 매도 {facts['n_sell']}건 {facts['total_sell_krw']}원 / 매수 {facts['n_buy']}건 {facts['total_buy_krw']}원",
    ]
    if scaled_note:
        parts += ["", scaled_note]
    parts += ["", sentences["requests"], "", "감사합니다.", "",
              f"※ 초안입니다. 담당자 승인 전 발송 금지. (run_id: {facts['run_id']})"]
    return "\n".join(parts)
