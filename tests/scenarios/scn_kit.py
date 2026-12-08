"""시나리오 테스트 공용 도구 (QA 원태).

사용자처럼 HTTP 로만 움직이고, 워커는 테스트 안에서 "한 번 돌기" 함수(rebal.jobs.worker.run_once)를 직접 부른다.
석윤(백엔드)과 확정한 이름·값은 이 파일 맨 위에 모았다.

주의: 이 폴더에 conftest.py 를 두지 않는다. tests/test_*.py 가 `from conftest import PASSWORD` 로
공용 conftest 를 이름으로 불러오는데, conftest.py 가 둘이면 어느 쪽이 잡힐지 꼬일 수 있어서다.
그래서 fixture 는 이 모듈에 두고 각 시나리오 파일이 `from scn_kit import *` 로 가져다 쓴다.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import yaml
from fastapi.testclient import TestClient

# ---------------------------------------------------------------- 석윤과 확정한 계약 (F3)

API = "/api/v1"
BASE = "http://127.0.0.1:8765"  # 실제 화면과 같은 Host (운영 허용 목록에 testserver 를 넣지 않으려고)
ASOF = "2026-12-10"  # 시연 기준일 (paths.DEFAULT_ASOF). 리밸런싱 실행 기록은 이 날짜로 남는다
KST = ZoneInfo("Asia/Seoul")

MAX_ATTEMPTS = 3  # 첫 시도 포함 총 3번 (리드 결정, rebal.jobs.queue.MAX_ATTEMPTS)
LOCK_TIMEOUT = timedelta(minutes=15)  # 이보다 오래 소식 없는 작업은 죽은 워커의 것으로 보고 되살린다

# run 상태
QUEUED, RUNNING, DONE = "queued", "running", "done"
PENDING, REFUSED, FAILED = "pending_review", "refused", "failed"
APPROVED, REJECTED, EXPORTED = "approved", "rejected", "exported"
FINAL_AFTER_WORKER = {PENDING, REFUSED, FAILED, DONE}
# 단계 상태 / 작업(job) 상태
STEP_DONE, STEP_REFUSED, STEP_SKIPPED = "done", "refused", "skipped"
JOB_DONE, JOB_REFUSED, JOB_FAILED = "done", "refused", "failed"

REBALANCING_STEPS = ["computed", "compliance", "validation", "order_sheet", "email_draft"]
DISCLOSURE_STEPS = ["fetched", "analyzed", "briefing_draft"]

PROBLEM_CT = "application/problem+json"


# ---------------------------------------------------------------- 시계·워커·예약

class FakeClock:
    """테스트용 시계. 재시도 대기(30/60/120초)·잠금 만료(15분)를 실제로 기다리지 않으려고 쓴다."""

    def __init__(self, start: datetime):
        self.t = start

    def now(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t = self.t + timedelta(**kw)


@pytest.fixture
def clock(monkeypatch):
    """작업 큐의 시계(rebal.jobs.queue.now)를 가짜 시계로 바꿔 끼운다. 시작: 2026-12-07(월) 09:00 KST."""
    from rebal.jobs import queue

    c = FakeClock(datetime(2026, 12, 7, 9, 0, tzinfo=KST))
    monkeypatch.setattr(queue, "now", c.now)
    return c


@pytest.fixture(autouse=True)
def _fast_sse(monkeypatch):
    """진행 알림이 DB 를 다시 보는 간격을 줄여 시험을 빠르게."""
    from rebal.api.routers import runs

    monkeypatch.setattr(runs, "SSE_POLL_SECONDS", 0.05)


def worker_once(worker_id: str = "worker-test", clock: FakeClock | None = None) -> dict | None:
    """`python -m rebal.jobs worker --once` 와 같은 일: 작업 하나를 처리. 할 일이 없으면 None."""
    from rebal.jobs import worker

    return worker.run_once(worker_id=worker_id, now=clock.now() if clock else None)


def drain(clock: FakeClock | None = None, worker_id: str = "worker-test", max_jobs: int = 30,
          idle_advance=timedelta(minutes=5), idle_rounds: int = 2) -> int:
    """할 일이 없을 때까지 워커를 돌린다. 재시도 대기 중인 작업이 있을 수 있으니,
    할 일이 없으면 시계를 5분 앞당겨 다시 본다 (백오프 최대 120초보다 길고 잠금 만료 15분보다 짧게)."""
    done, idle = 0, 0
    while done < max_jobs and idle < idle_rounds:
        if worker_once(worker_id, clock):
            done, idle = done + 1, 0
        else:
            idle += 1
            if clock is None:
                break
            clock.advance(seconds=idle_advance.total_seconds())
    return done


def schedule_tick(now: datetime) -> dict | None:
    """예약 확인을 한 번 (rebal.jobs.schedule.tick). 새로 만들었으면 {run_id, job_id, ...}, 아니면 None."""
    from rebal.jobs import schedule

    return schedule.tick(now=now)


# ---------------------------------------------------------------- 사람·프로그램 (HTTP 클라이언트)

@pytest.fixture(autouse=True)
def _no_process_principal(home):
    """conftest 의 home 은 "작성자"를 프로세스 기본 주체로 깔아 둔다.
    그대로 두면 워커가 요청자 대신 기본 주체로 실행해도 기록이 '작성자'로 남아 시험이 거짓 통과한다.
    웹 서버·워커 프로세스처럼 기본 주체를 비운다."""
    from rebal.auth.principal import set_process_principal

    set_process_principal(None)
    yield


@pytest.fixture
def login(home):
    """로그인한 브라우저 만들기. 사람마다 쿠키 보관함이 따로 있도록 TestClient 를 새로 만든다."""
    from rebal.web import app as webapp

    def make(email: str | None = None) -> TestClient:
        c = TestClient(webapp.app, base_url=BASE)
        c.csrf = None
        if email:
            from conftest import PASSWORD

            r = c.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
            assert r.status_code == 200, r.text
            c.csrf = r.json()["csrf"]
        return c

    return make


@pytest.fixture
def token_client(home):
    """API 토큰(Authorization: Bearer)을 쓰는 프로그램. service: agent/scheduler, owner: 책임자 이메일."""
    from rebal.auth import accounts

    def make(service: str, owner_email: str, name: str = "시나리오 토큰") -> TestClient:
        raw = accounts.issue_token(service, owner_email, name)  # 운영자가 CLI 로 만드는 것과 같음
        return bearer_client(raw)

    return make


def bearer_client(raw: str) -> TestClient:
    """토큰 원문으로 들어오는 프로그램(에이전트)."""
    from rebal.web import app as webapp

    c = TestClient(webapp.app, base_url=BASE, headers={"Authorization": f"Bearer {raw}"})
    c.csrf = None
    return c


def issue_my_token(person: TestClient, name: str = "내 에이전트"):
    """화면에 로그인한 사람이 '내 에이전트용' 토큰을 발급한다 (POST /api/v1/tokens). 응답을 그대로 돌려준다."""
    return post(person, f"{API}/tokens", {"name": name})


def post(c: TestClient, path: str, json_body=None, csrf: bool = True, **headers):
    """상태를 바꾸는 요청. 브라우저처럼 CSRF 토큰을 붙인다."""
    if csrf and c.csrf:
        headers["X-CSRF-Token"] = c.csrf
    return c.post(path, json=json_body if json_body is not None else {}, headers=headers)


def request_rebalancing(c, fund_id: str, key: str | None = None, csrf: bool = True):
    h = {"Idempotency-Key": key} if key else {}
    return post(c, f"{API}/runs", {"kind": "rebalancing", "fund_id": fund_id}, csrf=csrf, **h)


def request_disclosure(c, date: str = "2026-12-07", lookback_days: int = 3, key: str | None = None):
    h = {"Idempotency-Key": key} if key else {}
    return post(c, f"{API}/runs", {"kind": "disclosure", "asof": date, "lookback_days": lookback_days}, **h)


def queued_run(c, fund_id: str) -> str:
    """실행 요청 → 201 queued 확인 → run_id."""
    r = request_rebalancing(c, fund_id)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == QUEUED and body["run_id"] and isinstance(body["job_id"], int)
    assert body["events_url"] == f"{API}/runs/{body['run_id']}/events"
    return body["run_id"]


def detail(c, run_id: str) -> dict:
    r = c.get(f"{API}/runs/{run_id}")
    assert r.status_code == 200, r.text
    return r.json()


def decide(c, run_id: str, decision: str = "approve", comment: str = ""):
    return post(c, f"{API}/runs/{run_id}/approval", {"decision": decision, "comment": comment})


def export(c, run_id: str):
    return post(c, f"{API}/runs/{run_id}/export")


def list_runs(c, **params) -> tuple[list[dict], str | None]:
    """목록 한 쪽: (items, next_cursor). 더 없으면 next_cursor 는 None."""
    r = c.get(f"{API}/runs", params=params)
    assert r.status_code == 200, r.text
    body = r.json()
    return body["items"], body["next_cursor"]


def all_runs(c) -> list[dict]:
    out, cursor = [], None
    for _ in range(50):
        items, cursor = list_runs(c, **({"cursor": cursor} if cursor else {}))
        out += items
        if not cursor:
            return out
    pytest.fail("목록이 50쪽을 넘어도 끝나지 않음 (next_cursor 가 계속 나옴)")


def assert_problem(r, status: int) -> dict:
    """오류 응답이 약속한 모양(problem+json)인지."""
    assert r.status_code == status, (r.status_code, r.text)
    assert r.headers["content-type"].startswith(PROBLEM_CT), r.headers["content-type"]
    body = r.json()
    assert {"type", "title", "status", "detail"} <= set(body), body
    assert body["status"] == status
    return body


# ---------------------------------------------------------------- 실행 기록

def records_for(run_id: str, asof: str = ASOF) -> list[dict]:
    """그 run 에 관한 실행 기록(audit). 입력·결과 어딘가에 run_id 가 들어 있는 줄."""
    from rebal.core import audit

    return [x for x in audit.read(asof)
            if run_id in json.dumps([x.get("inputs"), x.get("result")], ensure_ascii=False, default=str)]


def users_for(run_id: str, tool_prefix: str, asof: str = ASOF) -> set:
    return {x["user"] for x in records_for(run_id, asof) if x["tool"].startswith(tool_prefix)}


# ---------------------------------------------------------------- 가짜 DART

@pytest.fixture
def fake_dart(home, monkeypatch):
    """관심 종목을 가상 회사 둘로 바꾸고, DART 를 tests/test_disclosure.py 의 가짜 응답으로 바꾼다.
    돌려주는 객체의 fail_times 를 정하면 그 횟수만큼 '네트워크 오류'를 낸 뒤 정상 응답한다."""
    import httpx
    from test_disclosure import fixture_client

    from rebal.core import paths
    from rebal.disclosure import service as disclosure

    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"}]},
        allow_unicode=True), encoding="utf-8")

    class Flaky:
        def __init__(self):
            self.inner = fixture_client()
            self.fail_times = 0
            self.failures = 0
            self.lock = threading.Lock()

        def _maybe_fail(self):
            with self.lock:
                if self.failures < self.fail_times:
                    self.failures += 1
                    raise httpx.ConnectError("가짜 네트워크 오류 (테스트)")

        def get_json(self, endpoint, params):
            self._maybe_fail()
            return self.inner.get_json(endpoint, params)

        def get_zip(self, endpoint, params):
            self._maybe_fail()
            return self.inner.get_zip(endpoint, params)

    flaky = Flaky()
    monkeypatch.setattr(disclosure, "live_client", lambda: flaky)
    return flaky


# ---------------------------------------------------------------- SSE

def read_sse(c: TestClient, run_id: str, timeout: float = 10.0) -> tuple[int, list[tuple[str, dict]]]:
    """진행 알림을 끝까지 읽는다. timeout 안에 연결이 닫히지 않으면 실패 (SSE 가 끝나지 않는 위험).
    돌려주는 값: (HTTP 상태, [(이벤트 이름, 데이터)])."""
    result: dict = {}

    def _read():
        try:
            with c.stream("GET", f"{API}/runs/{run_id}/events") as r:
                result["status"] = r.status_code
                events, name, data = [], "message", []
                for line in r.iter_lines():
                    if line == "":
                        if data:
                            raw = "\n".join(data)
                            try:
                                events.append((name, json.loads(raw)))
                            except ValueError:
                                events.append((name, {"raw": raw}))
                        name, data = "message", []
                    elif line.startswith("event:"):
                        name = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].strip())
                if data:
                    events.append((name, json.loads("\n".join(data))))
                result["events"] = events
        except Exception as e:  # noqa: BLE001 — 스레드 밖에서 보고
            result["error"] = e

    t = threading.Thread(target=_read, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), f"진행 알림이 {timeout}초 안에 끝나지 않음 (done 이벤트 뒤 연결이 닫혀야 함)"
    if "error" in result:
        raise result["error"]
    return result["status"], result.get("events", [])


def pg_only() -> bool:
    from rebal.db import session

    return session.database_url().startswith("postgresql")


__all__ = [n for n in dir() if not n.startswith("__")]
