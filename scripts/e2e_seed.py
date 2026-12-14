"""E2E 시험 준비 (F7): 새 임시 REBAL_HOME·빈 DB 에 시연 데이터와 **시험용 가짜 계정**을 만든다.

    REBAL_E2E=1 REBAL_HOME=<새 임시 폴더> [REBAL_DATABASE_URL=<빈 시험 DB>] uv run python scripts/e2e_seed.py

안전장치 (하나라도 걸리면 아무것도 만들지 않고 종료 코드 2, 이유는 stderr 에 한 줄. 주소·비밀번호는 내지 않음):
- REBAL_E2E=1 이 아니면 거절
- REBAL_HOME: 명시돼 있고, 저장소 폴더(또는 그 안)가 아니고, 심볼릭 링크가 아니고, 없거나 **빈 폴더**일 때만.
  (실제 데이터 폴더나 ~ 를 잘못 줘도 비어 있지 않아 거절된다.) 만든 뒤 하위 폴더(state/·config/ 등)가 링크면 거절
- DB 주소 (허용 목록 방식):
  - SQLite: 파일이 REBAL_HOME 안일 때만. 쿼리(?uri=true 등)·file: 형식·메모리 DB 는 거절
  - PostgreSQL: DB 이름이 rebal_e2e 또는 rebal_<이름>_e2e 일 때만. 호스트가 주소에 있어야 하고,
    주소 쿼리는 sslmode·connect_timeout·application_name 만 (dbname·service·options·host 등 접속 대상을 바꾸는 키 거절),
    환경 변수 PGDATABASE·PGSERVICE·PGSERVICEFILE·PGOPTIONS 가 있으면 거절 (주소와 다른 DB 로 붙을 수 있어서)
  - 그 밖의 DB 는 거절
- DB 가 비어 있지 않으면(사용자나 run 이 하나라도 있으면) 거절 → 같은 DB 로 두 번 실행해도 거절.
  이 검사는 스키마를 바꾸기 전에 한다 (실제 DB 를 잘못 가리켜도 마이그레이션이 먼저 돌지 않게)

하는 일
1. bootstrap-home (config·가상 데이터), 관심 종목을 가상 회사로 바꿈, state/e2e_home 표시 파일
   (표시 파일이 있어야 가짜 DART(REBAL_DART_FAKE=1)가 켜진다: rebal/disclosure/e2e_fake.py)
2. DB 스키마 최신으로
3. 계정 5개 (작성자·승인자 2·열람자·관리자). rebal.auth.accounts.create_user 를 그대로 쓴다 (비밀번호 규칙 등 정책 동일)
4. 무작위 비밀번호는 $REBAL_HOME/state/e2e_accounts.json (권한 0600) 에만 적는다. 화면(stdout/stderr)에는 아무것도 내지 않는다.

정리: 시험이 끝나면 임시 REBAL_HOME 폴더를 지운다. PostgreSQL 이면 시험마다 새 DB(컨테이너)를 쓰고 버린다.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ACCOUNTS_FILE = "e2e_accounts.json"
# (키, 이메일, 이름, 역할) — 시험용 가상 인물
E2E_USERS = [
    ("author", "author@e2e.test", "시험작성", "preparer"),
    ("approver1", "approver1@e2e.test", "시험승인1", "approver"),
    ("approver2", "approver2@e2e.test", "시험승인2", "approver"),
    ("viewer", "viewer@e2e.test", "시험열람", "viewer"),
    ("admin", "admin@e2e.test", "시험관리", "admin"),
]


class SeedRefused(Exception):
    pass


def _inside(p: Path, root: Path) -> bool:
    p, root = p.resolve(), root.resolve()
    return p == root or p.is_relative_to(root)


PG_NAME = re.compile(r"rebal(_\w+)?_e2e")
PG_QUERY_OK = {"sslmode", "connect_timeout", "application_name"}
PG_ENV_BLOCK = ("PGDATABASE", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")
HOME_SUBDIRS = ("config", "data", "outputs", "outbox", "state")


def check_flag() -> None:
    if os.environ.get("REBAL_E2E") != "1":
        raise SeedRefused("REBAL_E2E=1 일 때만 실행합니다 (E2E 시험 전용)")


def check_home() -> Path:
    """REBAL_HOME: 명시, 저장소 밖, 링크 아님, 없거나 빈 폴더."""
    from rebal.core import paths

    raw = os.environ.get("REBAL_HOME", "").strip()
    if not raw:
        raise SeedRefused("REBAL_HOME 을 새 임시 폴더로 지정하세요")
    home = Path(raw)
    if _inside(home, paths.PACKAGE_ROOT):
        raise SeedRefused("REBAL_HOME 이 저장소 폴더(또는 그 안)입니다. 저장소 밖 임시 폴더를 쓰세요")
    if home.is_symlink():
        raise SeedRefused("REBAL_HOME 이 심볼릭 링크입니다. 새 빈 폴더를 쓰세요")
    if home.exists():
        if not home.is_dir():
            raise SeedRefused("REBAL_HOME 이 폴더가 아닙니다")
        if any(home.iterdir()):
            raise SeedRefused("REBAL_HOME 이 빈 폴더가 아닙니다. 매번 새 빈 폴더를 쓰세요")
    return home


def check_subdirs(home: Path) -> None:
    """만든 뒤: 하위 폴더가 다른 곳(예: 저장소 state/)으로 가는 링크면 거절."""
    for name in HOME_SUBDIRS:
        d = home / name
        if d.is_symlink() or (d.exists() and not _inside(d, home)):
            raise SeedRefused(f"REBAL_HOME/{name} 이 링크입니다 (다른 폴더에 쓰지 않음)")


def check_db_url(home: Path):
    """DB 주소를 허용 목록으로 확인한다 (연결하지 않음). 통과하면 SQLAlchemy URL 을 돌려준다."""
    from sqlalchemy.engine import make_url

    from rebal.db.session import database_url

    url = make_url(database_url())
    backend = url.get_backend_name()
    if backend == "sqlite":
        db = url.database or ""
        if url.query or not db or db == ":memory:" or db.startswith("file:"):
            raise SeedRefused("SQLite 는 REBAL_HOME 안의 파일 경로만 씁니다 (쿼리·file:·메모리 DB 거절)")
        if not _inside(Path(db), home):
            raise SeedRefused("SQLite DB 파일이 REBAL_HOME 밖입니다 (실제 DB 금지)")
    elif backend == "postgresql":
        if not PG_NAME.fullmatch(url.database or ""):
            raise SeedRefused("PostgreSQL DB 이름은 rebal_e2e 또는 rebal_<이름>_e2e 만 씁니다")
        if not url.host:
            raise SeedRefused("PostgreSQL 주소에 호스트를 적으세요")
        bad = sorted(set(url.query) - PG_QUERY_OK)
        if bad:
            raise SeedRefused(f"PostgreSQL 주소의 쿼리 키 {', '.join(bad)} 는 쓸 수 없습니다 (접속 대상이 바뀔 수 있음)")
        env = [k for k in PG_ENV_BLOCK if os.environ.get(k)]
        if env:
            raise SeedRefused(f"환경 변수 {', '.join(env)} 를 지우고 실행하세요 (주소와 다른 DB 로 붙을 수 있음)")
    else:
        raise SeedRefused(f"지원하지 않는 DB 종류: {backend}")
    return url


def check_db_empty(url) -> None:
    """DB 가 비어 있는지 스키마를 건드리지 않는 별도 연결로 읽기만 한다."""
    from sqlalchemy import create_engine, func, inspect, select, table

    eng = create_engine(url)
    try:
        with eng.connect() as c:
            names = set(inspect(c).get_table_names())
            for t in ("users", "runs"):
                if t in names and c.execute(select(func.count()).select_from(table(t))).scalar():
                    raise SeedRefused(f"DB 가 비어 있지 않습니다 ({t} 에 행이 있음). 새 빈 DB 를 쓰세요")
    finally:
        eng.dispose()


def check_target() -> Path:
    """만들기 전에 확인한다 (순서: 표시 → 폴더 → DB 주소 → DB 비었나)."""
    check_flag()
    home = check_home()
    url = check_db_url(home)
    check_db_empty(url)
    return home


def _write_secret_file(path: Path, data: dict) -> None:
    """처음부터 0600 으로 만든다 (만든 뒤 chmod 하면 잠깐 다른 사람이 읽을 수 있는 틈이 생김). 있으면 실패."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.chmod(path, 0o600)  # umask 와 상관없이


