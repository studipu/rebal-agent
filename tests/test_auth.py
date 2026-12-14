"""인증·권한 (rebal/auth, F2). 설계: docs/fullstack_design.md 4장.

이 파일이 확인하는 것
- 비밀번호: 원문을 저장하지 않는다(argon2 해시), 틀리면 로그인 안 됨, 너무 짧으면 거절.
- 세션: 만료·로그아웃·비활성 계정이면 더 이상 쓸 수 없다.
- API 토큰: 원문은 발급 때 한 번만, DB 에는 해시만. 폐기하면 즉시 무효, 마지막 사용 시각 기록.
- 권한표: 역할마다 할 수 있는 일(view/run/decide/export/admin)이 설계와 같다.
- 결재 규칙: 서비스 계정 금지, 승인 권한 필요, 4-eyes.
- 업무 함수 입구(audited): 권한 없는 주체는 PermissionDenied, 그리고 그 시도가 실행 기록에 남는다.
- seed-demo: 시연용 비밀번호는 파일(권한 600)에만, 화면에는 경로만.

테스트용 계정·비밀번호·토큰은 모두 임시 DB 에만 존재한다.
"""

import os
import stat
from datetime import datetime, timedelta

import pytest

from rebal.auth import accounts, policy
from rebal.auth.principal import Principal, acting_as, set_process_principal
from rebal.core import approval, audit
from rebal.db import repo

ASOF = "2026-12-10"
PW = "another-password-5678"  # 이 파일에서만 쓰는 테스트 비밀번호


# ---------------- 비밀번호·사용자 ----------------

def test_password_is_hashed_not_stored(home):
    u = accounts.create_user("new@test.local", "새사람", "preparer", PW)
    stored = repo.get_user(u["id"])["password_hash"]
    assert PW not in stored and stored.startswith("$argon2")
    # 같은 비밀번호라도 사람마다 해시가 다르다 (소금 salt)
    u2 = accounts.create_user("new2@test.local", "새사람2", "preparer", PW)
    assert repo.get_user(u2["id"])["password_hash"] != stored


def test_authenticate_right_and_wrong(home):
    accounts.create_user("New@Test.local", "새사람", "approver", PW)
    p = accounts.authenticate("new@test.local", PW)
    assert p is not None and p.role == "approver" and p.is_service is False
    assert accounts.authenticate(" NEW@test.local ", PW) is not None  # 이메일 대소문자·공백 무시
    assert accounts.authenticate("new@test.local", PW + "x") is None
    assert accounts.authenticate("nobody@test.local", PW) is None


def test_set_password_changes_login(home):
    accounts.create_user("new@test.local", "새사람", "viewer", PW)
    accounts.set_password("new@test.local", "changed-password-9")
    assert accounts.authenticate("new@test.local", PW) is None
    assert accounts.authenticate("new@test.local", "changed-password-9") is not None
    with pytest.raises(accounts.AccountError):
        accounts.set_password("new@test.local", "short")
    with pytest.raises(accounts.AccountError):  # 서비스 계정에는 비밀번호를 줄 수 없다
        accounts.set_password("agent@system.local", PW)


@pytest.mark.parametrize("email,name,role,password", [
    ("a@test.local", "짧음", "preparer", "short"),          # 10자 미만
    ("prep@test.local", "중복", "preparer", PW),            # conftest 가 이미 만든 이메일
    ("PREP@test.local", "중복", "preparer", PW),            # 대소문자만 다른 중복
    ("bot@test.local", "봇", "agent", PW),                  # 서비스 역할로 사람 계정 생성
    ("bot@test.local", "봇", "scheduler", PW),
    ("bot@test.local", "봇", "superuser", PW),              # 없는 역할
    ("no-at-sign", "이름", "viewer", PW),                   # 이메일 형식
    ("x@test.local", "  ", "viewer", PW),                   # 빈 이름
])
def test_create_user_rejects(home, email, name, role, password):
    with pytest.raises(accounts.AccountError):
        accounts.create_user(email, name, role, password)


