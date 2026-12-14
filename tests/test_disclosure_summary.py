"""공시 저장 3단계: 요약 문장과 근거의 검사, 대상 고르기, 저장·다시 만들기. Claude 는 가짜 함수로 바꿔 넣는다."""

from __future__ import annotations

import pytest
from test_disclosure_document import A, B, DocClient, fund, zipped  # noqa: F401 — fund 는 fixture

from rebal.disclosure import document, store, summary


def cell(t, cs=1, rs=1, h=False):
    return {"t": t, "cs": cs, "rs": rs, "h": h}


BLOCKS = [
    {"id": "b0", "type": "h", "text": "자기주식 처분 결정"},
    {"id": "b1", "type": "table", "rows": [
        [cell("1. 처분예정주식(주)", rs=2), cell("보통주식"), cell("31,019")],
        [cell("기타주식"), cell("-")],
        [cell("2. 처분목적", cs=2), cell("임직원 보상\n목적의 처분")]]},
    {"id": "b2", "type": "table", "rows": [[cell("날짜", h=True), cell("수량", h=True)], [cell("12월 17일"), cell("500")], [cell("12월 18일"), cell("500")]]},
    {"id": "b3", "type": "p", "text": "이사회는 2026년 12월 10일에 결의하였다."},
    {"id": "b4", "type": "img", "text": "그림"},
]


def s(text, *evidence):
    return {"text": text, "evidence": [{"ref": r, "quote": q} for r, q in evidence]}


# ---------------- 자리 ----------------

def test_labels_explain_a_cell_with_merged_and_header_cells():
    assert document.labels(BLOCKS, "b1.r0.c2") == ["1. 처분예정주식(주)", "보통주식"]
    assert document.labels(BLOCKS, "b1.r1.c1") == ["1. 처분예정주식(주)", "기타주식"]  # 세로로 합친 칸이 위 행에 있다
    assert document.labels(BLOCKS, "b2.r2.c1") == ["12월 18일", "수량"]
    assert document.labels(BLOCKS, "b3") == ["자기주식 처분 결정"] and document.labels(BLOCKS, "b0") == []


@pytest.mark.parametrize("ref", ["b9", "b1", "b1.r9.c0", "b1.r0.c9", "b3.r0.c0", "b4", "x", "b1.r0.c0 "])
def test_unknown_places_have_no_text(ref):
    assert document.text_at(BLOCKS, ref) is None


def test_rendered_document_shows_refs_and_merged_cells():
    text = summary.render(BLOCKS)
    assert "b1.r0: c0 1. 처분예정주식(주) | c1 보통주식 | c2 31,019" in text
    assert "b1.r1: c0 기타주식 | c1 - (← 1. 처분예정주식(주))" in text and "그림" not in text


# ---------------- 검사 ----------------

def test_verified_sentence_keeps_exact_source_text_and_offsets():
    good, bad = summary.verify([s("임직원 보상 목적으로 처분합니다.", ("b1.r2.c1", "보상 목적의 처분"))], BLOCKS)
    e = good[0]["evidence"][0]
    assert not bad and e["quote"] == "보상\n목적의 처분"  # 공백 모양만 다르면 원문 글자로 바꿔 담는다
    assert document.text_at(BLOCKS, e["ref"])[e["start"]:e["end"]] == e["quote"]


@pytest.mark.parametrize("sentence,why", [
    (s("지어낸 문장입니다.", ("b3", "주주총회가 승인하였다")), "없는 구절"),
    (s("근거가 없습니다."), "근거 없음"),
    (s("31,020주를 처분합니다.", ("b1.r0.c2", "31,019")), "31,020"),
    (s("31,019주를 처분합니다.", ("b1.r0.c1", "보통주식")), "31,019"),
    (s("1,019주를 처분합니다.", ("b1.r0.c2", "1,019")), "없는 구절"),  # 숫자의 일부만 떼어 옴
    (s("31주를 처분합니다.", ("b1.r0.c2", "31")), "없는 구절"),
    (s("1주를 처분합니다.", ("b1.r0.c0", "1. 처분예정주식(주)")), "숫자"),  # 항목 번호는 근거가 아니다
    (s("해당 사항이 없습니다.", ("b1.r1.c1", "-")), "없는 구절"),
    (s("500주입니다.", ("b9.r0.c0", "500")), "없는 구절"),  # 자리가 틀렸고 두 곳에 있어 정할 수 없다
    (s("둘 중 하나가 틀렸습니다.", ("b1.r0.c1", "보통주식"), ("b3", "없는 말")), "없는 구절"),
])
def test_unsupported_sentences_are_dropped(sentence, why):
    good, bad = summary.verify([sentence], BLOCKS)
    assert good == [] and why in bad[0]


