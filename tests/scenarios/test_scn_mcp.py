# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 4: 에이전트(MCP)가 API 클라이언트로 일한다 (docs/test_plan.md F4 절, S70~S79).

F4 부터 MCP 서버(rebal_mcp)는 업무 코드를 직접 부르지 않고, 사람이 발급한 '내 에이전트용' 토큰으로
API(/api/v1)를 부르는 프로그램이 된다. 그래서
- 에이전트는 승인할 수 없다 (서버가 403, 시도도 기록됨)
- 에이전트에게 시킨 사람(책임자)은 그 초안을 결재할 수 없다 (4-eyes)
- 에이전트는 단계 순서를 건너뛸 수 없다 (단계는 워커가 정한 순서대로, 도구는 결과를 읽기만)
를 사용자 흐름으로 확인한다.

시험에서는 MCP 도구 함수를 파이썬에서 직접 부르고, API 호출은 같은 프로세스의 TestClient 로 보낸다.
도구가 작업 완료를 기다리는 동안(POLL_HOOK) 워커를 한 번씩 돌려 준다. 네트워크(DART·Claude)는 쓰지 않는다.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from scn_kit import *  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def mcp(home, monkeypatch):
    """MCP 서버를 '토큰을 가진 에이전트'로 준비하는 함수. agent_for(raw) → ApiClient."""
    from rebal.jobs import worker
    from rebal.web import app as webapp
    from rebal_mcp import client as mc
    from rebal_mcp import server

    monkeypatch.delenv("REBAL_AGENT_TOKEN", raising=False)
    monkeypatch.setattr(server, "POLL_HOOK", lambda: worker.run_once())  # 기다리는 동안 워커가 일한다
    monkeypatch.setattr(server, "POLL_SECONDS", 0)
    monkeypatch.setattr(server, "WAIT_TIMEOUT", 20)

    def agent_for(raw: str | None):
        c = mc.ApiClient(BASE, raw, http=TestClient(webapp.app, base_url=BASE))
        server.set_client(c)
        return c

    yield agent_for
    server.set_client(None)


def tools():
    from rebal_mcp import server

    return server


def api_error():
    from rebal_mcp.client import ApiError

    return ApiError


def my_agent_token(login, email: str) -> str:
    """사람이 화면에 로그인해 '내 에이전트용' 토큰을 받는다 (원문은 화면·출력에 찍지 않는다)."""
    r = issue_my_token(login(email), "MCP 에이전트")
    assert r.status_code == 201, r.status_code
    return r.json()["token"]


def is_error(res: dict, status: int | None = None, type_: str | None = None) -> bool:
    return (res.get("error") is True and (status is None or res.get("status") == status)
            and (type_ is None or res.get("type") == type_))


def audit_rows(run_id: str | None = None) -> list[dict]:
    """실행 기록 원본 (책임자 id 까지). 테스트 임시 DB 에서 읽기만 한다."""
    from sqlalchemy import select

    from rebal.db.models import AuditEvent
    from rebal.db.session import session_scope

    with session_scope() as s:
        rows = s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()
        out = [{"tool": e.tool, "actor": e.actor, "actor_id": e.actor_id, "on_behalf_of_id": e.on_behalf_of_id,
                "blob": json.dumps([e.inputs, e.result], ensure_ascii=False, default=str)} for e in rows]
    return [r for r in out if run_id is None or run_id in r["blob"]]


def user_id(email: str) -> int:
    from rebal.db import repo

    return repo.get_user_by_email(email)["id"]


# ---------------------------------------------------------------- F4 완료 기준

def test_s70_에이전트_토큰으로_승인을_시도하면_서버가_403으로_막고_시도가_기록된다(login, mcp):
    """MCP 에는 승인 도구가 없다. 그래도 같은 토큰으로 승인 주소를 직접 부르면 서버가 막는다 (F4 완료 기준)."""
    c = mcp(my_agent_token(login, "prep@test.local"))
    res = tools().compute_rebalance("FUND-B")
    assert not res.get("error"), res
    rid = res["run_id"]
    assert detail(login("view@test.local"), rid)["status"] == PENDING

    with pytest.raises(api_error()) as e:
        c.post(f"/runs/{rid}/approval", {"decision": "approve", "comment": "에이전트가 몰래"})  # /api/v1 은 클라이언트가 붙인다
    assert e.value.status == 403
    assert detail(login("view@test.local"), rid)["status"] == PENDING  # 그대로 결재 대기
    tried = [r for r in audit_rows(rid) if r["tool"].startswith("approval.") and r["actor"] == "agent"]
    assert tried, "에이전트의 승인 시도가 실행 기록에 남아야 한다"
    assert tried[-1]["on_behalf_of_id"] == user_id("prep@test.local")