def test_service_accounts_cannot_log_in(home):
    accounts.service_account("agent")
    assert accounts.authenticate("agent@system.local", "") is None
    assert accounts.login("agent@system.local", PW) is None


# ---------------- 세션 ----------------

def test_session_login_logout(home):
    from conftest import PASSWORD

    raw, csrf, p = accounts.login("appr@test.local", PASSWORD)
    found = accounts.session_principal(raw)
    assert found is not None and found[0].email == "appr@test.local" and found[1] == csrf
    # DB 에는 쿠키 값 그대로가 아니라 해시만 있다
    assert repo.get_session(raw) is None
    accounts.logout(raw)
    assert accounts.session_principal(raw) is None
    assert accounts.session_principal(None) is None and accounts.session_principal("made-up") is None


def test_session_expires(home, monkeypatch):
    from conftest import PASSWORD

    raw, _, _ = accounts.login("appr@test.local", PASSWORD)
    later = datetime.now() + timedelta(hours=accounts.SESSION_HOURS, minutes=1)
    monkeypatch.setattr(accounts, "_now", lambda: later)
    assert accounts.session_principal(raw) is None


def test_inactive_user_session_and_login_refused(home):
    from conftest import PASSWORD

    raw, _, p = accounts.login("appr@test.local", PASSWORD)
    repo.update_user(p.user_id, active=False)  # 퇴사·정지
    assert accounts.session_principal(raw) is None
    assert accounts.login("appr@test.local", PASSWORD) is None


# ---------------- API 토큰 ----------------

def test_token_issue_verify_revoke(home):
    raw = accounts.issue_token("agent", "appr@test.local", "테스트 토큰")
    assert raw.startswith(accounts.TOKEN_PREFIX)
    t = next(t for t in repo.list_tokens() if t["name"] == "테스트 토큰")
    assert t["last_used_at"] is None
    assert raw not in str(repo.list_tokens())  # 원문은 어디에도 저장되지 않는다

    p = accounts.token_principal(raw)
    assert p.is_service and p.role == "agent" and p.actor_kind == "agent"
    owner = repo.get_user_by_email("appr@test.local")
    assert p.on_behalf_of_id == owner["id"] and p.on_behalf_of_name == "승인자"
    assert next(x for x in repo.list_tokens() if x["id"] == t["id"])["last_used_at"] is not None

    assert accounts.revoke_token(t["id"]) is True
    assert accounts.token_principal(raw) is None
    assert accounts.revoke_token(99999) is False


def test_token_rejects_bad_input(home):
    assert accounts.token_principal(None) is None
    assert accounts.token_principal("rbl_not-a-real-token") is None
    assert accounts.token_principal("no-prefix") is None
    with pytest.raises(accounts.AccountError):  # 책임자는 사람이어야 한다
        accounts.issue_token("agent", "agent@system.local", "x")
    with pytest.raises(accounts.AccountError):
        accounts.issue_token("agent", "nobody@test.local", "x")


@pytest.mark.parametrize("owner", [None, "", "   "])
def test_token_requires_owner(home, owner):
    """책임자 없는 토큰은 발급하지 않는다: 누가 시켰는지 모르면 4-eyes 를 지킬 수 없어서."""
    with pytest.raises(accounts.AccountError):
        accounts.issue_token("agent", owner, "책임자 없음")
    assert repo.list_tokens() == []


def test_cli_create_token_requires_owner(home, capsys):
    from rebal.auth.__main__ import main

    with pytest.raises(SystemExit):  # argparse: --owner 가 빠지면 실행하지 않음
        main(["create-token", "--service", "agent", "--name", "x"])
    assert repo.list_tokens() == []


