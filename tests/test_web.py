"""웹 화면 서버의 보안·결재 규칙 (F2 검사를 F3 의 API v1 로 옮김). 로그인한 사람(세션 쿠키) 또는 API 토큰을 가진
프로그램만 쓸 수 있다.

확인하는 것
- 누구인지: 로그인 실패·비로그인·로그아웃·폐기된 토큰은 401.
- 브라우저 요청 위조(CSRF) 방어: CSRF 토큰이 없거나 다른 사이트(Origin)·다른 Host 에서 온 요청은 403/400.
- 누가 무엇을: 열람자는 실행·결정 403, 에이전트 토큰은 실행만 되고 결정은 403, 관리자도 결정 403.
- 4-eyes: 초안 작성·수정에 참여한 사람(또는 에이전트에게 시킨 책임자)은 승인자여도 결재할 수 없다(409).
- 실행은 작업 큐로: 요청(201) → 워커(테스트에서는 run_once 를 직접 부름) → 결재 대기.

F3 에서 옛 /api/* 가 없어지면서 "단계 버튼"(계산·한도·…를 하나씩 누르는 주소)도 없어졌다.
그래서 "다른 사람이 메일 단계만 다시 실행" 같은 상황은 그 사람의 이름으로 업무 함수를 직접 불러 만든다
(MCP·CLI 가 하는 것과 같은 경로).

테스트용 계정·비밀번호·토큰은 모두 conftest 와 이 파일에서 임시 DB 에만 만든다.
"""

import pytest
import yaml
from fastapi.testclient import TestClient

from rebal.api import views
from rebal.auth import accounts, policy
from rebal.auth.principal import acting_as
from rebal.core import approval, audit, paths
from rebal.db import repo
from rebal.disclosure import service as disclosure
from rebal.jobs import worker

ASOF = "2026-12-10"
# 실제 화면 주소와 같은 Host 로 요청한다. 운영 코드의 허용 Host 목록에 테스트 전용 이름(testserver)을 넣지 않으려고
BASE = "http://127.0.0.1:8765"
V1 = "/api/v1"
PROBLEM = "application/problem+json"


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

            r = c.post(f"{V1}/auth/login", json={"email": email, "password": PASSWORD})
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
    """상태를 바꾸는 요청 (path 는 /api/v1 뒤). 브라우저처럼 CSRF 토큰을 헤더에 붙인다 (csrf=False 면 안 붙임)."""
    if csrf and c.csrf:
        headers.setdefault("X-CSRF-Token", c.csrf)
    return c.post(V1 + path, json=json if json is not None else {}, headers=headers)


def get(c, path, **kw):
    return c.get(V1 + path, **kw)


def request_fund(c, fund, **headers):
    return post(c, "/runs", {"kind": "rebalancing", "fund_id": fund}, **headers)


def drain():
    """워커를 할 일이 없을 때까지 돌린다 (python -m rebal.jobs worker 와 같은 일)."""
    while worker.run_once("test-worker"):
        pass


def run_fund(c, fund):
    """화면에서 실행 버튼을 누르고 워커가 끝까지 처리한 상태. (run_id, 상세) 를 돌려준다."""
    r = request_fund(c, fund)
    assert r.status_code == 201, r.text
    rid = r.json()["run_id"]
    drain()
    return rid, get(c, f"/runs/{rid}").json()


def decide(c, rid, decision="approve", comment=""):
    return post(c, f"/runs/{rid}/approval", {"decision": decision, "comment": comment})


def row(c, run_id):
    return next(r for r in get(c, "/runs", params={"limit": 200}).json()["items"] if r["run_id"] == run_id)


def as_token(raw: str):
    """토큰의 주체(서비스 계정 + 책임자). 업무 함수를 그 이름으로 직접 부를 때 쓴다."""
    return accounts.token_principal(raw)


# ---------------- 로그인 ----------------

