"""에이전트 A 단계: 정정 전후 값, 과거 1년 목록, 공시의 맥락(정정·후속·연속·정기·새 사건). 회사·공시는 모두 가상이다."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from test_disclosure_document import DocClient, fund, zipped  # noqa: F401 — fund 는 fixture
from test_disclosure_store import row

from rebal.disclosure import changes, corrections, store


def cell(t, cs=1, rs=1, h=False):
    return {"t": t, "cs": cs, "rs": rs, "h": h}


def table(*rows, bid="b0"):
    return {"id": bid, "type": "table", "rows": [list(r) for r in rows]}


# ---------------- 정정 전후 ----------------

EXCHANGE_FORM = [table(
    [cell("1. 정정관련 공시서류"), cell("단일판매·공급계약 체결", cs=2)],
    [cell("2. 정정관련 공시서류제출일"), cell("2026-06-25", cs=2)],
    [cell("3. 정정사유"), cell("계약금액 및 기간 변경", cs=2)],
    [cell("4. 정정사항", cs=3)],
    [cell("정정항목"), cell("정정전"), cell("정정후")],
    [cell("2.계약내역 중 계약금액"), cell("35,526,878,922"), cell("37,354,682,922")],
    [cell("5. 계약기간 종료일"), cell("2026-12-21"), cell("2026-12-23")],
)]
DART_FORM = [table(
    [cell("항 목"), cell("정정요구ㆍ명령관련 여부"), cell("정정사유"), cell("정 정 전"), cell("정 정 후")],
    [cell("※ 본 [기재정정] 보고서는 보완 기재입니다", cs=5)],
    [cell("4. 잔액"), cell("아니오"), cell("만기연장"), cell("62,500백만원"), cell("75,743백만원")],
    [cell("3. 거래금액"), cell("아니오"), cell("원화 기재"), cell("USD 8,500,000"), cell("10,084백만원")],
    [cell("1. 거래상대방"), cell("아니오"), cell("사명 변경"), cell("가 운용(주)"), cell("나 운용(주)")],
)]


def test_exchange_form_correction_items_and_changes():
    d = changes.correction_diff(EXCHANGE_FORM)
    assert d["reason"] == "계약금액 및 기간 변경"
    money, day = d["items"]
    assert money["item"] == "2.계약내역 중 계약금액" and money["refs"] == {"before": "b0.r5.c1", "after": "b0.r5.c2"}
    assert money["change"] == {"unit": "", "delta": "1827804000", "pct": "5.14"}
    assert day["change"] == {"unit": "일", "delta": "2", "pct": None}


def test_dart_form_skips_notice_rows_and_only_compares_same_units():
    d = changes.correction_diff(DART_FORM)
    assert [i["item"] for i in d["items"]] == ["4. 잔액", "3. 거래금액", "1. 거래상대방"]
    assert d["items"][0]["reason"] == "만기연장"
    assert d["items"][0]["change"] == {"unit": "백만원", "delta": "13243", "pct": "21.19"}
    assert d["items"][1]["change"] is None  # USD 와 백만원: 단위가 달라 계산하지 않는다
    assert d["items"][2]["change"] is None  # 글


@pytest.mark.parametrize("before,after,want", [
    ("2026년 12월 17일", "2026년 12월 21일", ("일", "4")), ("2026.12.04", "2026.11.30", ("일", "-4")),
    ("총6명", "총12명", None), ("-", "2026-12-21", None), ("0", "5", ("", "5")),
])
def test_change(before, after, want):
    c = changes.change(before, after)
    assert (c and (c["unit"], c["delta"])) == want or (c is None and want is None)


def test_no_correction_table():
    assert changes.correction_diff([{"id": "b0", "type": "p", "text": "정정 전 후"}]) is None


def test_original_filing_date_from_exchange_form():
    assert corrections.first_filed(EXCHANGE_FORM) == date(2026, 6, 25)


# ---------------- 과거 1년 목록 ----------------

class HistoryClient(DocClient):
    """회사를 지정한 목록 조회(과거 이력)도 받는 가짜 DART."""

    def __init__(self, history=(), **kw):
        super().__init__(**kw)
        self.history = list(history)

    def get_json(self, endpoint, params):
        if endpoint == "list.json" and "corp_code" in params:
            self.calls.append((endpoint, params))
            rows = [r for r in self.history if r["corp_code"] == params["corp_code"]]
            return {"status": "000", "page_no": 1, "total_page": 1, "list": rows}
        return super().get_json(endpoint, params)


OLD = [row("20260301000001", "00000001", "가상전자", "111110", "주요사항보고서(자기주식취득결정)"),
       row("20260601000002", "00000001", "가상전자", "111110", "임원ㆍ주요주주특정증권등소유상황보고서")]


def ingest(client, history=True):
    return store.ingest(date(2026, 12, 7), date(2026, 12, 8), client=client, throttle=0, history=history)


def test_history_is_filled_once_for_fund_holdings_without_documents(fund):  # noqa: F811
    c = HistoryClient(OLD)
    r = ingest(c)
    assert r["status"] == "ok" and r["n_history_companies"] == 1 and r["n_history_new"] == 2
    asked = [p for e, p in c.calls if e == "list.json" and "corp_code" in p]
    assert [(p["corp_code"], p["bgn_de"], p["end_de"]) for p in asked] == [("00000001", "20251209", "20261209")]
    assert len(store.for_stock("111110", limit=50)["items"]) == 4
    assert "20260301000001" not in [p["rcept_no"] for e, p in c.calls if e == "document.xml"]  # 과거 이력은 원문을 받지 않는다
    again = HistoryClient(OLD)
    assert ingest(again)["n_history_companies"] == 0 and not [1 for e, p in again.calls if "corp_code" in p]


def test_history_is_off_unless_asked(fund):  # noqa: F811
    c = HistoryClient(OLD)
    assert ingest(c, history=False)["n_history_companies"] == 0


def test_history_failure_keeps_todays_collection(fund):  # noqa: F811
    class Broken(HistoryClient):
        def get_json(self, endpoint, params):
            if "corp_code" in params:
                raise RuntimeError("연결 끊김")
            return super().get_json(endpoint, params)

    r = ingest(Broken())
    assert r["status"] == "partial" and "과거 공시 목록" in r["error"] and r["n_new"] == 3


# ---------------- 맥락 ----------------

def ctx(no):
    return store.document_page(no, 0, 1)["context"]


def put(*rows, monkeypatch, history=True, docs=None):
    import test_disclosure_document as t

    monkeypatch.setattr(t, "ROWS", list(rows))
    store.ingest(date(2026, 12, 7), date(2026, 12, 8), client=HistoryClient(OLD if history else (), docs=docs or {}),
                 throttle=0, history=history)


R = lambda no, title, filer="가상전자": {**row(no, "00000001", "가상전자", "111110", title), "flr_nm": filer}  # noqa: E731


def test_follow_up_links_the_earlier_decision(fund, monkeypatch):  # noqa: F811
    put(R("20261208000003", "자기주식취득결과보고서"), monkeypatch=monkeypatch)
    c = ctx("20261208000003")
    assert c["kind"] == "follow_up" and c["prior"][0]["rcept_no"] == "20260301000001"
    assert c["history_since"] == "2025-12-09" and c["history_days"] == 364


def test_answer_links_the_request_but_the_request_is_not_a_follow_up(fund, monkeypatch):  # noqa: F811
    put(R("20261207000001", "조회공시요구(풍문또는보도)", filer="유가증권시장본부"),
        R("20261208000002", "조회공시요구(풍문또는보도)에대한답변(미확정)"), monkeypatch=monkeypatch)
    assert ctx("20261208000002")["kind"] == "follow_up"
    assert ctx("20261208000002")["prior"][0]["rcept_no"] == "20261207000001"
    assert ctx("20261207000001")["kind"] in ("new", "related")


def test_series_routine_and_new(fund, monkeypatch):  # noqa: F811
    put(R("20261208000004", "임원ㆍ주요주주특정증권등소유상황보고서"), R("20261208000005", "분기보고서 (2026.09)"),
        R("20261208000006", "생산중단"), monkeypatch=monkeypatch)
    s = ctx("20261208000004")
    assert s["kind"] == "series" and s["prior"][0]["rcept_no"] == "20260601000002"
    assert ctx("20261208000005")["kind"] == "routine"
    new = ctx("20261208000006")
    assert new["kind"] == "new" and new["prior"] == [] and "새 사건" in new["label"]


def test_short_history_does_not_claim_new(fund, monkeypatch):  # noqa: F811
    put(R("20261208000006", "생산중단"), monkeypatch=monkeypatch, history=False)
    c = ctx("20261208000006")
    assert c["kind"] == "unknown" and c["history_days"] == 0


def test_correction_shows_original_and_changed_values(fund, monkeypatch):  # noqa: F811
    doc = zipped(**{"x__xml": "<body><table><tr><td>2. 정정관련 공시서류제출일</td><td>2026-12-07</td></tr>"
                              "<tr><td>정정항목</td><td>정정전</td><td>정정후</td></tr>"
                              "<tr><td>계약금액</td><td>1,000</td><td>1,200</td></tr></table></body>"})
    put(R("20261207000007", "단일판매ㆍ공급계약체결"), R("20261208000008", "[기재정정]단일판매ㆍ공급계약체결"),
        monkeypatch=monkeypatch, docs={"20261208000008": doc})
    c = ctx("20261208000008")
    assert c["kind"] == "correction" and c["prior"][0]["rcept_no"] == "20261207000007"
    item = c["correction_diff"]["items"][0]
    assert (item["item"], item["before"], item["after"]) == ("계약금액", "1,000", "1,200")
    assert item["change"] == {"unit": "", "delta": "200", "pct": "20.00"}


def test_recent_cutoff_follows_stored_data_not_the_clock(fund, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "_now", lambda: datetime(2027, 6, 1, 7, 30))  # 시계가 한참 뒤여도
    put(R("20261208000009", "공시 둘"), monkeypatch=monkeypatch, history=False)
    assert store.document_page("20261208000009", 0, 1)["document"] is not None


def test_document_api_has_context(fund, monkeypatch):  # noqa: F811
    from conftest import PASSWORD
    from fastapi.testclient import TestClient

    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    put(R("20261208000006", "생산중단"), monkeypatch=monkeypatch)
    set_process_principal(None)
    c = TestClient(webapp.app, base_url="http://127.0.0.1:8765")
    assert c.post("/api/v1/auth/login", json={"email": "view@test.local", "password": PASSWORD}).status_code == 200
    body = c.get("/api/v1/disclosures/20261208000006").json()
    assert body["context"]["kind"] == "new" and body["context"]["correction_diff"] is None
