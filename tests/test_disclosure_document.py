"""공시 저장 2단계: 원문(document.xml) 해석, 펀드 종목 원문 저장, 원문 조회 API. 회사·공시는 모두 가상이다."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pytest
import yaml
from fastapi.testclient import TestClient
from test_disclosure_store import BASE, Client, row

from rebal.disclosure import dart, document, store

D1, D2 = date(2026, 12, 7), date(2026, 12, 8)


def zipped(**files: str | bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name.replace("__", "."), text)
    return buf.getvalue()


# ---------------- 해석 ----------------

def test_dart_xml_titles_paragraphs_and_input_cells():
    bl = document.parse_text('''<?xml version="1.0"?><DOCUMENT><DOCUMENT-NAME>머리말</DOCUMENT-NAME><SUMMARY><EXTRACTION>숨은값</EXTRACTION></SUMMARY>
      <BODY><SECTION-1><TITLE ATOC="Y">1. <SPAN>결정</SPAN> 내용</TITLE><TABLE><THEAD><TR><TH COLSPAN="2">구분</TH></TR></THEAD>
      <TBODY><TR><TD>금액 (원)</TD><TE ALIGN="RIGHT">1,000</TE></TR><TR><TU>날짜</TU><TD>2026년&cr;12월</TD></TR></TBODY></TABLE>
      <P>가 &amp; 나</P><P></P><IMAGE><IMG>a.jpg</IMG></IMAGE></SECTION-1></BODY></DOCUMENT>''')
    assert [b["type"] for b in bl] == ["h", "table", "p", "img"]
    assert bl[0]["text"] == "1. 결정 내용" and bl[2]["text"] == "가 & 나"
    assert bl[1]["rows"] == [[{"t": "구분", "cs": 2, "rs": 1, "h": True}],
                             [{"t": "금액 (원)", "cs": 1, "rs": 1, "h": False}, {"t": "1,000", "cs": 1, "rs": 1, "h": False}],
                             [{"t": "날짜", "cs": 1, "rs": 1, "h": False}, {"t": "2026년\n12월", "cs": 1, "rs": 1, "h": False}]]


def test_html_without_scripts_styles_and_source_line_breaks():
    bl = document.parse_text('''<html><head><title>x</title><style>p{}</style></head><body><div class="xforms_title"><div><span>공급계약</span></div></div>
      <script>alert(1)</script><p>첫
      줄<br>둘째 줄</p><img src="a.png"><p onclick="x()">끝 &lt;b&gt;</p></body></html>''')
    assert [(b["type"], b["text"]) for b in bl] == [("h", "공급계약"), ("p", "첫 줄\n둘째 줄"), ("img", "그림"), ("p", "끝 <b>")]


def test_nested_tables_and_rowspans_keep_all_text():
    bl = document.parse_text("<body><table><tr><td rowspan=2>가</td><td>나<table><tr><td>안1</td><td>안2</td></tr></table>다</td></tr>"
                             "<tr><td></td></tr><tr><td></td><td></td></tr></table></body>")
    assert len(bl) == 1 and len(bl[0]["rows"]) == 2  # 세로 합침이 덮는 빈 행은 남기고, 나머지 빈 행은 버린다
    assert bl[0]["rows"][0][1]["t"] == "나\n안1 안2\n다"


def test_unclosed_tags_do_not_lose_text():
    bl = document.parse_text("<body><p>앞<table><tr><td>가<td>나<tr><td>다")
    assert [document.text_of(b) for b in bl] == ["앞", "가 | 나\n다"]


def test_zip_main_document_first_then_attachments_with_ids():
    z = zipped(**{"1_00760__xml": "<DOCUMENT><DOCUMENT-NAME>감사보고서</DOCUMENT-NAME><BODY><P>첨부 글</P></BODY></DOCUMENT>",
                  "1__xml": "<DOCUMENT><BODY><P>본문</P></BODY></DOCUMENT>"})
    bl = document.parse_zip(z, "1")
    assert [(b["id"], b["text"]) for b in bl] == [("b0", "본문"), ("b1", "첨부: 감사보고서"), ("b2", "첨부 글")]


def test_korean_legacy_encoding():
    assert document.parse_zip(zipped(**{"1__xml": "<body><p>한글 공시</p></body>".encode("cp949")}), "1")[0]["text"] == "한글 공시"


@pytest.mark.parametrize("raw", [b"PK broken", zipped(**{"1__xml": "<body><p> </p></body>"}), zipped(**{"a__jpg": b"x"})])
def test_unreadable_documents_raise(raw):
    with pytest.raises(document.DocumentError):
        document.parse_zip(raw, "1")


def test_zip_bomb_is_refused(monkeypatch):
    monkeypatch.setattr(document, "MAX_BYTES", 100)
    with pytest.raises(document.DocumentError):
        document.parse_zip(zipped(**{"1__xml": "<body>" + "가" * 200 + "</body>"}), "1")


# ---------------- 저장 ----------------

A, B, OTHER = "20261208000003", "20261207000001", "20261208000004"
ROWS = [row(B, "00000001", "가상전자", "111110", "유상증자결정"), row(A, "00000001", "가상전자", "111110", "공시 둘"),
        row(OTHER, "00000002", "가상바이오", "222220", "펀드에 없는 종목의 공시")]
DOC = zipped(**{"x__xml": "<body><h1>제목</h1><table><tr><td>금액</td><td>1,000</td></tr></table></body>"})


class DocClient(Client):
    def __init__(self, docs=None, **kw):
        super().__init__(rows=ROWS, **kw)
        self.docs = docs or {}

    def get_zip(self, endpoint, params):
        self.calls.append((endpoint, params))
        v = self.docs.get(params["rcept_no"], DOC)
        if isinstance(v, Exception):
            raise v
        return v

    @property
    def asked(self):
        return [p["rcept_no"] for e, p in self.calls if e == "document.xml"]


@pytest.fixture
def fund(home, monkeypatch):
    (home / "config" / "disclosure_funds.yaml").write_text(yaml.safe_dump({"funds": [
        {"fund_id": "T", "name": "시험", "asof": "2026-12-01", "cash_krw": 0,
         "positions": [{"stock_code": "111110", "name": "가상전자", "quantity": 1, "valuation_price_krw": 1}]}]},
        allow_unicode=True), encoding="utf-8")
    from datetime import datetime

    monkeypatch.setattr(store, "_now", lambda: datetime(2026, 12, 9, 7, 30))
    return home


def ingest(c):
    return store.ingest(D1, D2, client=c, throttle=0)


def status_of(stock="111110"):
    return {i["rcept_no"]: i["document_status"] for i in store.for_stock(stock)["items"]}


def test_only_fund_holdings_get_documents_newest_first_and_once(fund):
    c = DocClient()
    r = ingest(c)
    assert c.asked == [A, B] and r["status"] == "ok" and r["n_docs_saved"] == 2 and r["n_docs_pending"] == 0
    assert status_of() == {A: "ok", B: "ok"} and status_of("222220") == {OTHER: None}
    again = DocClient()
    assert ingest(again)["n_docs_saved"] == 0 and again.asked == []
    page = store.document_page(A)
    assert [b["id"] for b in page["blocks"]] == ["b0", "b1"] and page["blocks"][1]["rows"][0][1]["t"] == "1,000"
    assert page["document"]["n_blocks"] == 2 and len(page["document"]["sha256"]) == 64 and page["next_offset"] is None


def test_missing_document_is_marked_and_asked_again_only_for_a_week(fund, monkeypatch):
    from datetime import datetime

    none = dart.DartError("014", "파일이 존재하지 않습니다")
    r = ingest(DocClient({A: none, B: none}))
    assert r["status"] == "ok" and r["n_docs_saved"] == 0 and r["n_docs_pending"] == 0
    assert status_of() == {A: "unavailable", B: "unavailable"}
    late = DocClient({B: none})
    ingest(late)
    assert late.asked == [A, B] and status_of()[A] == "ok"
    monkeypatch.setattr(store, "_now", lambda: datetime(2026, 12, 20, 7, 30))
    old = DocClient()
    ingest(old)
    assert old.asked == []


def test_temporary_error_is_retried_and_daily_limit_stops(fund):
    r = ingest(DocClient({A: RuntimeError("연결 끊김")}))
    assert r["status"] == "ok" and r["n_docs_saved"] == 1 and r["n_docs_pending"] == 1 and status_of()[A] is None
    limited = ingest(DocClient({A: dart.DartError("020", "요청 제한 초과")}))
    assert limited["status"] == "partial" and "020" in limited["error"] and limited["n_docs_pending"] == 1
    assert ingest(DocClient())["n_docs_pending"] == 0


def test_unreadable_document_is_kept_and_reparsed_without_calling_dart(fund, monkeypatch):
    real = document.parse_zip

    def broken(raw, no):
        raise document.DocumentError("읽을 수 없음")

    monkeypatch.setattr(document, "parse_zip", broken)
    r = ingest(DocClient())
    assert r["status"] == "ok" and status_of() == {A: "failed", B: "failed"} and r["n_docs_pending"] == 0
    assert store.document_page(A)["document"] is None
    monkeypatch.setattr(document, "parse_zip", real)
    monkeypatch.setattr(document, "PARSER_VERSION", document.PARSER_VERSION + 1)  # 해석 방법을 고쳤다
    c = DocClient()
    assert ingest(c)["n_docs_saved"] == 2 and c.asked == [] and status_of() == {A: "ok", B: "ok"}


def test_long_document_is_paged(fund):
    long = zipped(**{"x__xml": "<body>" + "".join(f"<p>문단 {i}</p>" for i in range(5)) + "</body>"})
    ingest(DocClient({A: long}))
    got, offset = [], 0
    while offset is not None:
        page = store.document_page(A, offset, 2)
        got += [b["text"] for b in page["blocks"]]
        offset = page["next_offset"]
    assert got == [f"문단 {i}" for i in range(5)]


# ---------------- API ----------------

def test_document_api(fund):
    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    set_process_principal(None)
    ingest(DocClient())
    c = TestClient(webapp.app, base_url=BASE)
    assert c.get(f"/api/v1/disclosures/{A}").status_code == 401
    assert c.post("/api/v1/auth/login", json={"email": "view@test.local", "password": PASSWORD}).status_code == 200
    body = c.get(f"/api/v1/disclosures/{A}").json()
    assert body["disclosure"]["title"] == "공시 둘" and body["stock_code"] == "111110"
    assert body["blocks"][0] == {"id": "b0", "type": "h", "text": "제목", "rows": None}
    other = c.get(f"/api/v1/disclosures/{OTHER}").json()
    assert other["document"] is None and other["blocks"] == [] and other["disclosure"]["document_status"] is None
    assert c.get("/api/v1/disclosures/20990101000001").status_code == 404
    assert c.get("/api/v1/disclosures/abc").status_code == 422
    assert c.get("/api/v1/disclosures/status").json()["last"]["n_docs_saved"] == 2
