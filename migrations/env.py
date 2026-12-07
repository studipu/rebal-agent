"""Alembic 실행 환경.

- 접속 주소: rebal.db.session.database_url() (REBAL_DATABASE_URL 또는 state/rebal.db)
- 비교 기준: rebal.db.models 의 테이블 정의 (autogenerate 가 둘을 비교해 마이그레이션 초안을 만든다)
- 앱이 시작할 때는 session.ensure_schema() 가 이미 연 연결을 넘겨준다 (config.attributes["connection"]).
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

from rebal.db.models import Base
from rebal.db.session import database_url

config = context.config
target_metadata = Base.metadata


def run_with(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite 는 ALTER 가 약해서 표를 새로 만드는 방식으로
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


conn = config.attributes.get("connection")
if conn is not None:  # 앱(ensure_schema)에서 호출: 로깅 설정을 건드리지 않는다
    run_with(conn)
elif context.is_offline_mode():  # SQL 문만 출력: uv run alembic upgrade head --sql
    context.configure(url=database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:  # 터미널에서 uv run alembic ...
    if config.config_file_name:
        fileConfig(config.config_file_name)
    with create_engine(database_url()).connect() as c:
        run_with(c)
        c.commit()