def test_index_page_has_no_secret(web):
    """첫 주소 / 는 로그인 없이 열리지만 React 화면(/app/)으로 보낼 뿐, 토큰 같은 비밀을 심지 않는다 (F8)."""
    r = web().get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/app/"
    assert "rbl_" not in r.text and "rbl_" not in r.headers["location"] and "set-cookie" not in r.headers


def test_login_wrong_password_401(web):
    c = web()
    r = c.post(f"{V1}/auth/login", json={"email": "appr@test.local", "password": "wrong-password"})
    assert r.status_code == 401 and "rebal_session" not in r.cookies
    assert r.headers["content-type"].startswith(PROBLEM)
    # 없는 이메일도 같은 응답 (계정이 있는지 알려 주지 않음)
    r2 = c.post(f"{V1}/auth/login", json={"email": "nobody@test.local", "password": "wrong-password"})
    assert r2.status_code == 401 and r2.json() == r.json()


def test_api_requires_login_401(web):
    c = web()
    for path in ("/runs", "/funds", "/audit", "/status", "/auth/me", "/runs/20261210_FUND-B_01",
                 "/runs/20261210_FUND-B_01/events", "/runs/20261210_FUND-B_01/artifacts/orders.csv"):
        assert get(c, path).status_code == 401, path
    assert request_fund(c, "FUND-B").status_code == 401
    assert decide(c, "20261210_FUND-B_01").status_code == 401
    assert post(c, "/runs/20261210_FUND-B_01/export").status_code == 401


