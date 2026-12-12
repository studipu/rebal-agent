# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-3: 워커 고장·재시도 (docs/test_plan.md S20~S24).

작업이 두 번 실행되지 않는지, 워커가 죽어도 작업이 영원히 멈추지 않는지,
외부(DART) 오류는 몇 번 다시 해 보고 업무 거절은 다시 하지 않는지.
"""

import threading

import pytest
from scn_kit import *


class WorkerKilled(BaseException):
    """워커 프로세스가 갑자기 죽은 상황 흉내. 일반 Exception 이 아니라서 워커가 '실패'로 정리하지 못한다."""


def _compute_count(rid: str) -> int:
    return sum(1 for x in records_for(rid) if x["tool"].startswith("compute"))


def test_s20_워커_둘이_동시에_돌아도_작업마다_한_번씩만_실행된다(login, clock):
    if not pg_only():
        pytest.skip("동시 잠금(SKIP LOCKED)은 PostgreSQL 에서만 의미 있음 — REBAL_DATABASE_URL 로 실행")
    prep = login("prep@test.local")
    rids = [queued_run(prep, f) for f in ("FUND-A", "FUND-B", "FUND-A", "FUND-B", "FUND-C", "FUND-A")]

    start = threading.Barrier(2)
    counts, errors = {}, []

    def work(name):
        try:
            start.wait()
            n = 0
            while worker_once(name, clock):
                n += 1
            counts[name] = n
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=work, args=(n,)) for n in ("worker-1", "worker-2")]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert not errors, errors
    assert sum(counts.values()) == len(rids), counts  # 6개 작업을 둘이 나눠 정확히 6번
    for rid in rids:
        d = detail(prep, rid)
        assert d["status"] == (REFUSED if d["run"]["meta"].get("fund_id") == "FUND-C" else PENDING), d["status"]
        assert d["job"]["attempts"] == 1
        assert _compute_count(rid) == 1, rid  # 같은 run 을 두 번 계산하지 않았다


def test_s21_워커_A가_끝낸_작업을_워커_B가_다시_집지_않는다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")
    assert worker_once("worker-A", clock)
    assert not worker_once("worker-B", clock)
    assert detail(prep, rid)["status"] == PENDING
    assert detail(prep, rid)["job"]["attempts"] == 1
    assert _compute_count(rid) == 1


def test_s22_워커가_도중에_죽어도_잠금이_오래되면_다른_워커가_되살려_끝낸다(login, clock, monkeypatch):
    from rebal.rebalancing import service

    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")

    with monkeypatch.context() as m:
        def die(*a, **k):
            raise WorkerKilled()

        m.setattr(service, "write_order_sheet", die)  # 주문지 단계에서 워커가 죽는다
        with pytest.raises(WorkerKilled):
            worker_once("worker-dies", clock)

    d = detail(prep, rid)
    assert d["status"] == RUNNING and d["job"]["status"] == "running"  # 끝나지 못하고 멈춰 있다
    # 잠금이 아직 새것이면 다른 워커는 건드리지 않는다 (두 번 실행 방지)
    assert not worker_once("worker-2", clock)
    clock.advance(minutes=14)  # 아직 잠금 만료(15분) 전
    assert not worker_once("worker-2", clock)

    clock.advance(minutes=2)  # 15분이 넘었다 → 죽은 워커의 작업으로 보고 되살린다
    assert worker_once("worker-2", clock)
    d = detail(prep, rid)
    assert d["status"] == PENDING
    assert d["job"]["status"] == JOB_DONE
    assert all(s["status"] == STEP_DONE for s in d["steps"])
    assert _compute_count(rid) == 1  # 이미 끝낸 계산 단계는 다시 하지 않고 이어서 했다
    assert d["approval"]["requested_by"]["name"] == "작성자"  # 되살린 뒤에도 요청자는 그대로
    assert decide(login("appr@test.local"), rid).status_code == 200


def test_s23_DART가_한_번_실패하면_다시_시도해_브리핑을_완성한다(login, fake_dart, clock):
    fake_dart.fail_times = 1
    prep = login("prep@test.local")
    r = request_disclosure(prep)
    assert r.status_code == 201, r.text
    rid = r.json()["run_id"]

    drain(clock)
    d = detail(prep, rid)
    assert d["status"] == "draft", d
    assert fake_dart.failures == 1
    assert d["job"]["status"] == JOB_DONE and d["job"]["attempts"] == 2
    assert [s["name"] for s in d["steps"]] == DISCLOSURE_STEPS
    assert post(prep, f"{API}/runs/{rid}/submit-review").status_code == 200
    assert decide(login("appr@test.local"), rid).status_code == 200


def test_s24_DART가_계속_실패하면_정해진_횟수만_시도하고_failed로_멈춘다(login, fake_dart, clock):
    fake_dart.fail_times = 100
    prep = login("prep@test.local")
    rid = request_disclosure(prep).json()["run_id"]

    drain(clock, idle_rounds=6)
    d = detail(prep, rid)
    assert d["status"] == FAILED, d
    assert d["job"]["status"] == JOB_FAILED
    assert d["job"]["attempts"] == d["job"]["max_attempts"] == MAX_ATTEMPTS  # 첫 시도 포함 3번 (리드 결정)
    assert fake_dart.failures == MAX_ATTEMPTS
    assert d["approval"] is None and d["can_decide"] is None
    assert_problem(decide(login("appr@test.local"), rid), 409)

    clock.advance(days=1)
    assert not worker_once(clock=clock)  # 무한 재시도하지 않는다
