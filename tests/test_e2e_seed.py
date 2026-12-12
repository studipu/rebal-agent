"""E2E 시험 준비 (F7): scripts/e2e_seed.py 안전장치와 가짜 DART (REBAL_DART_FAKE).

- 시드는 새 임시 REBAL_HOME·빈 DB 에서만 계정을 만든다. 거절 경우마다 아무것도 만들지 않는지 본다.
  거절이 깨져도 실제 저장소·실제 DB 에 쓰지 못하게, 거절 시험에서는 쓰기 함수와 DB 연결을 먼저 실패하게 바꿔 둔다.
- 비밀번호는 0600 파일에만. 화면 출력(stdout/stderr)은 없다.
- 가짜 DART 는 REBAL_E2E=1 + REBAL_DART_FAKE=1 + 시드가 만든 표시 파일이 모두 있을 때만 켜진다.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "scripts" / "e2e_seed.py"
BASE = "http://127.0.0.1:8767"
V1 = "/api/v1"


@pytest.fixture
def target(tmp_path, monkeypatch):
    """새 빈 임시 REBAL_HOME + 그 안의 새 SQLite DB.

    PostgreSQL 시드는 DB 이름이 rebal_e2e / rebal_<이름>_e2e 인 빈 DB 에서만 된다 (허용 목록).
    공용 시험 DB(conftest 의 REBAL_DATABASE_URL)는 이름이 맞지 않아 쓰지 않는다. PG 주소 검사는 주소만으로 시험하고,
    "비어 있지 않은 DB 거절"은 conftest DB 로, 실제 PG 시드는 REBAL_E2E_TEST_PG_URL 이 있을 때만 시험한다.
    """
    home = tmp_path / "e2e-home"
    home.mkdir()
    monkeypatch.setenv("REBAL_HOME", str(home))
    monkeypatch.delenv("REBAL_DATABASE_URL", raising=False)
    monkeypatch.setenv("REBAL_E2E", "1")
    monkeypatch.setenv("REBAL_LLM_DISABLED", "1")
    monkeypatch.delenv("REBAL_DART_FAKE", raising=False)
    for k in ("PGDATABASE", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"):
        monkeypatch.delenv(k, raising=False)
    from rebal.auth.principal import set_process_principal

    set_process_principal(None)
    yield home
    set_process_principal(None)


def run_seed(env_extra: dict | None = None):
    env = dict(os.environ, **(env_extra or {}))
    return subprocess.run([sys.executable, str(SEED)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)


def accounts_file(home: Path) -> Path:
    return home / "state" / "e2e_accounts.json"


def load_seed_module():
    sys.path.insert(0, str(ROOT / "scripts"))
    import e2e_seed

    return e2e_seed


# ---------------- 성공 ----------------

def test_seed_creates_accounts_silently_with_private_file(target):
    from rebal.auth import accounts

    p = run_seed()
    assert p.returncode == 0, p.stderr
    assert p.stdout == "" and p.stderr == ""  # 화면 출력 없음

    f = accounts_file(target)
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    data = json.loads(f.read_text(encoding="utf-8"))
    accs = data["accounts"]
    assert [(a["key"], a["email"], a["role"]) for a in accs] == [
        ("author", "author@e2e.test", "preparer"), ("approver1", "approver1@e2e.test", "approver"),
        ("approver2", "approver2@e2e.test", "approver"), ("viewer", "viewer@e2e.test", "viewer"),
        ("admin", "admin@e2e.test", "admin")]
    pws = [a["password"] for a in accs]
    assert len(set(pws)) == 5 and all(len(pw) >= 20 for pw in pws)  # 무작위, 서로 다름
    for a in accs:
        assert a["password"] not in p.stdout + p.stderr
        assert accounts.authenticate(a["email"], a["password"]) is not None  # 같은 DB 에 정책대로 만들어짐

    # 준비된 것: 가상 데이터·가상 관심 종목·가짜 DART 표시 파일
    assert (target / "data" / "vendor" / "prices_20261210.csv").is_file()
    assert "가상전자" in (target / "config" / "watchlist.yaml").read_text(encoding="utf-8")
    assert (target / "state" / "e2e_home").is_file()


def test_seed_into_new_folder_that_does_not_exist_yet(target, tmp_path):
    new = tmp_path / "not-yet" / "home"
    p = run_seed({"REBAL_HOME": str(new)})
    assert p.returncode == 0, p.stderr
    assert accounts_file(new).is_file()


def test_seed_twice_is_refused(target):
    assert run_seed().returncode == 0
    before = accounts_file(target).read_bytes()
    p = run_seed()
    assert p.returncode == 2 and "e2e_seed 거절" in p.stderr and p.stdout == ""
    assert accounts_file(target).read_bytes() == before  # 덮어쓰지 않음


@pytest.mark.skipif(not os.environ.get("REBAL_E2E_TEST_PG_URL"),
                    reason="빈 PG 시험 DB(rebal_*_e2e) 주소를 REBAL_E2E_TEST_PG_URL 로 줄 때만")
def test_seed_on_empty_pg_e2e_db(target):
    """CI 처럼 빈 rebal_e2e DB 가 있을 때: 시드 성공, 같은 DB 로 다시 하면 거절."""
    url = os.environ["REBAL_E2E_TEST_PG_URL"]
    p = run_seed({"REBAL_DATABASE_URL": url})
    assert p.returncode == 0, p.stderr
    assert p.stdout == "" and p.stderr == ""
    p2 = run_seed({"REBAL_DATABASE_URL": url, "REBAL_HOME": str(target.parent / "second")})
    assert p2.returncode == 2 and "비어 있지 않습니다" in p2.stderr


# ---------------- 거절 (아무것도 만들지 않음) ----------------

@pytest.fixture
def guarded(target, monkeypatch):
    """거절 시험용: 거절이 깨져도 쓰지 못하게 쓰기 함수·DB 연결을 실패하게 바꿔 둔다."""
    import sqlalchemy

    e2e_seed = load_seed_module()
    from rebal.auth import accounts
    from rebal.core import bootstrap

    def must_not(*a, **k):
        raise AssertionError("거절해야 하는데 진행했습니다")

    monkeypatch.setattr(bootstrap, "bootstrap_home", must_not)
    monkeypatch.setattr(accounts, "create_user", must_not)
    monkeypatch.setattr(e2e_seed, "_write_secret_file", must_not)
    monkeypatch.setattr(sqlalchemy, "create_engine", must_not)  # 주소·폴더만 보고 거절, DB 에 연결하지 않음
    return e2e_seed, must_not


def _refused(e2e_seed, capsys, words: str):
    assert e2e_seed.main([]) == 2
    out = capsys.readouterr()
    assert out.out == "" and words in out.err, out.err
    assert "s3cretpw" not in out.err  # 주소의 비밀번호를 내지 않음


def test_refused_without_e2e_flag(guarded, monkeypatch, capsys):
    e2e_seed, _ = guarded
    for v in (None, "", "0", "true"):
        if v is None:
            monkeypatch.delenv("REBAL_E2E", raising=False)
        else:
            monkeypatch.setenv("REBAL_E2E", v)
        _refused(e2e_seed, capsys, "REBAL_E2E=1")


def test_refused_without_home_or_in_repo(guarded, monkeypatch, capsys):
    e2e_seed, _ = guarded
    monkeypatch.setenv("REBAL_HOME", "")
    _refused(e2e_seed, capsys, "REBAL_HOME")
    for p in (ROOT, ROOT / "state", ROOT / "outputs" / "x"):
        monkeypatch.setenv("REBAL_HOME", str(p))
        _refused(e2e_seed, capsys, "저장소 폴더")


def test_refused_unless_new_empty_real_folder(guarded, target, tmp_path, monkeypatch, capsys):
    """실제 데이터 폴더·~ 처럼 비어 있지 않은 폴더, 링크, 파일은 거절 (watchlist 등을 덮어쓰지 않게)."""
    e2e_seed, _ = guarded
    (target / "config").mkdir()
    (target / "config" / "watchlist.yaml").write_text("# 실제 설정\n", encoding="utf-8")
    _refused(e2e_seed, capsys, "빈 폴더가 아닙니다")
    assert (target / "config" / "watchlist.yaml").read_text(encoding="utf-8") == "# 실제 설정\n"

    monkeypatch.setenv("REBAL_HOME", str(Path.home()))
    _refused(e2e_seed, capsys, "빈 폴더가 아닙니다")

    empty = tmp_path / "empty"
    empty.mkdir()
    link = tmp_path / "link-home"
    link.symlink_to(empty, target_is_directory=True)
    monkeypatch.setenv("REBAL_HOME", str(link))
    _refused(e2e_seed, capsys, "심볼릭 링크")

    f = tmp_path / "a-file"
    f.write_text("x", encoding="utf-8")
    monkeypatch.setenv("REBAL_HOME", str(f))
    _refused(e2e_seed, capsys, "폴더가 아닙니다")


def test_subdir_links_refused(target, tmp_path):
    """만든 뒤 state/ 등이 다른 곳(예: 저장소 state/)으로 가는 링크면 거절."""
    e2e_seed = load_seed_module()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (target / "state").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(e2e_seed.SeedRefused, match="state"):
        e2e_seed.check_subdirs(target)
    (target / "state").unlink()
    (target / "state").mkdir()
    e2e_seed.check_subdirs(target)  # 진짜 폴더면 통과


def _home_db(home: Path, *parts: str) -> str:
    return str(home.joinpath(*parts))


@pytest.mark.parametrize("url", [
    "sqlite:///{repo}/state/rebal.db",            # 실제 DB
    "sqlite:///{tmp}/elsewhere.db",               # REBAL_HOME 밖
    "sqlite:///relative.db",                      # 상대 경로 (작업 폴더 기준 → 밖)
    "sqlite:///file:{home}/state/x.db?uri=true",  # uri 형식
    "sqlite:///{home}/state/x.db?mode=ro",        # 쿼리
    "sqlite://",                                  # 메모리
    "sqlite:///:memory:",
])
def test_refused_sqlite_urls(guarded, target, tmp_path, monkeypatch, capsys, url):
    e2e_seed, _ = guarded
    monkeypatch.setenv("REBAL_DATABASE_URL", url.format(repo=ROOT, tmp=tmp_path, home=target))
    _refused(e2e_seed, capsys, "SQLite")


PG_OK = "postgresql+psycopg://u:s3cretpw@localhost:5432"


@pytest.mark.parametrize("url, words", [
    (f"{PG_OK}/rebal_demo", "rebal_e2e"),
    (f"{PG_OK}/rebal", "rebal_e2e"),                       # 개발 DB
    (f"{PG_OK}/rebal_seokyoon", "rebal_e2e"),              # 개인 시험 DB
    (f"{PG_OK}/", "rebal_e2e"),                            # 이름 없음 → PGDATABASE·사용자 이름 기본값
    (f"{PG_OK}/?dbname=rebal_demo", "rebal_e2e"),          # 이름이 쿼리에
    (f"{PG_OK}/rebal_e2e_x", "rebal_e2e"),
    (f"{PG_OK}/xrebal_e2e", "rebal_e2e"),
    (f"{PG_OK}/rebal-x_e2e", "rebal_e2e"),
    (f"{PG_OK}/rebal_e2e?dbname=rebal_demo", "dbname"),
    (f"{PG_OK}/rebal_e2e?service=prod", "service"),
    (f"{PG_OK}/rebal_e2e?options=-csearch_path%3Dother", "options"),
    (f"{PG_OK}/rebal_e2e?host=other-host", "host"),
    (f"{PG_OK}/rebal_e2e?hostaddr=10.0.0.1", "hostaddr"),
    (f"{PG_OK}/rebal_e2e?port=5433", "port"),
    ("postgresql+psycopg:///rebal_e2e", "호스트"),           # 호스트 없음 → PGHOST·소켓
    ("mysql+pymysql://u:s3cretpw@localhost/rebal_e2e", "지원하지 않는"),
])
def test_refused_pg_urls(guarded, monkeypatch, capsys, url, words):
    e2e_seed, _ = guarded
    monkeypatch.setenv("REBAL_DATABASE_URL", url)
    _refused(e2e_seed, capsys, words)


@pytest.mark.parametrize("var", ["PGDATABASE", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"])
def test_refused_pg_env_overrides(guarded, monkeypatch, capsys, var):
    e2e_seed, _ = guarded
    monkeypatch.setenv("REBAL_DATABASE_URL", f"{PG_OK}/rebal_e2e")
    monkeypatch.setenv(var, "rebal_demo")
    _refused(e2e_seed, capsys, var)


@pytest.mark.parametrize("url", [
    f"{PG_OK}/rebal_e2e", f"{PG_OK}/rebal_ci_e2e", f"{PG_OK}/rebal_seokyoon_e2e",
    f"{PG_OK}/rebal_e2e?sslmode=disable&connect_timeout=5&application_name=e2e",
])
def test_allowed_pg_urls_pass_address_check(target, monkeypatch, url):
    e2e_seed = load_seed_module()
    monkeypatch.setenv("REBAL_DATABASE_URL", url)
    assert e2e_seed.check_db_url(target).database.endswith("_e2e")  # 주소 검사만 (연결하지 않음)


def test_allowed_sqlite_inside_home(target, monkeypatch):
    e2e_seed = load_seed_module()
    monkeypatch.setenv("REBAL_DATABASE_URL", f"sqlite:///{target / 'state' / 'other.db'}")
    e2e_seed.check_db_url(target)


def test_non_empty_db_refused_without_schema_change(home, monkeypatch):
    """사용자가 있는 DB 면 거절 (SQLite·PG 둘 다 이 시험 DB 로). 스키마를 바꾸지 않는 별도 연결로 읽기만 한다."""
    from sqlalchemy.engine import make_url

    from rebal.db import session

    e2e_seed = load_seed_module()

    def must_not(*a, **k):
        raise AssertionError("마이그레이션 전에 거절해야 합니다")

    url = make_url(session.database_url())
    monkeypatch.setattr(session, "ensure_schema", must_not)
    monkeypatch.setattr(session, "engine", must_not)
    with pytest.raises(e2e_seed.SeedRefused, match="비어 있지 않습니다"):
        e2e_seed.check_db_empty(url)


# ---------------- 가짜 DART ----------------

def _seeded(target) -> dict:
    assert run_seed().returncode == 0
    return {a["key"]: a for a in json.loads(accounts_file(target).read_text(encoding="utf-8"))["accounts"]}


def _login(acc) -> TestClient:
    from rebal.web import app as webapp

    c = TestClient(webapp.app, base_url=BASE)
    r = c.post(f"{V1}/auth/login", json={"email": acc["email"], "password": acc["password"]})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    return c


def test_fake_dart_runs_disclosure_without_network(target, monkeypatch):
    from rebal.disclosure import dart
    from rebal.jobs import worker

    accs = _seeded(target)
    monkeypatch.setenv("REBAL_DART_FAKE", "1")
    monkeypatch.setenv("REBAL_WEB_PORT", "8767")
    monkeypatch.delenv("DART_API_KEY", raising=False)

    def no_network(*a, **k):
        raise AssertionError("가짜 DART 모드에서 실제 DART 를 부르면 안 됩니다")

    monkeypatch.setattr(dart.DartClient, "get_json", no_network)
    monkeypatch.setattr(dart.DartClient, "get_zip", no_network)

    c = _login(accs["author"])
    assert c.get(f"{V1}/status").json()["dart_key"] is True  # 화면의 공시 실행 단추가 열림
    r = c.post(f"{V1}/runs", json={"kind": "disclosure", "asof": "2026-12-10"})
    assert r.status_code == 201, r.text
    rid = r.json()["run_id"]
    while worker.run_once("e2e-test"):
        pass
    d = c.get(f"{V1}/runs/{rid}").json()
    assert d["status"] == "draft", d
    assert d["disclosure"]["analysis"]["counts"]["high"] == 2  # 화면이 받는 요약
    from rebal.core import runs

    a = runs.read_json(rid, "analysis.json")  # 항목 상세는 산출 파일에서
    names = {it["corp_name"] for it in a["items"]}
    assert names == {"가상전자", "가상바이오"}
    assert all(it.get("extracted") for it in a["items"] if it["importance"] == "high")  # 수치까지

    # 같은 기준일을 다시 돌리면 이미 본 공시라 새 공시 0건, 다른 날이면 다시 나온다
    r2 = c.post(f"{V1}/runs", json={"kind": "disclosure", "asof": "2026-12-11"})
    while worker.run_once("e2e-test"):
        pass
    d2 = c.get(f"{V1}/runs/{r2.json()['run_id']}").json()
    assert d2["disclosure"]["analysis"]["counts"]["high"] == 2
    r3 = c.post(f"{V1}/runs", json={"kind": "disclosure", "asof": "2026-12-10"})
    while worker.run_once("e2e-test"):
        pass
    d3 = c.get(f"{V1}/runs/{r3.json()['run_id']}").json()
    assert d3["status"] == "done" and d3["disclosure"]["analysis"] is None, d3  # 새 공시 없음: 분석 없이 끝


@pytest.mark.parametrize("missing", ["e2e_flag", "marker"])
def test_fake_dart_refused_outside_e2e_home(target, monkeypatch, missing):
    """REBAL_DART_FAKE=1 만 있고 E2E 조건이 안 맞으면 실제 DART 로 넘어가지 않고 거절한다."""
    from rebal.core.service_base import Refused
    from rebal.disclosure import dart, e2e_fake, service

    _seeded(target)
    monkeypatch.setenv("REBAL_DART_FAKE", "1")
    monkeypatch.setenv("DART_API_KEY", "would-be-real-key")
    monkeypatch.setattr(dart, "DartClient", lambda *a, **k: (_ for _ in ()).throw(AssertionError("실제 DART")))
    if missing == "e2e_flag":
        monkeypatch.setenv("REBAL_E2E", "0")
    else:
        e2e_fake.marker_path().unlink()
    assert not e2e_fake.active()
    with pytest.raises(Refused, match="E2E 시험 전용"):
        service.live_client()


def test_fake_dart_off_by_default(target, monkeypatch):
    from rebal.disclosure import e2e_fake

    _seeded(target)
    monkeypatch.delenv("REBAL_DART_FAKE", raising=False)
    assert not e2e_fake.requested() and not e2e_fake.active()


# ---------------- 단계 지연 (REBAL_E2E_STEP_DELAY_MS) ----------------

@pytest.fixture
def fresh_delay_log(monkeypatch):
    from rebal.jobs import pipeline

    monkeypatch.setattr(pipeline, "_delay_ignored_logged", False)
    return pipeline


def test_step_delay_off_by_default_and_outside_e2e_home(target, fresh_delay_log, monkeypatch, caplog):
    """운영 경로: 변수가 없으면 0. 변수가 있어도 E2E 시험 폴더(REBAL_E2E=1 + 표시 파일)가 아니면 0, 로그 한 번."""
    import logging

    pipeline = fresh_delay_log
    monkeypatch.delenv("REBAL_E2E_STEP_DELAY_MS", raising=False)
    assert pipeline.e2e_step_delay() == 0
    monkeypatch.setenv("REBAL_E2E_STEP_DELAY_MS", "1000")
    with caplog.at_level(logging.WARNING, logger="rebal.jobs"):
        assert pipeline.e2e_step_delay() == 0  # 표시 파일 없음 (시드 전)
        assert pipeline.e2e_step_delay() == 0
    ignored = [r for r in caplog.records if "REBAL_E2E_STEP_DELAY_MS 무시" in r.getMessage()]
    assert len(ignored) == 1  # 로그는 한 줄만

    _seeded(target)
    monkeypatch.setenv("REBAL_E2E", "0")
    assert pipeline.e2e_step_delay() == 0


def test_step_delay_values_and_cap(target, fresh_delay_log, monkeypatch):
    pipeline = fresh_delay_log
    _seeded(target)
    for raw, expected in [("1200", 1.2), (" 250 ", 0.25), ("0", 0), ("99999", 5.0), ("-5", 0), ("abc", 0), ("1.5", 0)]:
        monkeypatch.setenv("REBAL_E2E_STEP_DELAY_MS", raw)
        assert pipeline.e2e_step_delay() == expected, raw


def test_step_delay_within_heartbeat_and_lock_timeout():
    from rebal.jobs import pipeline, queue

    longest = max(len(s) for s in pipeline.STEPS.values())
    assert pipeline.STEP_DELAY_MAX_MS / 1000 < pipeline.HEARTBEAT_EVERY
    assert longest * pipeline.STEP_DELAY_MAX_MS / 1000 < queue.LOCK_TIMEOUT.total_seconds() / 10


@pytest.mark.parametrize("kind", ["rebalancing", "disclosure"])
def test_step_delay_runs_each_step_one_at_a_time(target, fresh_delay_log, monkeypatch, kind):
    """지연 중에는 지금 단계만 '실행 중'이고 앞 단계는 끝, 뒤 단계는 대기 → 화면(SSE)이 단계를 하나씩 본다.
    heartbeat 를 아주 자주 보내게 해도(지연 중에도 heartbeat 스레드가 돎) 작업을 잃지 않고 끝난다."""
    import time as _time

    from rebal.db import repo
    from rebal.jobs import worker

    pipeline = fresh_delay_log
    accs = _seeded(target)
    monkeypatch.setenv("REBAL_E2E_STEP_DELAY_MS", "200")
    monkeypatch.setenv("REBAL_DART_FAKE", "1")
    monkeypatch.setenv("REBAL_WEB_PORT", "8767")
    monkeypatch.setattr(pipeline, "HEARTBEAT_EVERY", 0.05)
    seen = []
    real_sleep = _time.sleep

    class _T:
        @staticmethod
        def sleep(sec):
            seen.append((sec, [(s["step"], s["status"]) for s in repo.list_steps(rid)]))
            real_sleep(sec)

    monkeypatch.setattr(pipeline, "time", _T)
    c = _login(accs["author"])
    body = {"kind": "rebalancing", "fund_id": "FUND-A"} if kind == "rebalancing" else {"kind": "disclosure",
                                                                                         "asof": "2026-12-10"}
    r = c.post(f"{V1}/runs", json=body)
    assert r.status_code == 201, r.text
    rid = r.json()["run_id"]
    t0 = _time.monotonic()
    assert worker.run_once("e2e-delay")["status"] == "done"
    names = [n for n, _ in pipeline.STEPS[kind]]
    assert _time.monotonic() - t0 >= 0.2 * len(names) * 0.9
    assert [sec for sec, _ in seen] == [0.2] * len(names)
    for i, (_, steps) in enumerate(seen):
        st = dict(steps)
        assert [n for n in names if st[n] == "running"] == [names[i]]
        assert all(st[n] == "done" for n in names[:i]) and all(st[n] == "pending" for n in names[i + 1:])
    assert c.get(f"{V1}/runs/{rid}").json()["status"] == ("draft" if kind == "disclosure" else "pending_review")


def test_no_delay_env_means_no_sleep_in_pipeline(users, monkeypatch):
    """운영 경로(변수 없음): 파이프라인이 한 번도 기다리지 않는다."""
    from rebal.jobs import pipeline, worker

    monkeypatch.delenv("REBAL_E2E_STEP_DELAY_MS", raising=False)
    calls = []

    class _T:
        @staticmethod
        def sleep(sec):
            calls.append(sec)

    monkeypatch.setattr(pipeline, "time", _T)
    from rebal.jobs import service as js

    a, _ = js.request_run(users["preparer"], "rebalancing", {"fund_id": "FUND-A"})
    assert worker.run_once("no-delay")["status"] == "done"
    assert calls == []
    assert a["run_id"]


def test_e2e_home_ready_needs_explicit_home_outside_repo(target, fresh_delay_log, monkeypatch):
    """.env 등에 REBAL_E2E=1 이 잘못 들어가도 REBAL_HOME 이 없거나 저장소 안이면 가짜 DART·단계 지연이 켜지지 않는다."""
    from rebal.core import paths
    from rebal.disclosure import e2e_fake

    pipeline = fresh_delay_log
    _seeded(target)
    monkeypatch.setenv("REBAL_DART_FAKE", "1")
    monkeypatch.setenv("REBAL_E2E_STEP_DELAY_MS", "100")
    assert e2e_fake.e2e_home_ready() and e2e_fake.active() and pipeline.e2e_step_delay() == 0.1

    # 표시 파일은 그대로인데 그 폴더를 "저장소"로 보게 하면 꺼진다
    monkeypatch.setattr(paths, "PACKAGE_ROOT", target.parent)
    assert not e2e_fake.e2e_home_ready() and not e2e_fake.active() and pipeline.e2e_step_delay() == 0


@pytest.mark.parametrize("home_env", [None, "", "  "])
def test_e2e_home_ready_false_without_home(target, monkeypatch, home_env):
    from rebal.disclosure import e2e_fake

    _seeded(target)
    if home_env is None:
        monkeypatch.delenv("REBAL_HOME")
    else:
        monkeypatch.setenv("REBAL_HOME", home_env)
    monkeypatch.setenv("REBAL_DART_FAKE", "1")
    assert not e2e_fake.e2e_home_ready() and not e2e_fake.active()