def test_login_sets_httponly_cookie_and_me(web):
    from conftest import PASSWORD

    from rebal.web import app as webapp

    c = TestClient(webapp.app, base_url=BASE)
    r = c.post(f"{V1}/auth/login", json={"email": "appr@test.local", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "rebal_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    me = get(c, "/auth/me").json()
    assert me["via"] == "session" and me["csrf"] == r.json()["csrf"]
    assert me["user"]["role"] == "approver" and "decide" in me["user"]["permissions"]
    assert me["user"]["is_service"] is False


def test_write_requires_csrf_403(web):
    c = web("prep@test.local")
    assert request_fund(c, "FUND-B", **{"X-CSRF-Token": ""}).status_code == 403
    assert post(c, "/runs", {"kind": "rebalancing", "fund_id": "FUND-B"}, csrf=False).status_code == 403
    assert request_fund(c, "FUND-B", **{"X-CSRF-Token": "not-the-token"}).status_code == 403
    assert worker.run_once("test-worker") is None  # 거절된 요청으로는 작업이 생기지 않았다


def test_cross_site_origin_rejected_403(web):
    c = web("prep@test.local")
    assert request_fund(c, "FUND-B", origin="https://evil.example").status_code == 403
    # 로그인 요청도 다른 사이트에서 오면 거절
    from conftest import PASSWORD

    r2 = c.post(f"{V1}/auth/login", json={"email": "prep@test.local", "password": PASSWORD},
                headers={"origin": "https://evil.example"})
    assert r2.status_code == 403


def test_origin_must_be_on_allow_list(web):
    """Origin 은 Host 와 같은지가 아니라 '이 화면 자신의 주소' 목록과 비교한다."""
    c = web("prep@test.local")
    assert request_fund(c, "FUND-B", origin="http://127.0.0.1:8765").status_code == 201
    assert request_fund(c, "FUND-A", origin="http://localhost:8765").status_code == 201
    # 목록에 없는 주소는 거절. 같은 컴퓨터의 다른 포트(다른 프로그램)도 거절
    assert request_fund(c, "FUND-B", origin="http://testserver").status_code == 403
    assert request_fund(c, "FUND-B", origin="http://127.0.0.1:3000").status_code == 403


def test_origin_allow_list_follows_port(web, monkeypatch):
    monkeypatch.setenv("REBAL_WEB_PORT", "9000")
    c = web("prep@test.local")
    assert request_fund(c, "FUND-B", origin="http://127.0.0.1:9000").status_code == 201
    assert request_fund(c, "FUND-B", origin="http://127.0.0.1:8765").status_code == 403


def test_dns_rebinding_host_rejected(web):
    """DNS rebinding: 공격자 도메인이 127.0.0.1 을 가리키게 하면 Host·Origin 이 둘 다 evil.example 이 된다.
    Host 허용 목록에서 먼저 거절된다."""
    c = web("prep@test.local")
    h = {"host": "evil.example:8765", "origin": "http://evil.example:8765"}
    assert request_fund(c, "FUND-B", **h).status_code == 400
    assert get(c, "/runs", headers={"host": "evil.example:8765"}).status_code == 400
    assert get(c, "/runs", headers={"host": "localhost:8765"}).status_code == 200
    assert get(c, "/runs", headers={"host": "127.0.0.1:8765"}).status_code == 200


def test_non_ascii_csrf_header_is_403_not_500(web):
    c = web("prep@test.local")
    r = c.post(f"{V1}/runs", json={"kind": "rebalancing", "fund_id": "FUND-B"},
               headers={"X-CSRF-Token": "é토큰".encode()})
    assert r.status_code == 403


def test_unexpected_error_hides_details(web, monkeypatch):
    """처리하지 못한 오류는 일반 문구만 (내부 경로·메시지가 화면에 새지 않게). 자세한 내용은 서버 로그."""
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise RuntimeError("secret /internal/path detail")

    monkeypatch.setattr(service, "read_portfolio", boom)
    r = get(web("prep@test.local"), "/funds")
    assert r.status_code == 500 and r.headers["content-type"].startswith(PROBLEM)
    assert "secret" not in r.text and "RuntimeError" not in r.text


def test_approval_error_from_service_is_409(web, monkeypatch):
    from rebal.rebalancing import service

    def already(*a, **k):
        raise approval.ApprovalError("이미 승인됨")

    monkeypatch.setattr(service, "read_portfolio", already)
    r = get(web("prep@test.local"), "/funds")
    assert r.status_code == 409 and "이미 승인됨" in r.json()["detail"]


def test_logout_kills_session_401(web):
    c = web("prep@test.local")
    raw = c.cookies.get("rebal_session")
    assert post(c, "/auth/logout").status_code == 200
    # 쿠키를 지운 브라우저뿐 아니라, 예전 쿠키 값을 몰래 다시 보내도 서버가 거절해야 한다
    from rebal.web import app as webapp

    stale = TestClient(webapp.app, base_url=BASE, cookies={"rebal_session": raw})
    assert get(stale, "/auth/me").status_code == 401


# ---------------- 리밸런싱 흐름 + 결재 ----------------

def test_rebalancing_flow_and_web_approval(web):
    prep = web("prep@test.local")
    rid, d = run_fund(prep, "FUND-B")
    assert d["status"] == "pending_review"
    assert row(prep, rid)["status"] == "pending_review" and row(prep, rid)["facts"]["주문"] == 3

    assert d["document"]["text"].startswith("안녕하세요") and len(d["rebalancing"]["orders"]) == 3
    # 작성자에게는 결재 권한이 없다 → 화면에 이유와 함께 "결재 불가"
    assert d["can_decide"]["allowed"] is False and d["can_decide"]["reason"]
    assert d["approval"]["requested_by"]["name"] == "작성자"

    # 내보내기는 승인 전 거절
    assert post(prep, f"/runs/{rid}/export").status_code == 409

    appr = web("appr@test.local")
    assert get(appr, f"/runs/{rid}").json()["can_decide"] == {"allowed": True, "reason": None, "warning": None}
    r = decide(appr, rid, comment="확인")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    a = approval.read(rid)
    assert a["history"][-1]["channel"] == "web" and a["decided_by_id"] == repo.get_user_by_email("appr@test.local")["id"]
    recs = audit.read(ASOF)
    assert any(x["tool"] == "approval.approve" and x["actor"] == "human-web" and x["user"] == "승인자" for x in recs)
    # 워커가 대신 실행했지만 실행 기록은 요청한 사람 이름으로 남는다
    assert any(x["tool"] == "compute_rebalance" and x["actor"] == "human-web" and x["user"] == "작성자" for x in recs)
    r = post(prep, f"/runs/{rid}/export")
    assert r.status_code == 200 and r.json()["exported"] is True


def test_redraft_by_agent_token_does_not_unlock_original_author_409(web):
    """리뷰 재현 1: 승인자 A 가 화면에서 초안 → 에이전트 토큰으로 메일 단계만 재실행 → 그래도 A 는 409."""
    from rebal.rebalancing import service

    a = web("appr@test.local")
    rid, _ = run_fund(a, "FUND-B")
    assert decide(a, rid).status_code == 409
    bot = as_token(accounts.issue_token("agent", "prep@test.local", "작성자의 에이전트"))
    with acting_as(bot):
        assert service.draft_order_email(rid)["status"] == "pending_review"
    r = decide(a, rid)
    assert r.status_code == 409 and r.json()["detail"] == policy.FOUR_EYES_REASON
    assert get(a, f"/runs/{rid}").json()["can_decide"]["allowed"] is False
    assert decide(web("appr2@test.local"), rid).status_code == 200


def test_redraft_by_other_preparer_keeps_first_approver_blocked_409(web, users):
    """리뷰 재현 2: 승인자 A 가 실행 → 다른 작성자가 메일만 다시 만들어도 A 는 409."""
    from rebal.rebalancing import service

    a = web("appr@test.local")
    rid, _ = run_fund(a, "FUND-B")
    with acting_as(users["preparer"]):
        assert service.draft_order_email(rid)["status"] == "pending_review"
    assert decide(a, rid).status_code == 409
    d = get(web("view@test.local"), f"/runs/{rid}").json()
    assert d["approval"]["requested_by"]["name"] == "승인자"  # 첫 요청자가 그대로 남는다
    assert set(d["approval"]["requested_by"]) == {"id", "name", "role", "is_service"}  # 이메일 없음
    assert decide(web("appr2@test.local"), rid).status_code == 200


def test_four_eyes_requester_cannot_approve_own_draft_409(web):
    """승인자 A 가 직접 초안을 요청했다면 A 는 결재할 수 없고(409), 다른 승인자 B 는 할 수 있다."""
    a = web("appr@test.local")
    rid, d = run_fund(a, "FUND-B")
    assert d["status"] == "pending_review"
    cd = d["can_decide"]
    assert cd["allowed"] is False and "4-eyes" in cd["reason"]
    r = decide(a, rid)
    assert r.status_code == 409 and "4-eyes" in r.json()["detail"] and r.json()["type"] == "/problems/four-eyes"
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
    assert decide(appr, rid, "maybe").status_code == 422  # 없는 결정 (v1: 입력값 오류)


def test_viewer_cannot_run_or_decide_403(web):
    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    v = web("view@test.local")
    assert get(v, "/runs").status_code == 200  # 조회는 가능
    assert request_fund(v, "FUND-A").status_code == 403
    assert post(v, f"/runs/{rid}/export").status_code == 403
    cd = get(v, f"/runs/{rid}").json()["can_decide"]
    assert cd["allowed"] is False and cd["reason"]
    assert decide(v, rid).status_code == 403
    assert approval.read(rid)["status"] == "pending_review"
    # 권한 없는 실행 요청도 기록된다
    assert any(x["tool"] == "request_run" and (x["result"] or {}).get("denied") and x["user"] == "열람자"
               for x in audit.read(None))


def test_admin_cannot_decide_403(web):
    """관리자는 사용자 관리만 한다. 결재 권한은 따로다 (권한 분리)."""
    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    assert decide(web("admin@test.local"), rid).status_code == 403


def test_blocked_fund_shows_reason_and_cannot_be_approved(web):
    rid, d = run_fund(web("prep@test.local"), "FUND-C")
    assert "C1" in d["job"]["error"]
    appr = web("appr@test.local")
    d = get(appr, f"/runs/{rid}").json()
    assert d["status"] == "refused" and d["approval"] is None and d["can_decide"] is None
    assert decide(appr, rid).status_code == 409


def test_run_list_has_can_decide_per_viewer(web):
    """결재함 목록: 결재 대기 문서마다 '지금 로그인한 사람'이 결재할 수 있는지. 대기가 아니면 null."""
    prep = web("prep@test.local")
    rid, _ = run_fund(prep, "FUND-B")
    blocked, _ = run_fund(prep, "FUND-C")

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


# ---------------- 책임자 없는 서비스 계정 경고 ----------------

@pytest.mark.parametrize("key", ["agent", "script"])
def test_tokenless_service_draft_shows_warning(web, key):
    """토큰 없는 MCP(agent)·CLI(script) 기본 모드: 누가 시켰는지 기록이 없어 4-eyes 를 확인할 수 없다 → 경고.
    경고는 결재를 막지 않는다 (allowed 그대로)."""
    from conftest import run_until_sheet

    from rebal.rebalancing import service

    with acting_as(accounts.system_principal(key)):  # 토큰 없이 도는 프로세스와 같은 주체
        rid, _ = run_until_sheet("FUND-B")
        service.draft_order_email(rid)
    appr = web("appr@test.local")
    for cd in (get(appr, f"/runs/{rid}").json()["can_decide"], row(appr, rid)["can_decide"]):
        assert cd == {"allowed": True, "reason": None, "warning": views.UNATTRIBUTED_WARNING}
    assert decide(appr, rid).status_code == 200


def test_token_with_owner_has_no_warning(web, bearer):
    bot = bearer(accounts.issue_token("agent", "prep@test.local", "책임자 있는 토큰"))
    rid, _ = run_fund(bot, "FUND-B")
    appr = web("appr@test.local")
    assert get(appr, f"/runs/{rid}").json()["can_decide"]["warning"] is None
    assert row(appr, rid)["can_decide"]["warning"] is None


def test_human_draft_has_no_warning(web):
    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    appr = web("appr@test.local")
    assert get(appr, f"/runs/{rid}").json()["can_decide"]["warning"] is None
    assert row(appr, rid)["can_decide"]["warning"] is None


def test_tokenless_step_on_human_draft_also_warns(web):
    """사람이 만든 초안이라도, 토큰 없는 에이전트가 한 단계라도 손댔으면 경고."""
    from rebal.rebalancing import service

    rid, _ = run_fund(web("prep@test.local"), "FUND-B")
    with acting_as(accounts.system_principal("agent")):
        service.draft_order_email(rid)
    assert get(web("appr@test.local"), f"/runs/{rid}").json()["can_decide"]["warning"] == views.UNATTRIBUTED_WARNING


def test_testserver_host_not_allowed_in_production_code(web):
    """테스트 전용 Host 이름이 운영 허용 목록에 남아 있지 않아야 한다."""
    from rebal.api import deps

    assert "testserver" not in deps.ALLOWED_HOSTS
    assert get(web(), "/runs", headers={"host": "testserver"}).status_code == 400


def test_run_detail_has_created_by(web, bearer):
    """run 작성자: 차단되어 결재 기록이 없는 run 도 누가 만들었는지 보인다. 이메일은 내보내지 않는다."""
    blocked, _ = run_fund(web("prep@test.local"), "FUND-C")
    d = get(web("view@test.local"), f"/runs/{blocked}").json()
    assert d["approval"] is None
    prep_id = repo.get_user_by_email("prep@test.local")["id"]
    assert d["created_by"] == {"id": prep_id, "name": "작성자", "role": "preparer", "is_service": False}

    rid, _ = run_fund(bearer(accounts.issue_token("agent", "prep@test.local", "작성자 확인")), "FUND-B")
    cb = get(web("view@test.local"), f"/runs/{rid}").json()["created_by"]
    assert cb["is_service"] is True and cb["role"] == "agent" and cb["name"] == "에이전트"


# ---------------- API 토큰 (에이전트 등 프로그램) ----------------

def test_agent_token_can_run_but_not_decide(web, bearer):
    raw = accounts.issue_token("agent", "prep@test.local", "테스트 에이전트")
    bot = bearer(raw)
    me = get(bot, "/auth/me").json()
    assert me["via"] == "token" and me["user"]["is_service"] is True and "decide" not in me["user"]["permissions"]
    rid, d = run_fund(bot, "FUND-B")  # 토큰 요청은 CSRF 없이 실행 가능 (쿠키가 아니라서 CSRF 대상이 아님)
    assert d["status"] == "pending_review"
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
    assert get(a, f"/runs/{rid}").json()["can_decide"]["allowed"] is False
    r = decide(a, rid)
    assert r.status_code == 409 and "에이전트" in r.json()["detail"]
    assert decide(web("appr2@test.local"), rid).status_code == 200


def test_revoked_or_bad_token_401(web, bearer):
    raw = accounts.issue_token("agent", "prep@test.local", "곧 폐기")
    assert get(bearer(raw), "/runs").status_code == 200
    tid = next(t["id"] for t in repo.list_tokens() if t["name"] == "곧 폐기")
    assert accounts.revoke_token(tid)
    assert get(bearer(raw), "/runs").status_code == 401
    assert get(bearer("rbl_made-up-token"), "/runs").status_code == 401
    assert get(bearer("not-even-prefixed"), "/runs").status_code == 401


# ---------------- 파일·기타 ----------------

def test_file_download_whitelist(web):
    """내려받기는 등록된 산출 파일만 (F3: 정해 둔 이름 목록 → artifacts 표에 등록된 파일)."""
    c = web("prep@test.local")
    rid, _ = run_fund(c, "FUND-B")
    assert get(c, f"/runs/{rid}/artifacts/order_sheet.xlsx").status_code == 200
    assert get(c, f"/runs/{rid}/artifacts/approval.json").status_code == 404
    assert get(c, f"/runs/{rid}/artifacts/draft_meta.json").status_code == 404  # 폴더에 있어도 등록 안 된 파일
    assert get(c, f"/runs/{rid}/artifacts/..%2Frun.json").status_code == 404
    assert get(web(), f"/runs/{rid}/artifacts/order_sheet.xlsx").status_code == 401  # 비로그인


def test_bad_run_id(web):
    c = web("view@test.local")
    assert get(c, "/runs/..%2F..%2Fetc").status_code in (400, 404)
    assert get(c, "/runs/20261210_NOPE_01").status_code == 404


def test_disclosure_flow_via_web(web, monkeypatch):
    from test_disclosure import fixture_client

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")
    fc = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: fc)
    c = web("prep@test.local")
    r = post(c, "/runs", {"kind": "disclosure", "asof": "2026-12-07", "lookback_days": 3})
    assert r.status_code == 201
    rid = r.json()["run_id"]
    drain()
    d = get(c, f"/runs/{rid}").json()
    steps = {s["step"]: s for s in d["steps"]}
    assert steps["analyzed"]["result"]["counts"]["high"] >= 1 and d["status"] == "draft"
    assert d["document"]["kind"] == "briefing" and d["document"]["text"].startswith("# [아침 브리핑]")
    assert post(c, f"/runs/{rid}/submit-review").status_code == 200
    # 브리핑도 같은 결재 게이트: 승인자가 결재하면 내보낼 수 있다
    assert decide(web("appr@test.local"), rid).status_code == 200
    assert post(c, f"/runs/{rid}/export").json()["exported"] is True


def test_status_endpoint(web):
    s = get(web("view@test.local"), "/status").json()
    assert s["llm"] is False  # 테스트는 REBAL_LLM_DISABLED=1


def test_legacy_api_is_gone(web):
    """F3 마무리: 옛 /api/* 주소는 없어졌다 (화면은 /api/v1 만 쓴다)."""
    c = web("prep@test.local")
    for path in ("/api/runs", "/api/funds", "/api/auth/me", "/api/status"):
        assert c.get(path).status_code == 404, path
    assert c.post("/api/rebalancing/compute/FUND-B", headers={"X-CSRF-Token": c.csrf}).status_code == 404
    assert c.post("/api/runs/20261210_FUND-B_01/decision", json={}, headers={"X-CSRF-Token": c.csrf}).status_code == 404
