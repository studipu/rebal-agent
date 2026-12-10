"""데이터 폴더(REBAL_HOME) 첫 실행 준비 (F6, Docker 볼륨용).

    uv run python -m rebal.db bootstrap-home

컨테이너의 REBAL_HOME 은 처음에 빈 볼륨이다. 여기서 업무에 필요한 파일만 채운다.
- config/ : 저장소의 config/*.yaml 중 **없는 파일만** 복사 (이미 있는 설정은 덮어쓰지 않는다)
- data/   : 시연 기준일(2026-12-10)의 가상 데이터(가격·보유내역·목표 비중)가 없으면 scripts/make_data.py 로 만든다
- outputs/ outbox/ state/ : 빈 폴더

하지 않는 것
- 계정·토큰을 만들지 않는다 (사람 전용: python -m rebal.auth). DB 에 연결하지도 않는다 (DB 구조는 alembic upgrade head).
- REBAL_HOME 이 없으면 거절한다: 저장소 폴더(실제 data/·state/)에 쓰지 않게.
여러 번 불러도 같다 (있는 것은 그대로 둔다). 모든 데이터는 가상이다.
"""

from __future__ import annotations

import importlib.util
import os
import shutil

from . import paths

DIRS = ("config", "data", "outputs", "outbox", "state")


def demo_data_files() -> list:
    d, s = paths.data_dir(), paths.ymd(paths.DEFAULT_ASOF)
    return [d / "vendor" / f"prices_{s}.csv", d / "admin" / f"holdings_{s}.xlsx", d / "model" / f"target_weights_{s}.csv"]


def _make_data() -> None:
    """scripts/make_data.py 를 불러 기본 기준일 데이터를 만든다 (현재 REBAL_HOME 의 data/ 에)."""
    spec = importlib.util.spec_from_file_location("rebal_make_data", paths.PACKAGE_ROOT / "scripts" / "make_data.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("scripts/make_data.py 를 찾을 수 없습니다")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main([])


def bootstrap_home() -> dict:
    if not os.environ.get("REBAL_HOME", "").strip():
        raise RuntimeError("REBAL_HOME 이 설정되지 않았습니다. 데이터 폴더를 REBAL_HOME 으로 지정하세요.")
    home = paths.root()
    if home.resolve() == paths.PACKAGE_ROOT.resolve():
        raise RuntimeError("REBAL_HOME 이 저장소 폴더입니다. 별도 데이터 폴더를 지정하세요.")
    for name in DIRS:
        (home / name).mkdir(parents=True, exist_ok=True)

    copied = []
    for src in sorted((paths.PACKAGE_ROOT / "config").glob("*.yaml")):
        dst = paths.config_dir() / src.name
        if not dst.exists():
            shutil.copy2(src, dst)
            copied.append(src.name)

    data_created = False
    if not all(f.is_file() for f in demo_data_files()):
        _make_data()
        data_created = True
    return {"home": str(home), "config_copied": copied, "data_created": data_created}
