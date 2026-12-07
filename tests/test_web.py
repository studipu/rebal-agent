"""로컬 웹 화면 (rebal/web). F2 부터는 로그인한 사람(세션 쿠키) 또는 API 토큰을 가진 프로그램만 쓸 수 있다.

확인하는 것
- 누구인지: 로그인 실패·비로그인·로그아웃·폐기된 토큰은 401.
- 브라우저 요청 위조(CSRF) 방어: CSRF 토큰이 없거나 다른 사이트(Origin)에서 온 요청은 403.
- 누가 무엇을: 열람자는 실행·결정 403, 에이전트 토큰은 실행만 되고 결정은 403.
- 4-eyes: 초안을 요청한 사람(또는 에이전트에게 시킨 책임자)은 승인자 역할이어도 결재할 수 없다(409).
- 업무 흐름은 CLI·MCP 와 같은 service 함수를 부르므로 결과가 같다 (리밸런싱·공시).

테스트용 계정·비밀번호·토큰은 모두 conftest 와 이 파일에서 임시 DB 에만 만든다.
"""

import pytest
import yaml
from fastapi.testclient import TestClient

from rebal.auth import accounts, policy
from rebal.core import approval, audit, paths
from rebal.db import repo
from rebal.disclosure import service as disclosure

ASOF = "2026-12-10"
# 실제 화면 주소와 같은 Host 로 요청한다. 운영 코드의 허용 Host 목록에 테스트 전용 이름(testserver)을 넣지 않으려고
BASE = "http://127.0.0.1:8765"


@pytest.fixture
def web(home):
    """로그인한 브라우저를 만드는 함수. 사람마다 쿠키 보관함이 따로 있도록 TestClient 를 새로 만든다."""
    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    # 웹 서버에는 "프로세스 기본 주체"가 없다. 남아 있으면 로그인 검사가 빠져도 테스트가 통과할 수 있어 지운다.
    set_process_principal(None)

    def login(email: str | None = None) -> TestClient:
        c = TestClient(webapp.app, base_url=BASE)
        c.csrf = None
        if email:
            from conftest import PASSWORD

            r = c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
            assert r.status_code == 200, r.text
            c.csrf = r.json()["csrf"]
        return c

    return login


@pytest.fixture
def bearer(home):
    """API 토큰(Authorization: Bearer)을 쓰는 프로그램용 클라이언트를 만드는 함수."""
    from rebal.web import app as webapp

    def make(raw: str) -> TestClient:
        c = TestClient(webapp.app, base_url=BASE, headers={"Authorization": f"Bearer {raw}"})
        c.csrf = None
        return c

    return make


def post(c, path, json=None, csrf=True, **headers):
    """상태를 바꾸는 요청. 브라우저처럼 CSRF 토큰을 헤더에 붙인다 (csrf=False 면 안 붙임)."""
    if csrf and c.csrf:
        headers["X-CSRF-Token"] = c.csrf
    return c.post(path, json=json or {}, headers=headers)


def run_fund(c, fund):
    """화면에서 버튼을 차례로 누르듯 리밸런싱 단계를 실행한다. 거절되면 그 단계에서 멈춘다."""
    r = post(c, f"/api/rebalancing/compute/{fund}")
    assert r.status_code == 200, r.text
    rid = r.json()["run_id"]
    for step in ("compliance", "validate", "sheet", "email"):
        last = post(c, f"/api/rebalancing/{rid}/{step}").json()
        if last.get("refused"):
            break
    return rid, last


def decide(c, rid, decision="approve", comment=""):
    return post(c, f"/api/runs/{rid}/decision", {"decision": decision, "comment": comment})


# ---------------- 로그인 ----------------

def test_index_page_has_no_secret(web):
    """첫 화면은 로그인 없이 열리지만, 예전처럼 토큰을 심어 두지 않는다."""
    r = web().get("/")
    assert r.status_code == 200 and "rbl_" not in r.text


def test_login_wrong_password_401(web):
    c = web()
    r = c.post("/api/auth/login", json={"email": "appr@test.local", "password": "wrong-password"})
    assert r.status_code == 401 and "rebal_session" not in r.cookies
    # 없는 이메일도 같은 응답 (계정이 있는지 알려 주지 않음)
    r2 = c.post("/api/auth/login", json={"email": "nobody@test.local", "password": "wrong-password"})
    assert r2.status_code == 401 and r2.json() == r.json()


