"""펀드 기준 공시 수집과 내부 검토는 주문/배포 결재와 독립적이다."""
import yaml
from test_api_v1 import V1, api, post, problem  # noqa: F401
from test_disclosure import E1, fixture_client

from rebal.core import paths, runs
from rebal.db import repo
from rebal.disclosure import dart, service
from rebal.jobs import worker


def setup_funds(monkeypatch):
    fund = {"fund_id": "TEST-A", "name": "시험 펀드 A", "asof": "2026-12-01", "cash_krw": 100000,
            "positions": [{"stock_code": "111110", "name": "테스트전자", "quantity": 10, "valuation_price_krw": 10000},
                          {"stock_code": "999990", "name": "매핑불가", "quantity": 10, "valuation_price_krw": 10000}]}
    other = {**fund, "fund_id": "TEST-B", "name": "시험 펀드 B"}
    (paths.config_dir() / "disclosure_funds.yaml").write_text(yaml.safe_dump({"funds": [fund, other]}))
    monkeypatch.setattr(service, "live_client", fixture_client)
    monkeypatch.setattr(dart, "DartClient", lambda *a, **kw: fixture_client())


def test_fund_scope_snapshot_and_independent_reviews(api, monkeypatch):  # noqa: F811
    setup_funds(monkeypatch)
    prep, appr, viewer = api("prep@test.local"), api("appr@test.local"), api("view@test.local")
    listed = prep.get(V1 + "/disclosure-funds").json()
    assert listed[0]["positions"][0]["weight"] == 1 / 3
    service.mark_seen([E1])  # 관심 종목에서 본 공시라도 펀드 검토에는 포함
    run_ids = []
    for fid in ("TEST-A", "TEST-B"):
        r = post(prep, "/runs", {"kind": "disclosure", "fund_id": fid, "asof": "2026-12-07"})
        assert r.status_code == 201, r.text
        rid = r.json()["run_id"]
        worker.run_once("test-fund")
        d = prep.get(V1 + f"/runs/{rid}").json()
        assert d["status"] == "draft", d
        assert d["disclosure"]["fund"]["fund_id"] == fid
        assert d["disclosure"]["missing_companies"] == ["매핑불가"]
        item = next(i for i in d["disclosure"]["items"] if i["rcept_no"] == E1)
        assert item["holding"]["quantity"] == 10
        assert item["review"]["status"] == "unreviewed"
        run_ids.append(rid)
    rid = run_ids[0]
    before = paths.sha256_file(runs.run_dir(rid) / "briefing.md")
    url = f"/runs/{rid}/disclosures/{E1}/review"
    problem(post(viewer, url, {"status": "reviewed"}), 403)
    problem(post(prep, url, {"status": "follow_up", "comment": " "}), 422)
    problem(post(prep, f"/runs/{rid}/disclosures/unknown/review", {"status": "reviewed"}), 422)
    assert post(prep, url, {"status": "follow_up", "comment": "원문 수치 확인"}).status_code == 200
    assert post(appr, url, {"status": "reviewed", "comment": "확인함"}).status_code == 200
    d = prep.get(V1 + f"/runs/{rid}").json()
    item = next(i for i in d["disclosure"]["items"] if i["rcept_no"] == E1)
    assert len(item["history"]) == 2 and item["review"]["by"] == "승인자"
    assert d["status"] == "draft" and not d["can_decide"]
    assert paths.sha256_file(runs.run_dir(rid) / "briefing.md") == before
    assert post(prep, f"/runs/{rid}/submit-review").status_code == 200
    # 내부 확인만 한 승인자는 문서 작성자가 아니므로 공식 결재 가능
    assert post(appr, f"/runs/{rid}/approval", {"decision": "approve"}).status_code == 200
    other = prep.get(V1 + f"/runs/{run_ids[1]}").json()
    assert all(i["review"]["status"] == "unreviewed" for i in other["disclosure"]["items"])
    assert repo.run_status(run_ids[1]) == "draft"


def test_future_holdings_rejected_and_snapshot_frozen(api, monkeypatch):  # noqa: F811
    setup_funds(monkeypatch)
    prep = api("prep@test.local")
    problem(post(prep, "/runs", {"kind": "disclosure", "fund_id": "FUND-A", "asof": "2026-12-07"}), 422)
    problem(post(prep, "/runs", {"kind": "disclosure", "fund_id": "TEST-A", "asof": "2026-11-30"}), 422)
    r = post(prep, "/runs", {"kind": "disclosure", "fund_id": "TEST-A", "asof": "2026-12-07"})
    rid = r.json()["run_id"]
    (paths.config_dir() / "disclosure_funds.yaml").write_text("funds: []")
    worker.run_once("test-snapshot")
    d = prep.get(V1 + f"/runs/{rid}").json()
    assert d["disclosure"]["fund"]["positions"][0]["quantity"] == 10
    assert d["disclosure"]["items"]


def test_explicit_formal_submission_mode_is_preserved(api, monkeypatch):  # noqa: F811
    setup_funds(monkeypatch)
    prep = api("prep@test.local")
    r = post(prep, "/runs", {"kind": "disclosure", "fund_id": "TEST-A", "asof": "2026-12-07",
                             "defer_review": False})
    assert r.status_code == 201
    rid = r.json()["run_id"]
    worker.run_once("test-explicit-submit")
    assert repo.run_status(rid) == "pending_review"


def test_review_record_requires_csrf_origin_and_a_person(api, monkeypatch):  # noqa: F811
    """공시별 검토 기록은 상태를 바꾸는 요청: CSRF 토큰·같은 Origin·사람 계정이 모두 필요하다."""
    from test_api_v1 import _bearer

    setup_funds(monkeypatch)
    prep = api("prep@test.local")
    rid = post(prep, "/runs", {"kind": "disclosure", "fund_id": "TEST-A", "asof": "2026-12-07"}).json()["run_id"]
    worker.run_once("test-fund")
    url = f"/runs/{rid}/disclosures/{E1}/review"
    body = {"status": "reviewed"}
    problem(prep.post(V1 + url, json=body), 403)  # CSRF 토큰 없음
    problem(post(prep, url, body, **{"X-CSRF-Token": "x"}), 403)  # 틀린 토큰
    problem(post(prep, url, body, Origin="http://evil.example"), 403)  # 다른 사이트
    bot = _bearer(post(prep, "/tokens", {"name": "내 에이전트"}).json()["token"])
    problem(post(bot, url, body), 403)  # 에이전트 토큰
    d = prep.get(V1 + f"/runs/{rid}").json()
    item = next(i for i in d["disclosure"]["items"] if i["rcept_no"] == E1)
    assert item["review"]["status"] == "unreviewed" and not item["history"]
    assert post(prep, url, body).status_code == 200
