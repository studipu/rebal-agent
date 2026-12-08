# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-7: 내 에이전트용 토큰 (docs/test_plan.md S60~S64, F3 리뷰 반영).

사람이 화면에 로그인해 '내 에이전트용' 토큰을 받는다. 책임자는 발급한 본인으로 고정이라,
그 토큰으로 에이전트가 만든 초안은 본인이 결재할 수 없다 (4-eyes).
토큰 원문과 이메일은 실행 기록에 남지 않는다.
"""

import json

import pytest
from scn_kit import *


def test_s60_작성자가_자기_에이전트_토큰을_받아_실행하면_본인은_결재할_수_없고_다른_승인자는_할_수_있다(login, clock):
    a = login("appr@test.local")  # 승인자 A 가 자기 에이전트에게 일을 시킨다
    r = issue_my_token(a, "A 의 에이전트")
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["token"].startswith("rbl_")
    assert t["owner"]["name"] == "승인자" and t["service"]["role"] == "agent"

    bot = bearer_client(t["token"])
    rid = queued_run(bot, "FUND-B")
    drain(clock)
    assert detail(a, rid)["status"] == PENDING
    assert detail(a, rid)["can_decide"]["warning"] is None  # 누가 시켰는지 기록이 있으니 경고 없음

    assert_problem(decide(a, rid), 409)  # 내가 시킨 초안은 내가 결재할 수 없다
    assert decide(login("appr2@test.local"), rid).status_code == 200


def test_s60b_작성자도_자기_토큰을_받을_수_있고_목록에는_자기_것만_보인다(login):
    prep, a = login("prep@test.local"), login("appr@test.local")
    assert issue_my_token(prep, "작성자 에이전트").status_code == 201
    assert issue_my_token(a, "승인자 에이전트").status_code == 201
    mine = prep.get(f"{API}/tokens")
    assert mine.status_code == 200
    assert [t["name"] for t in mine.json()] == ["작성자 에이전트"]
    assert all("token" not in t for t in mine.json())  # 원문은 발급 때 한 번만
    assert {t["name"] for t in login("admin@test.local").get(f"{API}/tokens").json()} >= {"작성자 에이전트", "승인자 에이전트"}


def test_s61_관리자_열람자_토큰호출자는_토큰을_발급할_수_없다(login, token_client):
    assert_problem(issue_my_token(login("admin@test.local")), 403)  # 관리자가 실행 권한을 얻는 길을 막는다
    assert_problem(issue_my_token(login("view@test.local")), 403)
    bot = token_client("agent", "prep@test.local")
    assert_problem(post(bot, f"{API}/tokens", {"name": "토큰으로 토큰 만들기"}), 403)


def test_s61b_남을_책임자로_지정하거나_예약_계정_토큰을_요청하면_422(login):
    prep = login("prep@test.local")
    assert_problem(post(prep, f"{API}/tokens", {"name": "남의 것", "owner_email": "appr@test.local"}), 422)
    assert_problem(post(prep, f"{API}/tokens", {"name": "예약", "service": "scheduler"}), 422)


def test_s61c_남의_토큰은_폐기할_수_없고_관리자는_할_수_있다(login):
    a = login("appr@test.local")
    tid = issue_my_token(a, "A 토큰").json()["id"]
    prep = login("prep@test.local")
    assert_problem(prep.delete(f"{API}/tokens/{tid}", headers={"X-CSRF-Token": prep.csrf}), 403)
    admin = login("admin@test.local")
    assert admin.delete(f"{API}/tokens/{tid}", headers={"X-CSRF-Token": admin.csrf}).status_code == 204


def test_s62_토큰을_발급하고_폐기해도_실행_기록에_토큰_원문과_이메일이_남지_않는다(login, clock):
    prep = login("prep@test.local")
    t = issue_my_token(prep, "기록 확인용").json()
    bot = bearer_client(t["token"])
    queued_run(bot, "FUND-A")
    drain(clock)
    assert prep.delete(f"{API}/tokens/{t['id']}", headers={"X-CSRF-Token": prep.csrf}).status_code == 204
    assert bearer_client(t["token"]).get(f"{API}/runs").status_code == 401  # 폐기된 토큰은 더 못 쓴다

    viewer = login("view@test.local")
    days = viewer.get(f"{API}/audit").json()["days"]
    assert days
    every = []
    for day in days:
        r = viewer.get(f"{API}/audit", params={"date": day})
        assert r.status_code == 200
        every += r.json()["records"]
    assert any(x["tool"] == "tokens.issue" for x in every) and any(x["tool"] == "tokens.revoke" for x in every)
    dumped = json.dumps(every, ensure_ascii=False, default=str)
    assert t["token"] not in dumped and "rbl_" not in dumped  # 토큰 원문 없음
    assert "@" not in dumped  # 이메일 없음


def test_s63_책임자가_다른_두_토큰이_같은_요청키를_보내면_각자_run이_생긴다(login, clock):
    bot_p = bearer_client(issue_my_token(login("prep@test.local"), "P 에이전트").json()["token"])
    bot_a = bearer_client(issue_my_token(login("appr@test.local"), "A 에이전트").json()["token"])
    r1 = request_rebalancing(bot_p, "FUND-B", key="agent-key-1")
    r2 = request_rebalancing(bot_a, "FUND-B", key="agent-key-1")
    assert r1.status_code == r2.status_code == 201
    assert "Idempotent-Replayed" not in r2.headers
    assert r1.json()["run_id"] != r2.json()["run_id"]
    # 같은 책임자의 토큰이 같은 키로 다시 보내면 그건 같은 요청
    r3 = request_rebalancing(bot_p, "FUND-B", key="agent-key-1")
    assert r3.json() == r1.json() and r3.headers.get("Idempotent-Replayed") == "true"
    assert drain(clock) == 2
    appr2 = login("appr2@test.local")
    assert detail(appr2, r1.json()["run_id"])["approval"]["requested_by"]["role"] == "agent"


@pytest.mark.xfail(strict=True, reason="F4 후속: job 에 token_id 필요 (폐기한 토큰으로 이미 큐에 넣은 작업이 그대로 실행됨)")
def test_s64_토큰을_폐기하면_그_토큰으로_이미_넣어둔_작업도_실행되지_않는다(login, clock):
    prep = login("prep@test.local")
    t = issue_my_token(prep, "곧 폐기").json()
    rid = queued_run(bearer_client(t["token"]), "FUND-B")
    assert prep.delete(f"{API}/tokens/{t['id']}", headers={"X-CSRF-Token": prep.csrf}).status_code == 204
    drain(clock)
    assert detail(prep, rid)["status"] == REFUSED
