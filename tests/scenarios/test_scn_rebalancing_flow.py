# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-1: 리밸런싱 업무 흐름 (docs/test_plan.md S01~S05).

사용자가 화면에서 하는 순서 그대로: 로그인 → 실행 요청(바로 '대기 중') → 워커가 단계를 끝까지 처리
→ 다른 승인자가 결재 → 작성자가 내보내기. 그리고 막혀야 하는 흐름(4-eyes, 두 번 누르기, 한도 위반).
"""

from scn_kit import *


def test_s01_작성자가_요청하면_워커가_끝까지_만들고_다른_승인자가_승인한_뒤_내보낸다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")
    assert detail(prep, rid)["status"] == QUEUED  # 요청은 바로 끝나고, 아직 아무 단계도 안 했다

    assert drain(clock) == 1
    d = detail(prep, rid)
    assert d["run_id"] == rid and d["kind"] == "rebalancing" and d["status"] == PENDING
    assert d["job"]["status"] == JOB_DONE and d["job"]["attempts"] == 1
    assert [s["name"] for s in d["steps"]] == REBALANCING_STEPS
    assert all(s["status"] == STEP_DONE for s in d["steps"])
    # 워커가 대신 실행했지만, 결재 요청자는 '작성자'로 남는다
    assert d["approval"]["requested_by"]["name"] == "작성자"
    assert d["can_decide"]["allowed"] is False  # 작성자에게는 결재 권한이 없다

    appr = login("appr@test.local")
    assert detail(appr, rid)["can_decide"]["allowed"] is True
    r = decide(appr, rid, comment="수량 확인")
    assert r.status_code == 200, r.text
    assert detail(appr, rid)["status"] == APPROVED

    r = export(prep, rid)
    assert r.status_code == 200, r.text
    assert detail(prep, rid)["status"] == EXPORTED

    # 실행 기록: 계산은 작성자, 승인은 승인자, 내보내기는 작성자 — 워커 계정 이름이 아니다
    assert users_for(rid, "compute") == {"작성자"}
    assert users_for(rid, "approval.approve") == {"승인자"}
    assert "작성자" in users_for(rid, "export")


def test_s02_승인자_A가_직접_요청한_주문은_A가_결재할_수_없고_B는_할_수_있다(login, clock):
    a = login("appr@test.local")
    rid = queued_run(a, "FUND-A")
    drain(clock)
    assert detail(a, rid)["status"] == PENDING
    assert users_for(rid, "compute") == {"승인자"}  # 워커가 A 의 이름으로 실행했다

    cd = detail(a, rid)["can_decide"]
    assert cd["allowed"] is False and "4-eyes" in cd["reason"]
    body = assert_problem(decide(a, rid), 409)
    assert "4-eyes" in body["detail"]
    assert detail(a, rid)["status"] == PENDING

    assert decide(login("appr2@test.local"), rid).status_code == 200
    assert detail(a, rid)["status"] == APPROVED


def test_s03_이미_승인된_주문을_다시_승인하면_409(login, clock):
    rid = queued_run(login("prep@test.local"), "FUND-A")
    drain(clock)
    appr = login("appr@test.local")
    assert decide(appr, rid).status_code == 200
    assert_problem(decide(appr, rid), 409)  # 같은 버튼 두 번
    assert_problem(decide(login("appr2@test.local"), rid, "reject"), 409)  # 다른 사람이 뒤늦게 반려도 불가
    assert detail(appr, rid)["status"] == APPROVED


def test_s04_승인_전에는_내보낼_수_없고_두_번_내보내도_오류가_나지_않는다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")
    drain(clock)
    assert_problem(export(prep, rid), 409)

    assert decide(login("appr@test.local"), rid).status_code == 200
    assert export(prep, rid).status_code == 200
    again = export(prep, rid)
    assert again.status_code == 200, again.text  # 다시 눌러도 오류 없이 같은 결과, 상태는 그대로
    assert detail(prep, rid)["status"] == EXPORTED


def test_s05_FUND_C는_한도_위반으로_멈추고_결재_대상이_아니며_다시_시도하지_않는다(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-C")
    assert drain(clock) == 1  # 작업은 딱 한 번만 처리된다 (재시도 없음)

    d = detail(prep, rid)
    assert d["status"] == REFUSED
    assert d["job"]["status"] == JOB_REFUSED and d["job"]["attempts"] == 1
    steps = {s["name"]: s for s in d["steps"]}
    assert steps["computed"]["status"] == STEP_DONE
    assert steps["compliance"]["status"] == STEP_REFUSED
    assert "C1" in (steps["compliance"]["error"] or "") + (d["job"]["error"] or "")  # 거절 사유(한도 C1)
    assert {steps[n]["status"] for n in ("validation", "order_sheet", "email_draft")} == {STEP_SKIPPED}
    assert d["approval"] is None and d["can_decide"] is None

    appr = login("appr@test.local")
    assert_problem(decide(appr, rid), 409)
    assert_problem(export(prep, rid), 409)

    # 한참 뒤에 워커가 다시 돌아도 할 일이 없다
    clock.advance(hours=2)
    assert not worker_once(clock=clock)
    assert detail(prep, rid)["job"]["attempts"] == 1