def test_token_for_inactive_owner_refused(home):
    raw = accounts.issue_token("agent", "appr@test.local", "A 의 에이전트")
    assert accounts.token_principal(raw) is not None
    accounts.deactivate_user("appr@test.local")
    assert accounts.token_principal(raw) is None  # 책임자가 정지되면 토큰도 멈춤
    with pytest.raises(accounts.AccountError):  # 정지된 사람을 책임자로 새 토큰 발급도 안 됨
        accounts.issue_token("agent", "appr@test.local", "다시")


def test_set_password_revokes_all_sessions(home):
    from conftest import PASSWORD

    s1, _, _ = accounts.login("appr@test.local", PASSWORD)
    s2, _, _ = accounts.login("appr@test.local", PASSWORD)  # 다른 브라우저
    other, _, _ = accounts.login("appr2@test.local", PASSWORD)
    accounts.set_password("appr@test.local", "brand-new-password")
    assert accounts.session_principal(s1) is None and accounts.session_principal(s2) is None
    assert accounts.session_principal(other) is not None  # 다른 사람 세션은 그대로


def test_deactivate_user_command(home, capsys):
    from conftest import PASSWORD

    from rebal.auth.__main__ import main

    raw, _, _ = accounts.login("appr@test.local", PASSWORD)
    assert main(["deactivate-user", "--email", "appr@test.local"]) == 0
    assert "정지" in capsys.readouterr().out
    assert accounts.session_principal(raw) is None
    assert accounts.login("appr@test.local", PASSWORD) is None
    assert repo.get_user_by_email("appr@test.local")["active"] is False
    assert main(["deactivate-user", "--email", "agent@system.local"]) == 1  # 서비스 계정은 대상 아님


def test_token_of_deactivated_service_account_refused(home):
    raw = accounts.issue_token("agent", "prep@test.local", "x")
    repo.update_user(accounts.service_account("agent")["id"], active=False)
    assert accounts.token_principal(raw) is None


def test_use_process_account_with_bad_token_fails_loudly(home, monkeypatch):
    """MCP 서버에 잘못된 토큰이 설정되어 있으면 조용히 기본 계정으로 넘어가지 않는다."""
    monkeypatch.setenv("REBAL_TEST_TOKEN", "rbl_revoked-or-wrong")
    with pytest.raises(accounts.AccountError):
        accounts.use_process_account("agent", token_env="REBAL_TEST_TOKEN")
    monkeypatch.delenv("REBAL_TEST_TOKEN")
    p = accounts.use_process_account("agent", token_env="REBAL_TEST_TOKEN")
    assert p.is_service and p.email == "agent@system.local"


# ---------------- 권한표 ----------------

# 설계(4-2) 를 그대로 옮긴 기대값. policy.PERMISSIONS 를 바꾸면 이 표도 일부러 바꿔야 한다.
# F3: 실행(run)을 업무 종류별로 나눴다. 예약 실행(scheduler)은 공시 브리핑만.
# "run" 은 "어떤 업무든 하나라도 실행할 수 있나" (화면이 실행 버튼을 보여 줄지 정할 때 쓰는 묶음 이름).
RUN_ALL = {"run", "run:rebalancing", "run:disclosure"}
EXPECTED = {
    "viewer": {"view"},
    "preparer": {"view", "export"} | RUN_ALL,
    "approver": {"view", "decide", "export"} | RUN_ALL,
    "admin": {"view", "admin"},
    "agent": {"view", "export"} | RUN_ALL,
    "scheduler": {"view", "run", "run:disclosure"},
}
ACTIONS = ("view", "run", "run:rebalancing", "run:disclosure", "decide", "export", "admin")


@pytest.mark.parametrize("role,action", [(r, a) for r in EXPECTED for a in ACTIONS])
def test_permission_table(role, action):
    p = Principal(user_id=1, email="x@test.local", name="x", role=role, is_service=role in policy.SERVICE_ROLES)
    assert policy.can(p, action) is (action in EXPECTED[role])
    if action in EXPECTED[role]:
        policy.require(p, action)
    else:
        assert policy.deny_reason(p, action)
        with pytest.raises(policy.PermissionDenied):
            policy.require(p, action)


