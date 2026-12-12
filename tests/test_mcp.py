"""MCP 서버 = API v1 의 순수 클라이언트 (F4).

확인하는 것
- rebal_mcp 는 rebal.* (DB·업무 함수)를 import 하지 않는다 — API 만 거친다.
- 토큰이 없으면 도구가 NoToken 오류 (토큰 없는 기본 에이전트 모드는 없음).
- 도구 이름·인자는 그대로. compute_rebalance / fetch_disclosures 가 실행을 요청하고 기다리면, 나머지 단계 도구는
  서버(워커)가 이미 실행한 결과를 돌려준다 (다시 실행하지 않음). 차단이면 refused=true 와 사유 그대로.
- 에이전트 토큰으로 결재 주소를 부르면 403, 그 시도가 실행 기록에 남는다 (설계 12장 F4 기준).
- API 오류·대기 시간 초과·서버 꺼짐은 {"error": true, ...} 모양.

워커는 대기 루프의 POLL_HOOK 으로 같은 프로세스에서 돌린다 (웹 서버 없이).
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import rebal_mcp.server as mcp_server
from rebal.core import audit, paths
from rebal.jobs import worker
from rebal_mcp.client import ApiClient, ApiError

BASE = "http://127.0.0.1:8765"
V1 = "/api/v1"
ASOF = "2026-12-10"
MCP_DIR = Path(mcp_server.__file__).parent


@pytest.fixture
def web(home):
    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    set_process_principal(None)  # 웹 서버·워커에는 프로세스 기본 주체가 없다

    def login(email: str) -> TestClient:
        c = TestClient(webapp.app, base_url=BASE)
        r = c.post(f"{V1}/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        c.csrf = r.json()["csrf"]
        return c

    return login


@pytest.fixture
def agent(web, monkeypatch):
    """작성자가 웹 화면에서 '내 에이전트 토큰'을 발급 → MCP 서버가 그 토큰으로 API 를 부른다."""
    from rebal.web import app as webapp

    prep = web("prep@test.local")
    r = prep.post(f"{V1}/tokens", json={"name": "MCP 시험"}, headers={"X-CSRF-Token": prep.csrf})
    assert r.status_code == 201, r.text
    client = ApiClient(BASE, r.json()["token"], http=TestClient(webapp.app, base_url=BASE))
    mcp_server.set_client(client)
    monkeypatch.setattr(mcp_server, "POLL_SECONDS", 0)
    monkeypatch.setattr(mcp_server, "POLL_HOOK", lambda: worker.run_once("mcp-test"))
    yield client
    mcp_server.set_client(None)


# ---------------- 구조 ----------------

def test_mcp_package_does_not_import_rebal():
    """정적: rebal_mcp 의 어떤 파일도 rebal 패키지를 import 하지 않는다."""
    for f in MCP_DIR.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            for n in names:
                assert n != "rebal" and not n.startswith("rebal."), f"{f.name}: import {n}"


def test_mcp_server_import_loads_no_rebal_modules(tmp_path):
    """실행 시점: 서버를 띄워도(import) rebal.* 모듈이 하나도 올라오지 않는다. REBAL_HOME 은 임시 폴더."""
    code = ("import sys, rebal_mcp.server; "
            "print(sorted(m for m in sys.modules if m == 'rebal' or m.startswith('rebal.')))")
    env = {"PATH": "/usr/bin:/bin", "REBAL_HOME": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                         cwd=str(MCP_DIR.parent), timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_no_approval_tool():
    names = {n for n in dir(mcp_server) if not n.startswith("_")}
    assert not {"approve", "approve_run", "decide", "reject"} & names


def test_no_token_is_an_error(home, monkeypatch, tmp_path):
    mcp_server.set_client(None)
    monkeypatch.delenv("REBAL_AGENT_TOKEN", raising=False)
    monkeypatch.setenv("REBAL_HOME", str(tmp_path))  # .env 없는 폴더
    r = mcp_server.read_portfolio("FUND-B")
    assert r["error"] is True and r["type"] == "NoToken" and "REBAL_AGENT_TOKEN" in r["message"]
    assert mcp_server.compute_rebalance("FUND-B")["type"] == "NoToken"


def test_token_is_read_from_env_file_and_not_shown(home, monkeypatch, tmp_path):
    mcp_server.set_client(None)
    monkeypatch.delenv("REBAL_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("REBAL_API_URL", raising=False)
    monkeypatch.setenv("REBAL_HOME", str(tmp_path))
    (tmp_path / ".env").write_text("REBAL_AGENT_TOKEN=rbl_test-only-not-real\n", encoding="utf-8")
    try:
        c = mcp_server._get_client()
        assert c is not None and c.base_url == mcp_server.DEFAULT_API_URL
        assert "rbl_" not in repr(c)
    finally:
        mcp_server.set_client(None)
        monkeypatch.delenv("REBAL_AGENT_TOKEN", raising=False)


# ---------------- 리밸런싱 ----------------

def test_rebalancing_tools_read_server_results(agent):
    p = mcp_server.read_portfolio("FUND-B")
    assert [f["fund_id"] for f in p["funds"]] == ["FUND-B"] and p["asof"] == ASOF

    c = mcp_server.compute_rebalance("FUND-B")
    rid = c["run_id"]
    assert c["step"] == "computed" and c["step_status"] == "done" and c["executed_by"] == "server"
    assert c["run_status"] == "pending_review" and c["next"] == "check_compliance(run_id)"
    assert {"n_buy", "n_sell", "total_buy_krw", "total_sell_krw", "notes"} <= set(c) and c["orders"]
    assert c["pipeline"] == {"computed": "done", "compliance": "done", "validation": "done",
                             "order_sheet": "done", "email_draft": "done"}

    comp = mcp_server.check_compliance(rid)
    assert comp["passed"] is True and comp["results"] and comp["next"] == "validate_orders(run_id)"
    val = mcp_server.validate_orders(rid)
    assert val["passed"] is True and "metrics" in val and val["results"]
    sheet = mcp_server.write_order_sheet(rid)
    assert sheet["path"].endswith(f"/runs/{rid}/artifacts/order_sheet.xlsx") and "metrics" in sheet
    mail = mcp_server.draft_order_email(rid)
    assert mail["status"] == "pending_review" and mail["source"] in ("llm", "template_fallback")
    assert mail["path"].endswith("/artifacts/order_email.eml") and "웹 화면에서 결재" in mail["next"]

    st = mcp_server.get_run_status(rid)
    assert st["status"] == "pending_review" and st["approval_status"] == "pending_review"
    assert [s["status"] for s in st["steps"]] == ["done"] * 5 and "order_email.eml" in st["files"]

    # 단계 도구를 여러 번 불러도 다시 실행하지 않는다 (실행 기록의 check_compliance 가 한 번뿐)
    mcp_server.check_compliance(rid)
    calls = [r for r in audit.read(ASOF) if r["tool"] == "check_compliance" and r["inputs"].get("run_id") == rid]
    assert len(calls) == 1 and calls[0]["actor"] == "agent"


def test_blocked_fund_is_refused_with_reason(agent):
    c = mcp_server.compute_rebalance("FUND-C")
    rid = c["run_id"]
    assert c["run_status"] == "refused" and c["pipeline"]["compliance"] == "refused"
    comp = mcp_server.check_compliance(rid)
    assert comp["refused"] is True and comp["passed"] is False and "C1" in comp["reason"]
    assert any(not r["passed"] for r in comp["results"])  # 위반 상세 (종목·실제값·한도)
    for tool in (mcp_server.validate_orders, mcp_server.write_order_sheet, mcp_server.draft_order_email):
        r = tool(rid)
        assert r["refused"] is True and r["skipped"] is True and "compliance" in r["reason"]


def test_api_errors_and_wrong_kind(agent):
    r = mcp_server.compute_rebalance("FUND-Z")
    assert r["error"] is True and r["status"] == 422 and "FUND-Z" in r["message"]
    r = mcp_server.get_run_status("20261210_FUND-B_99")
    assert r["error"] is True and r["status"] == 404
    rid = mcp_server.compute_rebalance("FUND-B")["run_id"]
    r = mcp_server.analyze_disclosures(rid)
    assert r["error"] is True and r["type"] == "WrongKind"
    # 결재 전 내보내기 → 서버가 409
    r = mcp_server.export_approved(rid)
    assert r["error"] is True and r["status"] == 409


def test_export_after_human_approval(agent, web):
    rid = mcp_server.compute_rebalance("FUND-B")["run_id"]
    appr = web("appr@test.local")
    r = appr.post(f"{V1}/runs/{rid}/approval", json={"decision": "approve"}, headers={"X-CSRF-Token": appr.csrf})
    assert r.status_code == 200, r.text
    out = mcp_server.export_approved(rid)
    assert out["exported"] is True and out["file"] == f"{rid}.eml"
    log = mcp_server.get_audit_log(ASOF)
    assert log["date"] == ASOF and any(x["tool"] == "export_approved" for x in log["records"])


def test_agent_token_approval_attempt_is_403_and_logged(agent):
    """설계 12장 F4 기준: 에이전트가 결재를 시도하면 403, 그 시도가 실행 기록에 남는다."""
    from rebal.core import approval

    rid = mcp_server.compute_rebalance("FUND-B")["run_id"]
    with pytest.raises(ApiError) as e:
        agent.post(f"/runs/{rid}/approval", {"decision": "approve"})
    assert e.value.status == 403 and e.value.problem["type"] == "/problems/forbidden"
    assert approval.read(rid)["status"] == "pending_review"
    tries = [r for r in audit.read(ASOF) if r["tool"] == "approval.approve" and r["inputs"].get("run_id") == rid]
    assert tries and tries[-1]["actor"] == "agent" and tries[-1]["result"]["refused"] is True
    assert "결재할 수 없습니다" in tries[-1]["result"]["reason"]
    assert tries[-1]["user"] == "에이전트"


# ---------------- 공시 ----------------

def test_disclosure_tools(agent, monkeypatch):
    from test_disclosure import fixture_client

    from rebal.disclosure import service as disclosure

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")
    fc = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: fc)

    f = mcp_server.fetch_disclosures(date="2026-12-07", lookback_days=3)
    rid = f["run_id"]
    assert f["step"] == "fetched" and f["n_new"] >= 1 and f["next"] == "analyze_disclosures(run_id)"
    assert "missing_companies" in f and f["pipeline"]["briefing_draft"] == "done"
    a = mcp_server.analyze_disclosures(rid)
    assert a["counts"]["high"] >= 1 and a["important"] and "figures" in a["important"][0]
    b = mcp_server.draft_briefing(rid)
    assert b["status"] == "draft" and b["path"].endswith("/artifacts/briefing.md")
    assert "공식 배포가 필요할 때만 결재 요청" in b["next"]


# ---------------- 대기·연결 ----------------

def test_wait_timeout(agent, monkeypatch):
    monkeypatch.setattr(mcp_server, "POLL_HOOK", None)  # 워커 없음 → 끝나지 않음
    monkeypatch.setattr(mcp_server, "WAIT_TIMEOUT", 0)
    r = mcp_server.compute_rebalance("FUND-B")
    assert r["error"] is True and r["type"] == "Timeout" and r["run_id"] and r["run_status"] == "queued"
    assert "status" not in r  # status 는 API 오류의 HTTP 숫자에만 쓴다


def test_empty_token_is_rejected_at_construction():
    for bad in (None, "", "   "):
        with pytest.raises(ValueError):
            ApiClient(BASE, bad)


def test_server_down_is_connection_error(home):
    mcp_server.set_client(ApiClient("http://127.0.0.1:9", "rbl_not-real"))
    try:
        r = mcp_server.read_portfolio("FUND-B")
        assert r["error"] is True and r["type"] == "ConnectionError" and "rbl_" not in r["message"]
    finally:
        mcp_server.set_client(None)


# ---------------- 실제 stdio 로 띄우기 (예전 scripts/mcp_smoke.py 대체) ----------------

def test_stdio_server_lists_tools_and_uses_scratch_home(tmp_path):
    """MCP 서버를 실제 하위 프로세스(stdio)로 띄운다. 하위 프로세스에 REBAL_HOME 이 넘어가는지도 확인한다
    (F2 사고: MCP 클라이언트는 기본으로 몇 개 환경 변수만 넘겨 실제 폴더를 쓰게 됐다).
    임시 폴더의 .env 에 닿을 수 없는 API 주소를 적어 두고, 오류 메시지에 그 주소가 나오는지로 확인한다."""
    import asyncio
    import os

    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    (tmp_path / ".env").write_text("REBAL_API_URL=http://127.0.0.1:9\nREBAL_AGENT_TOKEN=rbl_not-real\n",
                                   encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("REBAL_")}
    env["REBAL_HOME"] = str(tmp_path)
    params = StdioServerParameters(command=sys.executable, args=["-m", "rebal_mcp.server"], env=env,
                                   cwd=str(MCP_DIR.parent))

    async def go():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            names = sorted(t.name for t in (await s.list_tools()).tools)
            res = await s.call_tool("read_portfolio", {"fund_id": "FUND-B"})
            return names, res.content[0].text

    names, text = asyncio.run(asyncio.wait_for(go(), 60))
    assert names == sorted(["read_portfolio", "compute_rebalance", "check_compliance", "validate_orders",
                            "write_order_sheet", "draft_order_email", "fetch_disclosures", "analyze_disclosures",
                            "draft_briefing", "get_run_status", "export_approved", "get_audit_log"])
    assert "ConnectionError" in text and "127.0.0.1:9" in text and "rbl_" not in text


# ---------------- F4 리뷰: 접속 주소·.env·run_id ----------------

@pytest.fixture
def env_home(home, monkeypatch, tmp_path):
    """설정을 처음부터 다시 읽는 상태: 환경 변수 없음, 임시 폴더의 .env 만."""
    mcp_server.set_client(None)
    for k in ("REBAL_AGENT_TOKEN", "REBAL_API_URL", "REBAL_API_URL_ALLOW_REMOTE", "DART_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    d = tmp_path / "mcp_home"
    d.mkdir()
    monkeypatch.setenv("REBAL_HOME", str(d))
    yield d
    mcp_server.set_client(None)


@pytest.mark.parametrize("url,allow,ok", [
    ("http://127.0.0.1:8765", "", True),
    ("http://localhost:8765", "", True),
    ("https://localhost", "", True),
    ("http://rebal.example.com", "", False),  # 원격 http 는 허용 안 함
    ("http://rebal.example.com", "1", False),  # 허용 표시가 있어도 http 는 안 됨
    ("https://rebal.example.com", "", False),  # https 라도 허용 표시가 없으면 안 됨
    ("https://rebal.example.com", "1", True),
    ("https://user:secret@rebal.example.com", "1", False),  # 주소에 계정 정보
    ("ftp://127.0.0.1", "", False),
])
def test_api_url_allow_list(env_home, url, allow, ok):
    (env_home / ".env").write_text(f"REBAL_AGENT_TOKEN=rbl_not-real\nREBAL_API_URL={url}\n"
                                   f"REBAL_API_URL_ALLOW_REMOTE={allow}\n", encoding="utf-8")
    if ok:
        c = mcp_server._get_client()
        assert c is not None and c.base_url == url.rstrip("/")
    else:
        r = mcp_server.read_portfolio("FUND-B")  # 토큰을 보내기 전에 막는다 (클라이언트를 만들지 않음)
        assert r["error"] is True and r["type"] == "BadApiUrl", r
        assert mcp_server._client is None and "secret" not in r["message"] and "rbl_" not in r["message"]


def test_startup_line_shows_address_but_never_token(env_home):
    (env_home / ".env").write_text("REBAL_AGENT_TOKEN=rbl_not-real\nREBAL_API_URL=http://user:pw@127.0.0.1:8765/x?y=1\n",
                                   encoding="utf-8")
    line = mcp_server.startup_line()
    assert "http://127.0.0.1:8765" in line and "rbl_" not in line and "pw" not in line
    (env_home / ".env").write_text("", encoding="utf-8")
    assert "토큰 없음" in mcp_server.startup_line()


def test_env_file_other_secrets_are_not_loaded(env_home):
    """.env 는 필요한 값만 골라 읽는다: DART_API_KEY 같은 다른 비밀은 이 프로세스 환경에 올라오지 않는다."""
    import os

    (env_home / ".env").write_text("REBAL_AGENT_TOKEN=rbl_not-real\nDART_API_KEY=not-a-real-key\n"
                                   "ANTHROPIC_API_KEY=not-a-real-key\n", encoding="utf-8")
    assert mcp_server._get_client() is not None
    assert "DART_API_KEY" not in os.environ and "ANTHROPIC_API_KEY" not in os.environ
    assert "REBAL_AGENT_TOKEN" not in os.environ  # 토큰도 환경에 올리지 않고 클라이언트 안에만


def test_env_var_wins_over_env_file(env_home, monkeypatch):
    (env_home / ".env").write_text("REBAL_AGENT_TOKEN=rbl_from-file\nREBAL_API_URL=http://localhost:1\n",
                                   encoding="utf-8")
    monkeypatch.setenv("REBAL_API_URL", "http://127.0.0.1:2")
    assert mcp_server.settings()["REBAL_API_URL"] == "http://127.0.0.1:2"


@pytest.mark.parametrize("bad", ["../etc/passwd", "20261210_FUND-B_01/../../x", "20261210_fund-b_01",
                                 "20261210_FUND-B_1", "x", "20261210_FUND-B_01?decision=approve", ""])
def test_bad_run_id_is_rejected_before_request(agent, bad):
    for tool in (mcp_server.check_compliance, mcp_server.get_run_status, mcp_server.export_approved,
                 mcp_server.draft_briefing):
        r = tool(bad)
        assert r["error"] is True and r["type"] == "BadRunId", (tool.__name__, r)


def test_good_run_id_still_works(agent):
    rid = mcp_server.compute_rebalance("FUND-B")["run_id"]
    assert mcp_server.RUN_ID_RE.match(rid) and mcp_server.get_run_status(rid)["status"] == "pending_review"
