"""작업 큐·워커 (rebal.jobs, F3). HTTP 를 거치지 않고 큐와 워커를 직접 확인한다.

확인하는 것
- 한 작업은 한 워커만 가져간다 (SQLite 조건부 UPDATE / PostgreSQL SKIP LOCKED)
- 다시 시도: 외부 오류만, 기다리는 시간은 두 배씩, 3번까지. 업무 거절·코드 오류는 다시 하지 않는다
- 워커가 죽어 멈춘 작업 되살리기, 되살린 뒤 늦게 깨어난 옛 워커는 손대지 못함
- 워커는 요청자의 이름으로 실행 (정지된 계정이면 실행하지 않음)
- 예약 시각 판단, run 상태 규칙, CLI(직접 실행) run 의 상태
시계는 now= 로 넣어 실제로 기다리지 않는다.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from rebal.auth.principal import set_process_principal
from rebal.db import repo
from rebal.jobs import pipeline, queue, schedule, worker
from rebal.jobs.service import IdempotencyMismatch, request_run

T0 = datetime(2026, 12, 7, 9, 0, tzinfo=queue.KST)  # 월요일 09:00


@pytest.fixture
def q(home, users, monkeypatch):
    """프로세스 기본 주체를 비운다 (워커가 요청자 대신 기본 주체로 실행해도 통과하는 거짓 성공을 막으려고).
    예약의 "오늘 실패함" 표시도 테스트마다 비운다."""
    set_process_principal(None)
    monkeypatch.setattr(schedule, "_state", schedule.new_state())
    return users


def _req(p, fund="FUND-B", key=None, at=T0):
    body, _ = request_run(p, "rebalancing", {"fund_id": fund}, key, at=at)
    return body


def _job(run_id):
    return queue.latest_for_run(run_id)


# ---------------- 가져가기 ----------------

def test_claim_takes_each_job_once_with_threads(q):
    """여러 스레드가 동시에 가져가도 한 작업은 한 번만 (SQLite 는 조건부 UPDATE, PostgreSQL 은 SKIP LOCKED)."""
    ids = {_req(q["preparer"], f)["job_id"] for f in ("FUND-A", "FUND-B", "FUND-C") * 3}
    got, lock = [], threading.Lock()
    start = threading.Barrier(4)

    def take(name):
        start.wait()
        while True:
            j = queue.claim(name, T0)
            if j is None:
                return
            with lock:
                got.append(j["id"])

    ts = [threading.Thread(target=take, args=(f"w{i}",)) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert sorted(got) == sorted(ids)  # 빠짐도 겹침도 없음


def test_claim_respects_run_after(q):
    rid = _req(q["preparer"])["run_id"]
    assert queue.claim("w", T0 - timedelta(seconds=1)) is None  # 아직 차례가 아님
    j = queue.claim("w", T0)
    assert j["run_id"] == rid and j["status"] == "running" and j["attempts"] == 1 and j["locked_by"] == "w"
    assert repo.run_status(rid) == "running"


# ---------------- 다시 시도 ----------------

def test_backoff_doubles():
    assert [queue.backoff(n).total_seconds() for n in (1, 2, 3)] == [30, 60, 120]


def test_retry_then_fail_after_max_attempts(q):
    rid = _req(q["preparer"])["run_id"]
    t = T0
    for n in (1, 2):
        j = queue.claim("w", t)
        r = queue.retry_later(j["id"], "w", "네트워크 오류", t)
        assert r["status"] == "queued" and r["attempts"] == n
        assert queue.claim("w", t) is None  # 기다리는 중
        t = t + queue.backoff(n)
    j = queue.claim("w", t)
    assert j["attempts"] == 3
    r = queue.retry_later(j["id"], "w", "네트워크 오류", t)
    assert r["status"] == "failed" and "3번 시도" in r["error"]
    assert repo.run_status(rid) == "failed"


def _fail_with(monkeypatch, exc):
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(service, "compute_rebalance", boom)


def test_unexpected_error_fails_without_retry_and_hides_detail(q, monkeypatch):
    rid = _req(q["preparer"])["run_id"]
    _fail_with(monkeypatch, RuntimeError("secret /internal/path"))
    r = worker.run_once("w", now=T0)
    assert r["status"] == "failed"
    j = _job(rid)
    assert j["status"] == "failed" and j["attempts"] == 1 and "secret" not in j["error"]
    steps = {s["step"]: s for s in repo.list_steps(rid)}
    assert steps["computed"]["status"] == "failed" and "secret" not in steps["computed"]["error"]
    assert steps["email_draft"]["status"] == "skipped"
    assert worker.run_once("w", now=T0 + timedelta(days=1)) is None


def test_external_error_is_retried(q, monkeypatch):
    import httpx

    rid = _req(q["preparer"])["run_id"]
    # 주의: monkeypatch.undo() 를 쓰면 home 이 바꾼 REBAL_HOME 까지 되돌아간다 → context() 로 이것만 되돌림
    with monkeypatch.context() as m:
        _fail_with(m, httpx.ConnectError("끊김"))
        r = worker.run_once("w", now=T0)
    assert r["status"] == "queued"
    j = _job(rid)
    assert j["run_after"] == (T0 + timedelta(seconds=30)).replace(tzinfo=None).isoformat()
    assert repo.run_status(rid) == "queued"
    assert worker.run_once("w", now=T0 + timedelta(seconds=10)) is None
    assert worker.run_once("w", now=T0 + timedelta(seconds=30))["status"] == "done"
    assert repo.run_status(rid) == "pending_review" and _job(rid)["attempts"] == 2


def test_dart_key_error_is_not_retried(q, monkeypatch):
    from rebal.disclosure.dart import DartError

    assert pipeline.is_retryable(DartError("020", "요청 제한")) is True
    assert pipeline.is_retryable(DartError("010", "키 없음")) is False
    assert pipeline.is_retryable(ValueError("x")) is False


# ---------------- 되살리기 ----------------

def test_reclaim_stale_job_and_old_worker_cannot_finish(q):
    rid = _req(q["preparer"])["run_id"]
    j = queue.claim("old", T0)
    repo.update_step_state(rid, "computed", "running", started=True)
    assert queue.reclaim_stale(T0 + timedelta(minutes=5)) == []  # 아직 새것
    assert queue.reclaim_stale(T0 + queue.LOCK_TIMEOUT + timedelta(seconds=1)) == [j["id"]]
    assert _job(rid)["status"] == "queued"
    assert {s["step"]: s["status"] for s in repo.list_steps(rid)}["computed"] == "pending"
    # 옛 워커가 늦게 깨어나도 끝내거나 살아 있다고 표시할 수 없다 (이제 자기 작업이 아님)
    assert queue.heartbeat(j["id"], "old") is False
    assert queue.finish(j["id"], "old", "done") is False
    r = worker.run_once("new", now=T0 + timedelta(hours=1))
    assert r["status"] == "done" and repo.run_status(rid) == "pending_review"


def test_reclaim_after_max_attempts_fails(q):
    rid = _req(q["preparer"])["run_id"]
    t = T0
    for _ in range(3):
        queue.claim("w", t)
        t += queue.LOCK_TIMEOUT + timedelta(minutes=1)
        queue.reclaim_stale(t)
    assert _job(rid)["status"] == "failed" and repo.run_status(rid) == "failed"


# ---------------- 누구로 실행하나 ----------------

def test_worker_runs_as_requester_and_skips_inactive_account(q):
    from rebal.db.models import User
    from rebal.db.session import session_scope

    rid = _req(q["preparer"])["run_id"]
    with session_scope() as s:  # 요청 뒤 계정이 정지됨
        s.get(User, q["preparer"].user_id).active = False
    r = worker.run_once("w", now=T0)
    assert r["status"] == "refused" and "정지" in r["error"]
    assert repo.run_status(rid) == "refused"


def test_permission_rechecked_at_request(q):
    from rebal.auth import accounts, policy

    sched = accounts.system_principal("scheduler")
    with pytest.raises(policy.PermissionDenied):
        request_run(sched, "rebalancing", {"fund_id": "FUND-A"}, at=T0)
    with pytest.raises(policy.PermissionDenied):
        request_run(q["viewer"], "disclosure", {}, at=T0)
    assert worker.run_once("w", now=T0) is None


def test_idempotency_is_per_user_and_checks_body(q):
    a = _req(q["preparer"], "FUND-A", key="k1")
    assert _req(q["preparer"], "FUND-A", key="k1") == a
    assert _req(q["approver"], "FUND-A", key="k1")["run_id"] != a["run_id"]  # 다른 사람의 같은 키는 별개
    with pytest.raises(IdempotencyMismatch):
        _req(q["preparer"], "FUND-B", key="k1")


def test_unknown_fund_and_kind_rejected(q):
    with pytest.raises(ValueError):
        _req(q["preparer"], "FUND-Z")
    with pytest.raises(ValueError):
        request_run(q["preparer"], "trading", {}, at=T0)
    with pytest.raises(ValueError):
        request_run(q["preparer"], "disclosure", {"lookback_days": 99}, at=T0)


# ---------------- 공시: 새 공시 0건이면 done ----------------

def test_disclosure_with_no_new_items_ends_done(q, monkeypatch):
    from test_disclosure import E1, E2, E3, E4, E5, OLD, fixture_client

    from rebal.disclosure import service as disclosure

    client = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: client)
    disclosure.mark_seen([E1, E2, E3, E4, E5, OLD])  # 가짜 DART 의 공시를 모두 이미 본 것으로
    body, _ = request_run(q["preparer"], "disclosure", {"asof": "2026-12-07", "lookback_days": 3}, at=T0)
    r = worker.run_once("w", now=T0)
    assert r["status"] == "done"
    steps = {s["step"]: s for s in repo.list_steps(body["run_id"])}
    assert steps["fetched"]["status"] == "done" and steps["fetched"]["result"]["n_new"] == 0
    assert steps["analyzed"]["status"] == "skipped" and steps["briefing_draft"]["status"] == "skipped"
    assert repo.run_status(body["run_id"]) == "done"


# ---------------- 예약 ----------------

@pytest.mark.parametrize("when,expected", [
    (datetime(2026, 12, 7, 7, 29), False), (datetime(2026, 12, 7, 7, 30), True),
    (datetime(2026, 12, 11, 11, 59), True), (datetime(2026, 12, 11, 12, 0), False),  # 정오 이후엔 '아침' 브리핑 안 만듦
    (datetime(2026, 12, 12, 8, 0), False), (datetime(2026, 12, 13, 8, 0), False),  # 토·일
])
def test_schedule_due(when, expected):
    assert schedule.due(when.replace(tzinfo=queue.KST)) is expected


def test_schedule_uses_kst_even_if_clock_is_utc(q):
    utc = datetime(2026, 12, 6, 22, 30, tzinfo=UTC)
    assert schedule.due(utc) is True  # UTC 12-06 22:30 = KST 12-07(월) 07:30
    made = schedule.tick(utc)
    assert made and made["run_id"].startswith("20261207_BRIEF_")
    assert schedule.tick(utc + timedelta(minutes=5)) is None
    assert repo.get_run(made["run_id"])["created_by"]["role"] == "scheduler"


# ---------------- run 상태 규칙 ----------------

@pytest.mark.parametrize("job,appr,exported,steps,expected", [
    ("queued", None, False, ["pending"], "queued"),
    ("refused", None, False, ["done", "refused"], "refused"),
    ("done", None, False, ["done", "skipped"], "done"),
    ("done", "pending_review", False, ["done"], "pending_review"),
    # 작업이 아직 진행 중이면 결재 기록이 있어도 진행 중 (마지막 단계가 초안을 만든 직후 ~ 작업 종료 사이, F7)
    ("running", "pending_review", False, ["done", "running"], "running"),
    ("queued", "pending_review", False, ["done", "failed"], "queued"),  # 재시도 대기
    ("running", "approved", False, ["done", "running"], "running"),
    ("done", "approved", True, ["done"], "exported"),
    ("done", "invalidated", True, ["done"], "invalidated"),
    (None, None, False, ["done", "refused"], "refused"),
    (None, None, False, ["done"], "incomplete"),
])
def test_compute_run_status(job, appr, exported, steps, expected):
    assert repo.compute_run_status(job, appr, exported, steps) == expected


def test_cli_style_runs_get_status_too(home):
    """CLI·MCP 처럼 단계를 직접 부른 run 도 상태가 맞게 남는다 (작업 없음)."""
    from conftest import run_until_sheet

    from rebal.rebalancing import service

    rid_c, sheet = run_until_sheet("FUND-C")
    assert sheet["refused"] and repo.run_status(rid_c) == "refused"
    rid_b, _ = run_until_sheet("FUND-B")
    assert repo.run_status(rid_b) == "incomplete"
    service.draft_order_email(rid_b)
    assert repo.run_status(rid_b) == "pending_review"
    assert {a["name"] for a in repo.list_artifacts(rid_b)} >= {"orders.csv", "order_sheet.xlsx", "order_email.eml"}


# ---------------- F3 리뷰 반영 ----------------

def test_old_worker_reclaimed_mid_step_drops_result_and_stops(q, monkeypatch):
    """옛 워커가 단계(한도 점검) 도중 되살려지면: 그 단계 결과를 반영하지 않고, 다음 단계로 가지 않는다.
    새 워커가 그 단계부터 다시 해서 끝낸다."""
    from rebal.rebalancing import service

    rid = _req(q["preparer"])["run_id"]
    real_compliance, real_sheet = service.check_compliance, service.write_order_sheet
    calls = {"sheet": 0}

    def compliance_then_reclaimed(run_id, **kw):
        out = real_compliance(run_id, **kw)
        if not calls.get("reclaimed"):
            calls["reclaimed"] = True
            assert queue.reclaim_stale(T0 + queue.LOCK_TIMEOUT + timedelta(seconds=1))  # 옛 워커가 죽은 것으로 보임
        return out

    def sheet(run_id, **kw):
        calls["sheet"] += 1
        return real_sheet(run_id, **kw)

    monkeypatch.setattr(service, "check_compliance", compliance_then_reclaimed)
    monkeypatch.setattr(service, "write_order_sheet", sheet)
    r = worker.run_once("old", now=T0)
    assert r["status"] == "lost"
    steps = {s["step"]: s["status"] for s in repo.list_steps(rid)}
    assert steps["computed"] == "done" and steps["compliance"] == "pending"  # 옛 워커의 결과는 버려짐
    assert calls["sheet"] == 0 and _job(rid)["status"] == "queued"
    # 옛 워커는 단계 기록도 바꾸지 못한다
    assert repo.update_step_state(rid, "compliance", "done", job_id=r["job_id"], worker_id="old") is None

    r2 = worker.run_once("new", now=T0 + timedelta(hours=1))
    assert r2["status"] == "done" and repo.run_status(rid) == "pending_review" and calls["sheet"] == 1


def test_retry_later_only_by_lock_holder(q):
    rid = _req(q["preparer"])["run_id"]
    j = queue.claim("old", T0)
    queue.reclaim_stale(T0 + queue.LOCK_TIMEOUT + timedelta(seconds=1))
    queue.claim("new", T0 + timedelta(hours=1))
    assert queue.retry_later(j["id"], "old", "늦게 깨어난 오류", T0 + timedelta(hours=1)) == {"status": "lost"}
    after = _job(rid)
    assert after["status"] == "running" and after["locked_by"] == "new" and after["error"] != "늦게 깨어난 오류"


def test_heartbeat_thread_keeps_long_step_alive(q, monkeypatch):
    """단계가 오래 걸리면 실행 중에도 따로 스레드가 heartbeat 를 보낸다."""
    import time

    from rebal.rebalancing import service

    monkeypatch.setattr(pipeline, "HEARTBEAT_EVERY", 0.05)
    beats = []
    real_hb = queue.heartbeat

    def hb(job_id, worker_id, at=None):
        beats.append(threading.current_thread().name)
        return real_hb(job_id, worker_id, at)

    monkeypatch.setattr(queue, "heartbeat", hb)
    real = service.validate_orders

    def slow(run_id, **kw):
        time.sleep(0.3)
        return real(run_id, **kw)

    monkeypatch.setattr(service, "validate_orders", slow)
    rid = _req(q["preparer"])["run_id"]
    assert worker.run_once("w", now=T0)["status"] == "done" and repo.run_status(rid) == "pending_review"
    assert any(n.startswith("rebal-heartbeat-") for n in beats)


def test_schedule_transient_error_retries_every_5_minutes_and_logs_once(q, monkeypatch, caplog):
    """일시 오류(DB 잠김 등): 기록은 하루 한 번, 5분 뒤 다시 시도해 브리핑을 만든다 (1초마다 반복하지 않음)."""
    import logging

    from sqlalchemy.exc import OperationalError

    from rebal.jobs import service as jobs_service

    real = jobs_service.request_run
    calls = []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) <= 2:
            raise OperationalError("UPDATE jobs", {}, Exception("database is locked"))
        return real(*a, **kw)

    monkeypatch.setattr(jobs_service, "request_run", flaky)
    morning = datetime(2026, 12, 7, 7, 40, tzinfo=queue.KST)
    with caplog.at_level(logging.ERROR, logger="rebal.jobs"):
        for i in range(5):  # 같은 분 안에서 여러 번 불러도 시도는 한 번
            assert schedule.tick(morning + timedelta(seconds=i)) is None
        assert len(calls) == 1
        assert schedule.tick(morning + timedelta(minutes=4, seconds=59)) is None and len(calls) == 1
        assert schedule.tick(morning + timedelta(minutes=5)) is None and len(calls) == 2  # 5분 뒤 다시 (또 실패)
        made = schedule.tick(morning + timedelta(minutes=10))  # 그다음 5분 뒤 성공
    assert made and made["run_id"].startswith("20261207_BRIEF_") and len(calls) == 3
    assert len([r for r in caplog.records if "예약 브리핑 요청 실패" in r.getMessage()]) == 1
    assert schedule.tick(morning + timedelta(minutes=15)) is None  # 이미 만들었으면 다시 안 만듦


def test_schedule_permanent_error_stops_for_the_day(q, monkeypatch, caplog):
    """다시 해도 같은 결과인 오류(키 충돌 등): 그날은 중단, 기록 한 번. 다음 날은 다시 시도."""
    import logging

    from rebal.jobs import service as jobs_service

    calls = []

    def boom(*a, **kw):
        calls.append(1)
        raise jobs_service.IdempotencyMismatch("테스트용 실패")

    monkeypatch.setattr(jobs_service, "request_run", boom)
    morning = datetime(2026, 12, 7, 7, 40, tzinfo=queue.KST)
    with caplog.at_level(logging.ERROR, logger="rebal.jobs"):
        for minutes in (0, 5, 30, 120):
            assert schedule.tick(morning + timedelta(minutes=minutes)) is None
    assert len(calls) == 1
    assert len([r for r in caplog.records if "예약 브리핑 요청 실패" in r.getMessage()]) == 1
    monkeypatch.setattr(jobs_service, "request_run", lambda *a, **kw: ({"run_id": "x"}, True))
    assert schedule.tick(morning + timedelta(days=1)) == {"run_id": "x"}  # 다음 날은 다시 시도


def test_schedule_uses_system_key_not_user_key(q):
    morning = datetime(2026, 12, 7, 7, 40, tzinfo=queue.KST)
    made = schedule.tick(morning)
    assert _job(made["run_id"])["idempotency_key"] == "sys:morning-brief:2026-12-07"
    body, _ = request_run(q["preparer"], "rebalancing", {"fund_id": "FUND-A"}, "morning-brief:2026-12-07", at=T0)
    assert _job(body["run_id"])["idempotency_key"] == "obo:0:morning-brief:2026-12-07"
    with pytest.raises(ValueError):
        request_run(q["preparer"], "rebalancing", {"fund_id": "FUND-A"}, at=T0, system_key="morning-brief:x")


def test_scheduled_briefing_has_no_unattributed_warning(q, monkeypatch):
    """예약 실행이 만든 아침 브리핑에는 '누가 시켰는지 기록 없음' 경고를 띄우지 않는다 (사람이 시킨 일이 아님)."""
    import yaml
    from test_disclosure import fixture_client

    from rebal.core import approval, paths
    from rebal.disclosure import service as disclosure

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")
    fc = fixture_client()
    monkeypatch.setattr(disclosure, "live_client", lambda: fc)
    monkeypatch.setattr(schedule, "LOOKBACK_DAYS", 3)
    made = schedule.tick(datetime(2026, 12, 7, 7, 40, tzinfo=queue.KST))
    while worker.run_once("w", now=T0):
        pass
    assert repo.run_status(made["run_id"]) == "pending_review"
    assert approval.read(made["run_id"])["unattributed_service"] is False


def test_backfill_skips_files_changed_after_approval_pin(q, monkeypatch):
    """backfill-artifacts: 결재 기록에 해시가 고정된 파일은 해시가 같을 때만 올린다."""
    from rebal.core import runs
    from rebal.db.__main__ import backfill_artifacts

    rid = _req(q["preparer"])["run_id"]
    with monkeypatch.context() as m:  # undo() 는 home 의 REBAL_HOME 까지 되돌리므로 쓰지 않는다
        m.setattr(runs, "register_artifact", lambda *a, **kw: None)  # F3 이전 run 처럼: 목록에 안 올림
        assert worker.run_once("w", now=T0)["status"] == "done"
    assert repo.list_artifacts(rid) == []
    sheet = runs.run_dir(rid) / "order_sheet.xlsx"
    sheet.write_bytes(sheet.read_bytes() + b"changed")  # 결재 요청 뒤 파일이 바뀜
    out = backfill_artifacts()
    names = {a["name"] for a in repo.list_artifacts(rid)}
    assert "order_sheet.xlsx" not in names and "order_email.eml" in names
    assert {"run_id": rid, "file": "order_sheet.xlsx", "reason": "결재 때 해시와 다름"} in out["skipped"]


# ---------------- F4: 폐기한 토큰으로 넣어 둔 작업 ----------------

def test_job_from_revoked_token_is_refused(q):
    """토큰으로 넣은 작업에는 토큰 번호가 남고(jobs.token_id), 실행 전에 토큰이 폐기됐으면 워커가 거절한다."""
    from rebal.auth import accounts

    raw = accounts.issue_token("agent", "prep@test.local", "곧 폐기")
    p = accounts.token_principal(raw)
    assert p.token_id is not None and p.on_behalf_of_id == q["preparer"].user_id
    body, _ = request_run(p, "rebalancing", {"fund_id": "FUND-B"}, at=T0)
    assert _job(body["run_id"])["token_id"] == p.token_id

    accounts.revoke_token(p.token_id)
    r = worker.run_once("w", now=T0)
    assert r["run_id"] == body["run_id"] and r["status"] == "refused" and "토큰 폐기" in r["error"]
    assert repo.run_status(body["run_id"]) == "refused"
    assert {s["status"] for s in repo.list_steps(body["run_id"])} == {"skipped"}


def test_human_request_has_no_token_id(q):
    body, _ = request_run(q["preparer"], "rebalancing", {"fund_id": "FUND-B"}, at=T0)
    assert _job(body["run_id"])["token_id"] is None
    assert worker.run_once("w", now=T0)["status"] == "done"


def test_token_revoked_mid_run_stops_at_next_step(q, monkeypatch):
    """단계 도중 토큰이 폐기되면 다음 단계에서 멈춘다 (끝난 단계 결과는 그대로, 초안은 만들지 않음)."""
    from rebal.auth import accounts
    from rebal.core import approval
    from rebal.rebalancing import service

    raw = accounts.issue_token("agent", "prep@test.local", "도중 폐기")
    p = accounts.token_principal(raw)
    body, _ = request_run(p, "rebalancing", {"fund_id": "FUND-B"}, at=T0)
    real = service.check_compliance

    def then_revoke(run_id, **kw):
        out = real(run_id, **kw)
        accounts.revoke_token(p.token_id)
        return out

    monkeypatch.setattr(service, "check_compliance", then_revoke)
    r = worker.run_once("w", now=T0)
    assert r["status"] == "refused" and "토큰 폐기" in r["error"]
    steps = {s["step"]: s for s in repo.list_steps(body["run_id"])}
    assert steps["computed"]["status"] == "done" and steps["compliance"]["status"] == "done"
    assert steps["validation"]["status"] == "refused" and "토큰 폐기" in steps["validation"]["error"]
    assert steps["order_sheet"]["status"] == "skipped" and steps["email_draft"]["status"] == "skipped"
    assert approval.read(body["run_id"]) is None and repo.run_status(body["run_id"]) == "refused"



def test_last_step_drafting_keeps_run_running_until_job_finishes(q, monkeypatch):
    """마지막 단계가 결재 초안을 만든 순간에도 run 은 '실행 중'. 작업이 끝나야(단계 '끝남' 뒤) 결재 대기가 된다.
    진행 알림용 한 시점 읽기(run_progress)도 그 사이에 '결재 대기 + 실행 중 단계' 조합을 내지 않는다."""
    from rebal.jobs import pipeline

    seen = {}
    steps = list(pipeline.STEPS["rebalancing"])
    name, fn = steps[-1]

    def last(job):
        out = fn(job)
        seen["approval"] = repo.get_approval(job["run_id"])["status"]
        seen["status"] = repo.run_status(job["run_id"])
        seen["progress"] = repo.run_progress(job["run_id"])
        return out

    steps[-1] = (name, last)
    monkeypatch.setitem(pipeline.STEPS, "rebalancing", steps)
    rid = _req(q["preparer"], "FUND-A")["run_id"]
    assert worker.run_once("w")["status"] == "done"
    assert seen["approval"] == "pending_review" and seen["status"] == "running"
    p_steps, p_status = seen["progress"]
    assert p_status == "running" and [s["status"] for s in p_steps][-1] == "running"
    assert repo.run_status(rid) == "pending_review"
    steps_after, status_after = repo.run_progress(rid)
    assert status_after == "pending_review" and all(s["status"] == "done" for s in steps_after)
