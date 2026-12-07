"""F1: DB 계층 테스트 (마이그레이션, 저장소, 트랜잭션, 파일 기록 이전).

기본은 테스트마다 새 SQLite 파일. REBAL_DATABASE_URL 을 주면 같은 테스트가 PostgreSQL 에서 돈다 (CI).
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, inspect, select

from rebal.core import approval, audit, runs
from rebal.db import repo, session
from rebal.db.models import ApprovalEvent, Run, RunStep
from rebal.rebalancing import service

TABLES = {"runs", "run_steps", "approvals", "approval_events", "audit_events", "disclosure_seen"}


def _alembic(url, *args):
    from alembic import command
    from alembic.config import Config

    from rebal.core import paths

    cfg = Config(str(paths.PACKAGE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(paths.PACKAGE_ROOT / "migrations"))
    eng = create_engine(url)
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        getattr(command, args[0])(cfg, args[1])
    return eng


def test_migration_up_down_up(tmp_path):
    """빈 DB → 최신 → 처음으로 되돌리기 → 다시 최신. 마이그레이션이 양방향으로 동작해야 한다."""
    url = f"sqlite:///{tmp_path / 'm.db'}"
    eng = _alembic(url, "upgrade", "head")
    assert TABLES <= set(inspect(eng).get_table_names())
    eng = _alembic(url, "downgrade", "base")
    assert not TABLES & set(inspect(eng).get_table_names())
    eng = _alembic(url, "upgrade", "head")
    assert TABLES <= set(inspect(eng).get_table_names())


def test_run_and_steps_are_rows(home):
    r = service.compute_rebalance("FUND-B")
    service.check_compliance(r["run_id"])
    service.validate_orders(r["run_id"])
    with session.session_scope() as s:
        run = s.get(Run, r["run_id"])
        assert run.kind == "rebalancing" and run.subject == "FUND-B"
        assert [st.step for st in run.steps] == ["computed", "compliance", "validation"]  # 기록된 순서 유지
    assert not (runs.run_dir(r["run_id"]) / "run.json").exists()  # 메타데이터는 더 이상 파일에 없다
    assert (runs.run_dir(r["run_id"]) / "orders.csv").exists()  # 산출 파일은 그대로 폴더에


def test_step_rerun_overwrites_one_row(home):
    r = service.compute_rebalance("FUND-B")
    service.check_compliance(r["run_id"])
    service.check_compliance(r["run_id"])
    with session.session_scope() as s:
        rows = s.scalars(select(RunStep).where(RunStep.run_id == r["run_id"], RunStep.step == "compliance")).all()
    assert len(rows) == 1


def test_transaction_rolls_back_on_error(home):
    """블록 안에서 오류가 나면 그 블록의 변경은 하나도 남지 않는다."""
    from datetime import date, datetime

    with pytest.raises(RuntimeError), session.session_scope() as s:
        s.add(Run(run_id="20261210_X_01", kind="rebalancing", asof=date(2026, 12, 10), subject="X",
                  created_at=datetime.now(), code_version="t", meta={}))
        s.flush()  # DB 에 보냈지만 아직 확정(commit) 전
        raise RuntimeError("중간 실패")
    assert repo.get_run("20261210_X_01") is None


def test_approval_history_is_append_only(home, drafted):
    approval.decide(drafted, "approve", "검토자", "확인")
    with session.session_scope() as s:
        events = [e.event for e in s.scalars(select(ApprovalEvent).where(ApprovalEvent.run_id == drafted)
                                             .order_by(ApprovalEvent.id))]
    assert events == ["draft_created", "approved"]
    # 예전 이력을 고친 dict 를 저장해도 이미 저장된 이력은 바뀌지 않는다
    data = approval.read(drafted)
    data["history"][0]["event"] = "tampered"
    repo.save_approval(data)
    assert approval.read(drafted)["history"][0]["event"] == "draft_created"


def test_run_id_continues_after_old_folders(home):
    """DB 이전 전에 만든 폴더가 있으면 그 순번 다음부터 (같은 run_id 를 두 번 쓰지 않는다)."""
    (runs.run_dir("20261210_FUND-A_05")).mkdir(parents=True)
    assert service.compute_rebalance("FUND-A")["run_id"] == "20261210_FUND-A_06"
    assert service.compute_rebalance("FUND-A")["run_id"] == "20261210_FUND-A_07"


def test_audit_days(home):
    service.compute_rebalance("FUND-B")
    assert audit.days() == ["2026-12-10"]
    assert audit.read("2026-12-10")[0]["tool"] == "compute_rebalance"


def _legacy_files(home):
    d = home / "outputs" / "2026-12-09" / "20261209_FUND-A_01"
    d.mkdir(parents=True)
    (d / "orders.csv").write_text("ticker\n", encoding="utf-8")
    (d / "run.json").write_text(json.dumps({
        "run_id": "20261209_FUND-A_01", "kind": "rebalancing", "asof": "2026-12-09",
        "created_at": "2026-12-09T09:00:00", "code_version": "abc", "fund_id": "FUND-A",
        "steps": {"computed": True, "order_sheet": "order_sheet.xlsx"}}), encoding="utf-8")
    (d / "approval.json").write_text(json.dumps({
        "run_id": "20261209_FUND-A_01", "status": "pending_review", "file_names": {"orders": "orders.csv"},
        "export_file": "orders.csv", "files": {"orders": "x" * 64}, "reviewer": None, "decided_at": None,
        "comment": None, "history": [{"at": "2026-12-09T09:01:00", "event": "draft_created"}]}), encoding="utf-8")
    (d.parent / "audit.jsonl").write_text(json.dumps({
        "ts": "2026-12-09T09:00:00", "tool": "compute_rebalance", "actor": "agent",
        "inputs": {"fund_id": "FUND-A"}, "result": {"run_id": "20261209_FUND-A_01"}}) + "\n", encoding="utf-8")
    return d


def test_import_legacy_files(home):
    from rebal.db import importer

    d = _legacy_files(home)
    before = (d / "approval.json").read_bytes()
    assert importer.import_files() == {"runs": 1, "runs_skipped": 0, "approvals": 1, "audit_days": 1, "audit_records": 1}
    meta = runs.read_meta("20261209_FUND-A_01")
    assert meta["fund_id"] == "FUND-A" and meta["steps"]["order_sheet"] == "order_sheet.xlsx"
    assert approval.read("20261209_FUND-A_01")["status"] == "pending_review"  # 상태는 그대로 복사
    assert audit.read("2026-12-09")[0]["actor"] == "agent"
    assert (d / "approval.json").read_bytes() == before  # 원본 파일은 고치지 않는다
    # 두 번 실행해도 중복되지 않는다
    assert importer.import_files()["runs_skipped"] == 1
    assert len(audit.read("2026-12-09")) == 1


def test_db_cli_status(home, capsys):
    from rebal.db.__main__ import main

    service.compute_rebalance("FUND-B")
    assert main(["status"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["rows"]["runs"] == 1
    assert main(["reset"]) == 1  # --yes 없으면 지우지 않는다
    assert main(["reset", "--yes"]) == 0
    assert repo.list_runs() == []