def test_permissions_list_for_screen():
    """화면에 주는 권한 목록: 세분된 run:* 와 묶음 이름 run 이 함께 있다 (React 화면이 can("run") 을 본다)."""
    assert policy.permissions_of("scheduler") == ["run", "run:disclosure", "view"]
    assert "run" not in policy.permissions_of("viewer")
    with pytest.raises(ValueError):
        policy.run_action("unknown")


def test_only_approver_role_has_decide():
    assert [r for r in policy.ROLES if "decide" in policy.PERMISSIONS[r]] == ["approver"]
    assert policy.can(None, "view") is False


# ---------------- 결재 규칙 (decide_check) ----------------

def _p(uid, role, service=False):
    return Principal(user_id=uid, email=f"u{uid}@test.local", name=f"u{uid}", role=role, is_service=service)


@pytest.mark.parametrize("who,appr,expected", [
    (None, {}, "permission"),
    (_p(9, "agent", True), {}, "permission"),
    (_p(9, "approver", True), {}, "permission"),   # 서비스 계정이면 역할이 approver 여도 안 됨
    (_p(9, "viewer"), {}, "permission"),
    (_p(9, "preparer"), {}, "permission"),
    (_p(9, "admin"), {}, "permission"),
    (_p(9, "approver"), {"requested_by_id": 9}, "four_eyes"),
    (_p(9, "approver"), {"requested_by_id": 3, "on_behalf_of_id": 9}, "four_eyes"),
    (_p(9, "approver"), {"requested_by_id": 3, "on_behalf_of_id": 4}, None),
    # 마지막 요청자가 아니어도, 이 run 에 손댄 적이 있으면(participant_ids) 결재 불가
    (_p(9, "approver"), {"requested_by_id": 3, "participant_ids": [3, 9]}, "four_eyes"),
    (_p(9, "approver"), {"requested_by_id": 3, "participant_ids": [3, 5]}, None),
    (_p(9, "approver"), {"requested_by_id": None, "on_behalf_of_id": None}, None),
])
def test_decide_check(who, appr, expected):
    r = policy.decide_check(who, appr)
    if expected is None:
        assert r is None
    else:
        assert r[0] == expected and r[1]


# ---------------- 업무 함수 입구 (audited) ----------------

def test_no_principal_cannot_call_service(home):
    from rebal.rebalancing import service

    set_process_principal(None)
    with pytest.raises(policy.PermissionDenied):
        service.read_portfolio("all")
    with pytest.raises(policy.PermissionDenied):
        service.compute_rebalance("FUND-B")
    recs = audit.read(None)
    assert any(r["tool"] == "compute_rebalance" and r["result"].get("denied") and r["actor"] == "unknown"
               for r in recs)


def test_viewer_cannot_run_and_attempt_is_audited(home, users):
    from rebal.rebalancing import service

    with acting_as(users["viewer"]):
        assert service.read_portfolio("all")  # 조회는 가능
        with pytest.raises(policy.PermissionDenied):
            service.compute_rebalance("FUND-B")
    rec = [r for r in audit.read(None) if r["tool"] == "compute_rebalance"][-1]
    assert rec["result"]["refused"] and rec["result"]["denied"] and rec["user"] == "열람자"


def test_viewer_cannot_export(drafted, users):
    from rebal.core import tools

    with acting_as(users["viewer"]):
        with pytest.raises(policy.PermissionDenied):
            tools.export_approved(drafted)
    assert any(r["tool"] == "export_approved" and r["result"].get("denied") for r in audit.read(ASOF))


def test_draft_records_requester(drafted, users):
    a = approval.read(drafted)
    assert a["requested_by_id"] == users["preparer"].user_id and a["on_behalf_of_id"] is None
    assert a["requested_by"]["name"] == "작성자"


