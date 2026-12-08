# ruff: noqa: F403, F405 — 공용 도구(scn_kit)를 * 로 가져온다
"""시나리오 3-2: 누가 실행·결재할 수 있나 (docs/test_plan.md S10~S14).

막혀야 하는 사람은 HTTP 단계에서 막히고(작업 자체가 안 생김), 에이전트가 대신 만든 초안은
그 에이전트에게 시킨 사람(책임자)이 결재하지 못한다.
"""

from scn_kit import *


def test_s10_열람자가_실행을_요청하면_403이고_작업이_생기지_않는다(login, clock):
    v = login("view@test.local")
    before = len(all_runs(v))
    assert_problem(request_rebalancing(v, "FUND-A"), 403)
    assert not worker_once(clock=clock)  # 워커가 할 일이 없다
    assert len(all_runs(v)) == before


def test_s11_로그인하지_않으면_실행_목록_진행알림_모두_401(login, clock):
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-A")
    anon = login()
    assert_problem(request_rebalancing(anon, "FUND-A"), 401)
    assert_problem(anon.get(f"{API}/runs"), 401)
    assert_problem(anon.get(f"{API}/runs/{rid}"), 401)
    assert anon.get(f"{API}/runs/{rid}/events").status_code == 401
    assert_problem(decide(anon, rid), 401)
    # 비로그인 요청으로는 아무 작업도 추가되지 않았다 (작성자의 것 하나만)
    assert drain(clock) == 1


def test_s12_승인자_A의_에이전트가_만든_초안은_A가_결재할_수_없고_B는_할_수_있다(login, token_client, clock):
    bot = token_client("agent", "appr@test.local", "A 의 에이전트")
    rid = queued_run(bot, "FUND-B")  # 토큰 요청은 CSRF 없이 된다 (쿠키가 아니라서)
    drain(clock)
    d = detail(bot, rid)
    assert d["status"] == PENDING
    assert d["created_by"]["role"] == "agent"

    assert_problem(decide(bot, rid), 403)  # 에이전트에게는 결재 권한 자체가 없다

    a = login("appr@test.local")
    assert detail(a, rid)["can_decide"]["allowed"] is False
    assert_problem(decide(a, rid), 409)  # 자기가 시킨 일을 자기가 승인할 수 없다 (4-eyes)
    assert decide(login("appr2@test.local"), rid).status_code == 200


def test_s13_화면에서_CSRF_토큰_없이_실행을_요청하면_403(login, clock):
    prep = login("prep@test.local")
    assert_problem(request_rebalancing(prep, "FUND-A", csrf=False), 403)
    assert not worker_once(clock=clock)


def test_s14_예약_계정은_리밸런싱을_실행할_수_없다(token_client, clock):
    sched = token_client("scheduler", "admin@test.local", "예약 토큰")
    assert_problem(request_rebalancing(sched, "FUND-A"), 403)
    assert not worker_once(clock=clock)


def test_s15_열람자는_결재도_내보내기도_못하고_에이전트_토큰은_결재를_못한다(login, token_client, clock):
    """v1 의 /approval·/export 권한 조합. 에이전트는 '승인된 것 내보내기'는 할 수 있다 (MCP export_approved 와 같음)."""
    prep = login("prep@test.local")
    rid = queued_run(prep, "FUND-B")
    drain(clock)
    v = login("view@test.local")
    bot = token_client("agent", "prep@test.local", "작성자의 에이전트")

    assert_problem(decide(v, rid, "approve"), 403)
    assert_problem(decide(v, rid, "reject"), 403)
    assert_problem(decide(bot, rid, "reject"), 403)
    assert_problem(export(v, rid), 403)
    assert_problem(export(bot, rid), 409)  # 승인 전이라 (권한은 있음)
    assert detail(v, rid)["status"] == PENDING

    assert decide(login("appr@test.local"), rid).status_code == 200
    assert_problem(export(v, rid), 403)  # 승인 뒤에도 열람자는 내보낼 수 없다
    assert export(bot, rid).status_code == 200
    assert detail(v, rid)["status"] == EXPORTED


def test_s16_산출_파일_목록에_run_폴더_밖_경로가_들어가도_내려받을_수_없다(login, clock):
    """누군가 DB 의 산출 파일 목록을 바꿔 run 폴더 밖 파일(다른 run·프로젝트 파일)을 가리키게 해도 404.
    (이 시험의 DB 직접 수정은 테스트 전용 임시 DB 에서만 한다.)"""
    from rebal.core import paths, runs
    from rebal.db import repo

    prep = login("prep@test.local")
    rid, other = queued_run(prep, "FUND-B"), queued_run(prep, "FUND-A")
    drain(clock)
    names = [x["name"] for x in detail(prep, rid)["artifacts"]]
    assert "order_sheet.xlsx" in names
    assert prep.get(f"{API}/runs/{rid}/artifacts/order_sheet.xlsx").status_code == 200

    outside = paths.root() / "secret.txt"
    outside.write_text("run 폴더 밖 파일", encoding="utf-8")
    other_sheet = runs.run_dir(other) / "order_sheet.xlsx"
    sneaky = {
        "../../secret.txt": outside,
        str(other_sheet.relative_to(paths.root())): other_sheet,  # 다른 run 의 파일
        str(outside): outside,  # 절대 경로
    }
    for stored, real in sneaky.items():
        repo.register_artifact(rid, "order_sheet.xlsx", stored, paths.sha256_file(real), real.stat().st_size)
        r = prep.get(f"{API}/runs/{rid}/artifacts/order_sheet.xlsx")
        assert_problem(r, 404)
        assert "run 폴더 밖 파일" not in r.text
    assert_problem(prep.get(f"{API}/runs/{rid}/artifacts/approval.json"), 404)  # 목록에 없는 이름
