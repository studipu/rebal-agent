"""테스트 공통 준비.

모든 테스트는 임시 폴더를 프로젝트 루트(REBAL_HOME)로 삼는다.
config/ 를 복사하고 make_data 로 데이터를 새로 만들어, 실제 outputs/ 와 data/ 를 건드리지 않는다.
LLM은 기본으로 끈다 (REBAL_LLM_DISABLED=1). LLM 동작은 가짜 함수를 주입해 테스트한다.

DB: 기본은 임시 폴더 안의 새 SQLite 파일(state/rebal.db)이라 테스트끼리 섞이지 않는다.
REBAL_DATABASE_URL 로 PostgreSQL 을 주면(CI) 모든 테스트가 한 DB 를 같이 쓰므로, 시작할 때마다 비운다.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

# 안전망 (F3): 테스트 프로세스의 기본 REBAL_HOME 을 처음부터 빈 임시 폴더로 둔다.
# 테스트가 monkeypatch.undo() 등으로 home 의 설정을 실수로 되돌려도 실제 프로젝트 폴더(state/rebal.db)로
# 떨어지지 않고 이 빈 폴더를 보게 된다. (F3 작업 중 undo() 로 실제 DB 가 마이그레이션된 사고가 있었다)
os.environ["REBAL_HOME"] = tempfile.mkdtemp(prefix="rebal-test-default-")
os.environ["REBAL_LLM_DISABLED"] = "1"

# 안전망 (F8): PostgreSQL 로 돌릴 때 시험은 DB 를 통째로 비운다(session.reset_all).
# 개발 DB(rebal)·시연 DB(rebal_demo)를 실수로 가리키면 지워지므로, 이름이 _test 로 끝나는 DB 만 허용한다
# (허용 목록). DB 를 다른 곳에서 고르게 하는 libpq 설정(PGDATABASE 등)과 낯선 주소 옵션도 거절한다.
PG_TEST_QUERY_KEYS = {"sslmode", "connect_timeout", "application_name"}
PG_REDIRECT_ENV = ("PGDATABASE", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")


def pg_test_db_problem(url: str | None, env: dict) -> str | None:
    """시험에 써도 되는 DB 주소면 None, 아니면 거절 이유."""
    if not url:
        return None
    from sqlalchemy.engine import make_url

    u = make_url(url)
    if not u.drivername.startswith("postgresql"):
        return None
    if not (u.database or "").endswith("_test"):
        return f"시험용 PostgreSQL DB 이름은 _test 로 끝나야 합니다 (지금: {u.database!r}). 시험은 DB 를 비웁니다."
    if not u.host:
        return "시험용 PostgreSQL 주소에 host 가 필요합니다."
    extra = set(u.query) - PG_TEST_QUERY_KEYS
    if extra:
        return f"시험용 PostgreSQL 주소에 허용되지 않은 옵션: {sorted(extra)}"
    bad = [k for k in PG_REDIRECT_ENV if env.get(k)]
    if bad:
        return f"PostgreSQL 시험 중에는 {bad} 를 설정하지 마세요 (다른 DB 로 연결될 수 있음)."
    return None


_pg_problem = pg_test_db_problem(os.environ.get("REBAL_DATABASE_URL"), dict(os.environ))
if _pg_problem:
    pytest.exit(_pg_problem, returncode=4)


# ---------------- 시험 속도 (2026-12-14) ----------------
# 시험 하나마다 home 이 새 DB·계정 5개를 만든다. 시간의 대부분이 두 곳이었다 (시험 600여 개 × 매번):
# 1) 비밀번호 해시(argon2): 운영은 일부러 느린 설정이다. 시험 계정은 임시 DB 에만 있는 가짜라
#    가벼운 설정으로 바꾼다. 운영 설정은 PRODUCTION_HASHER 로 남겨 두고 test_auth 가 약해지지 않았는지 확인한다.
# 2) DB 구조 만들기(Alembic 마이그레이션 전체): SQLite 는 한 번 만든 최신 구조 파일을 복사해 쓰고,
#    이미 최신인 DB 는 마이그레이션 도구를 띄우지 않고 버전 표만 확인한다 (PostgreSQL 도 같은 DB 라 해당).
from argon2 import PasswordHasher  # noqa: E402

from rebal.auth import accounts as _accounts  # noqa: E402
from rebal.db import session as _session  # noqa: E402

PRODUCTION_HASHER = _accounts._ph
_accounts._ph = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)

_real_ensure_schema = _session.ensure_schema
_HEAD: list[str] = []


def _head_revision() -> str:
    if not _HEAD:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        from rebal.core import paths

        cfg = Config(str(paths.PACKAGE_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(paths.PACKAGE_ROOT / "migrations"))
        _HEAD.append(ScriptDirectory.from_config(cfg).get_current_head())
    return _HEAD[0]


def _fast_ensure_schema(eng) -> None:
    """이미 최신(head)이면 바로 끝, 아니면 원래대로 마이그레이션."""
    from sqlalchemy import inspect, text

    with eng.connect() as conn:
        if inspect(conn).has_table("alembic_version"):
            if conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == _head_revision():
                return
    _real_ensure_schema(eng)


_session.ensure_schema = _fast_ensure_schema
_SQLITE_TEMPLATE: list[Path] = []


def _sqlite_template() -> Path:
    """최신 구조만 있는 빈 SQLite 파일 (시험 프로세스에서 한 번 만든다)."""
    if not _SQLITE_TEMPLATE:
        from sqlalchemy import create_engine

        f = Path(tempfile.mkdtemp(prefix="rebal-test-template-")) / "rebal.db"
        eng = create_engine(f"sqlite:///{f}")
        _real_ensure_schema(eng)
        eng.dispose()
        _SQLITE_TEMPLATE.append(f)
    return _SQLITE_TEMPLATE[0]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """임시 프로젝트 폴더 + 빈 DB + 테스트 계정. 기본 실행 주체는 작성자(preparer)."""
    shutil.copytree(ROOT / "config", tmp_path / "config")
    monkeypatch.setenv("REBAL_HOME", str(tmp_path))
    monkeypatch.setenv("REBAL_LLM_DISABLED", "1")
    import make_data

    make_data.main([])
    if not os.environ.get("REBAL_DATABASE_URL"):  # SQLite: 최신 구조 파일을 복사해 시작 (마이그레이션 생략)
        (tmp_path / "state").mkdir(exist_ok=True)
        shutil.copyfile(_sqlite_template(), tmp_path / "state" / "rebal.db")
    from rebal.auth.principal import set_process_principal
    from rebal.db import session

    session.reset_all()
    users = _make_users()
    set_process_principal(users["preparer"])  # 별도 지정이 없으면 "작성자"가 실행한 것으로
    yield tmp_path
    set_process_principal(None)


PASSWORD = "test-password-1234"  # 테스트 전용 (임시 DB 에만 존재)


def _make_users() -> dict:
    """테스트용 가상 계정: 작성자, 승인자 2명, 열람자, 관리자, 에이전트 서비스 계정."""
    from rebal.auth import accounts

    out = {}
    for key, email, name, role in [("preparer", "prep@test.local", "작성자", "preparer"),
                                   ("approver", "appr@test.local", "승인자", "approver"),
                                   ("approver2", "appr2@test.local", "승인자2", "approver"),
                                   ("viewer", "view@test.local", "열람자", "viewer"),
                                   ("admin", "admin@test.local", "관리자", "admin")]:
        out[key] = accounts.principal_of(accounts.create_user(email, name, role, PASSWORD))
    out["agent"] = accounts.system_principal("agent")
    return out


@pytest.fixture
def users(home) -> dict:
    """역할별 Principal. home 이 만든 계정을 이메일로 다시 읽는다."""
    from rebal.auth import accounts
    from rebal.db import repo

    out = {k: accounts.principal_of(repo.get_user_by_email(e)) for k, e in
           [("preparer", "prep@test.local"), ("approver", "appr@test.local"), ("approver2", "appr2@test.local"),
            ("viewer", "view@test.local"), ("admin", "admin@test.local")]}
    out["agent"] = accounts.system_principal("agent")
    return out


@pytest.fixture
def drafted(home):
    """주문 메일 초안까지 만든(승인 대기) FUND-B run."""
    from rebal.rebalancing import service

    run_id, _ = run_until_sheet("FUND-B")
    service.draft_order_email(run_id)
    return run_id


@pytest.fixture
def trading(home):
    from rebal.core import paths

    return paths.load_constraints()["trading"]


def make_portfolio(rows, cash, fund_id="TEST"):
    """rows: [(ticker, quantity, price, target_weight)] 로 Portfolio를 직접 만든다."""
    from rebal.core import paths
    from rebal.rebalancing.portfolio import Portfolio

    df = pd.DataFrame(rows, columns=["ticker", "quantity", "price_krw", "target_weight"])
    df["name"] = df["ticker"]
    df["value_krw"] = df["quantity"] * df["price_krw"]
    nav = int(df["value_krw"].sum()) + cash
    df["weight"] = df["value_krw"] / nav
    df["drift"] = df["weight"] - df["target_weight"]
    df = df[["ticker", "name", "quantity", "price_krw", "value_krw", "weight", "target_weight", "drift"]]
    return Portfolio(fund_id, paths.DEFAULT_ASOF, cash, nav, df, 1 - df["target_weight"].sum())


def run_until_sheet(fund_id):
    from rebal.rebalancing import service

    r = service.compute_rebalance(fund_id)
    run_id = r["run_id"]
    sheet = service.write_order_sheet(run_id)
    return run_id, sheet