def test_api_requires_login_401(web):
    c = web()
    for path in ("/api/runs", "/api/funds", "/api/audit", "/api/status", "/api/auth/me"):
        assert c.get(path).status_code == 401, path
    assert post(c, "/api/rebalancing/compute/FUND-B").status_code == 401


def test_login_sets_httponly_cookie_and_me(web):
    from conftest import PASSWORD

    from rebal.web import app as webapp

    c = TestClient(webapp.app, base_url=BASE)
    r = c.post("/api/auth/login", json={"email": "appr@test.local", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "rebal_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    me = c.get("/api/auth/me").json()
    assert me["via"] == "session" and me["csrf"] == r.json()["csrf"]
    assert me["user"]["role"] == "approver" and "decide" in me["user"]["permissions"]
    assert me["user"]["is_service"] is False


def test_write_requires_csrf_403(web):
    c = web("prep@test.local")
    assert post(c, "/api/rebalancing/compute/FUND-B", csrf=False).status_code == 403
    r = post(c, "/api/rebalancing/compute/FUND-B", csrf=False, **{"X-CSRF-Token": "not-the-token"})
    assert r.status_code == 403


def test_cross_site_origin_rejected_403(web):
    c = web("prep@test.local")
    r = post(c, "/api/rebalancing/compute/FUND-B", origin="https://evil.example")
    assert r.status_code == 403
    # 로그인 요청도 다른 사이트에서 오면 거절
    from conftest import PASSWORD

    r2 = c.post("/api/auth/login", json={"email": "prep@test.local", "password": PASSWORD},
                headers={"origin": "https://evil.example"})
    assert r2.status_code == 403


def test_origin_must_be_on_allow_list(web):
    """Origin 은 Host 와 같은지가 아니라 '이 화면 자신의 주소' 목록과 비교한다."""
    c = web("prep@test.local")
    assert post(c, "/api/rebalancing/compute/FUND-B", origin="http://127.0.0.1:8765").status_code == 200
    assert post(c, "/api/rebalancing/compute/FUND-A", origin="http://localhost:8765").status_code == 200
    # 목록에 없는 주소는 거절. 같은 컴퓨터의 다른 포트(다른 프로그램)도 거절
    assert post(c, "/api/rebalancing/compute/FUND-B", origin="http://testserver").status_code == 403
    assert post(c, "/api/rebalancing/compute/FUND-B", origin="http://127.0.0.1:3000").status_code == 403


def test_origin_allow_list_follows_port(web, monkeypatch):
    monkeypatch.setenv("REBAL_WEB_PORT", "9000")
    c = web("prep@test.local")
    assert post(c, "/api/rebalancing/compute/FUND-B", origin="http://127.0.0.1:9000").status_code == 200
    assert post(c, "/api/rebalancing/compute/FUND-B", origin="http://127.0.0.1:8765").status_code == 403


def test_dns_rebinding_host_rejected(web):
    """DNS rebinding: 공격자 도메인이 127.0.0.1 을 가리키게 하면 Host·Origin 이 둘 다 evil.example 이 된다.
    예전 검사(Origin == Host)는 통과했지만, 이제 Host 허용 목록에서 먼저 거절된다."""
    c = web("prep@test.local")
    h = {"host": "evil.example:8765", "origin": "http://evil.example:8765"}
    assert post(c, "/api/rebalancing/compute/FUND-B", **h).status_code == 400
    assert c.get("/api/runs", headers={"host": "evil.example:8765"}).status_code == 400
    assert c.get("/api/runs", headers={"host": "localhost:8765"}).status_code == 200
    assert c.get("/api/runs", headers={"host": "127.0.0.1:8765"}).status_code == 200


def test_non_ascii_csrf_header_is_403_not_500(web):
    c = web("prep@test.local")
    r = c.post("/api/rebalancing/compute/FUND-B", json={}, headers={"X-CSRF-Token": "é토큰".encode()})
    assert r.status_code == 403


def test_unexpected_error_hides_details(web, monkeypatch):
    """처리하지 못한 오류는 일반 문구만 (내부 경로·메시지가 화면에 새지 않게). 자세한 내용은 서버 로그."""
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise RuntimeError("secret /internal/path detail")

    monkeypatch.setattr(service, "compute_rebalance", boom)
    r = post(web("prep@test.local"), "/api/rebalancing/compute/FUND-B")
    assert r.status_code == 500 and "secret" not in r.text and "RuntimeError" not in r.text


def test_approval_error_from_service_is_409(web, monkeypatch):
    from rebal.rebalancing import service

    def already(*a, **k):
        raise approval.ApprovalError("이미 승인됨")

    monkeypatch.setattr(service, "compute_rebalance", already)
    r = post(web("prep@test.local"), "/api/rebalancing/compute/FUND-B")
    assert r.status_code == 409 and "이미 승인됨" in r.json()["detail"]


def test_logout_kills_session_401(web):
    c = web("prep@test.local")
    raw = c.cookies.get("rebal_session")
    assert post(c, "/api/auth/logout").status_code == 200
    # 쿠키를 지운 브라우저뿐 아니라, 예전 쿠키 값을 몰래 다시 보내도 서버가 거절해야 한다
    from rebal.web import app as webapp

    stale = TestClient(webapp.app, base_url=BASE, cookies={"rebal_session": raw})
    assert stale.get("/api/auth/me").status_code == 401


# ---------------- 리밸런싱 흐름 + 결재 ----------------

def test_rebalancing_flow_and_web_approval(web):
    prep = web("prep@test.local")
    rid, last = run_fund(prep, "FUND-B")
    assert last["status"] == "pending_review"
    listed = {r["run_id"]: r for r in prep.get("/api/runs").json()["runs"]}
    assert listed[rid]["status"] == "pending_review" and listed[rid]["facts"]["주문"] == 3

    d = prep.get(f"/api/runs/{rid}").json()
    assert d["email"]["text"].startswith("안녕하세요") and len(d["orders"]) == 3
    # 작성자에게는 결재 권한이 없다 → 화면에 이유와 함께 "결재 불가"
    assert d["can_decide"]["allowed"] is False and d["can_decide"]["reason"]
    assert d["approval"]["requested_by"]["name"] == "작성자"

    # 내보내기는 승인 전 거절
    assert post(prep, f"/api/runs/{rid}/export").json()["exported"] is False

    appr = web("appr@test.local")
    assert appr.get(f"/api/runs/{rid}").json()["can_decide"] == {"allowed": True, "reason": None, "warning": None}
    r = decide(appr, rid, comment="확인")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    a = approval.read(rid)
    assert a["history"][-1]["channel"] == "web" and a["decided_by_id"] == repo.get_user_by_email("appr@test.local")["id"]
    recs = audit.read(ASOF)
    assert any(x["tool"] == "approval.approve" and x["actor"] == "human-web" and x["user"] == "승인자" for x in recs)
    assert any(x["tool"] == "compute_rebalance" and x["actor"] == "human-web" and x["user"] == "작성자" for x in recs)
    assert post(prep, f"/api/runs/{rid}/export").json()["exported"] is True


def test_redraft_by_agent_token_does_not_unlock_original_author_409(web, bearer):
    """리뷰 재현 1: 승인자 A 가 화면에서 초안 → 에이전트 토큰으로 메일 단계만 재실행 → 그래도 A 는 409."""
    a = web("appr@test.local")
    rid, _ = run_fund(a, "FUND-B")
    assert decide(a, rid).status_code == 409
    bot = bearer(accounts.issue_token("agent", "prep@test.local", "작성자의 에이전트"))
    assert post(bot, f"/api/rebalancing/{rid}/email").json()["status"] == "pending_review"
    r = decide(a, rid)
    assert r.status_code == 409 and r.json()["detail"] == policy.FOUR_EYES_REASON
    assert a.get(f"/api/runs/{rid}").json()["can_decide"]["allowed"] is False
    assert decide(web("appr2@test.local"), rid).status_code == 200


def test_redraft_by_other_preparer_keeps_first_approver_blocked_409(web):
    """리뷰 재현 2: 승인자 A 가 실행 → 다른 작성자가 메일만 다시 눌러도 A 는 409."""
    a = web("appr@test.local")
    rid, _ = run_fund(a, "FUND-B")
    assert post(web("prep@test.local"), f"/api/rebalancing/{rid}/email").json()["status"] == "pending_review"
    assert decide(a, rid).status_code == 409
    d = web("view@test.local").get(f"/api/runs/{rid}").json()
    assert d["approval"]["requested_by"]["name"] == "승인자"  # 첫 요청자가 그대로 남는다
    assert set(d["approval"]["requested_by"]) == {"id", "name", "role", "is_service"}  # 이메일 없음
    assert decide(web("appr2@test.local"), rid).status_code == 200


def test_four_eyes_requester_cannot_approve_own_draft_409(web):
    """승인자 A 가 직접 초안을 만들었다면 A 는 결재할 수 없고(409), 다른 승인자 B 는 할 수 있다."""
    a = web("appr@test.local")
    rid, last = run_fund(a, "FUND-B")
    assert last["status"] == "pending_review"
    cd = a.get(f"/api/runs/{rid}").json()["can_decide"]
    assert cd["allowed"] is False and "4-eyes" in cd["reason"]
    r = decide(a, rid)
    assert r.status_code == 409 and "4-eyes" in r.json()["detail"]
    assert approval.read(rid)["status"] == "pending_review"
    # 시도 자체가 실행 기록에 남는다
    assert any(x["tool"] == "approval.approve" and (x["result"] or {}).get("refused") and x["user"] == "승인자"
               for x in audit.read(ASOF))

    b = web("appr2@test.local")
    assert decide(b, rid).status_code == 200
    assert approval.read(rid)["reviewer"] == "승인자2"


def test_decision_only_once_409(web):
    rid, _ = run_fund(web("prep@test.local"), "FUND-A")
    appr = web("appr@test.local")
    assert decide(appr, rid, "reject", "수량 확인").status_code == 200
    again = decide(appr, rid, "approve")
    assert again.status_code == 409  # 반려된 초안은 승인할 수 없음
    assert decide(appr, rid, "maybe").status_code == 409  # 없는 결정


def test_viewer_cannot_run_or_decide_403(web):
    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    v = web("view@test.local")
    assert v.get("/api/runs").status_code == 200  # 조회는 가능
    assert post(v, "/api/rebalancing/compute/FUND-A").status_code == 403
    assert post(v, f"/api/runs/{rid}/export").status_code == 403
    cd = v.get(f"/api/runs/{rid}").json()["can_decide"]
    assert cd["allowed"] is False and cd["reason"]
    assert decide(v, rid).status_code == 403
    assert approval.read(rid)["status"] == "pending_review"
    # 권한 없는 실행 시도도 기록된다
    assert any(x["tool"] == "compute_rebalance" and (x["result"] or {}).get("denied") and x["user"] == "열람자"
               for x in audit.read(ASOF))


def test_admin_cannot_decide_403(web):
    """관리자는 사용자 관리만 한다. 결재 권한은 따로다 (권한 분리)."""
    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    assert decide(web("admin@test.local"), rid).status_code == 403


def test_blocked_fund_shows_reason_and_cannot_be_approved(web):
    rid, last = run_fund(web("prep@test.local"), "FUND-C")
    assert last.get("refused") and "C1" in last["reason"]
    appr = web("appr@test.local")
    d = appr.get(f"/api/runs/{rid}").json()
    assert d["status"] == "blocked" and d["approval"] is None and d["can_decide"] is None
    assert decide(appr, rid).status_code == 409


def test_run_list_has_can_decide_per_viewer(web):
    """결재함 목록: 결재 대기 문서마다 '지금 로그인한 사람'이 결재할 수 있는지. 대기가 아니면 null."""
    prep = web("prep@test.local")
    rid, _ = run_fund(prep, "FUND-B")
    blocked, _ = run_fund(prep, "FUND-C")

    def row(c, run_id):
        return next(r for r in c.get("/api/runs").json()["runs"] if r["run_id"] == run_id)

    appr = web("appr@test.local")
    assert row(appr, rid)["can_decide"] == {"allowed": True, "reason": None, "warning": None}
    for c in (prep, web("view@test.local"), web("admin@test.local")):
        cd = row(c, rid)["can_decide"]
        assert cd["allowed"] is False and cd["reason"]
    assert row(appr, blocked)["can_decide"] is None  # 차단된 run 은 결재 대상이 아님
    # 승인자 A 가 직접 만든 초안은 A 의 목록에서 4-eyes 사유와 함께 결재 불가
    own, _ = run_fund(appr, "FUND-A")
    cd = row(appr, own)["can_decide"]
    assert cd["allowed"] is False and "4-eyes" in cd["reason"]
    assert row(web("appr2@test.local"), own)["can_decide"]["allowed"] is True

    assert decide(appr, rid).status_code == 200
    assert row(appr, rid)["can_decide"] is None  # 결정된 뒤에는 null


def _row(c, run_id):
    return next(r for r in c.get("/api/runs").json()["runs"] if r["run_id"] == run_id)


@pytest.mark.parametrize("key", ["agent", "script"])
def test_tokenless_service_draft_shows_warning(web, key):
    """토큰 없는 MCP(agent)·CLI(script) 기본 모드: 누가 시켰는지 기록이 없어 4-eyes 를 확인할 수 없다 → 경고.
    경고는 결재를 막지 않는다 (allowed 그대로)."""
    from conftest import run_until_sheet

    from rebal.auth.principal import acting_as
    from rebal.rebalancing import service

    with acting_as(accounts.system_principal(key)):  # 토큰 없이 도는 프로세스와 같은 주체
        rid, _ = run_until_sheet("FUND-B")
        service.draft_order_email(rid)
    appr = web("appr@test.local")
    for cd in (appr.get(f"/api/runs/{rid}").json()["can_decide"], _row(appr, rid)["can_decide"]):
        assert cd == {"allowed": True, "reason": None, "warning": webapp_warning()}
    assert decide(appr, rid).status_code == 200


def test_token_with_owner_has_no_warning(web, bearer):
    bot = bearer(accounts.issue_token("agent", "prep@test.local", "책임자 있는 토큰"))
    rid, _ = run_fund(bot, "FUND-B")
    appr = web("appr@test.local")
    assert appr.get(f"/api/runs/{rid}").json()["can_decide"]["warning"] is None
    assert _row(appr, rid)["can_decide"]["warning"] is None


def test_human_draft_has_no_warning(web):
    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    appr = web("appr@test.local")
    assert appr.get(f"/api/runs/{rid}").json()["can_decide"]["warning"] is None
    assert _row(appr, rid)["can_decide"]["warning"] is None


def test_tokenless_step_on_human_draft_also_warns(web):
    """사람이 만든 초안이라도, 토큰 없는 에이전트가 한 단계라도 손댔으면 경고."""
    from rebal.auth.principal import acting_as
    from rebal.rebalancing import service

    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    with acting_as(accounts.system_principal("agent")):
        service.draft_order_email(rid)
    assert web("appr@test.local").get(f"/api/runs/{rid}").json()["can_decide"]["warning"] == webapp_warning()


def webapp_warning():
    from rebal.web import app as webapp

    return webapp.UNATTRIBUTED_WARNING


def test_testserver_host_not_allowed_in_production_code(web):
    """테스트 전용 Host 이름이 운영 허용 목록에 남아 있지 않아야 한다."""
    from rebal.web import app as webapp

    assert "testserver" not in webapp.ALLOWED_HOSTS
    assert web().get("/api/runs", headers={"host": "testserver"}).status_code == 400


def test_run_detail_has_created_by(web, bearer):
    """run 작성자: 차단되어 결재 기록이 없는 run 도 누가 만들었는지 보인다. 이메일은 내보내지 않는다."""
    blocked, _ = run_fund(web("prep@test.local"), "FUND-C")
    d = web("view@test.local").get(f"/api/runs/{blocked}").json()
    assert d["approval"] is None
    prep_id = repo.get_user_by_email("prep@test.local")["id"]
    assert d["created_by"] == {"id": prep_id, "name": "작성자", "role": "preparer", "is_service": False}

    rid, _ = run_fund(bearer(accounts.issue_token("agent", "prep@test.local", "작성자 확인")), "FUND-B")
    cb = web("view@test.local").get(f"/api/runs/{rid}").json()["created_by"]
    assert cb["is_service"] is True and cb["role"] == "agent" and cb["name"] == "에이전트"


# ---------------- API 토큰 (에이전트 등 프로그램) ----------------

def test_agent_token_can_run_but_not_decide(web, bearer):
    raw = accounts.issue_token("agent", "prep@test.local", "테스트 에이전트")
    bot = bearer(raw)
    me = bot.get("/api/auth/me").json()
    assert me["via"] == "token" and me["user"]["is_service"] is True and "decide" not in me["user"]["permissions"]
    rid, last = run_fund(bot, "FUND-B")  # 토큰 요청은 CSRF 없이 실행 가능 (쿠키가 아니라서 CSRF 대상이 아님)
    assert last["status"] == "pending_review"
    assert any(x["tool"] == "compute_rebalance" and x["actor"] == "agent" for x in audit.read(ASOF))
    r = decide(bot, rid)
    assert r.status_code == 403
    assert approval.read(rid)["status"] == "pending_review"
    # 사람 승인자는 결재 가능
    assert decide(web("appr@test.local"), rid).status_code == 200


def test_token_owner_cannot_decide_drafts_made_with_that_token_409(web, bearer):
    """승인자 A 가 책임자인 토큰으로 에이전트가 만든 초안 → A 는 409, 다른 승인자 B 는 200."""
    bot = bearer(accounts.issue_token("agent", "appr@test.local", "A 의 에이전트"))
    rid, _ = run_fund(bot, "FUND-B")
    a_info = approval.read(rid)
    assert a_info["on_behalf_of_id"] == repo.get_user_by_email("appr@test.local")["id"]
    a = web("appr@test.local")
    assert a.get(f"/api/runs/{rid}").json()["can_decide"]["allowed"] is False
    r = decide(a, rid)
    assert r.status_code == 409 and "에이전트" in r.json()["detail"]
    assert decide(web("appr2@test.local"), rid).status_code == 200


def test_revoked_or_bad_token_401(web, bearer):
    raw = accounts.issue_token("agent", "prep@test.local", "곧 폐기")
    assert bearer(raw).get("/api/runs").status_code == 200
    tid = next(t["id"] for t in repo.list_tokens() if t["name"] == "곧 폐기")
    assert accounts.revoke_token(tid)
    assert bearer(raw).get("/api/runs").status_code == 401
    assert bearer("rbl_made-up-token").get("/api/runs").status_code == 401
    assert bearer("not-even-prefixed").get("/api/runs").status_code == 401


# ---------------- 파일·기타 ----------------

def test_file_download_whitelist(web):
    c = web("prep@test.local")
    rid, _ = run_fund(c, "FUND-B")
    assert c.get(f"/api/runs/{rid}/files/order_sheet.xlsx").status_code == 200
    assert c.get(f"/api/runs/{rid}/files/approval.json").status_code == 404
    assert c.get(f"/api/runs/{rid}/files/..%2Frun.json").status_code == 404
    assert web().get(f"/api/runs/{rid}/files/order_sheet.xlsx").status_code == 401  # 비로그인


def test_bad_run_id(web):
    c = web("view@test.local")
    assert c.get("/api/runs/..%2F..%2Fetc").status_code in (400, 404)
    assert c.get("/api/runs/20261210_NOPE_01").status_code == 404


def test_disclosure_flow_via_web(web, monkeypatch):
    from test_disclosure import fixture_client

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")
    fc = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: fc)
    c = web("prep@test.local")
    f = post(c, "/api/disclosure/fetch", {"date": "2026-12-07", "lookback_days": 3}).json()
    a = post(c, f"/api/disclosure/{f['run_id']}/analyze").json()
    b = post(c, f"/api/disclosure/{f['run_id']}/draft").json()
    assert a["counts"]["high"] >= 1 and b["status"] == "pending_review"
    d = c.get(f"/api/runs/{f['run_id']}").json()
    assert d["briefing"].startswith("# [아침 브리핑]")
    # 브리핑도 같은 결재 게이트: 승인자가 결재하면 내보낼 수 있다
    assert decide(web("appr@test.local"), f["run_id"]).status_code == 200
    assert post(c, f"/api/runs/{f['run_id']}/export").json()["exported"] is True


def test_status_endpoint(web):
    s = web("view@test.local").get("/api/status").json()
    assert s["llm"] is False  # 테스트는 REBAL_LLM_DISABLED=1