def test_run_records_creator(home, users):
    """run 을 만든 주체가 runs.created_by_id 에 남는다. 주체가 없으면(F1 때 만든 run 처럼) 비어 있다."""
    from datetime import date

    from rebal.core import runs

    with acting_as(users["approver"]):
        rid, _ = runs.create(date(2026, 12, 10), "TEST", "rebalancing", {})
    m = runs.read_meta(rid)
    assert m["created_by_id"] == users["approver"].user_id and m["created_by"]["name"] == "승인자"
    set_process_principal(None)
    rid2, _ = runs.create(date(2026, 12, 10), "TEST", "rebalancing", {})
    assert runs.read_meta(rid2)["created_by"] is None


# ---------------- 서비스 계정은 결재 불가 (어디서 불러도) ----------------

@pytest.mark.parametrize("key", ["agent", "script", "scheduler"])
def test_service_account_cannot_decide_even_directly(drafted, key):
    """hook 이 없더라도 서버 규칙이 막는다: approval.decide 를 직접 불러도 거절 + 기록."""
    svc = accounts.system_principal(key)
    for decision in ("approve", "reject"):
        with pytest.raises(policy.PermissionDenied):
            approval.decide(drafted, decision, svc, channel="web")
    assert approval.read(drafted)["status"] == "pending_review"
    refused = [r for r in audit.read(ASOF) if r["tool"].startswith("approval.") and r["result"].get("refused")]
    assert len(refused) == 2 and all(r["actor"] == svc.actor_kind for r in refused)


def test_agent_draft_owner_cannot_approve(home, users):
    """에이전트 토큰의 책임자(승인자)가 시킨 초안 → 그 책임자는 409, 다른 승인자는 가능."""
    from conftest import run_until_sheet

    from rebal.rebalancing import service

    raw = accounts.issue_token("agent", "appr@test.local", "A 의 에이전트")
    with acting_as(accounts.token_principal(raw)):
        rid, _ = run_until_sheet("FUND-B")
        service.draft_order_email(rid)
    with pytest.raises(policy.FourEyesViolation):
        approval.decide(rid, "approve", users["approver"])
    assert approval.decide(rid, "approve", users["approver2"])["status"] == "approved"


def test_requester_with_approver_role_cannot_self_approve(home, users):
    from conftest import run_until_sheet

    from rebal.rebalancing import service

    with acting_as(users["approver"]):
        rid, _ = run_until_sheet("FUND-B")
        service.draft_order_email(rid)
    with pytest.raises(policy.FourEyesViolation):
        approval.decide(rid, "approve", users["approver"])
    with pytest.raises(policy.FourEyesViolation):  # 반려도 마찬가지 (자기 초안을 스스로 처리하지 않음)
        approval.decide(rid, "reject", users["approver"])
    assert approval.read(rid)["status"] == "pending_review"


# ---------------- 4-eyes: "마지막 요청자 바꿔치기" 빈틈 (리뷰 지적) ----------------

def _approver_drafts_fund_b(users):
    from conftest import run_until_sheet

    from rebal.rebalancing import service

    with acting_as(users["approver"]):
        rid, _ = run_until_sheet("FUND-B")
        service.draft_order_email(rid)
    return rid


def test_agent_redraft_does_not_clear_original_author(home, users):
    """승인자 A 가 만든 초안을 에이전트가 메일 단계만 다시 실행해도 A 는 여전히 결재 불가."""
    from rebal.rebalancing import service

    rid = _approver_drafts_fund_b(users)
    raw = accounts.issue_token("agent", "prep@test.local", "작성자의 에이전트")
    with acting_as(accounts.token_principal(raw)):
        assert service.draft_order_email(rid)["status"] == "pending_review"
    a = approval.read(rid)
    assert a["requested_by_id"] == users["approver"].user_id  # 처음 요청자를 덮어쓰지 않음
    assert users["approver"].user_id in a["participant_ids"]
    assert users["preparer"].user_id in a["participant_ids"]  # 에이전트에게 시킨 책임자
    assert users["agent"].user_id not in a["participant_ids"]  # 서비스 계정은 사람이 아니라서 제외
    with pytest.raises(policy.FourEyesViolation) as e:
        approval.decide(rid, "approve", users["approver"])
    assert str(e.value) == policy.FOUR_EYES_REASON
    assert approval.decide(rid, "approve", users["approver2"])["status"] == "approved"


