"""아침 브리핑 초안 (SPEC 26장).

표·수치·링크는 코드가 만든다. LLM은 중요 공시마다 "왜 중요한가" 한 문장만, placeholder로 쓴다.
문장 검사·재생성·템플릿 대체는 core.drafts.write_sentences (주문 메일과 같은 루프).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..core import drafts
from . import dart
from .extract import fmt


class WhySentence(BaseModel):
    why: str = Field(description="이 공시가 운용 판단에 왜 중요한지 1문장. 숫자는 {key} placeholder로만")


TEMPLATE = {"why": "{corp_name}의 {category_name} 공시입니다. 아래 수치와 원문을 확인하시기 바랍니다."}

SYSTEM_PROMPT = """당신은 자산운용사 운용역에게 아침 공시 브리핑을 쓰는 리서치 보조입니다.
공시 하나에 대해 "운용 판단에 왜 중요한가"를 한 문장으로 씁니다.

규칙:
- 숫자를 직접 쓰지 마세요. 숫자가 필요하면 제공된 placeholder를 중괄호로 쓰세요. 예: 희석률 {fig_3}%
- 제공되지 않은 placeholder를 만들지 마세요.
- 주가 전망, 매수·매도 권유, 공시에 없는 사실을 쓰지 마세요. 공시가 의미하는 변화(희석, 자금 조달, 지배구조 등)만 쓰세요.
- 존댓말, 한 문장."""


def iso(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def item_facts(item: dict) -> tuple[dict, dict]:
    """공시 하나의 허용 사실과 placeholder 설명."""
    facts = {"corp_name": item["corp_name"], "category_name": item["category_name"], "title": item["title"],
             "rcept_date": iso(item["rcept_dt"])}
    desc = {"corp_name": "회사명", "category_name": "공시 범주", "title": "공시 제목", "rcept_date": "접수일"}
    ex = item.get("extracted")
    if ex:
        for i, (label, value) in enumerate(ex["figures"], start=1):
            facts[f"fig_{i}"] = fmt(value)  # 브리핑 표와 같은 표기(콤마 포함)로 문장에 들어간다
            desc[f"fig_{i}"] = label.strip()
        for j, (label, value) in enumerate(ex["text"], start=1):
            facts[f"txt_{j}"] = value
            desc[f"txt_{j}"] = label
    return facts, desc


def why_sentence(item: dict, llm_fn: drafts.LLMFn | None = None) -> tuple[str, dict]:
    facts, desc = item_facts(item)
    keys = "\n".join(f"- {{{k}}}: {d} (현재 값: {facts[k]})" for k, d in desc.items())

    def build_user(feedback):
        s = f"공시 정보와 사용할 수 있는 placeholder:\n{keys}\n\n'왜 중요한가' 한 문장(why)을 쓰세요."
        if feedback:
            s += f"\n\n이전 답변이 반려되었습니다. 사유: {feedback}\n숫자는 placeholder로만 쓰세요."
        return s

    allowed = drafts.allowed_from(facts, date_keys=("rcept_date",))
    rendered, meta = drafts.write_sentences(llm_fn=llm_fn or drafts.llm_for(WhySentence), system=SYSTEM_PROMPT,
                                            build_user=build_user, facts=facts, allowed=allowed,
                                            template=TEMPLATE)
    return rendered["why"], meta


def figures_table(ex: dict | None) -> list[str]:
    if not ex:
        return ["  - 핵심 수치: 구조화 데이터 없음 (원문 확인)"]
    lines = ["", "  | 항목 | 값 |", "  |---|---|"]
    lines += [f"  | {label.strip()} | {fmt(v) if not isinstance(v, str) else v} |" for label, v in ex["figures"]]
    lines += [f"  | {label} | {v} |" for label, v in ex["text"]]
    return lines


def compose(asof: str, analysis: dict, whys: dict[str, str], run_id: str) -> tuple[str, str]:
    items = analysis["items"]
    high = [i for i in items if i["importance"] == "high"]
    mid = [i for i in items if i["importance"] == "medium"]
    low = [i for i in items if i["importance"] == "low"]
    fund = analysis["meta"].get("fund_snapshot")
    target = fund["name"] + " 보유 종목" if fund else "관심 종목"
    title = f"[아침 브리핑] {asof} {target} 공시 (중요 {len(high)}건 / 전체 {len(items)}건)"
    out = [f"# {title}", ""]

    if fund:
        out += [f"- 대상 펀드: {fund['name']} ({fund['fund_id']})",
                f"- 보유 기준일: {fund['asof']} · 실제 종목코드, 가상 보유 수량·평가가격",
                "- 비중은 해당 기준일의 가상 평가금액 기준이며 현재 시세가 아닙니다.", ""]
    out += ["## 중요 공시", ""]
    if not high:
        out += ["- 없음", ""]
    for i in high:
        corr = " (정정)" if i.get("corrected") else ""
        out += [f"### {i['corp_name']} — {i['title']}{corr}",
                f"- 범주: {i['category_name']} · 접수일 {iso(i['rcept_dt'])} · 분류: {i['classified_by']}",
                f"- 원문: {dart.viewer_url(i['rcept_no'])}",
                f"- 왜 중요한가: {whys.get(i['rcept_no'], '')}"]
        out += figures_table(i.get("extracted"))
        if i.get("extract_note"):
            out += [f"  - 참고: {i['extract_note']}"]
        out += [""]

    out += ["## 참고 공시", ""]
    out += [f"- {i['corp_name']} — {i['title']} ({i['category_name']}) {dart.viewer_url(i['rcept_no'])}"
            for i in mid] or ["- 없음"]
    # 규칙에도 LLM에도 안 걸린 공시는 '그 외'에 묻지 않고 제목을 보여 준다 (실데이터에서 생산중단이 묻힌 사례)
    unknown = [i for i in low if i["category"] == "other"]
    if unknown:
        out += ["", "## 미분류 (규칙에 없음, 직접 확인)", ""]
        out += [f"- {i['corp_name']} — {i['title']} {dart.viewer_url(i['rcept_no'])}" for i in unknown]
    out += ["", "## 그 외", "", f"- {len(low) - len(unknown)}건 (임원 소유상황, 정기보고서 등)", ""]

    m = analysis["meta"]
    out += ["---",
            f"- 대상 종목 {m['n_companies']}개 · 수집 범위 {m['range']} · 새 공시 {len(items)}건",
            f"- 분류: 규칙 {m['classify']['n_rule']}건 · LLM {m['classify']['n_llm']}건 · "
            f"미분류 {m['classify']['n_unclassified']}건",
            f"- run_id: {run_id}",
            "- 내부 검토용 자료입니다. 검토 기록은 매매 승인이 아닙니다. 공식 배포가 필요한 경우 별도로 결재를 요청하세요."]
    return title, "\n".join(out) + "\n"
