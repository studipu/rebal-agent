"""실행(run) 단위 저장소 — 공통 (SPEC 10장).

MCP 도구들은 업무 데이터를 에이전트를 거쳐 주고받지 않는다. 첫 단계가 결과를 run 폴더에 저장하고
run_id만 돌려준다. 이후 도구는 run_id로 저장된 결과를 다시 읽는다 (SPEC 0-2 원칙 2).

run_id = <YYYYMMDD>_<대상>_<순번>   예) 20261210_FUND-B_01, 20261210_BRIEF_01
폴더   = outputs/<YYYY-MM-DD>/<run_id>/   (run.json 에 메타데이터)

업무별 저장 형식(주문 계획, 공시 목록 등)은 각 기능 패키지가 이 모듈 위에 얹는다.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from . import paths

RUN_ID_RE = re.compile(r"^(\d{8})_([A-Z0-9-]+)_(\d{2})$")


def run_dir(run_id: str) -> Path:
    m = RUN_ID_RE.match(run_id)
    if not m:
        raise ValueError(f"run_id 형식 오류: {run_id} (예: 20261210_FUND-B_01)")
    asof = datetime.strptime(m.group(1), "%Y%m%d").date()
    return paths.outputs_dir() / asof.isoformat() / run_id


def asof_of(run_id: str) -> str:
    return run_id[:8]


def new_run_id(asof: date, subject: str) -> str:
    base = paths.outputs_dir() / asof.isoformat()
    prefix = f"{paths.ymd(asof)}_{subject}_"
    seq = 1
    if base.exists():
        seqs = [int(p.name[len(prefix):]) for p in base.iterdir() if p.is_dir() and p.name.startswith(prefix)
                and p.name[len(prefix):].isdigit()]
        seq = max(seqs, default=0) + 1
    return f"{prefix}{seq:02d}"


def create(asof: date, subject: str, kind: str, meta: dict) -> tuple[str, Path]:
    """새 run 폴더를 만들고 run.json 에 공통 메타데이터를 기록한다."""
    run_id = new_run_id(asof, subject)
    d = run_dir(run_id)
    d.mkdir(parents=True, exist_ok=False)
    write_meta(run_id, {
        "run_id": run_id,
        "kind": kind,  # rebalancing / disclosure ...
        "asof": asof.isoformat(),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "code_version": paths.code_version(),
        **meta,
        "steps": meta.get("steps", {}),
    })
    return run_id, d


def file_hashes(files: dict[str, Path]) -> dict:
    root = paths.root()
    out = {}
    for k, v in files.items():
        try:
            rel = str(v.relative_to(root))
        except ValueError:
            rel = str(v)
        out[k] = {"path": rel, "sha256": paths.sha256_file(v)}
    return out


def read_meta(run_id: str) -> dict:
    f = run_dir(run_id) / "run.json"
    if not f.exists():
        raise FileNotFoundError(f"run 없음: {run_id}")
    return json.loads(f.read_text(encoding="utf-8"))


def write_meta(run_id: str, meta: dict) -> None:
    (run_dir(run_id) / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str),
                                              encoding="utf-8")


def update_step(run_id: str, step: str, value) -> dict:
    meta = read_meta(run_id)
    meta.setdefault("steps", {})[step] = value
    write_meta(run_id, meta)
    return meta


def write_json(run_id: str, name: str, obj) -> Path:
    p = run_dir(run_id) / name
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return p


def read_json(run_id: str, name: str):
    return json.loads((run_dir(run_id) / name).read_text(encoding="utf-8"))