def test_wrong_place_is_fixed_only_when_the_quote_is_unique():
    good, _ = summary.verify([s("31,019주를 처분합니다.", ("b2.r1.c1", "31,019"))], BLOCKS)
    assert good[0]["evidence"][0]["ref"] == "b1.r0.c2"


def test_numbers_in_dates_need_evidence():
    ok = s("2026년 12월 10일에 결의했습니다.", ("b3", "2026년 12월 10일에 결의"))
    no = s("2026년 12월 11일에 결의했습니다.", ("b3", "2026년 12월 10일에 결의"))
    good, bad = summary.verify([ok, no], BLOCKS)
    assert len(good) == 1 and len(bad) == 1 and "11" in bad[0]


# ---------------- 만들기 ----------------

GOOD = s("31,019주를 처분합니다.", ("b1.r0.c2", "31,019"))
BAD = s("99주를 처분합니다.", ("b1.r0.c2", "31,019"))


def llm(*answers):
    """차례로 답하는 가짜 Claude. 답이 문자열이면 그 상태로 실패."""
    seen = []

    def fn(system, user):
        seen.append(user)
        a = answers[min(len(seen), len(answers)) - 1]
        meta = {"model": "fake", "input_tokens": 10, "output_tokens": 2}
        return (None, {**meta, "status": a, "detail": "설명"}) if isinstance(a, str) else ({"sentences": a}, {**meta, "status": "ok"})
    fn.seen = seen
    return fn


def test_failed_sentence_is_rewritten_once_with_the_reason():
    fn = llm([GOOD, BAD], [GOOD, GOOD])
    r = summary.summarize("제목", "회사", BLOCKS, fn)
    assert r["status"] == "ok" and len(r["sentences"]) == 2 and r["n_dropped"] == 0
    assert len(fn.seen) == 2 and "99" in fn.seen[1].split("</document>")[1] and r["input_tokens"] == 20


def test_unsupported_sentence_never_reaches_the_summary():
    r = summary.summarize("제목", "회사", BLOCKS, llm([GOOD, BAD], [BAD]))
    assert r["status"] == "ok" and [x["text"] for x in r["sentences"]] == [GOOD["text"]] and r["n_dropped"] == 1
    r = summary.summarize("제목", "회사", BLOCKS, llm([BAD]))
    assert r["status"] == "failed" and r["sentences"] == [] and "99" in r["error"]


def test_clean_summary_calls_claude_once():
    fn = llm([GOOD])
    assert summary.summarize("제목", "회사", BLOCKS, fn)["status"] == "ok" and len(fn.seen) == 1


@pytest.mark.parametrize("status,want", [("api_error", "unavailable"), ("no_credentials", "unavailable"), ("refusal", "failed"), ("incomplete", "failed")])
def test_llm_failures(status, want):
    assert summary.summarize("제목", "회사", BLOCKS, llm(status))["status"] == want
    kept = summary.summarize("제목", "회사", BLOCKS, llm([GOOD, BAD], status))
    assert kept["status"] == "ok" and len(kept["sentences"]) == 1


# ---------------- 저장 ----------------

ANSWER = [s("금액은 1,000입니다.", ("b1.r0.c1", "1,000"))]  # test_disclosure_document.DOC 의 표


def ingest(fn=None, client=None):
    return store.ingest(*RANGE, client=client or DocClient(), throttle=0, llm_fn=fn)


