"""컨테이너 시작 때 시연용 PostgreSQL 데이터베이스가 없으면 만든다 (F6). 여러 번 돌려도 결과가 같다.

compose 의 시연 인스턴스는 개발용 `rebal` 데이터베이스와 섞이지 않게 같은 db 컨테이너 안의 `rebal_demo` 를 쓴다.
db 컨테이너를 개발에도 쓰므로 이미 초기화된 볼륨(pgdata)에는 POSTGRES_DB 설정이 다시 적용되지 않는다 → 여기서 만든다.
테이블은 만들지 않는다 (alembic upgrade head 가 한다). 계정도 만들지 않는다 — 시연 계정은 사람이 만든다.
"""

from __future__ import annotations

import os
import time


def ensure_database() -> None:
    url = os.environ.get("REBAL_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        return
    import psycopg
    from psycopg import sql
    from sqlalchemy.engine import make_url

    u = make_url(url)
    name = u.database
    kw = dict(host=u.host or "localhost", port=u.port or 5432, user=u.username, password=u.password,
              dbname="postgres", autocommit=True, connect_timeout=5)
    for attempt in range(30):  # db 컨테이너가 막 떠서 아직 접속을 못 받을 때를 대비해 잠깐 기다린다
        try:
            with psycopg.connect(**kw) as c:
                if c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is None:
                    try:
                        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
                        print(f"[ensure_database] 데이터베이스 {name} 를 만들었습니다.", flush=True)
                    except (psycopg.errors.DuplicateDatabase, psycopg.errors.UniqueViolation):
                        pass  # 두 컨테이너가 동시에 만들려 한 경우 (경쟁 시점에 따라 둘 중 하나로 온다)
            return
        except psycopg.OperationalError:
            if attempt == 29:
                raise
            time.sleep(1)


if __name__ == "__main__":
    ensure_database()
