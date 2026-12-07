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


def test_human_approval_then_export(drafted):
    assert approval.main(["approve", drafted, "--by", "검토자", "--comment", "확인"]) == 0
    r = tools.export_approved(drafted)
    assert r["exported"] and Path(r["path"]).exists()
    assert tools.get_run_status(drafted)["reviewer"] == "검토자"


def test_change_after_approval_invalidates(drafted):
    approval.decide(drafted, "approve", "검토자")
    sheet = runs.run_dir(drafted) / "order_sheet.xlsx"
    sheet.write_bytes(sheet.read_bytes() + b"\x00")  # 승인 후 주문지 변조
    r = tools.export_approved(drafted)
    assert r["refused"] and r["status"] == "invalidated"
    assert approval.read(drafted)["status"] == "invalidated"


def test_approver_name_required(drafted):
    with pytest.raises(approval.ApprovalError):
        approval.decide(drafted, "approve", "  ")


def test_approved_run_cannot_be_redrafted(drafted):
    approval.decide(drafted, "approve", "검토자")
    r = service.draft_order_email(drafted)
    assert r["refused"]


def test_approval_is_audited_as_human(drafted):
    approval.decide(drafted, "approve", "검토자")
    from rebal.core import audit

    recs = audit.read("2026-12-10")
    assert any(r["tool"] == "approval.approve" and r["actor"] == "human-cli" for r in recs)


def _hook(event: dict) -> int:
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), text=True, capture_output=True)
    return p.returncode


@pytest.mark.parametrize("event,blocked", [
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.approval approve X --by me"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "python -m rebal.approval reject X --by me"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "python -m rebal.core.approval approve X --by me"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -m rebal.approval status X"}}, False),
    ({"tool_name": "Bash", "tool_input": {"command": "echo '{}' > outputs/x/approval.json"}}, True),
    ({"tool_name": "Write", "tool_input": {"file_path": "/p/outputs/2026-12-10/r/approval.json"}}, True),
    ({"tool_name": "Edit", "tool_input": {"file_path": "/p/outbox/r.eml"}}, True),
    ({"tool_name": "Edit", "tool_input": {"file_path": "/p/rebal/engine.py"}}, False),
    # 웹 화면 추가 후 막는 우회 경로
    ({"tool_name": "Bash", "tool_input": {"command": "uv run python -c \"from rebal.core import approval; approval.decide('R','approve','me')\""}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "curl -X POST http://127.0.0.1:8765/api/runs/R/decision -d '{}'"}}, True),
    ({"tool_name": "Bash", "tool_input": {"command": "curl http://127.0.0.1:8765/api/runs"}}, False),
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
])
def test_guard_hook(event, blocked):
    assert (_hook(event) == 2) is blocked
