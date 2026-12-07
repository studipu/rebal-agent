"""DB 관리 명령 (사람이 터미널에서).

    uv run python -m rebal.db status         어느 DB 에 연결되는지, 테이블별 행 수
    uv run python -m rebal.db import-files   F1 이전 파일 기록(run.json·approval.json·audit.jsonl)을 DB 로 옮김
    uv run python -m rebal.db reset --yes    모든 업무 데이터 삭제 (시연 초기화). 테이블 구조는 남김

테이블 구조 변경은 Alembic:  uv run alembic upgrade head / uv run alembic downgrade -1
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from sqlalchemy import func, select

from . import importer
from .models import Base
from .session import database_url, engine, reset_all


def _masked(url: str) -> str:
    return re.sub(r"//([^:/@]+):[^@]+@", r"//\1:***@", url)  # 비밀번호 가리기


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.db", description="DB 관리")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("import-files")
    r = sub.add_parser("reset")
    r.add_argument("--yes", action="store_true", help="정말 지운다")
    a = ap.parse_args(argv)

    if a.cmd == "status":
        eng = engine()
        with eng.connect() as c:
            counts = {t.name: c.execute(select(func.count()).select_from(t)).scalar() for t in Base.metadata.sorted_tables}
        print(json.dumps({"database": _masked(database_url()), "rows": counts}, ensure_ascii=False, indent=2))
    elif a.cmd == "import-files":
        print(json.dumps(importer.import_files(), ensure_ascii=False, indent=2))
    elif a.cmd == "reset":
        if not a.yes:
            print("모든 run·결재·실행 기록을 지웁니다. 정말이면 --yes 를 붙이세요.", file=sys.stderr)
            return 1
        reset_all()
        print("DB 초기화 완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