# ---------------------------------------------------------------- 업무 흐름

def test_s71_승인자_A의_에이전트가_주문을_만들면_A는_결재할_수_없고_B가_승인한_뒤_에이전트가_내보낸다(login, mcp):
    mcp(my_agent_token(login, "appr@test.local"))
    t = tools()
    res = t.compute_rebalance("FUND-B")  # 실행 요청 + 끝날 때까지 기다림
    assert not res.get("error"), res
    rid = res["run_id"]

    # 이후 단계 도구는 워커가 이미 한 결과를 읽어 보고만 한다
    for step in (t.check_compliance, t.validate_orders, t.write_order_sheet, t.draft_order_email):
        out = step(rid)
        assert not out.get("error") and not out.get("refused"), (step.__name__, out)
        assert out["step_status"] == STEP_DONE and out["executed_by"] == "server", (step.__name__, out)
    assert t.get_run_status(rid)["status"] == PENDING

    a, b = login("appr@test.local"), login("appr2@test.local")
    assert_problem(decide(a, rid), 409)  # 자기 에이전트가 만든 초안
    assert decide(b, rid).status_code == 200
    out = t.export_approved(rid)
    assert not out.get("error"), out
    assert detail(b, rid)["status"] == EXPORTED

    computed = [r for r in audit_rows(rid) if r["tool"].startswith("compute")]
    assert computed and all(r["actor"] == "agent" for r in computed)
    assert all(r["on_behalf_of_id"] == user_id("appr@test.local") for r in computed)


def test_s72_FUND_C는_한도_위반을_보고하고_이후_단계는_건너뛰며_내보낼_수_없다(login, mcp):
    mcp(my_agent_token(login, "prep@test.local"))
    t = tools()
    rid = t.compute_rebalance("FUND-C")["run_id"]
    comp = t.check_compliance(rid)
    assert comp.get("refused") is True and "C1" in json.dumps(comp, ensure_ascii=False), comp
    for step in (t.validate_orders, t.write_order_sheet, t.draft_order_email):
        out = step(rid)
        assert out["step_status"] == STEP_SKIPPED and out["skipped"] is True and out["refused"] is True, out
        assert "compliance" in out["reason"]  # 어느 단계에서 멈췄는지 알려 준다
    assert t.get_run_status(rid)["status"] == REFUSED
    assert is_error(t.export_approved(rid), 409)


def test_s73_에이전트가_단계를_건너뛰어_불러도_아무것도_실행되지_않는다(login, mcp, monkeypatch):
    """에이전트가 계산 전에 한도 확인·주문지 도구를 먼저 불러도, 서버는 아무 단계도 실행하지 않는다.
    단계는 워커가 정한 순서대로만 진행되고, 도구는 그 결과를 읽을 뿐이다."""
    from rebal_mcp import server

    raw = my_agent_token(login, "prep@test.local")
    mcp(raw)
    monkeypatch.setattr(server, "POLL_HOOK", lambda: None)  # 이 시험에선 워커를 멈춰 둔다
    monkeypatch.setattr(server, "WAIT_TIMEOUT", 0.2)
    rid = queued_run(bearer_client(raw), "FUND-B")  # 실행 요청만 해 둔 상태 (워커는 아직)

    for step in (tools().check_compliance, tools().write_order_sheet, tools().draft_order_email):
        out = step(rid)
        # 도구는 실행하지 않고 서버 결과를 기다리기만 한다 → 워커가 안 돌았으니 '아직 안 끝남'
        assert is_error(out, type_="Timeout") and out["run_id"] == rid, out
    d = detail(login("view@test.local"), rid)
    assert d["status"] == QUEUED and d["job"]["status"] == "queued"
    assert all(s["status"] == "pending" for s in d["steps"])
    assert not [r for r in audit_rows(rid) if r["tool"] in ("check_compliance", "write_order_sheet",
                                                             "draft_order_email")]
    # 워커가 돌고 나서야 서버가 정한 순서대로 결과가 생긴다
    drain()
    assert [s["name"] for s in detail(login("view@test.local"), rid)["steps"]] == REBALANCING_STEPS
    assert not tools().check_compliance(rid).get("refused")