def test_other_preparer_redraft_keeps_first_approver_blocked(home, users):
    """다른 작성자가 메일만 다시 만들어도, 처음 실행한 승인자 A 는 결재 불가 (작성자도 마찬가지)."""
    from rebal.rebalancing import service

    rid = _approver_drafts_fund_b(users)
    with acting_as(users["preparer"]):
        service.draft_order_email(rid)
    for who in ("approver", "preparer"):  # 처음 실행한 승인자 A, 다시 만든 작성자(어차피 결재 권한 없음)
        with pytest.raises((policy.FourEyesViolation, policy.PermissionDenied)):
            approval.decide(rid, "approve", users[who])
    with pytest.raises(policy.FourEyesViolation):
        approval.decide(rid, "approve", users["approver"])
    assert approval.read(rid)["status"] == "pending_review"
    assert approval.decide(rid, "approve", users["approver2"])["status"] == "approved"


def test_approver_who_ran_any_middle_step_is_blocked(home, users):
    """중간 단계(한도 점검) 하나만 실행한 승인자도 참여자다."""
    from rebal.rebalancing import service

    with acting_as(users["preparer"]):
        r = service.compute_rebalance("FUND-B")
    with acting_as(users["approver2"]):
        service.check_compliance(r["run_id"])
    with acting_as(users["preparer"]):
        service.validate_orders(r["run_id"])
        service.write_order_sheet(r["run_id"])
        service.draft_order_email(r["run_id"])
    with pytest.raises(policy.FourEyesViolation):
        approval.decide(r["run_id"], "approve", users["approver2"])
    assert approval.decide(r["run_id"], "approve", users["approver"])["status"] == "approved"


def test_viewing_or_denied_attempts_do_not_make_participant(drafted, users):
    """조회·권한 없는 시도·결재 시도는 '작성·수정'이 아니다. 그걸로 결재가 막히면 안 된다."""
    from rebal.core import tools
    from rebal.rebalancing import service

    with acting_as(users["approver"]):
        tools.get_run_status(drafted)  # 조회
    with acting_as(users["viewer"]):
        with pytest.raises(policy.PermissionDenied):
            service.draft_order_email(drafted)  # 권한 없는 시도 (거절 기록만 남음)
    assert users["viewer"].user_id not in approval.read(drafted)["participant_ids"]
    assert users["approver"].user_id not in approval.read(drafted)["participant_ids"]
    assert approval.decide(drafted, "approve", users["approver"])["status"] == "approved"


def test_not_editing_tools_match_registry():
    """참여자에서 빼는 도구 목록(approval.NOT_EDITING)은 실제 조회·내보내기 도구와 같아야 한다.
    새 도구를 추가하면서 목록을 안 고치면 여기서 알려 준다."""
    import rebal.core.tools  # noqa: F401  @audited 등록을 위해 불러온다
    import rebal.disclosure.review  # noqa: F401  review_disclosure (혼자 돌릴 때도 등록되게)
    import rebal.disclosure.service  # noqa: F401
    import rebal.rebalancing.service  # noqa: F401
    from rebal.core.service_base import TOOL_ACTIONS

    assert {t for t, a in TOOL_ACTIONS.items() if not a.startswith("run")} == approval.NOT_EDITING


# ---------------- 결정 경쟁 조건 ----------------

