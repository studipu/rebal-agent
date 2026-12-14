# ruff: noqa: F811 — test_api_v1 의 api fixture 를 가져와 시험 인자로 쓴다
"""실패 원인·복구 안내 (설계 15-2 1단계, 읽기 전용).

완료 기준: 외부 API 일시 장애, 인증 문제, 업무 규칙 거절, 권한 문제, 처리 중 오류, LLM 실패 후 템플릿 대체를
각각 재현하고, 화면에 주는 안내(RunDetail.recovery)가 실제 처리 결과와 맞는지 본다.
외부 오류의 원문(인증키가 든 주소 등)은 DB·화면 어디에도 남지 않아야 한다.
"""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
from test_api_v1 import V1, api, drain, make_run, post  # noqa: F401 — api 는 fixture (아래 시험들이 인자로 받는다)

from rebal.db import repo
from rebal.jobs import diagnosis, queue, worker

SECRET = "SECRETKEY1234567890"


def _boom(monkeypatch, exc):
    from rebal.rebalancing import service

    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(service, "compute_rebalance", boom)


def _http_500():
    req = httpx.Request("GET", f"https://opendart.fss.or.kr/api/list.json?crtfc_key={SECRET}&page_no=1")
    return httpx.HTTPStatusError(f"Server error '500 Internal Server Error' for url '{req.url}'",
                                 request=req, response=httpx.Response(500, request=req))


def test_external_temporary_error_waits_then_fails_without_leaking_key(api, monkeypatch):
    prep = api("prep@test.local")
    rid = make_run(prep)
    with monkeypatch.context() as m:
        _boom(m, _http_500())
        drain()
        d = prep.get(f"{V1}/runs/{rid}").json()
        rec = d["recovery"]
        assert d["status"] == "queued"
        assert rec["state"] == "retry_wait" and rec["cause"] == "external_temporary"
        assert rec["step"] == "computed" and rec["attempts"] == 1 and rec["max_attempts"] == 3
        assert rec["next_retry_at"] == d["job"]["run_after"]
        assert "HTTP 500" in rec["message"] and "자동으로 다시" in rec["action"]
        # 남은 시도를 다 쓰면 실패
        far = queue.now() + timedelta(days=1)
        while worker.run_once("w", now=far):
            far += timedelta(days=1)
        d = prep.get(f"{V1}/runs/{rid}").json()
    rec = d["recovery"]
    assert d["status"] == "failed" and rec["state"] == "failed" and rec["cause"] == "external_temporary"
    # 시도를 다 썼으니 "자동으로 다시 합니다" 라고 하면 안 된다 (리뷰 지적)
    assert "자동으로 다시" not in rec["action"] and "모두 썼고" in rec["action"]
    assert rec["done_steps"] == [] and "결재할 문서는 만들어지지 않았습니다" in rec["impact"]
    assert SECRET not in json.dumps(d, ensure_ascii=False)
    assert SECRET not in (queue.latest_for_run(rid)["error"] or "")
    assert all(SECRET not in (s["error"] or "") for s in repo.list_steps(rid))


def test_dart_auth_error_is_not_retried_and_says_what_to_fix(api, monkeypatch):
    from rebal.disclosure.dart import DartError

    prep = api("prep@test.local")
    rid = make_run(prep)
    with monkeypatch.context() as m:
        _boom(m, DartError("010", "등록되지 않은 키입니다."))
        drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    rec = d["recovery"]
    assert d["status"] == "failed" and d["job"]["attempts"] == 1
    assert rec["cause"] == "external_auth" and "DART 인증 문제 (010 등록되지 않은 키)" in rec["message"]
    assert "관리자" in rec["action"]


def test_internal_error_hides_details(api, monkeypatch):
    prep = api("prep@test.local")
    rid = make_run(prep)
    with monkeypatch.context() as m:
        _boom(m, ValueError("내부 경로 /srv/secret 문제"))
        drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    rec = d["recovery"]
    assert rec["state"] == "failed" and rec["cause"] == "internal"
    assert "/srv/secret" not in json.dumps(d, ensure_ascii=False)
    assert "서버 기록" in rec["message"]


