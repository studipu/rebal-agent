"""터미널 CLI (python -m rebal.cli) — F4: 웹·에이전트와 같은 길(실행 요청 → 같은 pipeline)로 일한다.

- 단계를 직접 부르지 않고 작업 큐에 넣은 뒤, 그 작업 하나만 그 자리에서 처리한다 (웹 서버 없어도 끝남)
- 큐에 있는 남의 작업은 가져가지 않는다
- --email 로 로그인하면 그 사람(human-cli)으로, 없으면 스크립트 서비스 계정으로
"""

from __future__ import annotations

from datetime import datetime

import pytest

from rebal import cli
from rebal.core import approval, audit
from rebal.db import repo
from rebal.jobs import queue
from rebal.jobs.service import request_run

ASOF = "2026-12-10"


@pytest.fixture
def q(home, users):
    from rebal.auth.principal import set_process_principal

    set_process_principal(None)
    return users


def test_cli_run_goes_through_job_queue_as_script(q, capsys):
    assert cli.main(["run", "FUND-B"]) == 0
    out = capsys.readouterr().out
    rid = next(r["run_id"] for r in repo.list_runs())
    assert f"run_id={rid}" in out and "승인자가 웹 화면에서 결재" in out
    job = queue.latest_for_run(rid)
    from rebal.auth import accounts

    assert job["status"] == "done" and job["locked_by"] is None
    assert job["requested_by_id"] == accounts.system_principal("script").user_id
    assert repo.run_status(rid) == "pending_review"
    assert [s["status"] for s in repo.list_steps(rid)] == ["done"] * 5
    tools = [(r["tool"], r["actor"]) for r in audit.read(ASOF) if (r["inputs"] or {}).get("run_id") == rid
             or (r["result"] or {}).get("run_id") == rid]
    assert ("request_run", "script") in tools and ("compute_rebalance", "script") in tools


def test_cli_does_not_take_other_jobs(q):
    other, _ = request_run(q["preparer"], "rebalancing", {"fund_id": "FUND-A"},
                           at=datetime(2026, 12, 7, 9, 0, tzinfo=queue.KST))
    assert cli.main(["run", "FUND-B"]) == 0
    assert queue.latest_for_run(other["run_id"])["status"] == "queued"  # 남의 작업은 그대로
    assert repo.run_status(other["run_id"]) == "queued"


def test_cli_blocked_fund_stops_with_reason(q, capsys):
    assert cli.main(["run", "FUND-C"]) == 1
    out = capsys.readouterr().out
    assert "중단 (refused)" in out and "C1" in out
    rid = next(r["run_id"] for r in repo.list_runs())
    assert approval.read(rid) is None


def test_cli_with_email_runs_as_that_person(q, monkeypatch, capsys):
    from conftest import PASSWORD

    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": PASSWORD)
    assert cli.main(["--email", "prep@test.local", "run", "FUND-B"]) == 0
    rid = next(r["run_id"] for r in repo.list_runs())
    a = approval.read(rid)
    assert a["requested_by_id"] == q["preparer"].user_id
    rec = [r for r in audit.read(ASOF) if r["tool"] == "compute_rebalance"][-1]
    assert rec["actor"] == "human-cli" and rec["user"] == "작성자"


def test_cli_with_wrong_password_does_nothing(q, monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "wrong-password")
    assert cli.main(["--email", "prep@test.local", "run", "FUND-B"]) == 1
    assert repo.list_runs() == []


def test_cli_viewer_cannot_run(q, monkeypatch, capsys):
    from conftest import PASSWORD

    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": PASSWORD)
    assert cli.main(["--email", "view@test.local", "run", "FUND-B"]) == 1
    assert "실행할 수 없음" in capsys.readouterr().out and repo.list_runs() == []


def test_cli_brief_uses_same_pipeline(q, monkeypatch, capsys):
    import yaml
    from test_disclosure import fixture_client

    from rebal.core import paths
    from rebal.disclosure import service as disclosure

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")
    fc = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: fc)
    assert cli.main(["brief", "--date", "2026-12-07", "--lookback", "3"]) == 0
    out = capsys.readouterr().out
    assert "[공시 수집]" in out and "브리핑:" in out
    rid = next(r["run_id"] for r in repo.list_runs())
    assert queue.latest_for_run(rid)["status"] == "done" and repo.run_status(rid) == "pending_review"


def test_cli_timeout_tells_run_id_and_exits_1(q, monkeypatch, capsys):
    """기다리다 시간이 다 되면: run_id 상태를 확인하라고 안내하고 종료 코드 1."""
    from rebal.jobs import inline

    monkeypatch.setattr(inline, "TIMEOUT", 0)
    monkeypatch.setattr(queue, "claim_job", lambda *a, **kw: None)  # 아무도 가져가지 않는 상황
    assert cli.main(["run", "FUND-B"]) == 1
    out = capsys.readouterr().out
    rid = next(r["run_id"] for r in repo.list_runs())
    assert f"run_id {rid}" in out and "상태를 확인하세요" in out


def test_run_job_reclaims_job_left_by_dead_worker(q):
    """웹 워커가 작업을 가져간 채 죽었고 다른 워커가 없을 때: CLI 가 기다리면서 되살려 이어서 끝낸다."""
    from rebal.jobs import worker

    t0 = datetime(2026, 12, 7, 9, 0, tzinfo=queue.KST)
    body, _ = request_run(q["preparer"], "rebalancing", {"fund_id": "FUND-B"}, at=t0)
    assert queue.claim("dead-web-worker", t0)["id"] == body["job_id"]  # 하루 전에 가져가고 멈춤
    job = worker.run_job(body["job_id"], worker_id="cli-test", timeout=30, poll=0.01)
    assert job["status"] == "done" and job["attempts"] == 2
    assert repo.run_status(body["run_id"]) == "pending_review"
