# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-6: 진행 알림(SSE)과 브라우저 (docs/test_plan.md S50~S54).

화면은 진행 알림을 보고 단계를 표시할 뿐, 단계를 진행시키지 않는다.
알림은 순서대로 오고 'done' 으로 반드시 끝나야 한다 (안 끝나면 화면이 영원히 '진행 중').
"""

import threading
import time

from scn_kit import *


def _check_order(events: list, steps: list[dict]) -> None:
    names = [n for n, _ in events]
    assert names and names[-1] == "done", names  # 마지막은 done
    assert names.count("done") == 1
    assert set(names) <= {"step", "run", "done"}, names
    # 단계 이벤트가 처음 나온 순서 = 상세 화면의 단계 순서
    seen = []
    for n, data in events:
        if n == "step" and data["name"] not in seen:
            seen.append(data["name"])
    assert seen == [s["name"] for s in steps], (seen, steps)


def _run_statuses(events: list) -> list[str]:
    return [d["status"] for n, d in events if n == "run"]


def test_s50_작업이_끝난_뒤_진행알림을_열면_단계가_순서대로_오고_done으로_끝난다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")
    drain(clock)

    status, events = read_sse(login("view@test.local"), rid)  # 열람자도 볼 수 있다
    assert status == 200
    _check_order(events, detail(prep, rid)["steps"])
    assert _run_statuses(events) == [PENDING]  # 이미 끝난 작업: 지금 상태 한 번
    assert events[-1][1]["status"] == PENDING


def test_s51_진행알림을_먼저_열어두면_워커가_끝낼_때까지_받고_done으로_닫힌다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-A")

    def later():
        time.sleep(0.5)  # 알림 연결이 먼저 열리도록
        drain(clock)

    t = threading.Thread(target=later, daemon=True)
    t.start()
    status, events = read_sse(prep, rid, timeout=15)
    t.join(10)
    assert status == 200
    _check_order(events, detail(prep, rid)["steps"])
    assert _run_statuses(events) == [QUEUED, RUNNING, PENDING]  # 대기 → 실행 중 → 결재 대기, 순서대로


def test_s51b_한도_위반으로_멈춘_작업도_진행알림이_done으로_끝난다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-C")
    drain(clock)
    status, events = read_sse(prep, rid)
    assert status == 200 and events[-1] == ("done", {"run_id": rid, "status": REFUSED})
    assert _run_statuses(events) == [REFUSED]


def test_s52_로그인_없이_진행알림을_열면_401(login):
    rid = queued_run(login("prep@test.local"), "FUND-A")
    status, _ = read_sse(login(), rid)
    assert status == 401


def test_s53_브라우저를_닫아도_진행알림_없이_워커가_작업을_끝까지_마친다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")
    prep.close()  # 브라우저 닫음 — 진행 알림은 한 번도 열지 않았다

    drain(clock)
    appr = login("appr@test.local")
    assert detail(appr, rid)["status"] == PENDING
    assert decide(appr, rid).status_code == 200


def test_s54_목록을_커서로_끝까지_넘기면_모든_run이_중복_없이_나온다(login, clock):
    prep = login("prep@test.local")
    rids = {queued_run(prep, f) for f in ("FUND-A", "FUND-B", "FUND-C") * 4}
    assert len(rids) == 12
    items, cursor, sizes = [], None, []
    while True:
        page, cursor = list_runs(prep, limit=5, **({"cursor": cursor} if cursor else {}))
        items += page
        sizes.append(len(page))
        if not cursor or len(sizes) > 20:
            break
    assert sizes == [5, 5, 2]  # 12건을 5건씩: 세 쪽, 마지막 쪽 뒤에는 cursor 없음
    ids = [r["run_id"] for r in items]
    assert len(ids) == len(set(ids)) == 12  # 중복 없음
    assert set(ids) == rids  # 누락 없음


def test_s55_마지막_단계가_끝나기_전에는_진행알림이_done으로_닫히지_않는다(login, clock, monkeypatch):
    """마지막 단계(메일 초안)가 초안을 만든 직후 ~ 그 단계를 '끝남'으로 적기 전 사이에 진행 알림을 연다.
    알림이 done 으로 닫힌다면, 그때 보낸 단계 정보에는 모든 단계가 끝나 있어야 한다 (화면이 마지막 상태를 받도록)."""
    from rebal.jobs import pipeline

    prep = login("prep@test.local")
    viewer = login("view@test.local")
    rid = queued_run(prep, "FUND-A")
    seen: dict = {}

    steps = list(pipeline.STEPS["rebalancing"])
    name, fn = steps[-1]

    def last_step_then_peek(job):
        out = fn(job)  # 초안을 만든다 (결재 기록이 생김)
        # 단계가 '끝남'으로 적히기 전에 화면이 진행 알림을 연 경우. 알림은 작업이 끝날 때까지 열려 있어야 하므로
        # 따로 스레드에서 읽고, 이 단계는 그대로 돌아가 작업을 끝낸다 (F7 수정 전에는 여기서 바로 done 으로 닫혔다)
        t = threading.Thread(target=lambda: seen.__setitem__("sse", read_sse(viewer, rid, timeout=15)), daemon=True)
        t.start()
        time.sleep(1.0)  # 알림이 이 틈의 DB 상태를 한 번 이상 읽도록 (폴링 0.5초)
        seen["thread"] = t
        return out

    steps[-1] = (name, last_step_then_peek)
    monkeypatch.setitem(pipeline.STEPS, "rebalancing", steps)
    drain(clock)
    seen["thread"].join(20)

    status, events = seen["sse"]
    assert status == 200
    names = [n for n, _ in events]
    assert names[-1] == "done" and events[-1][1]["status"] == PENDING, names  # 작업이 끝난 뒤 결재 대기로 닫힘
    # 알림이 정말로 그 틈(초안은 생겼고 마지막 단계는 아직 진행 중)을 봤는지 — 못 봤다면 이 시험은 아무것도 확인하지 않은 것
    assert any(n == "step" and d["name"] == name and d["status"] == "running" for n, d in events), events
    last = {d["name"]: d["status"] for n, d in events if n == "step"}  # 마지막으로 보낸 각 단계 상태가 모두 '끝남'
    assert all(s == STEP_DONE for s in last.values()), (last, events[-1])
    assert PENDING not in _run_statuses(events)[:-1]  # 마지막 단계가 끝나기 전에는 결재 대기를 보내지 않음
