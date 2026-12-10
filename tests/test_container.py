"""컨테이너 실행 준비 (F6). Docker 없이 확인할 수 있는 앱 쪽 약속.

- python -m rebal.web --host: 기본 127.0.0.1, 0.0.0.0 이면 브라우저를 열지 않음
- --no-worker 면 워커·예약이 이 프로세스에서 정말 돌지 않음 (api 컨테이너는 워커를 띄우지 않는다)
- Origin 허용 목록: REBAL_PUBLIC_ORIGINS(공개 주소, nginx 8080) 우선, 없으면 REBAL_WEB_PORT 기준
- Host 허용 목록은 그대로 (nginx 가 Host 를 넘긴다). Host: api 로 오면 거절 → 헬스 체크는 컨테이너 안 127.0.0.1 로
- GET /healthz: 로그인 없이 {status, db} 만. DB 가 안 되면 503, 오류 내용은 내지 않음
- python -m rebal.db bootstrap-home: 빈 REBAL_HOME 에 config·가상 데이터. 계정·DB 는 건드리지 않음
- 웹과 별도 프로세스 워커(python -m rebal.jobs worker)가 같은 DB(SQLite/PostgreSQL)로 함께 동작
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8765"
V1 = "/api/v1"


@pytest.fixture
def login(home):
    from rebal.auth.principal import set_process_principal
    from rebal.web import app as webapp

    set_process_principal(None)  # 웹 서버·워커에는 프로세스 기본 주체가 없다

    def make(email: str | None = None, base_url: str = BASE) -> TestClient:
        c = TestClient(webapp.app, base_url=base_url)
        c.csrf = None
        if email:
            from conftest import PASSWORD

            r = c.post(f"{V1}/auth/login", json={"email": email, "password": PASSWORD})
            assert r.status_code == 200, r.text
            c.csrf = r.json()["csrf"]
        return c

    return make


def request_fund(c, fund="FUND-B", **headers):
    return c.post(f"{V1}/runs", json={"kind": "rebalancing", "fund_id": fund},
                  headers={"X-CSRF-Token": c.csrf, **headers})


# ---------------- Origin / Host ----------------

def test_public_origins_replace_port_based_list(login, monkeypatch):
    monkeypatch.setenv("REBAL_PUBLIC_ORIGINS", " http://127.0.0.1:8080/ , HTTP://localhost:8080,, ")
    c = login("prep@test.local")
    assert request_fund(c, origin="http://127.0.0.1:8080").status_code == 201
    assert request_fund(c, origin="http://localhost:8080").status_code == 201
    # 공개 주소를 주면 내부 포트 기준 주소는 더 이상 받지 않는다 (8765·8000 직접 접속 화면에서 온 요청 거절)
    assert request_fund(c, origin="http://127.0.0.1:8765").status_code == 403
    assert request_fund(c, origin="http://api:8000").status_code == 403


def test_public_origins_have_no_wildcard(login, monkeypatch):
    monkeypatch.setenv("REBAL_PUBLIC_ORIGINS", "*")
    c = login("prep@test.local")
    assert request_fund(c, origin="http://evil.example").status_code == 403
    assert request_fund(c, origin="http://127.0.0.1:8765").status_code == 403


def test_empty_public_origins_falls_back_to_port(login, monkeypatch):
    monkeypatch.setenv("REBAL_PUBLIC_ORIGINS", " , ")
    monkeypatch.setenv("REBAL_WEB_PORT", "9000")
    c = login("prep@test.local")
    assert request_fund(c, origin="http://127.0.0.1:9000").status_code == 201
    assert request_fund(c, origin="http://127.0.0.1:8080").status_code == 403


def test_host_allow_list_unchanged_behind_proxy(login, monkeypatch):
    """nginx 가 Host 를 넘기면(127.0.0.1:8080) 통과, 내부 이름(api:8000)이나 다른 도메인은 거절."""
    monkeypatch.setenv("REBAL_PUBLIC_ORIGINS", "http://127.0.0.1:8080,http://localhost:8080")
    c = login("prep@test.local", base_url="http://127.0.0.1:8080")
    assert request_fund(c, origin="http://127.0.0.1:8080").status_code == 201
    anon = login()
    assert anon.get("/healthz", headers={"host": "localhost:8080"}).status_code == 200
    assert anon.get("/healthz", headers={"host": "api:8000"}).status_code == 400
    assert anon.get("/healthz", headers={"host": "evil.example"}).status_code == 400


# ---------------- /healthz ----------------

def test_healthz_ok_without_login(login):
    r = login(base_url="http://127.0.0.1:8000").get("/healthz")  # 컨테이너 안 헬스 체크와 같은 Host
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok"}
    assert r.headers["cache-control"] == "no-store"
    assert "/healthz" not in login().get(f"{V1}/openapi.json").json()["paths"]


def test_healthz_db_down_is_503_without_details(login, monkeypatch):
    from rebal.db import session

    def broken():
        raise RuntimeError("connection to secret-host:5432 password=hunter2 failed")

    monkeypatch.setattr(session, "engine", broken)
    r = login().get("/healthz")
    assert r.status_code == 503
    assert r.json() == {"status": "error", "db": "error"}
    assert "secret" not in r.text and "hunter2" not in r.text


def test_engine_retries_after_db_was_not_ready(home, tmp_path, monkeypatch):
    """컨테이너가 DB 보다 먼저 뜨면 첫 연결이 실패한다. 반쯤 만든 엔진을 남기지 않아 다음 호출에서 정상이 된다."""
    from sqlalchemy import text

    from rebal.db import session

    real = session.ensure_schema
    with monkeypatch.context() as m:
        m.setenv("REBAL_DATABASE_URL", f"sqlite:///{tmp_path / 'later.db'}")

        def not_ready(eng):
            raise ConnectionError("db not ready")

        m.setattr(session, "ensure_schema", not_ready)
        with pytest.raises(ConnectionError):
            session.engine()
        assert session._engine is None and session._Session is None
        m.setattr(session, "ensure_schema", real)
        with session.session_scope() as s:  # 처음부터 다시: 스키마 적용 + 세션 준비
            assert s.execute(text("SELECT count(*) FROM jobs")).scalar() == 0


# ---------------- python -m rebal.web 옵션 ----------------

class _Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *a, **k):
        self.calls.append((a, k))


@pytest.fixture
def web_main(home, monkeypatch):
    """python -m rebal.web main() 을 uvicorn 없이 부른다. 브라우저·워커 호출을 기록한다."""
    import uvicorn

    from rebal.jobs import worker
    from rebal.web import __main__ as webmain

    monkeypatch.setenv("REBAL_WEB_PORT", os.environ.get("REBAL_WEB_PORT", "8765"))  # main() 이 바꾸는 값을 되돌림
    monkeypatch.delenv("REBAL_PUBLIC_ORIGINS", raising=False)
    monkeypatch.delenv("REBAL_IN_CONTAINER", raising=False)
    rec = {"uvicorn": _Recorder(), "timer": _Recorder(), "start_thread": []}
    monkeypatch.setattr(uvicorn, "run", rec["uvicorn"])
    monkeypatch.setattr(webmain.threading, "Timer", lambda *a, **k: rec["timer"](*a, **k) or _NoTimer())
    real_start = worker.start_thread

    def start_thread(*a, **k):
        rec["start_thread"].append(k)
        return real_start(*a, **k)

    monkeypatch.setattr(worker, "start_thread", start_thread)
    return webmain.main, rec


class _NoTimer:
    def start(self):
        pass


def test_web_default_host_is_loopback_and_opens_browser(web_main):
    main, rec = web_main
    main(["--no-worker"])
    (args, kw), = rec["uvicorn"].calls
    assert kw["host"] == "127.0.0.1" and kw["port"] == 8765
    assert len(rec["timer"].calls) == 1


def test_web_host_all_interfaces_does_not_open_browser(web_main, monkeypatch, capsys):
    main, rec = web_main
    monkeypatch.setenv("REBAL_IN_CONTAINER", "1")
    assert main(["--host", "0.0.0.0", "--port", "8000", "--no-worker", "--no-schedule"]) == 0
    (args, kw), = rec["uvicorn"].calls
    assert kw["host"] == "0.0.0.0" and kw["port"] == 8000
    assert rec["timer"].calls == [] and rec["start_thread"] == []
    assert "REBAL_PUBLIC_ORIGINS" in capsys.readouterr().out  # 공개 주소를 안 줬다는 경고


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.0.10", "::", "::1"])
@pytest.mark.parametrize("flag", [None, "", "0", "true"])
def test_non_loopback_host_refused_outside_container(web_main, monkeypatch, capsys, host, flag):
    """컨테이너 밖(REBAL_IN_CONTAINER=1 이 아님)에서 루프백이 아닌 주소로 열면 LAN 에 열리므로 거절한다.
    ::1 은 Host 허용 목록에 없어 열어도 접속이 거절되니 루프백으로 치지 않는다."""
    main, rec = web_main
    if flag is not None:
        monkeypatch.setenv("REBAL_IN_CONTAINER", flag)
    assert main(["--host", host, "--no-worker"]) == 2
    assert rec["uvicorn"].calls == [] and rec["start_thread"] == [] and rec["timer"].calls == []
    assert "REBAL_IN_CONTAINER=1" in capsys.readouterr().err


def test_localhost_allowed_without_container_flag(web_main):
    main, rec = web_main
    assert main(["--host", "localhost", "--no-worker", "--no-browser"]) == 0
    assert rec["uvicorn"].calls[0][1]["host"] == "localhost"


def test_cli_refuses_all_interfaces_outside_container(home):
    """실제 python -m rebal.web 실행도 종료 코드 2 로 멈춘다 (서버를 띄우지 않음)."""
    env = {k: v for k, v in os.environ.items() if k != "REBAL_IN_CONTAINER"}
    assert env["REBAL_HOME"] == str(home)
    p = subprocess.run([sys.executable, "-m", "rebal.web", "--host", "0.0.0.0", "--port", "8799", "--no-worker"],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and "REBAL_IN_CONTAINER=1" in p.stderr


def _run_main_and_watch(main, monkeypatch, argv, wait_for_tick: bool):
    """uvicorn.run 대신 잠깐 기다리며, 그 사이 워커 반복(run_once)·예약(tick)이 불렸는지 기록한다."""
    import uvicorn

    from rebal.jobs import schedule, worker

    seen = {"tick": 0, "run_once": 0, "worker_threads": 0}
    ticked = threading.Event()

    def tick():
        seen["tick"] += 1
        ticked.set()
        return None

    def run_once(worker_id=None, now=None):
        seen["run_once"] += 1
        return None

    def fake_run(*a, **k):
        if wait_for_tick:
            ticked.wait(5)
        else:
            ticked.wait(1.5)  # 워커 poll(1초)보다 길게 기다려도 아무것도 안 불려야 한다
        seen["worker_threads"] = sum(t.name == "rebal-worker" and t.is_alive() for t in threading.enumerate())

    monkeypatch.setattr(schedule, "tick", tick)
    monkeypatch.setattr(worker, "run_once", run_once)
    monkeypatch.setattr(uvicorn, "run", fake_run)
    main(argv)
    return seen


def test_no_worker_really_turns_off_worker_and_schedule(web_main, monkeypatch):
    main, rec = web_main
    monkeypatch.setenv("REBAL_IN_CONTAINER", "1")
    before = sum(t.name == "rebal-worker" and t.is_alive() for t in threading.enumerate())
    seen = _run_main_and_watch(main, monkeypatch, ["--host", "0.0.0.0", "--no-worker", "--no-schedule"], False)
    assert rec["start_thread"] == []
    assert seen["tick"] == 0 and seen["run_once"] == 0
    assert seen["worker_threads"] == before


def test_no_schedule_keeps_worker_but_not_schedule(web_main, monkeypatch):
    main, rec = web_main
    seen = _run_main_and_watch(main, monkeypatch, ["--no-browser", "--no-schedule"], False)
    assert rec["start_thread"] == [{"with_schedule": False}]
    assert seen["run_once"] >= 1 and seen["tick"] == 0


def test_default_runs_schedule(web_main, monkeypatch):
    """대조군: 아무 옵션이 없으면 예약 확인(tick)이 실제로 불린다 → 위 두 테스트의 '안 불림'이 의미 있다."""
    main, rec = web_main
    seen = _run_main_and_watch(main, monkeypatch, ["--no-browser"], True)
    assert rec["start_thread"] == [{"with_schedule": True}]
    assert seen["tick"] >= 1


# ---------------- 볼륨 첫 실행 준비 ----------------

def test_bootstrap_home_fills_empty_volume(tmp_path, monkeypatch, capsys):
    import json

    from rebal.core import bootstrap
    from rebal.db.__main__ import main

    vol = tmp_path / "vol"
    vol.mkdir()
    monkeypatch.setenv("REBAL_HOME", str(vol))
    assert main(["bootstrap-home"]) == 0
    printed = capsys.readouterr().out  # make_data 의 안내 줄 다음에 결과 JSON
    out = json.loads(printed[printed.index("\n{") + 1:] if not printed.startswith("{") else printed)
    assert out["home"] == str(vol) and out["data_created"] is True
    assert sorted(out["config_copied"]) == sorted(p.name for p in (ROOT / "config").glob("*.yaml"))
    for name in bootstrap.DIRS:
        assert (vol / name).is_dir()
    assert all(f.is_file() for f in bootstrap.demo_data_files())
    assert not (vol / "state" / "rebal.db").exists()  # DB 에 연결하지 않는다 (계정도 만들지 않음)
    assert not any((vol / "state").iterdir())

    # 두 번째: 있는 것은 그대로 (설정을 고쳐 둔 것도 덮어쓰지 않음)
    (vol / "config" / "watchlist.yaml").write_text("# 사용자가 고친 설정\n", encoding="utf-8")
    holdings = bootstrap.demo_data_files()[1]
    mtime = holdings.stat().st_mtime_ns
    assert bootstrap.bootstrap_home() == {"home": str(vol), "config_copied": [], "data_created": False}
    assert (vol / "config" / "watchlist.yaml").read_text(encoding="utf-8") == "# 사용자가 고친 설정\n"
    assert holdings.stat().st_mtime_ns == mtime


def test_bootstrap_home_refuses_without_rebal_home_or_repo_root(monkeypatch, capsys):
    """거절이 깨져도 실제 저장소 폴더(data/ 등)에 쓰지 않도록, 쓰기 함수들을 먼저 실패하게 바꿔 두고 시험한다."""
    from pathlib import Path as _P

    from rebal.core import bootstrap, paths
    from rebal.db.__main__ import main

    def must_not_write(*a, **k):
        raise AssertionError("거절해야 하는데 파일을 쓰려 했습니다")

    with monkeypatch.context() as m:
        m.setattr(bootstrap, "_make_data", must_not_write)
        m.setattr(bootstrap.shutil, "copy2", must_not_write)
        m.setattr(_P, "mkdir", must_not_write)
        m.setenv("REBAL_HOME", "")
        assert main(["bootstrap-home"]) == 1
        m.setenv("REBAL_HOME", str(paths.PACKAGE_ROOT))
        assert main(["bootstrap-home"]) == 1
    assert "REBAL_HOME" in capsys.readouterr().err


# ---------------- 별도 프로세스 워커 ----------------

def test_separate_worker_processes_share_the_queue(login, home):
    """api(워커 없음)가 요청을 큐에 넣고, 별도 프로세스 워커 두 개가 같은 DB 에서 나눠 처리한다.
    (PostgreSQL 이면 SKIP LOCKED, SQLite 면 조건부 UPDATE. REBAL_DATABASE_URL 이 있으면 그 DB 로 돈다)"""
    from rebal.jobs import queue

    c = login("prep@test.local")
    jobs = [request_fund(c, fund).json() for fund in ("FUND-A", "FUND-B")]
    assert all(queue.get_job(j["job_id"])["status"] == "queued" for j in jobs)  # 웹에서는 아무도 처리하지 않음

    env = dict(os.environ)
    assert env["REBAL_HOME"] == str(home)  # 하위 프로세스도 임시 폴더(와 같은 DB)를 본다
    cmd = [sys.executable, "-m", "rebal.jobs", "worker", "--once", "--no-schedule"]
    procs = [subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
             for _ in range(2)]
    outs = [p.communicate(timeout=180)[0] for p in procs]
    assert all(p.returncode == 0 for p in procs), outs

    done = [queue.get_job(j["job_id"]) for j in jobs]
    assert [d["status"] for d in done] == ["done", "done"], outs
    assert all(d["attempts"] == 1 for d in done)  # 한 작업을 두 워커가 잡지 않음
    assert all("처리한 작업: 1개" in o for o in outs), outs  # 두 프로세스가 하나씩 (이 테스트 프로세스는 처리 안 함)
    for j in jobs:
        r = c.get(f"{V1}/runs/{j['run_id']}")
        assert r.status_code == 200 and r.json()["status"] not in ("queued", "running")


# ---------------- 코드 버전 · 워커 시작 기록 ----------------

def test_code_version_from_env(home, monkeypatch):
    """.git 이 없는 이미지: 빌드 때 넣은 REBAL_CODE_VERSION 을 쓴다. 없으면 예전처럼 .git 에서."""
    from rebal.core import paths, runs

    paths.code_version.cache_clear()
    try:
        monkeypatch.setenv("REBAL_CODE_VERSION", "  " + "a1b2c3d4" * 6 + "  ")  # 48자 → DB 칸 40자에 맞춤
        assert paths.code_version() == ("a1b2c3d4" * 6)[:40]
        rid, _ = runs.create(paths.DEFAULT_ASOF, "FUND-A", "rebalancing", {})
        from rebal.db import repo

        assert repo.get_run(rid)["code_version"] == ("a1b2c3d4" * 6)[:40]
        paths.code_version.cache_clear()
        monkeypatch.setenv("REBAL_CODE_VERSION", " ")
        assert paths.code_version() != ""  # 비어 있으면 .git (또는 unknown/uncommitted)
    finally:
        paths.code_version.cache_clear()


def test_worker_start_log_has_kind_not_secrets(home, monkeypatch, caplog):
    import logging

    from rebal.core import paths
    from rebal.jobs import worker

    monkeypatch.setattr(worker, "run_once", lambda *a, **k: None)
    paths.code_version.cache_clear()
    try:
        monkeypatch.setenv("REBAL_CODE_VERSION", "deadbeef1234")
        with caplog.at_level(logging.INFO, logger="rebal.jobs"):
            worker.serve(worker_id="w-test", with_schedule=False, once=True)
        line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("워커 시작"))
        assert "id=w-test" in line and "예약=꺼짐" in line and "코드=deadbeef1234" in line
        assert "DB=" + ("postgresql" if os.environ.get("REBAL_DATABASE_URL") else "sqlite") in line

        # PostgreSQL 주소의 사용자·비밀번호·호스트는 찍지 않는다 (DB 에 연결하지 않고 종류만 읽는다)
        caplog.clear()
        monkeypatch.setenv("REBAL_DATABASE_URL", "postgresql+psycopg://rebal:s3cr3t-pw@db-host:5432/rebal")
        assert worker.db_kind() == "postgresql"
        monkeypatch.setenv("REBAL_DATABASE_URL", "not a url")
        assert worker.db_kind() == "unknown"
    finally:
        paths.code_version.cache_clear()


def test_worker_start_log_line_printed_by_cli_without_password(home, monkeypatch):
    """실제 python -m rebal.jobs worker --once 출력에도 시작 한 줄이 있고 비밀번호·주소가 없다."""
    env = dict(os.environ, REBAL_CODE_VERSION="cafe1234")
    assert env["REBAL_HOME"] == str(home)
    p = subprocess.run([sys.executable, "-m", "rebal.jobs", "worker", "--once", "--no-schedule"], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    out = p.stdout + p.stderr
    assert "워커 시작" in out and "예약=꺼짐" in out and "코드=cafe1234" in out
    url = os.environ.get("REBAL_DATABASE_URL", "")
    if url:
        assert url not in out and ":rebal@" not in out and "localhost" not in out


def test_engine_concurrent_first_calls_make_one_engine(home, tmp_path, monkeypatch):
    """첫 요청이 여러 개 동시에 와도 엔진은 하나, 스키마 확인은 한 번. 세션도 바로 쓸 수 있다 (TypeError 없음)."""
    import time

    from sqlalchemy import text

    from rebal.db import session

    real_schema, real_make = session.ensure_schema, session._make_engine
    calls = {"schema": 0, "make": 0}

    def slow_schema(eng):
        calls["schema"] += 1
        time.sleep(0.3)  # 틈을 넓혀 다른 스레드가 끼어들 기회를 준다
        real_schema(eng)

    def counted_make(url):
        calls["make"] += 1
        return real_make(url)

    n = 8
    barrier = threading.Barrier(n)
    engines, errors = [], []

    def hit(i):
        try:
            barrier.wait()
            if i % 2:
                engines.append(session.engine())
            else:
                with session.session_scope() as s:  # 엔진·세션 공장 사이 틈이 있으면 여기서 TypeError
                    s.execute(text("SELECT 1"))
                engines.append(session.engine())
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))

    with monkeypatch.context() as m:
        m.setenv("REBAL_DATABASE_URL", f"sqlite:///{tmp_path / 'concurrent.db'}")
        m.setattr(session, "ensure_schema", slow_schema)
        m.setattr(session, "_make_engine", counted_make)
        ts = [threading.Thread(target=hit, args=(i,)) for i in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
    assert errors == []
    assert len(engines) == n and len({id(e) for e in engines}) == 1
    assert calls == {"schema": 1, "make": 1}
