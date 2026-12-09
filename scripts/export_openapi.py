"""API 응답 모양 문서(OpenAPI)를 파일로 저장한다 — 서버를 띄우지 않고 (F5).

    uv run python scripts/export_openapi.py            # frontend/src/api/openapi.json 에 저장
    uv run python scripts/export_openapi.py --check    # 저장된 파일이 지금 코드와 같은지만 확인 (다르면 종료 코드 1, CI 용)
    uv run python scripts/export_openapi.py --out 다른/경로.json

프론트(React)는 이 파일로 TypeScript 타입을 만든다. 정렬된 JSON + 마지막 줄바꿈이라 git diff 로 바뀐 곳이 바로 보인다.
API 를 바꿨으면 이 스크립트를 다시 돌려 함께 커밋한다 (CI 의 --check 가 빠뜨린 것을 잡는다).

실제 DB 보호: app.openapi() 는 DB 를 열지 않는다. 그래도 혹시 모를 import 부작용에 대비해 REBAL_HOME 이 없으면
빈 임시 폴더로 정하고, 끝날 때 DB 연결이 만들어지지 않았는지 확인한다 (만들어졌으면 오류).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "frontend" / "src" / "api" / "openapi.json"


def render() -> str:
    """지금 코드의 OpenAPI 문서 (정렬된 JSON 문자열, 마지막 줄바꿈 포함)."""
    os.environ.setdefault("REBAL_HOME", tempfile.mkdtemp(prefix="rebal-openapi-"))
    sys.path.insert(0, str(ROOT))
    from rebal.db import session

    had_engine = session._engine is not None  # (테스트처럼 이미 연결이 있는 프로세스에서 부를 때)
    from rebal.web.app import app

    spec = app.openapi()
    if not had_engine and session._engine is not None:  # 문서를 만드는 데 DB 가 필요하면 안 된다
        raise RuntimeError("OpenAPI 문서를 만드는 중에 DB 연결이 만들어졌습니다 (import 부작용 확인 필요)")
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scripts/export_openapi.py", description="OpenAPI 문서를 파일로 저장")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"저장할 파일 (기본 {DEFAULT_OUT.relative_to(ROOT)})")
    ap.add_argument("--check", action="store_true", help="저장하지 않고, 파일이 지금 코드와 같은지만 확인")
    a = ap.parse_args(argv)
    text = render()
    if a.check:
        if not a.out.is_file():
            print(f"없음: {a.out} — scripts/export_openapi.py 를 실행해 만들고 커밋하세요", file=sys.stderr)
            return 1
        if a.out.read_text(encoding="utf-8") != text:
            print(f"다름: {a.out} 이 지금 API 와 다릅니다 — scripts/export_openapi.py 를 실행해 다시 만들고 커밋하세요",
                  file=sys.stderr)
            return 1
        print(f"같음: {a.out}")
        return 0
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8")
    spec = json.loads(text)
    print(f"저장: {a.out} (경로 {len(spec['paths'])}개, 스키마 {len(spec['components']['schemas'])}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
