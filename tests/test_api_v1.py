"""API v1 (/api/v1, F3). 오류 형식(problem+json), 목록 커서, 진행 알림(SSE), 산출 파일 제한, 토큰 관리.

업무 흐름 전체(요청 → 워커 → 결재 → 내보내기)는 QA 시나리오(tests/scenarios)가 사용자처럼 확인한다.
여기는 API 의 약속(모양·상태 코드·제한)을 하나씩 확인한다.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from rebal.db import repo
from rebal.jobs import worker

BASE = "http://127.0.0.1:8765"
V1 = "/api/v1"
PROBLEM = "application/problem+json"


@pytest.fixture
def api(home):
    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    set_process_principal(None)  # 웹 서버·워커에는 프로세스 기본 주체가 없다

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


def post(c, path, body=None, **headers):
    if c.csrf:
        headers.setdefault("X-CSRF-Token", c.csrf)
    return c.post(V1 + path, json=body if body is not None else {}, headers=headers)


def problem(r, status):
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith(PROBLEM)
    body = r.json()
    assert {"type", "title", "status", "detail"} <= set(body) and body["status"] == status
    return body


def drain():
    while worker.run_once("test-worker"):
        pass


def make_run(c, fund="FUND-B") -> str:
    r = post(c, "/runs", {"kind": "rebalancing", "fund_id": fund})
    assert r.status_code == 201, r.text
    return r.json()["run_id"]


# ---------------- 오류 형식 ----------------

def test_problem_json_shapes(api):
    anon = api()
    problem(anon.get(f"{V1}/runs"), 401)
    prep = api("prep@test.local")
    assert problem(prep.get(f"{V1}/runs/20261210_FUND-B_99"), 404)["type"] == "/problems/not-found"
    body = problem(post(prep, "/runs", {"kind": "rebalancing"}), 422)  # 펀드 없음
    assert "펀드" in body["detail"]
    body = problem(post(prep, "/runs", {"kind": "nope"}), 422)  # 모르는 종류 (요청 모양 검사)
    assert body["errors"]
    problem(post(api("view@test.local"), "/runs", {"kind": "rebalancing", "fund_id": "FUND-A"}), 403)
    problem(post(prep, "/runs", {"kind": "rebalancing", "fund_id": "FUND-A"}, **{"X-CSRF-Token": "x"}), 403)


def test_problem_json_only_under_v1(api):
    """problem+json 은 /api/v1 아래에만. 그 밖(화면 파일 등)은 FastAPI 기본 모양."""
    r = api().get("/no-such-page.js")
    assert r.status_code == 404 and not r.headers["content-type"].startswith(PROBLEM)
    problem(api().get(f"{V1}/no-such-path"), 404)


def test_four_eyes_is_409_with_type(api):
    a = api("appr@test.local")
    rid = make_run(a)
    drain()
    body = problem(post(a, f"/runs/{rid}/approval", {"decision": "approve"}), 409)
    assert body["type"] == "/problems/four-eyes"
    problem(post(a, f"/runs/{rid}/approval", {"decision": "maybe"}), 422)


def test_openapi_has_response_models(api):
    spec = api().get(f"{V1}/openapi.json").json()
    assert "/api/v1/runs/{run_id}" in spec["paths"] and "/api/runs" not in spec["paths"]  # 옛 주소는 문서에 없음
    names = set(spec["components"]["schemas"])
    assert {"RunDetail", "RunPage", "RunAccepted", "StepOut", "ProblemOut", "TokenCreated"} <= names


# ---------------- 실행 요청·목록 ----------------

def test_request_returns_201_and_replays_with_same_key(api):
    prep = api("prep@test.local")
    r1 = post(prep, "/runs", {"kind": "rebalancing", "fund_id": "FUND-B"}, **{"Idempotency-Key": "k"})
    assert r1.status_code == 201
    body = r1.json()
    assert body["status"] == "queued" and body["events_url"] == f"/api/v1/runs/{body['run_id']}/events"
    r2 = post(prep, "/runs", {"kind": "rebalancing", "fund_id": "FUND-B"}, **{"Idempotency-Key": "k"})
    assert r2.status_code == 201 and r2.json() == body and r2.headers["Idempotent-Replayed"] == "true"
    problem(post(prep, "/runs", {"kind": "rebalancing", "fund_id": "FUND-A"}, **{"Idempotency-Key": "k"}), 422)


def test_disclosure_request_accepts_asof_or_date(api):
    prep = api("prep@test.local")
    r = post(prep, "/runs", {"kind": "disclosure", "date": "2026-12-07", "lookback_days": 2})
    assert r.status_code == 201 and r.json()["run_id"].startswith("20261207_BRIEF_")
    r = post(prep, "/runs", {"kind": "disclosure", "asof": "2026-12-08"})
    assert r.json()["run_id"].startswith("20261208_BRIEF_")
    problem(post(prep, "/runs", {"kind": "disclosure", "lookback_days": 0}), 422)


def test_list_filters_and_cursor(api):
    prep = api("prep@test.local")
    rids = [make_run(prep, f) for f in ("FUND-A", "FUND-B", "FUND-C")]
    page = prep.get(f"{V1}/runs", params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = prep.get(f"{V1}/runs", params={"limit": 2, "cursor": page["next_cursor"]}).json()
    assert rest["next_cursor"] is None
    assert sorted(i["run_id"] for i in page["items"] + rest["items"]) == sorted(rids)
    assert [i["status"] for i in page["items"]] == ["queued", "queued"]
    drain()
    refused = prep.get(f"{V1}/runs", params={"status": "refused"}).json()["items"]
    assert [i["run_id"] for i in refused] == [rids[2]]
    assert prep.get(f"{V1}/runs", params={"kind": "disclosure"}).json()["items"] == []
    problem(prep.get(f"{V1}/runs", params={"status": "weird"}), 422)
    problem(prep.get(f"{V1}/runs", params={"cursor": "not-a-cursor"}), 422)


def test_detail_has_everything_screen_needs(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "queued" and d["job"]["status"] == "queued" and d["job"]["max_attempts"] == 3
    assert [s["step"] for s in d["steps"]] == ["computed", "compliance", "validation", "order_sheet", "email_draft"]
    assert all(s["status"] == "pending" and s["name"] == s["step"] for s in d["steps"])
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "pending_review" and d["run"]["status"] == "pending_review"
    assert d["steps"][0]["result"]["n_orders"] > 0 and "orders" not in d["steps"][0]["result"]
    assert d["rebalancing"]["orders"] and d["rebalancing"]["compliance"]["passed"] is True
    assert d["document"]["kind"] == "order_email" and d["document"]["text"]
    assert d["approval"]["requested_by"]["name"] == "작성자" and d["created_by"]["name"] == "작성자"
    assert {a["name"] for a in d["artifacts"]} >= {"orders.csv", "order_sheet.xlsx", "order_email.eml"}
    assert any(r["tool"] == "request_run" for r in d["audit"])


def test_fund_c_refused_step_shows_reason(api):
    prep = api("prep@test.local")
    rid = make_run(prep, "FUND-C")
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    steps = {s["step"]: s for s in d["steps"]}
    assert d["status"] == "refused" and d["job"]["status"] == "refused" and d["job"]["attempts"] == 1
    assert steps["compliance"]["status"] == "refused" and "C1" in steps["compliance"]["error"]
    assert steps["order_sheet"]["status"] == "skipped" and steps["email_draft"]["status"] == "skipped"


# ---------------- 진행 알림 (SSE) ----------------

def read_events(c, rid) -> list[tuple[str, dict]]:
    out = []
    with c.stream("GET", f"{V1}/runs/{rid}/events") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        name = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                out.append((name, json.loads(line[5:])))
    return out


def test_sse_sends_full_state_then_done(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    ev = read_events(prep, rid)
    names = [n for n, _ in ev]
    assert names == ["step"] * 5 + ["run", "done"]
    assert [d["step"] for n, d in ev if n == "step"] == ["computed", "compliance", "validation", "order_sheet",
                                                         "email_draft"]
    assert ev[-1][1] == {"run_id": rid, "status": "pending_review"}


def test_sse_resends_latest_steps_right_before_done(api, monkeypatch):
    """닫기 직전에 단계 목록을 한 번 더 읽어, 그 사이 바뀐 단계를 done 보다 먼저 보낸다 (F7).
    첫 읽기가 '마지막 단계 실행 중'이었어도 화면이 받는 마지막 단계 상태는 '끝남'이어야 한다."""
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    real = repo.run_progress
    calls = {"n": 0}

    def stale_first(run_id):
        steps, status = real(run_id)
        calls["n"] += 1
        if calls["n"] == 1:  # 일부러 옛 모습: 마지막 단계만 아직 실행 중
            steps = [*steps[:-1], {**steps[-1], "status": "running", "finished_at": None}]
        return steps, status

    monkeypatch.setattr(repo, "run_progress", stale_first)
    ev = read_events(prep, rid)
    names = [n for n, _ in ev]
    assert names[-1] == "done" and calls["n"] == 2
    last = {}
    for n, d in ev:
        if n == "step":
            last[d["step"]] = d["status"]
    assert last["email_draft"] == "done"
    i_done = names.index("done")
    assert names[i_done - 1] == "step" and ev[i_done - 1][1]["step"] == "email_draft"  # done 바로 앞에 고친 단계


def test_sse_closes_after_max_wait_without_done(api, monkeypatch):
    """끝나지 않은 run 은 최대 시간이 지나면 연결을 닫는다 (done 없이 → 브라우저가 다시 연결해 현재 상태를 받음)."""
    from rebal.api.routers import runs as runs_router

    monkeypatch.setattr(runs_router, "SSE_POLL_SECONDS", 0.01)
    monkeypatch.setattr(runs_router, "SSE_MAX_SECONDS", 0.05)
    monkeypatch.setattr(runs_router, "SSE_HEARTBEAT_SECONDS", 0.0)
    prep = api("prep@test.local")
    rid = make_run(prep)
    with prep.stream("GET", f"{V1}/runs/{rid}/events") as r:
        text = "".join(r.iter_text())
    assert "event: run" in text and '"queued"' in text and "event: done" not in text and ": ping" in text


def test_sse_requires_login_and_existing_run(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    assert api().get(f"{V1}/runs/{rid}/events").status_code == 401
    problem(prep.get(f"{V1}/runs/20261210_FUND-B_77/events"), 404)


# ---------------- 산출 파일 ----------------

def test_only_registered_artifacts_download(api):
    from rebal.core import runs

    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    r = prep.get(f"{V1}/runs/{rid}/artifacts/order_sheet.xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert f"{rid}_order_sheet.xlsx" in r.headers["content-disposition"]
    # 폴더에 있어도 등록되지 않은 파일(계산 중간 파일)은 못 가져감
    assert (runs.run_dir(rid) / "positions_before.csv").exists()
    problem(prep.get(f"{V1}/runs/{rid}/artifacts/positions_before.csv"), 404)
    problem(prep.get(f"{V1}/runs/{rid}/artifacts/..%2F..%2Fconfig%2Fconstraints.yaml"), 404)
    # 등록 뒤 파일이 바뀌면 내려주지 않는다
    (runs.run_dir(rid) / "orders.csv").write_text("changed", encoding="utf-8")
    assert problem(prep.get(f"{V1}/runs/{rid}/artifacts/orders.csv"), 409)["type"] == "/problems/artifact-changed"


# ---------------- 결재·내보내기 ----------------

def test_approval_and_export_via_v1(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    problem(post(prep, f"/runs/{rid}/export"), 409)
    problem(post(prep, f"/runs/{rid}/approval", {"decision": "approve"}), 403)  # 작성자는 결재 권한 없음
    r = post(api("appr@test.local"), f"/runs/{rid}/approval", {"decision": "approve", "comment": "확인"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["reviewer"] == "승인자"
    r = post(prep, f"/runs/{rid}/export")
    assert r.status_code == 200 and r.json() == {"run_id": rid, "exported": True, "file": f"{rid}.eml",
                                                  "reviewer": "승인자"}
    assert repo.run_status(rid) == "exported"


# ---------------- 조회 ----------------

def test_funds_status_audit_me(api):
    prep = api("prep@test.local")
    assert {f["fund_id"] for f in prep.get(f"{V1}/funds").json()["funds"]} == {"FUND-A", "FUND-B", "FUND-C"}
    assert set(prep.get(f"{V1}/status").json()) == {"dart_key", "llm", "model"}
    me = prep.get(f"{V1}/auth/me").json()
    assert me["via"] == "session" and "run:rebalancing" in me["user"]["permissions"] and "run" in me["user"]["permissions"]
    make_run(prep)
    drain()
    recs = prep.get(f"{V1}/audit", params={"date": "2026-12-10", "actor": "human-web"}).json()["records"]
    assert recs and all(r["actor"] == "human-web" for r in recs)
    assert prep.get(f"{V1}/audit", params={"date": "2026-12-10", "actor": "agent"}).json()["records"] == []


def test_logout_v1(api):
    prep = api("prep@test.local")
    assert post(prep, "/auth/logout").json() == {"ok": True}
    problem(prep.get(f"{V1}/auth/me"), 401)


# ---------------- 토큰 관리 (관리자만) ----------------

def _bearer(raw: str) -> TestClient:
    from rebal.web import app as webapp

    c = TestClient(webapp.app, base_url=BASE, headers={"Authorization": f"Bearer {raw}"})
    c.csrf = None
    return c


def test_token_issue_owner_is_always_me_and_raw_shown_once(api):
    """발급: 책임자는 발급자 본인 고정, 원문은 한 번만, 실행 기록에 이메일 없음."""
    prep = api("prep@test.local")
    r = post(prep, "/tokens", {"name": "내 에이전트"})
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["token"].startswith("rbl_") and made["owner"]["name"] == "작성자" and made["service"]["role"] == "agent"
    listed = prep.get(f"{V1}/tokens").json()
    assert [t["id"] for t in listed] == [made["id"]] and "token" not in listed[0]

    bot = _bearer(made["token"])
    me = bot.get(f"{V1}/auth/me").json()["user"]
    assert me["role"] == "agent"
    # 이 토큰으로 만든 초안은 발급자(작성자)가 시킨 것 → 그 사람은 결재 못 함 (4-eyes 는 test_web 에서도)
    rid = make_run(bot)
    drain()
    assert repo.get_approval(rid)["on_behalf_of_id"] == next(
        t["owner"]["id"] for t in listed)

    # 남을 책임자로 지정하거나 scheduler 를 달라는 요청은 모양부터 거절
    problem(post(prep, "/tokens", {"name": "x", "owner_email": "appr@test.local"}), 422)
    problem(post(prep, "/tokens", {"name": "x", "service": "scheduler"}), 422)
    problem(post(prep, "/tokens", {"name": ""}), 422)

    adm = api("admin@test.local")
    records = adm.get(f"{V1}/audit", params={"date": "2026-12-10"}).json()["records"]
    issued = [r for r in records if r["tool"] == "tokens.issue"]
    assert issued and "@" not in json.dumps(issued, ensure_ascii=False)
    assert issued[0]["inputs"]["owner_name"] == "작성자"


def test_token_issue_forbidden_for_admin_viewer_and_tokens(api):
    """관리자·열람자는 발급 403 (관리자가 토큰으로 실행 권한을 얻지 못하게). 토큰(프로그램)도 발급·조회 403."""
    problem(post(api("admin@test.local"), "/tokens", {"name": "x"}), 403)
    problem(post(api("view@test.local"), "/tokens", {"name": "x"}), 403)
    raw = post(api("appr@test.local"), "/tokens", {"name": "승인자 에이전트"}).json()["token"]
    bot = _bearer(raw)
    problem(post(bot, "/tokens", {"name": "y"}), 403)
    problem(bot.get(f"{V1}/tokens"), 403)
    assert api("view@test.local").get(f"{V1}/tokens").json() == []  # 열람자: 내 토큰 없음


def test_token_list_and_revoke_scope(api):
    """목록·폐기: 내가 책임자인 토큰만. 관리자는 전체."""
    prep, appr, adm = api("prep@test.local"), api("appr@test.local"), api("admin@test.local")
    t_prep = post(prep, "/tokens", {"name": "작성자 것"}).json()
    t_appr = post(appr, "/tokens", {"name": "승인자 것"}).json()
    assert [t["id"] for t in prep.get(f"{V1}/tokens").json()] == [t_prep["id"]]
    assert [t["id"] for t in appr.get(f"{V1}/tokens").json()] == [t_appr["id"]]
    assert {t["id"] for t in adm.get(f"{V1}/tokens").json()} == {t_prep["id"], t_appr["id"]}

    problem(prep.delete(f"{V1}/tokens/{t_appr['id']}", headers={"X-CSRF-Token": prep.csrf}), 403)
    assert prep.delete(f"{V1}/tokens/{t_prep['id']}", headers={"X-CSRF-Token": prep.csrf}).status_code == 204
    problem(_bearer(t_prep["token"]).get(f"{V1}/auth/me"), 401)
    assert adm.delete(f"{V1}/tokens/{t_appr['id']}", headers={"X-CSRF-Token": adm.csrf}).status_code == 204
    problem(_bearer(t_appr["token"]).get(f"{V1}/auth/me"), 401)
    problem(adm.delete(f"{V1}/tokens/999", headers={"X-CSRF-Token": adm.csrf}), 404)
    records = adm.get(f"{V1}/audit", params={"date": "2026-12-10"}).json()["records"]
    revoked = [r for r in records if r["tool"] == "tokens.revoke"]
    assert len(revoked) == 2 and "@" not in json.dumps(revoked, ensure_ascii=False)


def test_idempotency_key_is_scoped_by_token_owner(api):
    """같은 에이전트 서비스 계정이라도 책임자가 다른 토큰끼리는 같은 키가 섞이지 않는다."""
    a = _bearer(post(api("prep@test.local"), "/tokens", {"name": "작성자 에이전트"}).json()["token"])
    b = _bearer(post(api("appr@test.local"), "/tokens", {"name": "승인자 에이전트"}).json()["token"])
    body = {"kind": "rebalancing", "fund_id": "FUND-B"}
    ra = post(a, "/runs", body, **{"Idempotency-Key": "same"})
    rb = post(b, "/runs", body, **{"Idempotency-Key": "same"})
    assert ra.status_code == rb.status_code == 201 and ra.json()["run_id"] != rb.json()["run_id"]
    assert "Idempotent-Replayed" not in rb.headers
    again = post(a, "/runs", body, **{"Idempotency-Key": "same"})
    assert again.json()["run_id"] == ra.json()["run_id"] and again.headers["Idempotent-Replayed"] == "true"
    # 칸 길이(128)에 가까운 긴 키도 저장된다 (책임자 접두사를 붙이면 넘치므로 해시로)
    long_key = "k" * 128
    r1 = post(a, "/runs", body, **{"Idempotency-Key": long_key})
    r2 = post(a, "/runs", body, **{"Idempotency-Key": long_key})
    assert r1.status_code == 201 and r2.json()["run_id"] == r1.json()["run_id"]


def test_user_key_cannot_block_morning_brief(api):
    """사용자가 morning-brief:<오늘> 키로 먼저 요청해도 예약 브리핑은 따로 생긴다."""
    from datetime import datetime

    from rebal.jobs import queue, schedule

    prep = api("prep@test.local")
    r = post(prep, "/runs", {"kind": "disclosure", "date": "2026-12-07"}, **{"Idempotency-Key": "morning-brief:2026-12-07"})
    assert r.status_code == 201
    made = schedule.tick(datetime(2026, 12, 7, 7, 40, tzinfo=queue.KST))
    assert made and made["run_id"] != r.json()["run_id"]
    assert repo.get_run(made["run_id"])["created_by"]["role"] == "scheduler"


def test_scheduler_token_can_only_request_disclosure(api):
    from rebal.auth import accounts
    from rebal.web import app as webapp

    raw = accounts.issue_token("scheduler", "admin@test.local", "예약")
    c = TestClient(webapp.app, base_url=BASE, headers={"Authorization": f"Bearer {raw}"})
    c.csrf = None
    problem(post(c, "/runs", {"kind": "rebalancing", "fund_id": "FUND-A"}), 403)
    assert post(c, "/runs", {"kind": "disclosure", "date": "2026-12-07"}).status_code == 201


def test_sse_status_goes_queued_running_then_final(api, monkeypatch):
    """진행 알림을 먼저 열어 두면 run 상태가 queued → running → pending_review 순서로 온다.
    작업이 조회 간격보다 빨리 끝나도 running 을 건너뛰지 않는다."""
    import threading
    import time

    from rebal.api.routers import runs as runs_router

    monkeypatch.setattr(runs_router, "SSE_POLL_SECONDS", 0.05)
    prep = api("prep@test.local")
    rid = make_run(prep)

    def later():
        time.sleep(0.3)  # 알림 연결이 먼저 열리도록
        drain()

    t = threading.Thread(target=later, daemon=True)
    t.start()
    ev = read_events(prep, rid)
    t.join(10)
    statuses = [d["status"] for n, d in ev if n == "run"]
    assert statuses[0] == "queued" and statuses[1] == "running" and statuses[-1] == "pending_review"
    assert ev[-1][0] == "done"


def test_times_in_responses_carry_timezone(api):
    import re

    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    stamps = [d["run"]["created_at"], d["job"]["created_at"], d["job"]["run_after"], d["steps"][0]["started_at"],
              d["steps"][0]["finished_at"], d["artifacts"][0]["created_at"], d["audit"][0]["ts"]]
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+09:00", s) for s in stamps), stamps
    assert d["run"]["asof"] == "2026-12-10"  # 날짜만 있는 값은 그대로
    item = prep.get(f"{V1}/runs").json()["items"][0]
    assert item["created_at"].endswith("+09:00")


def test_run_status_is_running_while_worker_runs_steps(api, monkeypatch):
    """워커가 두 번째 단계(한도 점검)를 실행하는 도중 GET /runs/{id} 의 status 는 running.
    (단계 함수를 바꿔 끼워 그 순간의 상태를 읽는다. SSE 의 running 끼워 넣기에 기대지 않는 DB 상태 확인.)"""
    from rebal.rebalancing import service

    prep = api("prep@test.local")
    rid = make_run(prep)
    assert prep.get(f"{V1}/runs/{rid}").json()["status"] == "queued"
    seen = {}
    real = service.check_compliance

    def spy(run_id, **kw):
        body = prep.get(f"{V1}/runs/{run_id}").json()
        seen["status"] = body["status"]
        seen["steps"] = {s["name"]: s["status"] for s in body["steps"]}
        seen["db"] = repo.get_run(run_id)["status"]
        return real(run_id, **kw)

    monkeypatch.setattr(service, "check_compliance", spy)
    drain()
    assert seen["status"] == "running" and seen["db"] == "running", seen
    assert seen["steps"]["computed"] == "done" and seen["steps"]["compliance"] == "running", seen
    assert prep.get(f"{V1}/runs/{rid}").json()["status"] == "pending_review"


def test_briefing_preview_then_submit(api, monkeypatch):
    from test_disclosure import fixture_client

    from rebal.core import paths, runs
    from rebal.disclosure import dart

    (paths.config_dir() / "watchlist.yaml").write_text(
        "companies:\n  - stock_code: '111110'\n    name: 테스트전자\n", encoding="utf-8")
    monkeypatch.setenv("DART_API_KEY", "test-only")
    monkeypatch.setattr(dart, "DartClient", lambda *a, **kw: fixture_client())
    prep = api("prep@test.local")
    appr = api("appr@test.local")
    viewer = api("view@test.local")
    r = post(prep, "/runs", {"kind": "disclosure", "asof": "2026-12-07", "defer_review": True})
    rid = r.json()["run_id"]
    # 워커 실행 전에는 제출 불가
    problem(post(prep, f"/runs/{rid}/submit-review"), 409)
    worker.run_once("preview-test")
    detail = prep.get(f"{V1}/runs/{rid}").json()
    assert detail["status"] == "draft", detail
    assert detail["document"]["kind"] == "briefing"
    assert not detail["can_decide"]
    assert not prep.get(f"{V1}/runs?status=pending_review").json()["items"]
    problem(post(appr, f"/runs/{rid}/approval", {"decision": "approve"}), 409)
    problem(post(viewer, f"/runs/{rid}/submit-review"), 403)
    problem(post(appr, f"/runs/{rid}/submit-review"), 403)
    # 변경된 원문은 제출하지 않음
    file = runs.run_dir(rid) / "briefing.md"
    original = file.read_bytes()
    file.write_bytes(original + b"changed")
    problem(post(prep, f"/runs/{rid}/submit-review"), 409)
    file.write_bytes(original)
    for _ in range(2):
        r = post(prep, f"/runs/{rid}/submit-review")
        assert r.status_code == 200, r.text
    detail = prep.get(f"{V1}/runs/{rid}").json()
    assert detail["status"] == "pending_review"
    assert sum(e["event"] == "submitted" for e in detail["approval"]["history"]) == 1
    problem(post(prep, f"/runs/{rid}/approval", {"decision": "approve"}), 403)
    assert post(appr, f"/runs/{rid}/approval", {"decision": "approve"}).status_code == 200
    problem(post(prep, f"/runs/{rid}/submit-review"), 409)


def test_scheduled_briefing_submitter_cannot_approve(api, monkeypatch):
    """예약 실행 초안은 작성자·승인자 누구나 결재 대기로 올릴 수 있다. 올린 사람은 그 결재를 할 수 없다 (4-eyes)."""
    from test_disclosure import fixture_client

    from rebal.auth import accounts
    from rebal.core import paths
    from rebal.disclosure import dart
    from rebal.jobs.service import request_run

    (paths.config_dir() / "watchlist.yaml").write_text(
        "companies:\n  - stock_code: '111110'\n    name: 테스트전자\n", encoding="utf-8")
    monkeypatch.setenv("DART_API_KEY", "test-only")
    monkeypatch.setattr(dart, "DartClient", lambda *a, **kw: fixture_client())
    body, _ = request_run(accounts.system_principal("scheduler"), "disclosure",
                          {"asof": "2026-12-07", "defer_review": True})
    rid = body["run_id"]
    worker.run_once("sched-test")
    appr, appr2 = api("appr@test.local"), api("appr2@test.local")
    assert appr.get(f"{V1}/runs/{rid}").json()["status"] == "draft"
    assert post(appr, f"/runs/{rid}/submit-review").status_code == 200
    assert not appr.get(f"{V1}/runs/{rid}").json()["can_decide"]["allowed"]
    problem(post(appr, f"/runs/{rid}/approval", {"decision": "approve"}), 409)
    assert appr2.get(f"{V1}/runs/{rid}").json()["can_decide"]["allowed"]
    assert post(appr2, f"/runs/{rid}/approval", {"decision": "approve"}).status_code == 200
