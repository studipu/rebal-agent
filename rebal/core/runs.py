"""실행(run) 단위 저장소 — 공통 (SPEC 10장).

MCP 도구들은 업무 데이터를 에이전트를 거쳐 주고받지 않는다. 첫 단계가 결과를 저장하고
run_id만 돌려준다. 이후 도구는 run_id로 저장된 결과를 다시 읽는다 (SPEC 0-2 원칙 2).

run_id = <YYYYMMDD>_<대상>_<순번>   예) 20261210_FUND-B_01, 20261210_BRIEF_01

어디에 무엇을 저장하나 (F1부터)
- run 메타데이터·단계별 상태  → DB (runs, run_steps 테이블)   ← 예전 run.json
- 산출 파일(주문 csv, 주문지 xlsx, 메일, 브리핑 …) → 폴더 outputs/<YYYY-MM-DD>/<run_id>/

업무별 저장 형식(주문 계획, 공시 목록 등)은 각 기능 패키지가 이 모듈 위에 얹는다.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from ..db import repo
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
    """같은 기준일·대상의 다음 순번. DB 기록과 폴더를 둘 다 본다 (DB 이전 전에 만든 폴더와 겹치지 않게)."""
    base = paths.outputs_dir() / asof.isoformat()
    prefix = f"{paths.ymd(asof)}_{subject}_"
    seqs = [repo.max_seq(asof, subject)]
    if base.exists():
        seqs += [int(p.name[len(prefix):]) for p in base.iterdir() if p.is_dir() and p.name.startswith(prefix)
                 and p.name[len(prefix):].isdigit()]
    return f"{prefix}{max(seqs) + 1:02d}"


def create(asof: date, subject: str, kind: str, meta: dict, run_id: str | None = None) -> tuple[str, Path]:
    """새 run 을 DB 에 기록하고 산출 파일을 둘 폴더를 만든다. 지금 요청한 주체를 작성자로 남긴다 (F2).

    run_id 를 주면(F3) 새로 만들지 않고, API 가 실행 요청 때 미리 만들어 둔(예약한) run 에 내용을 채운다.
    API 는 요청 즉시 run_id 를 돌려줘야 하는데, 실제 계산은 나중에 워커가 하기 때문이다.
    """
    from ..auth.principal import current

    if run_id is not None:
        return _fill_reserved(run_id, asof, subject, kind, meta)
    run_id = new_run_id(asof, subject)
    d = run_dir(run_id)
    d.mkdir(parents=True, exist_ok=False)
    meta = dict(meta)
    steps = meta.pop("steps", {})
    p = current()
    repo.create_run(run_id, kind, asof, subject, datetime.now().replace(microsecond=0), paths.code_version(),
                    meta, steps, created_by_id=p.user_id if p else None)
    return run_id, d


def _fill_reserved(run_id: str, asof: date, subject: str, kind: str, meta: dict) -> tuple[str, Path]:
    """예약된 run 에 업무 내용을 채운다. 엉뚱한 run 을 덮어쓰지 않게 종류·기준일·대상을 확인하고,
    이미 결재 대상이 된 run(초안이 만들어진 run)은 건드리지 않는다."""
    cur = repo.get_run(run_id)
    if cur is None:
        raise FileNotFoundError(f"run 없음: {run_id}")
    if cur["kind"] != kind or not run_id.startswith(f"{paths.ymd(asof)}_{subject}_"):
        raise ValueError(f"{run_id} 는 {kind} {subject} {asof} 의 run 이 아님")
    if repo.get_approval(run_id) is not None:
        raise ValueError(f"{run_id} 는 이미 초안이 만들어진 run 이라 다시 채울 수 없음")
    meta = dict(meta)
    steps = meta.pop("steps", {})
    d = run_dir(run_id)
    d.mkdir(parents=True, exist_ok=True)
    repo.fill_run(run_id, meta, steps)
    return run_id, d


def register_artifact(run_id: str, name: str) -> dict:
    """run 폴더의 산출 파일을 목록(artifacts)에 올린다. 업무 함수가 내려받을 파일을 쓴 직후에 부른다.

    API 내려받기는 여기 등록된 파일만 준다. 등록할 때의 지문(sha256)도 함께 남겨,
    내려받을 때 파일이 그 사이 바뀌었는지 확인할 수 있게 한다.
    """
    p = run_dir(run_id) / name
    try:
        rel = str(p.relative_to(paths.root()))
    except ValueError:
        rel = str(p)
    return repo.register_artifact(run_id, name, rel, paths.sha256_file(p), p.stat().st_size)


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
    """run 메타데이터 (예전 run.json 과 같은 모양: 공통 항목 + 업무별 항목 + steps)."""
    run_dir(run_id)  # 형식 검사
    meta = repo.get_run(run_id)
    if meta is None:
        raise FileNotFoundError(f"run 없음: {run_id}")
    return meta


def list_all() -> list[dict]:
    """모든 run 메타데이터, 최근 것부터."""
    return repo.list_runs()


def update_step(run_id: str, step: str, value) -> dict:
    repo.set_step(run_id, step, value)
    return read_meta(run_id)


def write_json(run_id: str, name: str, obj) -> Path:
    p = run_dir(run_id) / name
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return p


def read_json(run_id: str, name: str):
    return json.loads((run_dir(run_id) / name).read_text(encoding="utf-8"))
