"""로컬 웹 화면 (rebal/web). 같은 service 함수를 부르는지, 결재 경계가 지켜지는지 확인한다."""

import pytest
import yaml
from fastapi.testclient import TestClient

from rebal.core import approval, audit, paths
from rebal.disclosure import service as disclosure


@pytest.fixture
def web(home):
    from rebal.web import app as webapp

    c = TestClient(webapp.app)
    c.token = webapp.TOKEN
    return c


def post(c, path, json=None, token=True, **headers):
    if token:
        headers["X-Rebal-Token"] = c.token
    return c.post(path, json=json or {}, headers=headers)


def test_index_embeds_token(web):
    r = web.get("/")
    assert r.status_code == 200 and web.token in r.text


def test_write_requires_token(web):
    assert post(web, "/api/rebalancing/compute/FUND-B", token=False).status_code == 403


def test_cross_site_origin_rejected(web):
    r = post(web, "/api/rebalancing/compute/FUND-B", origin="https://evil.example")
    assert r.status_code == 403


def run_fund(web, fund):
    rid = post(web, f"/api/rebalancing/compute/{fund}").json()["run_id"]
    for step in ("compliance", "validate", "sheet", "email"):
        last = post(web, f"/api/rebalancing/{rid}/{step}").json()
        if last.get("refused"):
            break
    return rid, last


def test_rebalancing_flow_and_web_approval(web):
    rid, last = run_fund(web, "FUND-B")
    assert last["status"] == "pending_review"
    runs = {r["run_id"]: r for r in web.get("/api/runs").json()["runs"]}
    assert runs[rid]["status"] == "pending_review" and runs[rid]["facts"]["주문"] == 3

    d = web.get(f"/api/runs/{rid}").json()
    assert d["email"]["text"].startswith("안녕하세요") and len(d["orders"]) == 3

    # 내보내기는 승인 전 거절
    assert web.post(f"/api/runs/{rid}/export", headers={"X-Rebal-Token": web.token}).json()["exported"] is False
    r = post(web, f"/api/runs/{rid}/decision", {"decision": "approve", "by": "검토자", "comment": "확인"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert approval.read(rid)["history"][-1]["channel"] == "web"
    recs = audit.read("2026-12-10")
    assert any(x["tool"] == "approval.approve" and x["actor"] == "human-web" for x in recs)
    assert any(x["tool"] == "compute_rebalance" and x["actor"] == "human-web" for x in recs)
    assert web.post(f"/api/runs/{rid}/export", headers={"X-Rebal-Token": web.token}).json()["exported"] is True


def test_decision_needs_name_and_pending(web):
    rid, _ = run_fund(web, "FUND-A")
    assert post(web, f"/api/runs/{rid}/decision", {"decision": "approve", "by": " "}).status_code == 409
    post(web, f"/api/runs/{rid}/decision", {"decision": "reject", "by": "검토자", "comment": "수량 확인"})
    again = post(web, f"/api/runs/{rid}/decision", {"decision": "approve", "by": "검토자"})
    assert again.status_code == 409  # 반려된 초안은 승인할 수 없음


def test_blocked_fund_shows_reason_and_cannot_be_approved(web):
    rid, last = run_fund(web, "FUND-C")
    assert last.get("refused") and "C1" in last["reason"]
    d = web.get(f"/api/runs/{rid}").json()
    assert d["status"] == "blocked" and d["approval"] is None
    assert post(web, f"/api/runs/{rid}/decision", {"decision": "approve", "by": "검토자"}).status_code == 409


def test_file_download_whitelist(web):
    rid, _ = run_fund(web, "FUND-B")
    assert web.get(f"/api/runs/{rid}/files/order_sheet.xlsx").status_code == 200
    assert web.get(f"/api/runs/{rid}/files/approval.json").status_code == 404
    assert web.get(f"/api/runs/{rid}/files/..%2Frun.json").status_code == 404


def test_bad_run_id(web):
    assert web.get("/api/runs/..%2F..%2Fetc").status_code in (400, 404)
    assert web.get("/api/runs/20261210_NOPE_01").status_code == 404


def test_disclosure_flow_via_web(web, monkeypatch):
    from test_disclosure import fixture_client

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")
    c = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: c)
    f = post(web, "/api/disclosure/fetch", {"date": "2026-12-07", "lookback_days": 3}).json()
    a = post(web, f"/api/disclosure/{f['run_id']}/analyze").json()
    b = post(web, f"/api/disclosure/{f['run_id']}/draft").json()
    assert a["counts"]["high"] >= 1 and b["status"] == "pending_review"
    d = web.get(f"/api/runs/{f['run_id']}").json()
    assert d["briefing"].startswith("# [아침 브리핑]")


def test_status_endpoint(web):
    s = web.get("/api/status").json()
    assert s["llm"] is False  # 테스트는 REBAL_LLM_DISABLED=1
