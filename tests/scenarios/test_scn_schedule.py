# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-5: 아침 브리핑 예약 (docs/test_plan.md S40~S44).

평일 07:30~12:00(한국 시각) 사이 첫 확인 때 하루 한 번, '예약 실행(scheduler)' 계정으로 공시 브리핑 작업을 만든다.
(워커가 07:30 에 꺼져 있었어도 오전 중에 켜지면 그날 브리핑을 만든다.)
2026-12-07 은 월요일, 12-12 는 토요일, 12-13 은 일요일.
"""

from datetime import datetime

from scn_kit import *


def kst(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=KST)


def disclosure_runs(c) -> list[dict]:
    return [r for r in all_runs(c) if r["kind"] == "disclosure"]


def test_s40_평일_0730에_예약이_돌면_브리핑_작업이_하나_생기고_예약_계정으로_기록된다(login, fake_dart, clock):
    v = login("view@test.local")
    made = schedule_tick(kst(2026, 12, 7, 7, 30))
    assert made is not None and made["status"] == QUEUED
    runs = disclosure_runs(v)
    assert [r["run_id"] for r in runs] == [made["run_id"]]
    rid = made["run_id"]
    d = detail(v, rid)
    assert d["run"]["asof"] == "2026-12-07"
    assert d["created_by"]["role"] == "scheduler" and d["created_by"]["is_service"] is True
    assert users_for(rid, "request_run", asof="2026-12-07") == {"예약 실행"}

    drain(clock)
    d = detail(v, rid)
    assert d["status"] == "draft"
    assert users_for(rid, "fetch_disclosures", asof="2026-12-07") == {"예약 실행"}  # 워커도 예약 계정 이름으로
    assert post(login("prep@test.local"), f"{API}/runs/{rid}/submit-review").status_code == 200
    # 공식 배포를 요청한 작성자와 다른 사람이 결재한다
    assert decide(login("appr@test.local"), rid).status_code == 200


def test_s41_같은_날_두_번째_예약_호출에는_새로_만들지_않는다(login, fake_dart):
    assert schedule_tick(kst(2026, 12, 7, 7, 30)) is not None
    assert schedule_tick(kst(2026, 12, 7, 7, 31)) is None
    assert schedule_tick(kst(2026, 12, 7, 8, 0)) is None
    assert len(disclosure_runs(login("view@test.local"))) == 1
    # 다음 평일에는 다시 하나
    assert schedule_tick(kst(2026, 12, 8, 7, 30)) is not None
    assert len(disclosure_runs(login("view@test.local"))) == 2


def test_s42_주말에는_예약_브리핑을_만들지_않는다(login, fake_dart):
    assert schedule_tick(kst(2026, 12, 12, 7, 30)) is None  # 토
    assert schedule_tick(kst(2026, 12, 13, 9, 0)) is None  # 일
    assert disclosure_runs(login("view@test.local")) == []


def test_s43_0730_전에는_만들지_않는다(login, fake_dart):
    assert schedule_tick(kst(2026, 12, 7, 7, 29)) is None
    assert disclosure_runs(login("view@test.local")) == []


def test_s44_워커가_늦게_켜져도_정오_전이면_만들고_정오부터는_만들지_않는다(login, fake_dart):
    assert schedule_tick(kst(2026, 12, 7, 12, 0)) is None  # 월 12:00 — 이미 늦음
    made = schedule_tick(kst(2026, 12, 8, 11, 59))  # 화 11:59 — 그날 첫 확인
    assert made is not None
    assert [r["run_id"] for r in disclosure_runs(login("view@test.local"))] == [made["run_id"]]


def test_s45_사용자가_예약과_같은_이름의_요청키를_먼저_써도_예약_브리핑은_만들어진다(login, fake_dart, clock):
    """예약의 중복 방지 키(sys:morning-brief:<날짜>)는 사람의 요청키와 따로 관리된다.
    작성자가 morning-brief:2026-12-07 이라는 키로 먼저 요청해도 예약이 막히거나 작성자의 run 을 가져가면 안 된다."""
    prep = login("prep@test.local")
    # 작성자의 요청은 다른 기준일(공시 없음)로 — 예약 브리핑이 볼 새 공시를 먼저 가져가지 않도록
    mine = request_disclosure(prep, date="2026-11-30", lookback_days=1, key="morning-brief:2026-12-07")
    assert mine.status_code == 201
    made = schedule_tick(kst(2026, 12, 7, 7, 30))
    assert made is not None and made["run_id"] != mine.json()["run_id"]
    v = login("view@test.local")
    assert detail(v, made["run_id"])["created_by"]["role"] == "scheduler"
    assert detail(v, mine.json()["run_id"])["created_by"]["name"] == "작성자"

    drain(clock)
    appr = login("appr@test.local")
    assert detail(appr, made["run_id"])["status"] == "draft"
    assert post(prep, f"{API}/runs/{made['run_id']}/submit-review").status_code == 200
    cd = detail(appr, made["run_id"])["can_decide"]
    # 예약 브리핑은 '누가 시켰는지 기록 없음' 경고 대상이 아니다 (예약 실행 계정 자체가 책임 주체)
    assert cd == {"allowed": True, "reason": None, "warning": None}


def test_scheduled_draft_submitter_cannot_approve(login, fake_dart, clock):
    made = schedule_tick(kst(2026, 12, 7, 7, 30))
    rid = made["run_id"]
    drain(clock)
    viewer = login("view@test.local")
    assert post(viewer, f"{API}/runs/{rid}/submit-review").status_code == 403
    appr = login("appr@test.local")
    assert post(appr, f"{API}/runs/{rid}/submit-review").status_code == 200
    assert detail(appr, rid)["can_decide"]["allowed"] is False
    assert decide(appr, rid).status_code == 409
