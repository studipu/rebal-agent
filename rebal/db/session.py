"""DB 연결과 트랜잭션.

어느 DB 를 쓰나
- 환경변수 REBAL_DATABASE_URL 이 있으면 그 DB (예: postgresql+psycopg://rebal:rebal@localhost:5432/rebal)
- 없으면 프로젝트 안의 SQLite 파일 state/rebal.db  → Docker 없이도 CLI·MCP·테스트가 그대로 돈다

스키마(테이블 구조)는 처음 연결할 때 Alembic 마이그레이션을 최신까지 적용해 맞춘다 (ensure_schema).
테스트도 이 경로를 그대로 타므로, 테스트가 돌 때마다 마이그레이션도 함께 검증된다.

사용법:
    with session_scope() as s:      # 블록이 끝나면 commit, 예외가 나면 rollback (트랜잭션)
        s.add(Run(...))
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from ..core import paths

_engine: Engine | None = None
_engine_url: str | None = None
_Session: sessionmaker | None = None


def database_url() -> str:
    from dotenv import load_dotenv

    load_dotenv(paths.root() / ".env", override=False)  # .env 에 적어 둔 REBAL_DATABASE_URL 도 읽는다
    url = os.environ.get("REBAL_DATABASE_URL")
    if url:
        return url
    f = paths.root() / "state" / "rebal.db"
    f.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{f}"


def _make_engine(url: str) -> Engine:
    eng = create_engine(url, future=True)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite 는 외래키 검사가 기본으로 꺼져 있다
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return eng


def engine() -> Engine:
    """현재 설정(REBAL_DATABASE_URL / REBAL_HOME)에 맞는 엔진. 설정이 바뀌면(테스트마다) 새로 만든다."""
    global _engine, _engine_url, _Session
    url = database_url()
    if _engine is None or url != _engine_url:
        if _engine is not None:
            _engine.dispose()
        _engine, _engine_url = _make_engine(url), url
        ensure_schema(_engine)
        _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def ensure_schema(eng: Engine) -> None:
    """Alembic 마이그레이션을 최신(head)까지 적용한다. 이미 최신이면 아무것도 하지 않는다."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(paths.PACKAGE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(paths.PACKAGE_ROOT / "migrations"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn  # env.py 가 새 연결을 만들지 않고 이 연결을 쓴다
        command.upgrade(cfg, "head")


@contextmanager
def session_scope() -> Iterator[Session]:
    engine()
    s = _Session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def reset_all() -> None:
    """모든 업무 데이터를 지운다 (시연 초기화·테스트용). 테이블 구조는 남긴다."""
    from .models import Base

    with engine().begin() as conn:
        for t in reversed(Base.metadata.sorted_tables):  # 자식 테이블부터
            conn.execute(text(f"DELETE FROM {t.name}"))
