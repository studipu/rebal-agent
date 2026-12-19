"""정정 공시 ↔ 원래 공시 잇기, 그리고 요약의 비교 문장 검사. 회사·공시는 모두 가상이다."""

from __future__ import annotations

from datetime import date

import pytest
from test_disclosure_document import DocClient, fund, zipped  # noqa: F401 — fund 는 fixture
from test_disclosure_store import row
from test_disclosure_summary import BLOCKS, s

from rebal.disclosure import corrections, store, summary

ORIG, OTHER_DAY, FIX = "20261208000001", "20261207000002", "20261208000009"


def fix_doc(day: str) -> bytes:
    return zipped(**{"x__xml": "<body><p>정 정 신 고 (보고)</p><table><tr><td>1. 정정대상 공시서류 :</td><td>임원 보고서</td></tr>"
                               f"<tr><td>2. 정정대상 공시서류의 최초제출일 :</td><td>{day}</td></tr></table></body>"})


@pytest.mark.parametrize("text,want", [
    ("2. 정정대상 공시서류의 최초제출일 : | 2026년 12월 09일", date(2026, 12, 9)),
    ("최초제출일 : 2016. 9. 21.", date(2016, 9, 21)),
    ("최초 제출일: 2026-12-01", date(2026, 12, 1)),
    ("정정사항만 있음", None),
    ("최초제출일 : 2026년 13월 40일", None),
])
def test_first_filed_date_is_read_from_the_correction(text, want):
    assert corrections.first_filed([{"id": "b0", "type": "p", "text": text}]) == want


def ingest(rows, docs, monkeypatch):
    import test_disclosure_document as t

    monkeypatch.setattr(t, "ROWS", rows)
    store.ingest(date(2026, 12, 7), date(2026, 12, 8), client=DocClient(docs), throttle=0)
    return {i["rcept_no"]: i for i in store.for_stock("111110")["items"]}


def r(no, title, filer="보고자"):
    x = row(no, "00000001", "가상전자", "111110", title)
    x["flr_nm"] = filer
    return x


def test_correction_and_original_are_linked_both_ways(fund, monkeypatch):  # noqa: F811
    items = ingest([r(ORIG, "임원 보고서"), r(OTHER_DAY, "임원 보고서"), r(FIX, "[기재정정]임원 보고서")],
                   {FIX: fix_doc("2026년 12월 08일")}, monkeypatch)
    assert items[FIX]["correction_of"] == {"first_filed": "2026-12-08", "n_candidates": 1,
                                           "original": {"rcept_no": ORIG, "rcept_dt": "2026-12-08", "title": "임원 보고서"}}
    assert items[ORIG]["corrected_by"] == [{"rcept_no": FIX, "rcept_dt": "2026-12-08", "title": "임원 보고서"}]
    assert items[OTHER_DAY]["corrected_by"] == [] and items[ORIG]["correction_of"] is None  # 다른 날 공시는 아니다
    page = store.document_page(ORIG)
    assert page["disclosure"]["corrected_by"][0]["rcept_no"] == FIX


def test_ambiguous_or_missing_originals_are_not_linked(fund, monkeypatch):  # noqa: F811
    two = "20261208000003"
    items = ingest([r(ORIG, "임원 보고서"), r(two, "임원 보고서"), r(FIX, "[기재정정]임원 보고서")],
                   {FIX: fix_doc("2026년 12월 08일")}, monkeypatch)
    assert items[FIX]["correction_of"] == {"first_filed": "2026-12-08", "original": None, "n_candidates": 2}
    assert items[ORIG]["corrected_by"] == [] and items[two]["corrected_by"] == []


def test_other_filer_or_title_is_not_the_original(fund, monkeypatch):  # noqa: F811
    items = ingest([r(ORIG, "임원 보고서", filer="다른 사람"), r(OTHER_DAY, "다른 보고서"), r(FIX, "[기재정정]임원 보고서")],
                   {FIX: fix_doc("2026년 12월 08일")}, monkeypatch)
    assert items[FIX]["correction_of"]["original"] is None and items[FIX]["correction_of"]["n_candidates"] == 0


def test_correction_without_stored_document_has_no_link(fund, monkeypatch):  # noqa: F811
    from rebal.disclosure import dart

    items = ingest([r(ORIG, "임원 보고서"), r(FIX, "[기재정정]임원 보고서")],
                   {FIX: dart.DartError("014", "파일 없음")}, monkeypatch)
    assert items[FIX]["correction_of"] is None and items[ORIG]["corrected_by"] == []


# ---------------- 요약: 비교 문장 ----------------

@pytest.mark.parametrize("sentence,ok", [
    (s("수량은 500주로 변동이 없습니다.", ("b2.r1.c1", "500")), False),  # 실제로 나온 모양: 값 하나로 "변동 없음"
    (s("수량은 500주로 같습니다.", ("b2.r1.c1", "500")), False),
    (s("12월 17일과 18일 수량은 500주로 같습니다.", ("b2.r1.c0", "12월 17일"), ("b2.r1.c1", "500"), ("b2.r2.c0", "12월 18일")), True),
    (s("임직원 보상 목적의 처분입니다.", ("b1.r2.c1", "보상\n목적의 처분")), True),  # 비교하지 않는 문장은 그대로
])
def test_comparison_needs_both_values(sentence, ok):
    good, bad = summary.verify([sentence], BLOCKS)
    assert bool(good) is ok
    if not ok:
        assert "비교" in bad[0]
