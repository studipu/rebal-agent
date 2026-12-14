# ruff: noqa: F811 — test_api_v1 의 api fixture 를 가져와 시험 인자로 쓴다
"""다시 실행 (설계 15-2 2단계).

완료 기준: 원 실행과 복구 실행의 관계·행위자를 추적할 수 있다. 중복·권한 없는 요청을 막는다.
업무 규칙 거절은 다시 실행으로 우회하지 않는다. 원 실행의 기록·산출물·결재 기록은 바뀌지 않는다.
"""

from __future__ import annotations

import threading

from test_api_v1 import V1, api, drain, make_run, post, problem  # noqa: F401

from rebal.db import repo


def _fail_once(monkeypatch):
    """첫 실행의 계산 단계를 처리 중 오류로 실패시킨다 (다시 시도하지 않는 오류)."""
    from rebal.rebalancing import service

    real = service.compute_rebalance
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일시적인 데이터 문제")
        return real(*a, **k)

    monkeypatch.setattr(service, "compute_rebalance", flaky)


def _snapshot(rid):
    return repo.get_run(rid), repo.list_steps(rid), repo.list_artifacts(rid)


def test_failed_run_reruns_as_new_linked_run(api, monkeypatch):
    _fail_once(monkeypatch)
    prep, appr = api("prep@test.local"), api("appr@test.local")
    rid = make_run(prep)
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "failed" and d["recovery"]["rerunnable"] and d["rerun"] is None
    before = _snapshot(rid)

    r = post(appr, f"/runs/{rid}/rerun", **{"Idempotency-Key": "k1"})  # 다른 사람(승인자)도 실행 권한이 있으면 가능
    assert r.status_code == 201, r.text
    new = r.json()["run_id"]
    assert new != rid
    # 같은 키로 다시 보내면 같은 응답 (두 번 눌러도 한 번)
    again = post(appr, f"/runs/{rid}/rerun", **{"Idempotency-Key": "k1"})
    assert again.status_code == 201 and again.json()["run_id"] == new and again.headers["Idempotent-Replayed"] == "true"
    # 다른 키로 또 누르면 이미 다시 실행했다고 거절하고 그 run 을 알려 준다
    r2 = post(prep, f"/runs/{rid}/rerun", **{"Idempotency-Key": "k2"})
    problem(r2, 409)
    assert r2.json()["existing_run_id"] == new

    drain()
    nd = appr.get(f"{V1}/runs/{new}").json()
    assert nd["status"] == "pending_review" and nd["rerun_of"] == rid
    assert nd["run"]["meta"]["fund_id"] == "FUND-B" and nd["run"]["asof"] == d["run"]["asof"]  # 같은 입력
    assert nd["created_by"]["name"] == "승인자"  # 누른 사람의 요청으로 기록
    # 누른 승인자는 새 run 의 작성 참여자라 결재할 수 없다 (4-eyes)
    assert nd["can_decide"]["allowed"] is False
    od = prep.get(f"{V1}/runs/{rid}").json()
    assert od["rerun"] == new and od["recovery"]["rerunnable"]
    assert _snapshot(rid)[1:] == before[1:] and _snapshot(rid)[0]["status"] == "failed"  # 원 run 은 그대로
    assert any(a["tool"] == "rerun_run" for a in od["audit"])


def test_business_rule_refusal_cannot_be_rerun(api):
    prep = api("prep@test.local")
    rid = make_run(prep, "FUND-C")
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["recovery"]["rerunnable"] is False and "우회할 수 없습니다" in d["recovery"]["rerun_note"]
    r = post(prep, f"/runs/{rid}/rerun")
    problem(r, 409)
    assert "우회할 수 없습니다" in r.json()["detail"] and repo.rerun_child(rid) is None


