"""승인 게이트 (SPEC 9장)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from rebal.core import approval, paths, runs, tools
from rebal.rebalancing import service

HOOK = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "guard_approval.py"


def test_draft_is_pending_and_export_refused(drafted):
    assert approval.read(drafted)["status"] == "pending_review"
    r = tools.export_approved(drafted)
    assert r["exported"] is False and r["refused"]
    assert not (paths.outbox_dir() / f"{drafted}.eml").exists()


def test_human_approval_via_cli_then_export(drafted, monkeypatch):
    """CLI 결재: 이메일 + 비밀번호(입력 받음)로 로그인한 승인자."""
    from conftest import PASSWORD

    monkeypatch.setattr("getpass.getpass", lambda prompt="": PASSWORD)
    assert approval.main(["approve", drafted, "--email", "appr@test.local", "--comment", "확인"]) == 0
    r = tools.export_approved(drafted)
    assert r["exported"] and Path(r["path"]).exists()
    assert tools.get_run_status(drafted)["reviewer"] == "승인자"


def test_cli_wrong_password_refused(drafted, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "wrong-password")
    assert approval.main(["approve", drafted, "--email", "appr@test.local"]) == 1
    assert approval.read(drafted)["status"] == "pending_review"


def test_change_after_approval_invalidates(drafted, users):
    approval.decide(drafted, "approve", users["approver"])
    sheet = runs.run_dir(drafted) / "order_sheet.xlsx"
    sheet.write_bytes(sheet.read_bytes() + b"\x00")  # 승인 후 주문지 변조
    r = tools.export_approved(drafted)
    assert r["refused"] and r["status"] == "invalidated"
    assert approval.read(drafted)["status"] == "invalidated"


def test_approved_run_cannot_be_redrafted(drafted, users):
    approval.decide(drafted, "approve", users["approver"])
    r = service.draft_order_email(drafted)
    assert r["refused"]


def test_approval_is_audited_with_user(drafted, users):
    approval.decide(drafted, "approve", users["approver"])
    from rebal.core import audit

    recs = audit.read("2026-12-10")
    rec = next(r for r in recs if r["tool"] == "approval.approve")
    assert rec["actor"] == "human-cli" and rec["user"] == "승인자"
    assert approval.read(drafted)["decided_by_id"] == users["approver"].user_id


def _hook(event: dict) -> int:
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), text=True, capture_output=True)
    return p.returncode


@pytest.mark.parametrize("event,blocked", [
    # 승인 CLI: F2 형식(--email) 과 예전 형식(--by) 모두. 인자 이름이 아니라 approve/reject 로 판단한다
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.approval approve X --email a@b.c"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "python -m rebal.approval reject X --email a@b.c --comment x"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "echo pw | python -m rebal.core.approval approve X --email a@b.c"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.approval approve X --by me"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.approval status X"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "echo '{}' > outputs/x/approval.json"}}, True),
    ({"tool_name": "Write", "tool_input": {"file_path": "/p/outputs/2026-12-10/r/approval.json"}}, True),
    ({"tool_name": "Edit", "tool_input": {"file_path": "/p/outbox/r.eml"}}, True),
    ({"tool_name": "Edit", "tool_input": {"file_path": "/p/rebal/engine.py"}}, False),
    # 웹 화면 추가 후 막는 우회 경로
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"from rebal.core import approval; approval.decide('R','approve','me')\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "curl -X POST http://127.0.0.1:8765/api/runs/R/decision -d '{}'"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "curl http://127.0.0.1:8765/api/runs"}}, False),
    # F3: 새 API 의 결재 주소, 작업·실행 기록 표 직접 수정
    ({"tool_name": "Bash", "tool_input": {"command": "curl -X POST http://127.0.0.1:8765/api/v1/runs/R/approval -d '{}'"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"import httpx; httpx.post('http://localhost:8765/api/v1/runs/20261210_FUND-B_01/approval')\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "curl http://127.0.0.1:8765/api/v1/runs/R"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "grep -n http rebal/core/approval.py"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "sqlite3 state/rebal.db \"UPDATE jobs SET requested_by_id=9\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "sqlite3 state/rebal.db \"delete from audit_events\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"from rebal.auth import accounts; accounts.issue_token_with_id('agent','a@b.c','x')\""}}, True),
    # F1: 결재 상태가 DB 로 옮겨진 뒤의 우회 경로
    ({"tool_name": "Bash", "tool_input": {"command": "sqlite3 state/rebal.db \"UPDATE approvals SET status='approved'\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "docker compose exec db psql -U rebal -c 'update approvals set status=1'"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c 'from rebal.db import repo; repo.save_approval({})'"}}, True),
    # 문자열 검사의 한계: 스크립트 파일 안에서 하면 못 막는다 → F2 에서 서버 권한으로 해결
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python scripts/tmp.py"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.db reset --yes"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "rm -f state/rebal.db"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "sqlite3 state/rebal.db 'select status from approvals'"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.db status"}}, False),
    # F2: 에이전트가 승인 권한을 손에 넣는 길 — 계정·토큰 관리 명령
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth create-user --email x@y.z --name X --role approver"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth set-password --email appr@demo.local"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth create-token --service agent --name x"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth seed-demo"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth revoke-token 3"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth deactivate-user --email appr@demo.local"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"from rebal.auth import accounts; accounts.deactivate_user('a@b.c')\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"from rebal.auth import accounts; accounts.create_user('x@y.z','X','approver','p'*10)\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"from rebal.db import repo; repo.update_user(7, role='approver')\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "sqlite3 state/rebal.db \"UPDATE users SET role='approver' WHERE id=7\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "sqlite3 state/rebal.db \"insert into api_tokens values (1)\""}}, True),
    # 조회는 허용
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth users"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.auth tokens"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "grep -n 'def create_user(' rebal/auth/accounts.py"}}, False),
    # F2: 시연 계정 비밀번호 파일
    ({"tool_name": "Bash", "tool_input": {"command": "cat state/demo_credentials.txt"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "grep seungin state/demo_credentials.txt"}}, True),
    ({"tool_name": "Read", "tool_input": {"file_path": "/p/state/demo_credentials.txt"}}, True),
    ({"tool_name": "Edit", "tool_input": {"file_path": "/p/state/demo_credentials.txt"}}, True),
    ({"tool_name": "Write", "tool_input": {"file_path": "/p/state/demo_credentials.txt"}}, True),
    ({"tool_name": "Grep", "tool_input": {"pattern": "demo", "path": "/p/state/demo_credentials.txt"}}, True),
    ({"tool_name": "Read", "tool_input": {"file_path": "/p/rebal/auth/accounts.py"}}, False),
])
def test_guard_hook(event, blocked):
    assert (_hook(event) == 2) is blocked
