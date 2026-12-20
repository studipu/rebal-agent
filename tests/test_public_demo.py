"""공개 시연 모드 (REBAL_PUBLIC_DEMO=1): 둘러보기 전용, 아무것도 바꾸지 못함, 요약 토큰 상한."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

BASE = "http://127.0.0.1:8765"
ORIGIN = {"Origin": BASE}


@pytest.fixture
def app(home, monkeypatch):
    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    set_process_principal(None)
    monkeypatch.setenv("REBAL_GUEST_EMAIL", "view@test.local")
    return webapp.app


def guest(app) -> TestClient:
    c = TestClient(app, base_url=BASE)
    r = c.post("/api/v1/auth/guest", headers=ORIGIN)
    assert r.status_code == 200, r.text
    c.headers.update({"X-CSRF-Token": r.json()["csrf"], **ORIGIN})
    return c


def test_off_by_default(app):
    c = TestClient(app, base_url=BASE)
    assert c.get("/api/v1/auth/mode").json() == {"public_demo": False}
    assert c.post("/api/v1/auth/guest", headers=ORIGIN).status_code == 404
    from conftest import PASSWORD

    assert c.post("/api/v1/auth/login", json={"email": "prep@test.local", "password": PASSWORD}).status_code == 200


@pytest.fixture
def demo(app, monkeypatch):
    monkeypatch.setenv("REBAL_PUBLIC_DEMO", "1")
    return app


def test_guest_enters_as_viewer_without_password(demo):
    c = TestClient(demo, base_url=BASE)
    assert c.get("/api/v1/auth/mode").json() == {"public_demo": True}
    r = c.post("/api/v1/auth/guest", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["user"]["role"] == "viewer"
    assert c.get("/api/v1/auth/me").json()["user"]["email"] == "view@test.local"
    assert c.get("/api/v1/disclosures/status").status_code == 200  # 둘러보기는 된다
    assert c.get("/api/v1/runs").status_code == 200


def test_password_login_is_off(demo):
    from conftest import PASSWORD

    c = TestClient(demo, base_url=BASE)
    r = c.post("/api/v1/auth/login", json={"email": "appr@test.local", "password": PASSWORD})
    assert r.status_code == 403 and "둘러보기" in r.json()["detail"]


@pytest.mark.parametrize("email", ["appr@test.local", "admin@test.local", "nobody@test.local", "agent@system.local"])
def test_guest_account_must_be_an_active_viewer(demo, monkeypatch, email):
    monkeypatch.setenv("REBAL_GUEST_EMAIL", email)
    r = TestClient(demo, base_url=BASE).post("/api/v1/auth/guest", headers=ORIGIN)
    assert r.status_code == 503


def test_guest_from_another_site_is_refused(demo):
    r = TestClient(demo, base_url=BASE).post("/api/v1/auth/guest", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def _write_routes(app):
    """API 명세(OpenAPI)에 있는 모든 쓰기 주소 — 화면이 쓰는 주소 목록과 같은 기준."""
    for path, ops in app.openapi()["paths"].items():
        for m in ops:
            if m.upper() not in {"GET", "HEAD", "OPTIONS"}:
                yield m.upper(), path


def test_every_write_is_refused_for_the_guest(demo):
    """새 쓰기 주소를 만들어도 빠지지 않게: 모든 쓰기 주소를 불러 본다 (로그아웃·둘러보기만 예외)."""
    from rebal.auth import public_demo

    c = guest(demo)
    routes = sorted(_write_routes(demo))
    assert len(routes) >= 8  # 주소 목록을 제대로 모았나
    for method, path in routes:
        if path in public_demo.ALLOWED_WRITES or path == "/api/v1/auth/login":  # 로그인은 test_password_login_is_off
            continue
        url = re.sub(r"\{[^}]+\}", "20261208000001", path)
        r = c.request(method, url, json={})
        assert r.status_code == 403, (method, path, r.status_code, r.text[:200])
        assert r.json()["detail"] == public_demo.READ_ONLY, (method, path)
    assert c.post("/api/v1/auth/logout").status_code == 200  # 로그아웃은 된다


def test_api_tokens_are_refused(demo):
    from rebal.auth import accounts

    raw = accounts.issue_token("agent", "prep@test.local", "시험")
    c = TestClient(demo, base_url=BASE, headers={"Authorization": f"Bearer {raw}"})
    assert c.get("/api/v1/runs").status_code == 403
    assert c.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-A"}).status_code == 403


def test_secure_cookie_for_https(demo, monkeypatch):
    monkeypatch.setenv("REBAL_COOKIE_SECURE", "1")
    r = TestClient(demo, base_url=BASE).post("/api/v1/auth/guest", headers=ORIGIN)
    cookie = r.headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie


def test_public_origin_hosts_are_allowed(monkeypatch):
    from rebal.api import deps

    monkeypatch.setenv("REBAL_PUBLIC_ORIGINS", "https://demo.example.com, https://www.demo.example.com/")
    assert deps.allowed_hosts() == ["127.0.0.1", "localhost", "demo.example.com", "www.demo.example.com"]
    monkeypatch.delenv("REBAL_PUBLIC_ORIGINS")
    assert deps.allowed_hosts() == ["127.0.0.1", "localhost"]


# ---------------- 요약 토큰 상한 ----------------

from test_disclosure_document import fund  # noqa: E402, F401 — fixture
from test_disclosure_summary import ANSWER, ingest, llm  # noqa: E402


def test_monthly_token_cap_stops_summaries(fund, monkeypatch):  # noqa: F811
    monkeypatch.setenv("REBAL_LLM_MONTHLY_TOKEN_CAP", "12")  # 가짜 요약 한 건 = 입력 10 + 출력 2
    fn = llm(ANSWER)
    r = ingest(fn)
    assert len(fn.seen) == 1 and r["n_summaries_made"] == 1 and r["n_summaries_pending"] == 1
    assert r["status"] == "partial" and "토큰 한도" in r["error"]
    monkeypatch.setenv("REBAL_LLM_MONTHLY_TOKEN_CAP", "0")  # 0 이면 상한 없음
    assert ingest(llm(ANSWER))["n_summaries_made"] == 1


def test_bad_token_cap_value_does_not_mean_unlimited(fund, monkeypatch):  # noqa: F811
    monkeypatch.setenv("REBAL_LLM_MONTHLY_TOKEN_CAP", "십만")
    fn = llm(ANSWER)
    r = ingest(fn)
    assert fn.seen == [] and "토큰 한도" in r["error"]
