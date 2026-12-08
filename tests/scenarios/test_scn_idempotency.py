# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-4: 같은 요청 두 번 (docs/test_plan.md S30~S32).

실행 버튼을 두 번 누르거나 네트워크가 끊겨 프로그램이 다시 보내도, 같은 Idempotency-Key 면 run 은 하나.
요청키는 사람별이고, 같은 키로 다른 내용을 보내면 422 (리드 결정).
"""

from scn_kit import *


def test_s30_같은_요청키로_두_번_요청하면_run은_하나이고_워커도_한_번만_일한다(login, clock):
    prep = login("prep@test.local")
    before = len(all_runs(prep))
    r1 = request_rebalancing(prep, "FUND-B", key="key-s30")
    r2 = request_rebalancing(prep, "FUND-B", key="key-s30")
    assert r1.status_code == 201, r1.text
    assert "Idempotent-Replayed" not in r1.headers
    assert r2.status_code == 201 and r2.headers.get("Idempotent-Replayed") == "true"
    assert r2.json() == r1.json()  # 처음 응답을 그대로
    assert len(all_runs(prep)) == before + 1

    assert drain(clock) == 1
    # 워커가 끝낸 뒤에 같은 키가 또 와도 새로 만들지 않는다
    r3 = request_rebalancing(prep, "FUND-B", key="key-s30")
    assert r3.status_code == 201 and r3.json() == r1.json()
    assert not worker_once(clock=clock)
    assert len(all_runs(prep)) == before + 1


def test_s31_다른_사람이_같은_요청키를_보내도_남의_run이_보이지_않는다(login, clock):
    r1 = request_rebalancing(login("prep@test.local"), "FUND-B", key="shared-key")
    assert r1.status_code == 201
    a = login("appr@test.local")
    r2 = request_rebalancing(a, "FUND-B", key="shared-key")
    assert r2.status_code == 201, r2.text  # 요청키는 사람별: A 에게는 새 run
    assert "Idempotent-Replayed" not in r2.headers
    assert r2.json()["run_id"] != r1.json()["run_id"]
    assert drain(clock) == 2
    # A 의 run 은 A 가 요청자 → A 는 결재 불가. 남의 run 을 가져왔다면 이 검사가 깨진다
    rid = r2.json()["run_id"]
    assert detail(a, rid)["approval"]["requested_by"]["name"] == "승인자"
    assert_problem(decide(a, rid), 409)


def test_s32_같은_요청키로_다른_펀드를_보내면_422로_거절된다(login, clock):
    prep = login("prep@test.local")
    assert request_rebalancing(prep, "FUND-A", key="key-s32").status_code == 201
    assert_problem(request_rebalancing(prep, "FUND-B", key="key-s32"), 422)
    assert drain(clock) == 1