def test_business_rule_refusal_is_not_offered_as_retry(api):
    prep = api("prep@test.local")
    rid = make_run(prep, "FUND-C")
    drain()
    rec = prep.get(f"{V1}/runs/{rid}").json()["recovery"]
    assert rec["state"] == "refused" and rec["cause"] == "business_rule" and rec["step"] == "compliance"
    assert "C1" in rec["message"] and "우회하지 않습니다" in rec["action"]
    assert rec["done_steps"] == ["주문 계산"]


def test_suspended_requester_is_permission_problem(api):
    from rebal.db.models import User
    from rebal.db.session import session_scope

    prep = api("prep@test.local")
    rid = make_run(prep)
    with session_scope() as s:
        s.get(User, repo.get_run(rid)["created_by"]["id"]).active = False
    drain()
    appr = api("appr@test.local")
    rec = appr.get(f"{V1}/runs/{rid}").json()["recovery"]
    assert rec["state"] == "refused" and rec["cause"] == "permission" and "정지" in rec["message"]


def test_template_fallback_is_shown_as_done_with_partial_fallback(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "pending_review"
    assert d["draft_meta"]["source"] == "template_fallback"  # 시험에는 Claude API 가 없다
    rec = d["recovery"]
    # 시험의 Claude API 는 꺼져 있다(설정) → 실패가 아니라 참고(info)로
    assert rec["state"] == "info" and rec["cause"] is None and rec["title"] == "완료 · 정해진 문장으로 작성"
    assert "꺼져 있어" in rec["message"] and "수치" in rec["impact"]


def test_clean_run_has_no_recovery_note(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    # 문장까지 Claude 가 쓴 경우(source=llm)와 진행 중(다시 시도 대기 아님)은 안내가 없다
    assert diagnosis.diagnose("rebalancing", d["status"], d["steps"], d["job"], {"source": "llm"}) is None
    assert diagnosis.diagnose("rebalancing", "running", [], {"status": "running", "attempts": 1}) is None


@pytest.mark.parametrize("text", [
    f"Server error for url 'https://opendart.fss.or.kr/api/list.json?crtfc_key={SECRET}&page_no=1'",
    f"https://x.test/?page=1&api_key={SECRET}",
])
def test_redact_hides_keys_in_old_records(text):
    assert SECRET not in diagnosis.redact(text) and "***" in diagnosis.redact(text)


def test_old_raw_error_in_job_is_redacted_on_output(api, monkeypatch):
    """이번 수정 전 기록에는 원문이 남아 있을 수 있다 → 내보낼 때 가린다."""
    from rebal.db.models import Job
    from rebal.db.session import session_scope

    prep = api("prep@test.local")
    rid = make_run(prep)
    with session_scope() as s:
        j = s.get(Job, prep.get(f"{V1}/runs/{rid}").json()["job"]["id"])
        j.error = f"외부 서비스 오류: Server error for url 'https://opendart.fss.or.kr/api/x?crtfc_key={SECRET}'"
    assert SECRET not in prep.get(f"{V1}/runs/{rid}").text


def test_disclosure_template_fallback_counts_items(api, monkeypatch):
    from test_disclosure import fixture_client

    from rebal.core import paths
    from rebal.disclosure import dart

    (paths.config_dir() / "watchlist.yaml").write_text(
        "companies:\n  - stock_code: '111110'\n    name: 테스트전자\n", encoding="utf-8")
    monkeypatch.setenv("DART_API_KEY", "test-only")
    monkeypatch.setattr(dart, "DartClient", lambda *a, **kw: fixture_client())
    prep = api("prep@test.local")
    rid = post(prep, "/runs", {"kind": "disclosure", "asof": "2026-12-07", "defer_review": True}).json()["run_id"]
    drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    n_t = d["draft_meta"]["n_template"]
    assert d["status"] == "draft" and n_t > 0
    rec = d["recovery"]
    assert rec["state"] == "info" and f"{n_t}건은" in rec["message"] and "원문 링크" in rec["impact"]


def test_missing_dart_key_is_a_setting_problem_not_business_rule(api, monkeypatch):
    from rebal.disclosure import dart

    monkeypatch.delenv("DART_API_KEY", raising=False)
    monkeypatch.setattr(dart, "api_key", lambda: None)
    prep = api("prep@test.local")
    rid = post(prep, "/runs", {"kind": "disclosure", "asof": "2026-12-07"}).json()["run_id"]
    drain()
    rec = prep.get(f"{V1}/runs/{rid}").json()["recovery"]
    assert rec["state"] == "refused" and rec["cause"] == "external_auth"
    assert rec["title"] == "실행하지 않음" and "관리자" in rec["action"] and "우회" not in rec["action"]


def test_reclaimed_job_says_it_continues_and_hides_worker_id(api):
    prep = api("prep@test.local")
    rid = make_run(prep)
    j = queue.claim("host-a:123:secret-worker", queue.now())
    repo.update_step_state(rid, "computed", "running", started=True)
    assert queue.reclaim_stale(queue.now() + queue.LOCK_TIMEOUT + timedelta(seconds=1)) == [j["id"]]
    d = prep.get(f"{V1}/runs/{rid}").json()
    rec = d["recovery"]
    assert rec["state"] == "retry_wait" and rec["cause"] == "worker_restart" and "이어서" in rec["action"]
    assert "secret-worker" not in json.dumps(d, ensure_ascii=False)


def test_logging_hides_keys_even_in_chained_tracebacks():
    import logging

    rec_ = None
    try:
        try:
            raise _http_500()
        except httpx.HTTPStatusError as e:
            raise ValueError("다른 오류") from e
    except ValueError:
        import sys

        rec_ = logging.LogRecord("rebal.jobs", logging.ERROR, __file__, 1, "실패 %s", (f"key={SECRET}",), sys.exc_info())
    assert diagnosis.RedactFilter().filter(rec_)
    out = logging.Formatter().format(rec_)
    assert SECRET not in out and "opendart.fss.or.kr" in out


def test_setup_logging_silences_httpx_request_lines():
    import logging

    names = ("alembic", "httpx", "httpcore")
    before = {n: logging.getLogger(n).level for n in names}
    root = logging.getLogger()
    filters = {h: list(h.filters) for h in root.handlers}
    try:
        diagnosis.setup_logging()
        assert all(logging.getLogger(n).getEffectiveLevel() >= logging.WARNING for n in names)
        assert all(any(isinstance(f, diagnosis.RedactFilter) for f in h.filters) for h in root.handlers)
    finally:
        for n, lv in before.items():
            logging.getLogger(n).setLevel(lv)
        for h, fs in filters.items():
            h.filters[:] = fs


@pytest.mark.parametrize("text", [
    "Authorization: Bearer rbl_abcdefghijklmnop",
    "headers={'x-api-key': 'sk-ant-abcdefghijkl'}",
])
def test_redact_headers_and_tokens(text):
    out = diagnosis.redact(text)
    assert "abcdefghij" not in out, out



def test_real_llm_failure_is_fallback_not_info(api, monkeypatch):
    """키가 있는데 호출이 실패해 템플릿을 쓴 경우는 '일부 대체 처리'로 (설정으로 끈 경우와 구분)."""
    from rebal.core import llm

    monkeypatch.setattr(llm, "generate", lambda *a, **k: llm.LLMResult(None, "api_error", "API 오류 529: overloaded", "m"))
    prep = api("prep@test.local")
    rid = make_run(prep)
    drain()
    rec = prep.get(f"{V1}/runs/{rid}").json()["recovery"]
    assert rec["state"] == "fallback" and "Claude API 호출이 실패해" in rec["message"]
    assert "overloaded" not in rec["message"]  # 외부 오류 원문은 쓰지 않는다


def test_no_new_disclosures_says_so(api, monkeypatch):
    from test_disclosure import fixture_client

    from rebal.core import paths
    from rebal.disclosure import dart

    (paths.config_dir() / "watchlist.yaml").write_text(
        "companies:\n  - stock_code: '111110'\n    name: 테스트전자\n", encoding="utf-8")
    monkeypatch.setenv("DART_API_KEY", "test-only")
    monkeypatch.setattr(dart, "DartClient", lambda *a, **kw: fixture_client())
    prep = api("prep@test.local")
    for _ in range(2):  # 두 번째 수집은 앞에서 본 공시뿐 → 새 공시 0건
        rid = post(prep, "/runs", {"kind": "disclosure", "asof": "2026-12-07", "defer_review": False}).json()["run_id"]
        drain()
    d = prep.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "done", d["status"]
    rec = d["recovery"]
    assert rec["state"] == "info" and rec["title"] == "완료 · 새 공시 없음" and "결재할 문서는 없습니다" in rec["impact"]
