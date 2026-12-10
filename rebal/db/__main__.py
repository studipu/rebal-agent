"""DB 관리 명령 (사람이 터미널에서).

    uv run python -m rebal.db status         어느 DB 에 연결되는지, 테이블별 행 수
    uv run python -m rebal.db import-files   F1 이전 파일 기록(run.json·approval.json·audit.jsonl)을 DB 로 옮김
    uv run python -m rebal.db backfill-artifacts  F3 이전 run 의 산출 파일을 내려받기 목록(artifacts)에 올림
    uv run python -m rebal.db reset --yes    모든 업무 데이터 삭제 (시연 초기화). 테이블 구조는 남김
    uv run python -m rebal.db bootstrap-home REBAL_HOME(빈 볼륨)에 config·가상 데이터 준비. DB·계정은 건드리지 않음 (F6)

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


# F3 이전에 만든 run 은 산출 파일이 목록(artifacts)에 없어 새 API 로 내려받을 수 없다. 예전 화면이 내려주던 파일만 올린다
LEGACY_DOWNLOADS = ("order_sheet.xlsx", "order_email.eml", "briefing.md", "compliance_report.csv", "orders.csv")


def backfill_artifacts() -> dict:
    """F3 이전 run 의 산출 파일을 내려받기 목록에 올린다.

    결재 기록(approvals.file_hashes)에 해시가 고정된 파일은 지금 파일의 해시가 같을 때만 올린다.
    다르면(결재 뒤 파일이 바뀜) 올리지 않고 건너뛴 목록(skipped)에 적어 출력한다 — 바뀐 파일이
    결재된 것처럼 내려받기 목록에 오르지 않게.
    """
    from ..core import paths, runs
    from . import repo

    added, skipped = 0, []
    for meta in repo.list_runs():
        rid = meta["run_id"]
        have = {a["name"] for a in repo.list_artifacts(rid)}
        d = runs.run_dir(rid)
        appr = repo.get_approval(rid)
        pinned = {}  # 파일명 → 결재 때 고정한 해시
        if appr:
            pinned = {f: appr["files"][k] for k, f in (appr.get("file_names") or {}).items() if k in (appr["files"] or {})}
        for name in LEGACY_DOWNLOADS:
            if name in have or not (d / name).is_file():
                continue
            if name in pinned and paths.sha256_file(d / name) != pinned[name]:
                skipped.append({"run_id": rid, "file": name, "reason": "결재 때 해시와 다름"})
                continue
            runs.register_artifact(rid, name)
            added += 1
    return {"registered": added, "skipped": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.db", description="DB 관리")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("import-files")
    sub.add_parser("backfill-artifacts")
    sub.add_parser("bootstrap-home", help="REBAL_HOME 에 config·가상 데이터 준비 (계정은 만들지 않음)")
    r = sub.add_parser("reset")
    r.add_argument("--yes", action="store_true", help="정말 지운다")
    a = ap.parse_args(argv)

    if a.cmd == "bootstrap-home":  # DB 에 연결하지 않는다 (파일만)
        from ..core.bootstrap import bootstrap_home

        try:
            print(json.dumps(bootstrap_home(), ensure_ascii=False, indent=2))
        except RuntimeError as e:
            print(str(e), file=sys.stderr)
            return 1
    elif a.cmd == "status":
        eng = engine()
        with eng.connect() as c:
            counts = {t.name: c.execute(select(func.count()).select_from(t)).scalar() for t in Base.metadata.sorted_tables}
        print(json.dumps({"database": _masked(database_url()), "rows": counts}, ensure_ascii=False, indent=2))
    elif a.cmd == "import-files":
        print(json.dumps(importer.import_files(), ensure_ascii=False, indent=2))
    elif a.cmd == "backfill-artifacts":
        print(json.dumps(backfill_artifacts(), ensure_ascii=False, indent=2))
    elif a.cmd == "reset":
        if not a.yes:
            print("모든 run·결재·실행 기록을 지웁니다. 정말이면 --yes 를 붙이세요.", file=sys.stderr)
            return 1
        reset_all()
        print("DB 초기화 완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
