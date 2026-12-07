"""메일 초안: 템플릿 + placeholder 렌더링 + 숫자 대조 (SPEC 8-2).

흐름
1. 코드가 '허용 사실(facts)'과 주문 표를 만든다. 숫자는 여기서만 나온다.
2. LLM은 문장만 쓰고, 숫자 자리에는 {total_buy_krw} 같은 placeholder를 쓴다.
3. 코드가 placeholder를 채운다.
4. 2차 방어: 렌더링된 문장의 모든 숫자가 허용 집합에 있는지 확인. 없으면 반려하고 재생성 (최대 2회).
5. 계속 실패하거나 API를 쓸 수 없으면 템플릿 문장으로 대체한다.
"""

from __future__ import annotations

import re
import string
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation

from .engine import Plan

MAX_REGENERATE = 2

TEMPLATE_SENTENCES = {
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


# ---------- 허용 사실 ----------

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


# ---------- 표 ----------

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


# ---------- 숫자 대조 ----------

NUM_RE = re.compile(r"(?<![A-Za-z0-9.])(\d[\d,]*(?:\.\d+)?)\s*(억|만)?")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _norm(d: Decimal) -> Decimal:
    return d.normalize() if d == d.to_integral() else d


def extract_numbers(text: str) -> list[tuple[str, Decimal]]:
    """본문의 숫자를 모두 뽑는다. '1,234' '1.2억' '120만' 같은 표기를 원 단위 값으로 정규화한다."""
    out = []
    for m in NUM_RE.finditer(text):
        raw, unit = m.group(1), m.group(2)
        try:
            v = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        if unit == "억":
            v *= Decimal(100_000_000)
        elif unit == "만":
            v *= Decimal(10_000)
        out.append((m.group(0).strip(), _norm(v)))
    return out


def allowed_numbers(facts: dict, plan: Plan) -> set[Decimal]:
    allowed = set(table_numbers(plan))
    for k, v in facts.items():
        if k == "run_id":
            continue
        for _, n in extract_numbers(str(v)):
            allowed.add(n)
    for k in ("trade_date", "settle_date"):  # 날짜 구성요소 (2026, 12, 10 …)
        y, m, d = facts[k].split("-")
        allowed.update({Decimal(int(y)), Decimal(int(m)), Decimal(int(d))})
    return {_norm(a) for a in allowed}


def check_numbers(text: str, allowed: set[Decimal]) -> list[str]:
    """허용 집합에 없는 숫자 목록 (비어 있으면 통과)."""
    text = DATE_RE.sub(lambda m: m.group(0).replace("-", " "), text)
    return [raw for raw, v in extract_numbers(text) if v not in allowed]


# ---------- placeholder ----------

def placeholders(text: str) -> list[str]:
    return [f for _, f, _, _ in string.Formatter().parse(text) if f]


def render(text: str, facts: dict) -> str:
    return text.format_map(facts)


# ---------- 문장 생성 ----------

LLMFn = Callable[[str, str], tuple[dict | None, dict]]


def _user_prompt(facts: dict, table: str, notes: list[str], feedback: str | None) -> str:
    keys = "\n".join(f"- {{{k}}}: {desc} (현재 값: {facts[k]})" for k, desc in FACT_DESCRIPTIONS.items())
    s = (f"사용 가능한 placeholder:\n{keys}\n\n주문 표 (참고용, 숫자를 옮겨 적지 말 것):\n{table}\n\n"
         f"계산 메모: {'; '.join(notes) if notes else '없음'}\n\n"
         "인사말(greeting), 변경 요약(summary), 요청 사항(requests)을 작성하세요.")
    if feedback:
        s += f"\n\n이전 답변이 반려되었습니다. 사유: {feedback}\n숫자는 placeholder로만 쓰세요."
    return s


def default_llm(system: str, user: str) -> tuple[dict | None, dict]:
    from . import llm

    r = llm.generate(system, user, llm.EmailSentences)
    meta = {"status": r.status, "detail": r.detail, "model": r.model, "request_id": r.request_id}
    return (r.parsed.model_dump() if r.parsed else None), meta


def write_sentences(plan: Plan, facts: dict, llm_fn: LLMFn | None = None) -> tuple[dict, dict]:
    """세 문장을 만든다. 반환: (렌더링된 문장 dict, 메타)."""
    llm_fn = llm_fn or default_llm
    allowed = allowed_numbers(facts, plan)
    table = render_table(plan)
    attempts = []
    feedback = None
    for attempt in range(1 + MAX_REGENERATE):
        raw, meta = llm_fn(SYSTEM_PROMPT, _user_prompt(facts, table, plan.notes, feedback))
        if raw is None:  # API 사용 불가 → 재시도해도 같으므로 바로 템플릿
            attempts.append({"attempt": attempt + 1, "result": "unavailable", **meta})
            break
        problems = []
        try:
            unknown = sorted({p for v in raw.values() for p in placeholders(v)} - set(facts))
            if unknown:
                problems.append(f"없는 placeholder {unknown}")
            else:
                rendered = {k: render(raw[k], facts) for k in ("greeting", "summary", "requests")}
                bad = check_numbers(" ".join(rendered.values()), allowed)
                if bad:
                    problems.append(f"표에 없는 숫자 {bad}")
        except (ValueError, KeyError, IndexError) as e:  # 짝이 안 맞는 중괄호 등
            problems.append(f"placeholder 형식 오류: {e}")
        if not problems:
            attempts.append({"attempt": attempt + 1, "result": "accepted", **meta})
            return rendered, {"source": "llm", "rejections": attempt, "attempts": attempts}
        attempts.append({"attempt": attempt + 1, "result": "rejected", "reason": "; ".join(problems), **meta})
        feedback = "; ".join(problems)

    rendered = {k: render(v, facts) for k, v in TEMPLATE_SENTENCES.items()}
    assert not check_numbers(" ".join(rendered.values()), allowed)
    rejections = sum(1 for a in attempts if a["result"] == "rejected")
    return rendered, {"source": "template_fallback", "rejections": rejections, "attempts": attempts}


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
