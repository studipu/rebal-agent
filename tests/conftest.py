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


@pytest.fixture
def home(tmp_path, monkeypatch):
    """임시 프로젝트 폴더 + 빈 DB + 테스트 계정. 기본 실행 주체는 작성자(preparer)."""
    shutil.copytree(ROOT / "config", tmp_path / "config")
    monkeypatch.setenv("REBAL_HOME", str(tmp_path))
    monkeypatch.setenv("REBAL_LLM_DISABLED", "1")
    import make_data

    make_data.main([])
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
