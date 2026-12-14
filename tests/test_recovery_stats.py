# ruff: noqa: F811 — test_api_v1 의 api fixture 를 가져와 시험 인자로 쓴다
"""복구 지표 (설계 15-2): 결과·원인별 수, 자동 재시도, 다시 실행과 복구 소요 시간."""

from __future__ import annotations

from datetime import timedelta

import httpx
from test_api_v1 import V1, api, drain, make_run, post, problem  # noqa: F401

from rebal.jobs import metrics, queue, worker


def _boom(m, exc):
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise exc

    m.setattr(service, "compute_rebalance", boom)


def test_stats_count_outcomes_retries_and_rerun_recovery(api, monkeypatch):
    prep = api("prep@test.local")
    make_run(prep)            # 정상 (시험은 문장 생성이 꺼져 있어 info)
    make_run(prep, "FUND-C")  # 한도 위반
    drain()
    # 자동 재시도 1번 뒤 성공
    make_run(prep)
    with monkeypatch.context() as m:
        _boom(m, httpx.ConnectError("끊김"))
        drain()
    worker.run_once("w", now=queue.now() + timedelta(minutes=5))
    # 처리 중 오류로 실패 → 다시 실행으로 복구
    failed = make_run(prep)
    with monkeypatch.context() as m:
        _boom(m, ValueError("x"))
        drain()
    assert post(prep, f"/runs/{failed}/rerun").status_code == 201
    drain()

    s = metrics.recovery_stats()
    assert s["n_runs"] == 5
    assert s["outcomes"]["refused"] == 1 and s["outcomes"]["failed"] == 1
    assert s["outcomes"]["info"] == 3  # ok·retried·new: 문서까지 감 (문장 생성 꺼짐 안내)
    assert s["causes"] == {"business_rule": 1, "internal": 1}
    assert s["auto_retry"] == {"runs": 1, "recovered": 1, "exhausted": 0}
    assert s["reruns"]["count"] == 1 and s["reruns"]["succeeded"] == 1 and s["reruns"]["recovered_chains"] == 1
    assert s["reruns"]["recovery_minutes_median"] is not None and s["reruns"]["recovery_minutes_median"] >= 0
    assert s["not_measured"]


def test_stats_api_for_viewers_and_period_filter(api):
    prep, viewer = api("prep@test.local"), api("view@test.local")
    make_run(prep)
    drain()
    r = viewer.get(f"{V1}/recovery-stats")
    assert r.status_code == 200 and r.json()["n_runs"] == 1
    assert viewer.get(f"{V1}/recovery-stats?since=2000-01-01&until=2000-01-31").json()["n_runs"] == 0
    problem(viewer.get(f"{V1}/recovery-stats?since=2026-12-10&until=2026-12-01"), 422)
    problem(api().get(f"{V1}/recovery-stats"), 401)
