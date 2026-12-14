"""공시 저장 1단계: 시장 전체 수집·저장·업종·종목별 조회·예약·조회 API.

DART 응답은 가짜(아래 Client). 회사·공시는 모두 가상이다.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from rebal.disclosure import store
from rebal.jobs import queue, schedule

D1, D2 = date(2026, 12, 7), date(2026, 12, 8)


def row(no: str, corp: str, name: str, stock: str, title: str) -> dict:
    return {"corp_cls": "Y" if stock else "E", "corp_name": name, "corp_code": corp, "stock_code": stock,
            "report_nm": title, "rcept_no": no, "flr_nm": name, "rcept_dt": no[:8], "rm": "유"}


ROWS = [
    row("20261207000001", "00000001", "가상전자", "111110", "유상증자결정"),
    row("20261207000002", "00000001", "가상전자", "111110", "[기재정정]단일판매ㆍ공급계약체결"),
    row("20261208000003", "00000001", "가상전자", "111110", "알수없는제목의공시"),
    row("20261208000004", "00000002", "가상바이오", "222220", "임원ㆍ주요주주특정증권등소유상황보고서"),
    row("20261208000005", "00000003", "가상비상장", "", "증권신고서(채무증권)"),
]


class Client:
    """list.json(쪽 나눔)·company.json 만 흉내 낸다."""

    def __init__(self, rows=ROWS, per_page=2, company=None, fail=None):
        self.rows, self.per_page, self.calls = rows, per_page, []
        self.company = company if company is not None else {"00000001": "264", "00000002": "21102", "00000003": "64"}
        self.fail = fail

    def get_json(self, endpoint, params):
        self.calls.append((endpoint, params))
        if self.fail:
            raise self.fail
        if endpoint == "list.json":
            assert "corp_code" not in params  # 시장 전체: 회사를 지정하지 않는다
            page = int(params["page_no"])
            total = max(1, -(-len(self.rows) // self.per_page))
            chunk = self.rows[(page - 1) * self.per_page: page * self.per_page]
            return {"status": "000", "page_no": page, "total_page": total, "total_count": len(self.rows), "list": chunk}
        code = params["corp_code"]
        v = self.company.get(code)
        if isinstance(v, dict):
            return v
        if v is None:
            return {"status": "013", "message": "조회된 데이타가 없습니다."}
        return {"status": "000", "corp_code": code, "corp_cls": "Y", "induty_code": v}


def ingest(client=None, **kw):
    return store.ingest(D1, D2, client=client or Client(), throttle=0, **kw)


def test_ingest_saves_all_pages_classifies_and_is_idempotent(home):
    c = Client()
    r = ingest(c)
    assert r["status"] == "ok" and r["n_listed"] == 5 and r["n_new"] == 5
    assert [p["page_no"] for e, p in c.calls if e == "list.json"] == [1, 2, 3]
    page = store.for_stock("111110")
    by_no = {i["rcept_no"]: i for i in page["items"]}
    assert by_no["20261207000001"]["category"] == "rights_offering" and by_no["20261207000001"]["importance"] == "high"
    fix = by_no["20261207000002"]
    assert fix["corrected"] is True and fix["title"] == "단일판매ㆍ공급계약체결" and fix["category"] == "supply_contract"
    assert by_no["20261208000003"]["category"] == "other" and by_no["20261208000003"]["classified_by"] == "unclassified"
    assert by_no["20261207000001"]["url"].endswith("rcpNo=20261207000001")
    again = ingest()
    assert again["status"] == "ok" and again["n_listed"] == 5 and again["n_new"] == 0  # 같은 공시는 한 줄만
    assert store.last_ingest()["n_stored"] == 5


def test_duplicate_rows_in_one_listing_are_saved_once(home):
    r = ingest(Client(rows=ROWS + ROWS[:2]))
    assert r["n_listed"] == 7 and r["n_new"] == 5


def test_for_stock_is_newest_first_and_pages_with_before(home):
    ingest()
    first = store.for_stock("111110", limit=2)
    assert [i["rcept_no"] for i in first["items"]] == ["20261208000003", "20261207000002"]
    assert first["next_before"] == "20261207000002"
    rest = store.for_stock("111110", limit=2, before=first["next_before"])
    assert [i["rcept_no"] for i in rest["items"]] == ["20261207000001"] and rest["next_before"] is None
    assert [i["corp_name"] for i in store.for_stock("222220")["items"]] == ["가상바이오"]
    assert store.for_stock("999990")["items"] == []


def test_paging_is_complete_when_receipt_date_differs_from_number(home):
    """접수일이 접수번호의 날짜보다 늦은 공시가 섞여도 쪽 사이에 빠지거나 겹치지 않는다."""
    rows = [dict(ROWS[0], rcept_no=f"202612070000{i:02d}", rcept_dt="20261208" if i % 2 else "20261207") for i in range(10, 17)]
    ingest(Client(rows=rows))
    want = [i["rcept_no"] for i in store.for_stock("111110")["items"]]
    got, before = [], None
    while True:
        page = store.for_stock("111110", limit=2, before=before)
        got += [i["rcept_no"] for i in page["items"]]
        before = page["next_before"]
        if not before:
            break
    assert len(want) == 7 and got == want
    with pytest.raises(ValueError):
        store.for_stock("111110", before="20990101000001")


def test_temporary_company_error_is_asked_again_next_time(home):
    down = {"status": "800", "message": "시스템 점검 중"}
    r = ingest(Client(company={"00000001": down, "00000002": "21102", "00000003": "64"}))
    assert r["n_sector_filled"] == 2 and r["n_sector_pending"] == 1
    c = Client()
    ingest(c)
    assert [p["corp_code"] for e, p in c.calls if e == "company.json"] == ["00000001"]


def test_sectors_are_filled_listed_first_and_resume_later(home):
    c = Client()
    r = ingest(c, sector_limit=2)
    calls = [p["corp_code"] for e, p in c.calls if e == "company.json"]
    assert calls == ["00000001", "00000002"]  # 상장사 먼저, 한도만큼
    assert r["n_sector_filled"] == 2 and r["n_sector_pending"] == 1
    info = store.company_info(["111110", "222220"])
    assert info["111110"]["sector_code"] == "26" and "전자부품" in info["111110"]["sector_name"]
    assert info["111110"]["market"] == "유가증권" and info["111110"]["induty_code"] == "264"
    assert info["222220"]["sector_code"] == "21"
    c2 = Client()
    r2 = ingest(c2)
    assert [p["corp_code"] for e, p in c2.calls if e == "company.json"] == ["00000003"]  # 남은 회사만 이어서
    assert r2["n_sector_pending"] == 0


def test_company_without_info_is_marked_and_not_asked_again(home):
    ingest(Client(company={}))
    assert store.company_info(["111110"])["111110"]["sector_code"] is None
    c = Client()
    ingest(c)
    assert not [1 for e, _ in c.calls if e == "company.json"]


def test_daily_limit_stops_sector_fill_as_partial(home):
    limited = {"00000001": {"status": "020", "message": "요청 제한 초과"}}
    r = ingest(Client(company=limited))
    assert r["status"] == "partial" and "020" in r["error"]
    assert r["n_new"] == 5 and r["n_sector_filled"] == 0 and r["n_sector_pending"] == 3


def test_too_many_pages_is_partial(home, monkeypatch):
    monkeypatch.setattr(store, "MAX_PAGES", 2)
    r = ingest(Client(per_page=2))
    assert r["status"] == "partial" and r["n_listed"] == 4 and "일부만" in r["error"]


def test_failure_is_recorded_with_key_hidden(home):
    from rebal.core import audit

    boom = RuntimeError("GET https://opendart.fss.or.kr/api/list.json?crtfc_key=SECRET123&page_no=1 실패")
    r = ingest(Client(fail=boom))
    assert r["status"] == "failed" and "SECRET123" not in r["error"] and "crtfc_key=***" in r["error"]
    last = store.last_ingest()
    assert last["last"]["status"] == "failed" and last["last_success"] is None
    rec = [x for x in audit.read(D2) if x["tool"] == "ingest_disclosures"]
    assert rec and rec[-1]["result"]["status"] == "failed" and "SECRET123" not in str(rec[-1])


def test_range_limits(home):
    with pytest.raises(ValueError):
        store.ingest(D2, D1, client=Client())
    with pytest.raises(ValueError):
        store.ingest(D1 - timedelta(days=90), D1, client=Client())
    assert store.window(D2, 3) == (date(2026, 12, 6), D2)


def test_fake_dart_supports_market_listing_and_company(home):
    from rebal.disclosure import e2e_fake

    r = store.ingest(D1, D1, client=e2e_fake.FakeDartClient(), throttle=0)
    assert r["status"] == "ok" and r["n_new"] == 4 and r["n_sector_pending"] == 0
    assert store.company_info(["990010"])["990010"]["sector_code"] == "26"


# ---------------- 예약 ----------------

@pytest.fixture
def sched(home, monkeypatch):
    """예약 시험: 수집 기록의 시각도 예약에 넘긴 시각을 따르게 한다 (tick 이 시계를 맞춘다)."""
    monkeypatch.setattr(schedule, "_state", schedule.new_state())
    clock = [queue.now()]
    monkeypatch.setattr(queue, "now", lambda: clock[0])
    real_tick = schedule.tick

    def tick(now):
        clock[0] = now
        return real_tick(now)

    monkeypatch.setattr(schedule, "tick", tick)
    calls = []
    real = store.ingest

    def fake_ingest(bgn, end, **kw):
        calls.append((bgn, end, kw.get("actor")))
        return real(bgn, end, client=Client(), throttle=0, actor=kw.get("actor", "script"))

    monkeypatch.setattr(store, "ingest", fake_ingest)
    return calls


def kst(d, hh, mm):
    return datetime(2026, 12, d, hh, mm, tzinfo=queue.KST)


@pytest.mark.parametrize("when,slot", [
    (kst(7, 7, 29), None), (kst(7, 7, 30), "07:30"), (kst(7, 18, 29), "07:30"), (kst(7, 18, 30), "18:30"),
    (kst(12, 9, 0), "07:30"),  # 토요일도 수집
])
def test_slot_of(when, slot):
    got = schedule.slot_of(when)
    assert (got[1].strftime("%H:%M") if got else None) == slot


def test_schedule_ingests_once_per_slot_as_scheduler(sched):
    from rebal.core import audit

    made = schedule.tick(kst(7, 7, 40))
    assert made and made["status"] == "ok" and sched == [(date(2026, 12, 5), date(2026, 12, 7), "scheduler")]
    assert schedule.tick(kst(7, 8, 0)) is None and len(sched) == 1
    assert schedule.tick(kst(7, 18, 31)) is not None and len(sched) == 2  # 저녁 차례
    rec = [x for x in audit.read(date(2026, 12, 7)) if x["tool"] == "ingest_disclosures"]
    assert rec and rec[-1]["actor"] == "scheduler" and rec[-1]["user"]


def test_schedule_uses_kst_even_if_clock_is_utc(sched):
    utc = datetime(2026, 12, 6, 22, 30, tzinfo=UTC)  # KST 12-07 07:30
    assert schedule.tick(utc) is not None and sched[0][1] == date(2026, 12, 7)


def test_schedule_skips_slot_already_done_by_another_worker(sched, monkeypatch):
    monkeypatch.setattr(queue, "now", lambda: kst(7, 7, 35))
    store.ingest(D1, D1)  # (sched 가 바꿔 끼운 수집) 다른 워커가 07:30 차례를 이미 성공
    sched.clear()
    assert schedule.tick(kst(7, 7, 40)) is None and sched == []
    assert schedule.tick(kst(7, 18, 40)) is not None and len(sched) == 1  # 저녁 차례는 한다


def test_schedule_failure_retries_after_30_minutes_and_logs_once(home, monkeypatch, caplog):
    monkeypatch.setattr(schedule, "_state", schedule.new_state())
    calls = []

    def flaky(bgn, end, **kw):
        calls.append(1)
        if len(calls) <= 2:
            return {"status": "failed", "error": "ConnectError: 연결 실패"}
        return {"status": "ok", "bgn": bgn.isoformat(), "end": end.isoformat(), "n_new": 0}

    monkeypatch.setattr(store, "ingest", flaky)
    t = kst(7, 7, 40)
    with caplog.at_level(logging.ERROR, logger="rebal.jobs"):
        for i in range(5):
            assert schedule.tick(t + timedelta(seconds=i)) is None
        assert len(calls) == 1
        assert schedule.tick(t + timedelta(minutes=29)) is None and len(calls) == 1
        assert schedule.tick(t + timedelta(minutes=30)) is None and len(calls) == 2
        assert schedule.tick(t + timedelta(minutes=60)) is not None and len(calls) == 3
    assert len([r for r in caplog.records if "예약 공시 수집 실패" in r.getMessage()]) == 1
    assert schedule.tick(t + timedelta(minutes=90)) is None and len(calls) == 3


def test_schedule_exception_does_not_escape(home, monkeypatch):
    monkeypatch.setattr(schedule, "_state", schedule.new_state())

    def boom(*a, **kw):
        raise RuntimeError("예상 못한 오류")

    monkeypatch.setattr(store, "ingest", boom)
    assert schedule.tick(kst(7, 7, 40)) is None


def test_long_ingest_does_not_block_jobs(home, monkeypatch):
    """예약 수집이 오래 걸려도 워커는 작업을 계속 집는다."""
    import threading

    from rebal.jobs import worker

    ingesting, release, polled_during = threading.Event(), threading.Event(), threading.Event()

    def slow_tick(now=None):
        ingesting.set()
        release.wait(5)

    def run_once(worker_id=None, now=None):
        if ingesting.is_set() and not release.is_set():
            polled_during.set()

    monkeypatch.setattr(schedule, "tick", slow_tick)
    monkeypatch.setattr(worker, "run_once", run_once)
    t, stop = worker.start_thread(poll=0.01)
    try:
        assert polled_during.wait(3)
    finally:
        stop.set()
        release.set()
        t.join(3)


# ---------------- 조회 API ----------------

BASE = "http://127.0.0.1:8765"


@pytest.fixture
def client(home):
    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    set_process_principal(None)
    ingest()
    c = TestClient(webapp.app, base_url=BASE)
    r = c.post("/api/v1/auth/login", json={"email": "view@test.local", "password": PASSWORD})
    assert r.status_code == 200
    return c


def test_api_lists_stock_disclosures_for_viewer(client):
    r = client.get("/api/v1/disclosures", params={"stock_code": "111110", "limit": 2})
    assert r.status_code == 200
    body = r.json()
    assert [i["rcept_no"] for i in body["items"]] == ["20261208000003", "20261207000002"]
    assert body["next_before"] == "20261207000002" and body["items"][1]["category_name"] == "공급계약"
    st = client.get("/api/v1/disclosures/status").json()
    assert st["n_stored"] == 5 and st["last"]["status"] == "ok" and st["stored_to"] == "2026-12-08"
    co = client.get("/api/v1/disclosures/companies", params={"codes": "111110,222220,333330"}).json()
    assert set(co) == {"111110", "222220"} and co["111110"]["market"] == "유가증권"


@pytest.mark.parametrize("params", [{"stock_code": "11111"}, {"stock_code": "111110", "before": "x"},
                                    {"stock_code": "111110", "limit": 0}])
def test_api_rejects_bad_input(client, params):
    assert client.get("/api/v1/disclosures", params=params).status_code == 422


def test_api_companies_rejects_bad_codes(client):
    assert client.get("/api/v1/disclosures/companies", params={"codes": "abc"}).status_code == 422


def test_api_requires_login(home):
    from rebal.web import app as webapp

    c = TestClient(webapp.app, base_url=BASE)
    assert c.get("/api/v1/disclosures", params={"stock_code": "111110"}).status_code == 401
    assert c.get("/api/v1/disclosures/status").status_code == 401
