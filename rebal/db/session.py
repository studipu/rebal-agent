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
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from ..core import paths

_engine: Engine | None = None
_engine_url: str | None = None
_Session: sessionmaker | None = None
_state: tuple[str, Engine, sessionmaker] | None = None  # (주소, 엔진, 세션 공장) — 잠금 밖에서 읽는 것은 이것뿐
_lock = threading.RLock()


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


def _current() -> tuple[str, Engine, sessionmaker]:
    """(주소, 엔진, 세션 공장) 한 벌. 설정(REBAL_DATABASE_URL / REBAL_HOME)이 바뀌면(테스트마다) 새로 만든다.

    여러 요청(스레드)이 처음에 동시에 와도 엔진은 하나, 스키마 확인(ensure_schema)도 한 번만 돌게 잠금으로 감싼다.
    잠금 밖에서는 한 벌짜리 튜플(_state)만 읽는다 → 엔진과 세션 공장이 서로 다른 벌에서 섞이지 않는다.
    """
    global _engine, _engine_url, _Session, _state
    url = database_url()
    st = _state
    if st is not None and st[0] == url:
        return st
    with _lock:
        st = _state
        if st is not None and st[0] == url:  # 기다리는 동안 다른 스레드가 이미 만들었다
            return st
        if st is not None:
            _state = _engine = _engine_url = _Session = None
            st[1].dispose()
        eng = _make_engine(url)
        try:
            ensure_schema(eng)
        except Exception:
            # DB 가 아직 안 떠 있으면(컨테이너 시작 순서) 여기서 실패한다. 반쯤 만든 엔진을 남기지 않고
            # 다음 호출에서 처음부터 다시 한다.
            eng.dispose()
            raise
        maker = sessionmaker(bind=eng, expire_on_commit=False)
        # 세션 공장 → 주소 → 엔진 순서로 채우고, 마지막에 한 벌을 한 번에 건다
        _Session = maker
        _engine_url = url
        _engine = eng
        _state = (url, eng, maker)
        return _state


def engine() -> Engine:
    """현재 설정에 맞는 엔진 (처음 부를 때 스키마를 최신으로 맞춘다)."""
    return _current()[1]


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
    s = _current()[2]()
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