def test_cannot_rerun_successful_waiting_or_active_runs(api, monkeypatch):
    import httpx

    prep = api("prep@test.local")
    ok = make_run(prep)
    problem(post(prep, f"/runs/{ok}/rerun"), 409)  # 아직 실행 전(대기)
    drain()
    problem(post(prep, f"/runs/{ok}/rerun"), 409)  # 결재 대기 (성공)
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise httpx.ConnectError("끊김")

    rid = make_run(prep)
    with monkeypatch.context() as m:
        m.setattr(service, "compute_rebalance", boom)
        drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["recovery"]["state"] == "retry_wait" and d["recovery"]["rerunnable"] is False
    r = post(prep, f"/runs/{rid}/rerun")
    problem(r, 409)
    assert "이어서" in r.json()["detail"]


def test_viewer_cannot_rerun_and_missing_run_is_404(api, monkeypatch):
    _fail_once(monkeypatch)
    prep, viewer = api("prep@test.local"), api("view@test.local")
    rid = make_run(prep)
    drain()
    problem(post(viewer, f"/runs/{rid}/rerun"), 403)
    assert repo.rerun_child(rid) is None
    problem(post(prep, "/runs/20261210_FUND-B_99/rerun"), 404)
    anon = api()
    problem(post(anon, f"/runs/{rid}/rerun"), 401)


