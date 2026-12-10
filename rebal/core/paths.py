"""프로젝트 경로와 설정 로딩.

모든 모듈은 경로를 직접 만들지 않고 이 모듈을 거친다.
테스트에서는 REBAL_HOME 환경변수로 임시 폴더를 루트로 바꿔 실제 outputs/를 건드리지 않는다.
"""

from __future__ import annotations

import hashlib
import os
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import yaml

DEFAULT_ASOF = date(2026, 12, 10)  # 시연 기준일 고정 (SPEC 4-1). 오늘 날짜를 쓰지 않는다.
PACKAGE_ROOT = Path(__file__).resolve().parents[2]  # rebal/core/paths.py → 저장소 루트


def root() -> Path:
    return Path(os.environ.get("REBAL_HOME", PACKAGE_ROOT))


def config_dir() -> Path:
    return root() / "config"


def data_dir() -> Path:
    return root() / "data"


def outputs_dir() -> Path:
    return root() / "outputs"


def outbox_dir() -> Path:
    return root() / "outbox"


def parse_asof(asof: str | date | None) -> date:
    if asof is None:
        return DEFAULT_ASOF
    if isinstance(asof, date):
        return asof
    s = asof.replace("-", "")
    return datetime.strptime(s, "%Y%m%d").date()


def ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def load_yaml(name: str) -> dict:
    with open(config_dir() / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_constraints() -> dict:
    return load_yaml("constraints.yaml")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=1)
def code_version() -> str:
    """현재 git commit (없으면 'uncommitted'). run.json에 기록해 어떤 코드로 계산했는지 남긴다.

    REBAL_CODE_VERSION 이 있으면 그 값을 쓴다 (F6: .git 이 없는 Docker 이미지에 빌드 때 커밋 해시를 넣는다).
    DB 칸(runs.code_version)이 40자라 앞 40자만 쓴다.
    """
    env = os.environ.get("REBAL_CODE_VERSION", "").strip()
    if env:
        return env[:40]
    head = PACKAGE_ROOT / ".git" / "HEAD"
    try:
        ref = head.read_text().strip()
        if ref.startswith("ref:"):
            ref_path = PACKAGE_ROOT / ".git" / ref.split(" ", 1)[1]
            return ref_path.read_text().strip()[:12] if ref_path.exists() else "uncommitted"
        return ref[:12]
    except OSError:
        return "unknown"