from test_disclosure_document import D1, D2  # noqa: E402

RANGE = (D1, D2)


def items():
    return {i["rcept_no"]: i for i in store.for_stock("111110")["items"]}


def test_fund_disclosures_are_summarized_once_and_shown_with_evidence(fund):  # noqa: F811
    fn = llm(ANSWER)
    r = ingest(fn)
    assert r["status"] == "ok" and r["n_summaries_made"] == 2 and r["n_summaries_pending"] == 0 and len(fn.seen) == 2
    assert items()[A]["summary_status"] == "ok" and items()[A]["summary_head"] == "금액은 1,000입니다."
    e = store.document_page(A)["summary"]["sentences"][0]["evidence"][0]
    assert e == {"ref": "b1.r0.c1", "quote": "1,000", "start": 0, "end": 5, "labels": ["금액"]}
    again = llm(ANSWER)
    assert ingest(again)["n_summaries_made"] == 0 and again.seen == []


def test_without_claude_key_only_documents_are_stored(fund):  # noqa: F811
    r = ingest()
    assert r["status"] == "ok" and r["error"] is None and r["n_docs_saved"] == 2 and r["n_summaries_pending"] == 2
    assert items()[A]["summary_status"] is None and store.document_page(A)["summary"] is None


def test_api_error_stops_without_saving_and_resumes_later(fund):  # noqa: F811
    down = llm("api_error")
    r = ingest(down)
    assert r["status"] == "partial" and "공시 요약 중단: 설명" in r["error"] and len(down.seen) == 1
    assert r["n_docs_saved"] == 2 and r["n_summaries_pending"] == 2
    assert ingest(llm(ANSWER))["n_summaries_made"] == 2


def test_unexpected_error_does_not_fail_the_ingest(fund):  # noqa: F811
    def boom(system, user):
        raise RuntimeError("예상 못한 오류")

    r = ingest(boom)
    assert r["status"] == "partial" and "RuntimeError" in r["error"] and r["n_new"] == 3


def test_failed_summary_is_not_retried_every_time(fund):  # noqa: F811
    r = ingest(llm([s("근거 없음")]))
    assert r["status"] == "ok" and r["n_summaries_made"] == 0 and r["n_summaries_pending"] == 0
    assert items()[A]["summary_status"] == "failed" and store.document_page(A)["summary"] is None
    again = llm(ANSWER)
    ingest(again)
    assert again.seen == []


def test_periodic_and_long_documents_are_not_summarized(fund, monkeypatch):  # noqa: F811
    import test_disclosure_document as t
    from test_disclosure_store import row

    monkeypatch.setattr(t, "ROWS", [row(B, "00000001", "가상전자", "111110", "[기재정정]분기보고서 (2026.09)"),
                                    row(A, "00000001", "가상전자", "111110", "공시 둘")])
    monkeypatch.setattr(summary, "MAX_CHARS", 20)
    fn = llm(ANSWER)
    ingest(fn, DocClient({A: zipped(**{"x__xml": "<body><p>" + "긴 글 " * 20 + "</p></body>"})}))
    assert fn.seen == [] and items()[B]["summary_status"] == "periodic" and items()[A]["summary_status"] == "too_long"


def test_summary_is_hidden_and_remade_when_the_parser_changes(fund, monkeypatch):  # noqa: F811
    ingest(llm(ANSWER))
    monkeypatch.setattr(document, "PARSER_VERSION", document.PARSER_VERSION + 1)
    ingest(llm("api_error"))  # 원문만 다시 해석되고 요약은 못 만든 상태
    assert items()[A]["summary_status"] is None and store.document_page(A)["summary"] is None
    assert ingest(llm(ANSWER))["n_summaries_made"] == 2 and items()[A]["summary_status"] == "ok"


def test_summary_is_remade_when_the_rules_change(fund, monkeypatch):  # noqa: F811
    ingest(llm(ANSWER))
    monkeypatch.setattr(summary, "PROMPT_VERSION", summary.PROMPT_VERSION + 1)
    assert ingest(llm(ANSWER))["n_summaries_made"] == 2