def test_concurrent_decisions_only_one_wins(drafted, users, monkeypatch):
    """두 승인자가 거의 동시에 누른 상황: 둘 다 '대기 중'을 읽었어도 저장은 먼저 온 한 건만."""
    import copy

    stale = approval.read(drafted)  # 두 번째 승인자가 화면을 열었을 때의 상태 (대기 중)
    approval.decide(drafted, "approve", users["approver"])
    # 주의: monkeypatch.undo() 는 home 이 바꾼 REBAL_HOME 까지 되돌려 실제 DB 를 보게 된다 → context() 로 이것만 되돌림
    with monkeypatch.context() as m:
        m.setattr(approval, "read", lambda run_id: copy.deepcopy(stale))  # 늦게 온 쪽은 옛 상태를 본다
        with pytest.raises(approval.ApprovalError):
            approval.decide(drafted, "reject", users["approver2"])
    a = approval.read(drafted)
    assert a["status"] == "approved" and a["reviewer"] == "승인자"
    assert [h["event"] for h in a["history"]].count("approved") == 1
    assert "rejected" not in [h["event"] for h in a["history"]]


def test_decide_approval_is_conditional(drafted, users):
    f = {"status": "approved", "reviewer": "x", "decided_by_id": users["approver"].user_id,
         "decided_at": "2026-12-10T09:00:00", "comment": ""}
    ev = {"at": f["decided_at"], "event": "approved", "by": "x", "by_id": users["approver"].user_id}
    assert repo.decide_approval(drafted, f, ev) is True
    assert repo.decide_approval(drafted, {**f, "status": "rejected"}, {**ev, "event": "rejected"}) is False
    assert approval.read(drafted)["status"] == "approved"


def test_approval_user_summaries_have_no_email(drafted):
    a = approval.read(drafted)
    assert set(a["requested_by"]) == {"id", "name", "role", "is_service"}


# ---------------- 관리 명령 (python -m rebal.auth) ----------------

def test_seed_demo_writes_passwords_only_to_private_file(home, capsys):
    from rebal.auth.__main__ import DEMO_USERS, main

    assert main(["seed-demo"]) == 0
    out = capsys.readouterr()
    f = home / "state" / "demo_credentials.txt"
    assert f.exists() and str(f) in out.out
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600  # 나만 읽을 수 있는 파일

    rows = [line.split("\t") for line in f.read_text(encoding="utf-8").splitlines() if "\t" in line]
    assert len(rows) == len(DEMO_USERS)
    for _label, _name, email, pw in rows:
        assert pw not in out.out and pw not in out.err  # 화면에는 비밀번호가 나오지 않는다
        assert accounts.authenticate(email, pw) is not None

    # 다시 실행해도 계정·비밀번호가 겹치거나 바뀌지 않는다
    before = f.read_text(encoding="utf-8")
    assert main(["seed-demo"]) == 0
    assert f.read_text(encoding="utf-8") == before
    assert "0개" in capsys.readouterr().out


def test_cli_users_and_tokens_listing_has_no_secrets(home, capsys):
    from rebal.auth.__main__ import main

    raw = accounts.issue_token("agent", "prep@test.local", "목록 확인")
    assert main(["users"]) == 0 and main(["tokens"]) == 0
    out = capsys.readouterr().out
    assert "prep@test.local" in out and "목록 확인" in out
    assert "argon2" not in out and raw not in out and "password" not in out


def test_production_password_hasher_is_not_weakened():
    """시험은 속도를 위해 가벼운 해시 설정을 쓴다(conftest). 운영 설정은 argon2 기본값 그대로여야 한다."""
    from argon2 import PasswordHasher
    from conftest import PRODUCTION_HASHER

    default = PasswordHasher()
    assert (PRODUCTION_HASHER.time_cost, PRODUCTION_HASHER.memory_cost, PRODUCTION_HASHER.parallelism) == \
        (default.time_cost, default.memory_cost, default.parallelism)
    assert PRODUCTION_HASHER.memory_cost >= 19 * 1024  # OWASP 권장 하한 (19 MiB)