def seed() -> Path:
    import yaml

    from rebal.auth import accounts
    from rebal.core import bootstrap, paths
    from rebal.db import session
    from rebal.disclosure import e2e_fake

    home = check_target()
    with contextlib.redirect_stdout(io.StringIO()):  # make_data 안내 줄도 내지 않는다
        bootstrap.bootstrap_home()
    check_subdirs(home)
    (paths.config_dir() / "watchlist.yaml").write_text(
        "# E2E 시험용 가상 회사 (scripts/e2e_seed.py)\n" + yaml.safe_dump(e2e_fake.WATCHLIST, allow_unicode=True),
        encoding="utf-8")
    (paths.config_dir() / "disclosure_funds.yaml").write_text(
        "funds:\n  - fund_id: E2E-FUND\n    name: 시험 펀드\n    asof: '2026-01-01'\n"
        "    cash_krw: 100000\n    positions:\n"
        "      - {stock_code: '990010', name: 가상전자, quantity: 10, valuation_price_krw: 10000}\n"
        "      - {stock_code: '990020', name: 가상바이오, quantity: 10, valuation_price_krw: 20000}\n",
        encoding="utf-8")
    e2e_fake.marker_path().write_text("E2E 시험용 임시 폴더 (scripts/e2e_seed.py)\n", encoding="utf-8")
    session.engine()  # 스키마 최신으로

    out = {"note": "E2E 시험용 가상 계정. 이 임시 폴더·DB 밖에서 쓰지 말 것", "accounts": []}
    for key, email, name, role in E2E_USERS:
        pw = secrets.token_urlsafe(18)
        accounts.create_user(email, name, role, pw)
        out["accounts"].append({"key": key, "email": email, "name": name, "role": role, "password": pw})
    # 펀드 공시 화면용: 가짜 DART(가상 회사 둘)의 공시를 저장해 둔다 (네트워크 없음)
    from datetime import date

    from rebal.disclosure import store

    r = store.ingest(date(2026, 12, 8), date(2026, 12, 8), client=e2e_fake.FakeDartClient(), throttle=0,
                     llm_fn=e2e_fake.summary_llm)
    if r["status"] != "ok":
        raise SystemExit(f"E2E 공시 저장 실패: {r['error']}")
    f = paths.root() / "state" / ACCOUNTS_FILE
    _write_secret_file(f, out)
    return f


def main(argv=None) -> int:
    try:
        seed()
    except SeedRefused as e:
        print(f"e2e_seed 거절: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
