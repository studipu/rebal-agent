"""LLM 문장 생성 공통: placeholder 렌더링 + 숫자 대조 + 재생성 + 템플릿 대체 (SPEC 8-2).

흐름
1. 업무 코드가 '허용 사실(facts)'을 만든다. 숫자는 여기서만 나온다.
2. LLM은 문장만 쓰고, 숫자 자리에는 {total_buy_krw} 같은 placeholder를 쓴다.
3. 코드가 placeholder를 채운다.
4. 2차 방어: 렌더링된 문장의 모든 숫자가 허용 집합에 있는지 확인. 없으면 반려하고 재생성 (최대 2회).
5. 계속 실패하거나 API를 쓸 수 없으면 템플릿 문장으로 대체한다.

업무별(주문 메일, 공시 브리핑)로 다른 것은 facts·프롬프트·템플릿·응답 스키마뿐이다.
"""

from __future__ import annotations

import re
import string
from collections.abc import Callable, Iterable
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel

MAX_REGENERATE = 2

# ---------- 숫자 대조 ----------

# 앞이 영문/숫자/점이 아닐 때만 숫자로 본다. (\w 를 쓰면 한글도 \w 라서 '총3억'을 놓친다 → DEVLOG 6)
NUM_RE = re.compile(r"(?<![A-Za-z0-9.])(\d[\d,]*(?:\.\d+)?)\s*(억|만)?")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _norm(d: Decimal) -> Decimal:
    return d.normalize() if d == d.to_integral() else d


def extract_numbers(text: str) -> list[tuple[str, Decimal]]:
    """본문의 숫자를 모두 뽑는다. '1,234' '1.2억' '120만' 같은 표기를 값으로 정규화한다."""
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


def allowed_from(facts: dict, extra: Iterable = (), date_keys: Iterable[str] = (),
                 skip_keys: Iterable[str] = ("run_id",)) -> set[Decimal]:
    """허용 숫자 집합: facts 값에 들어 있는 숫자 + 추가 숫자(표 등) + 날짜 구성요소."""
    allowed: set[Decimal] = set()
    skip = set(skip_keys)
    for k, v in facts.items():
        if k in skip:
            continue
        for _, n in extract_numbers(str(v)):
            allowed.add(n)
    for x in extra:
        allowed.add(Decimal(str(x)))
    for k in date_keys:
        y, m, d = str(facts[k]).split("-")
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


# ---------- 문장 생성 루프 ----------

# llm_fn(system, user) -> (응답 dict 또는 None, 메타 dict)
LLMFn = Callable[[str, str], tuple[dict | None, dict]]


def llm_for(schema: type[BaseModel]) -> LLMFn:
    """실제 Claude API를 쓰는 llm_fn."""
    def fn(system: str, user: str):
        from . import llm

        r = llm.generate(system, user, schema)
        meta = {"status": r.status, "detail": r.detail, "model": r.model, "request_id": r.request_id}
        return (r.parsed.model_dump() if r.parsed else None), meta
    return fn


def write_sentences(*, llm_fn: LLMFn, system: str, build_user: Callable[[str | None], str], facts: dict,
                    allowed: set[Decimal], template: dict[str, str]) -> tuple[dict, dict]:
    """LLM 문장 생성 → 검사 → 재생성 → 템플릿 대체.

    template 의 키가 곧 LLM 응답에서 기대하는 필드 목록이다.
    반환: (렌더링된 문장 dict, 메타 {source, rejections, attempts})
    """
    keys = list(template)
    attempts = []
    feedback = None
    for attempt in range(1 + MAX_REGENERATE):
        raw, meta = llm_fn(system, build_user(feedback))
        if raw is None:  # API 사용 불가 → 재시도해도 같으므로 바로 템플릿
            attempts.append({"attempt": attempt + 1, "result": "unavailable", **meta})
            break
        problems = []
        rendered: dict = {}
        try:
            missing = [k for k in keys if k not in raw]
            if missing:
                problems.append(f"필드 누락 {missing}")
            else:
                unknown = sorted({p for k in keys for p in placeholders(raw[k])} - set(facts))
                if unknown:
                    problems.append(f"없는 placeholder {unknown}")
                else:
                    rendered = {k: render(raw[k], facts) for k in keys}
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

    rendered = {k: render(v, facts) for k, v in template.items()}
    assert not check_numbers(" ".join(rendered.values()), allowed), "템플릿에 허용되지 않은 숫자"
    rejections = sum(1 for a in attempts if a["result"] == "rejected")
    return rendered, {"source": "template_fallback", "rejections": rejections, "attempts": attempts}