def test_concurrent_reruns_make_only_one_new_run(api, monkeypatch):
    _fail_once(monkeypatch)
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    from rebal.auth import accounts
    from rebal.jobs import service

    p = accounts.principal_of(repo.get_user(repo.get_run(rid)["created_by_id"]), None)
    results, start = [], threading.Barrier(4)

    def go(i):
        start.wait()
        try:
            results.append(service.rerun_run(p, rid, f"key-{i}")[0]["run_id"])
        except service.RerunRefused as e:
            results.append(("refused", e.existing))

    ts = [threading.Thread(target=go, args=(i,)) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    made = [r for r in results if isinstance(r, str)]
    assert len(made) == 1, results
    assert repo.rerun_child(rid) == made[0]


def test_rerun_of_rerun_continues_the_chain(api, monkeypatch):
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise ValueError("계속 실패")

    prep = api("prep@test.local")
    with monkeypatch.context() as m:
        m.setattr(service, "compute_rebalance", boom)
        rid = make_run(prep)
        drain()
        r1 = post(prep, f"/runs/{rid}/rerun").json()["run_id"]
        drain()
    assert prep.get(f"{V1}/runs/{r1}").json()["status"] == "failed"
    r2 = post(prep, f"/runs/{r1}/rerun")
    assert r2.status_code == 201
    drain()
    d = prep.get(f"{V1}/runs/{r2.json()['run_id']}").json()
    assert d["rerun_of"] == r1 and d["status"] == "pending_review"


def test_disclosure_failed_on_dart_key_reruns_after_fix(api, monkeypatch):
    """DART 키 문제로 실패 → 키를 고친 뒤 다시 실행하면 같은 기준일로 새로 수집한다.
    실패한 run 은 '이미 본 공시'를 남기지 않으므로 새 run 에서 공시가 빠지지 않는다."""
    from test_disclosure import fixture_client

    from rebal.core import paths
    from rebal.disclosure import dart

    (paths.config_dir() / "watchlist.yaml").write_text(
        "companies:\n  - stock_code: '111110'\n    name: 테스트전자\n", encoding="utf-8")
    monkeypatch.setenv("DART_API_KEY", "test-only")

    class BadKey:
        def __init__(self, *a, **kw):
            pass

        def __getattr__(self, name):
            def fail(*a, **kw):
                raise dart.DartError("010", "등록되지 않은 키")
            return fail

    prep = api("prep@test.local")
    with monkeypatch.context() as m:
        m.setattr(dart, "DartClient", BadKey)
        rid = post(prep, "/runs", {"kind": "disclosure", "asof": "2026-12-07", "defer_review": True}).json()["run_id"]
        drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "failed" and d["recovery"]["cause"] == "external_auth" and d["recovery"]["rerunnable"]
    monkeypatch.setattr(dart, "DartClient", lambda *a, **kw: fixture_client())
    new = post(prep, f"/runs/{rid}/rerun").json()["run_id"]
    drain()
    nd = prep.get(f"{V1}/runs/{new}").json()
    assert nd["status"] == "draft" and nd["rerun_of"] == rid and nd["run"]["asof"] == "2026-12-07"
    assert nd["disclosure"]["items"], "새 run 에서 공시가 빠지면 안 된다"


def test_fund_disclosure_rerun_keeps_frozen_snapshot_and_seen_records(api, monkeypatch):
    """리뷰 지적: 다시 실행이 보유 스냅숏을 잃으면 관심 종목 브리핑이 되어 '이미 본 공시'를 남긴다."""
    import yaml
    from test_disclosure_review import setup_funds

    from rebal.core import paths
    from rebal.disclosure import dart
    from rebal.disclosure import service as ds

    setup_funds(monkeypatch)
    prep = api("prep@test.local")

    def bad_key():
        raise dart.DartError("010", "등록되지 않은 키")

    with monkeypatch.context() as m:
        m.setattr(ds, "live_client", bad_key)
        rid = post(prep, "/runs", {"kind": "disclosure", "fund_id": "TEST-A", "asof": "2026-12-07"}).json()["run_id"]
        drain()
    od = prep.get(f"{V1}/runs/{rid}").json()
    assert od["status"] == "failed" and od["recovery"]["rerunnable"]
    # 그 사이 보유 내역 설정이 바뀌어도, 다시 실행은 원 run 이 얼려 둔 스냅숏을 쓴다
    cfg = paths.config_dir() / "disclosure_funds.yaml"
    funds = yaml.safe_load(cfg.read_text())
    funds["funds"][0]["positions"][0]["quantity"] = 999
    cfg.write_text(yaml.safe_dump(funds))
    seen_before = ds.load_seen()
    new = post(prep, f"/runs/{rid}/rerun").json()["run_id"]
    drain()
    nd = prep.get(f"{V1}/runs/{new}").json()
    assert nd["status"] == "draft" and nd["disclosure"]["fund"] == od["disclosure"]["fund"]
    assert nd["disclosure"]["fund"]["positions"][0]["quantity"] == 10
    assert nd["disclosure"]["items"]
    assert ds.load_seen() == seen_before  # 펀드 브리핑은 관심 종목의 '이미 본 공시'를 바꾸지 않는다


def test_rebalancing_rerun_fixes_the_original_asof(api, monkeypatch):
    from rebal.jobs import queue

    _fail_once(monkeypatch)
    prep = api("prep@test.local")
    rid = make_run(prep)  # 기준일 없이 요청 (그때의 최신 데이터)
    drain()
    new = post(prep, f"/runs/{rid}/rerun").json()["run_id"]
    assert queue.latest_for_run(new)["payload"]["params"]["asof"] == repo.get_run(rid)["asof"]


def test_reusing_the_original_request_key_is_refused(api, monkeypatch):
    _fail_once(monkeypatch)
    prep = api("prep@test.local")
    r = post(prep, "/runs", {"kind": "rebalancing", "fund_id": "FUND-B", "asof": "2026-12-10"}, **{"Idempotency-Key": "same"})
    rid = r.json()["run_id"]
    drain()
    r2 = post(prep, f"/runs/{rid}/rerun", **{"Idempotency-Key": "same"})
    problem(r2, 409)
    assert "다른 요청에 이미 쓰였습니다" in r2.json()["detail"] and repo.rerun_child(rid) is None


def test_permission_is_checked_before_state(api):
    prep, viewer = api("prep@test.local"), api("view@test.local")
    rid = make_run(prep)
    drain()  # 성공한 run: 상태로는 409 지만, 실행 권한이 없으면 먼저 403
    problem(post(viewer, f"/runs/{rid}/rerun"), 403)


def test_rerun_record_does_not_make_presser_a_participant_of_original(api, monkeypatch):
    from rebal.core import approval

    _fail_once(monkeypatch)
    prep, appr = api("prep@test.local"), api("appr@test.local")
    rid = make_run(prep)
    drain()
    post(appr, f"/runs/{rid}/rerun")
    appr_id = repo.get_run(repo.rerun_child(rid))["created_by_id"]
    assert appr_id not in (approval.read(rid) or {}).get("participant_ids", [])