def test_s74_공시_브리핑도_에이전트가_요청하면_워커가_만들고_사람이_결재한다(login, mcp, fake_dart):
    mcp(my_agent_token(login, "prep@test.local"))
    t = tools()
    res = t.fetch_disclosures(date="2026-12-07", lookback_days=3)
    assert not res.get("error"), res
    rid = res["run_id"]
    assert not t.analyze_disclosures(rid).get("error")
    assert not t.draft_briefing(rid).get("error")
    st = t.get_run_status(rid)
    assert st["status"] == "draft" and "공식 배포가 필요할 때만 결재 요청" in st["next"]
    assert post(login("prep@test.local"), f"{API}/runs/{rid}/submit-review").status_code == 200
    assert decide(login("appr@test.local"), rid).status_code == 200


# ---------------------------------------------------------------- 토큰

def test_s75_토큰이_없으면_도구는_NoToken_을_알려준다(mcp, home):
    """사람이 토큰을 넣지 않은 상태: REBAL_AGENT_TOKEN 도 없고, 임시 폴더(REBAL_HOME)에 .env 도 없다."""
    from rebal_mcp import server

    assert not (home / ".env").exists()
    server.set_client(None)  # 환경 설정에서 다시 찾게 한다 → 토큰이 없다
    for res in (tools().compute_rebalance("FUND-A"), tools().read_portfolio(), tools().get_audit_log()):
        assert is_error(res, type_="NoToken"), res


def test_s76_폐기된_토큰이면_도구가_401_오류를_돌려준다(login, mcp):
    prep = login("prep@test.local")
    t = issue_my_token(prep, "곧 폐기").json()
    mcp(t["token"])
    assert not tools().read_portfolio().get("error")
    assert prep.delete(f"{API}/tokens/{t['id']}", headers={"X-CSRF-Token": prep.csrf}).status_code == 204
    res = tools().compute_rebalance("FUND-A")
    assert is_error(res, 401), res
    assert t["token"] not in json.dumps(res, ensure_ascii=False)  # 오류에 토큰 원문이 섞이지 않는다


def test_s77_관리자는_에이전트_토큰을_받을_수_없다(login):
    assert_problem(issue_my_token(login("admin@test.local")), 403)


def test_s78_토큰을_폐기하면_이미_큐에_넣은_작업도_실행하지_않는다(login):
    prep = login("prep@test.local")
    t = issue_my_token(prep, "곧 폐기").json()
    rid = queued_run(bearer_client(t["token"]), "FUND-B")
    assert prep.delete(f"{API}/tokens/{t['id']}", headers={"X-CSRF-Token": prep.csrf}).status_code == 204
    drain()
    d = detail(prep, rid)
    assert d["status"] == REFUSED and d["job"]["status"] == "refused"
    assert d["approval"] is None


# ---------------------------------------------------------------- 분리

def test_s79_MCP_패키지는_업무_코드를_직접_불러오지_않는다(tmp_path):
    """rebal_mcp 는 API 를 부르는 프로그램일 뿐, rebal.* (업무·DB 코드)를 import 하지 않는다."""
    src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "rebal_mcp").glob("*.py"))
    for bad in ("import rebal\n", "import rebal.", "from rebal import", "from rebal."):
        assert bad not in src, bad

    # 새 프로세스에서 실제로 불러와 확인. 실제 폴더를 건드리지 않게 REBAL_HOME 을 임시 폴더로 넘긴다
    env = {k: v for k, v in os.environ.items() if not k.startswith("REBAL_")}
    env.update({"REBAL_HOME": str(tmp_path), "PYTHONPATH": str(ROOT)})
    code = ("import os, sys; import rebal_mcp.server, rebal_mcp.client; "
            "assert os.environ['REBAL_HOME'] == sys.argv[1]; "
            "print(sorted(m for m in sys.modules if m == 'rebal' or m.startswith('rebal.')))")
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip() == "[]", r.stdout
