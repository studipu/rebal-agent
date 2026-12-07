"""F1 이전의 파일 기록을 DB 로 옮긴다 (한 번만 하면 되는 데이터 이전).

옮기는 것
- outputs/<날짜>/<run_id>/run.json       → runs, run_steps
- outputs/<날짜>/<run_id>/approval.json  → approvals, approval_events (상태를 그대로 복사, 결정을 새로 하지 않음)
- outputs/<날짜>/audit.jsonl             → audit_events
- state/dart_seen.json                   → disclosure_seen (disclosure.service 가 처음 읽을 때 자동으로)

원본 파일은 **읽기만 하고 고치지 않는다** (approval.json 은 사람만 수정하는 파일이라서).
여러 번 실행해도 안전하다: 이미 DB 에 있는 run 은 건너뛰고, 실행 기록은 DB 에 그 날짜 기록이 없을 때만 옮긴다.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from ..core import paths
from . import repo

_COMMON = {"run_id", "kind", "asof", "created_at", "code_version", "steps"}


def import_files() -> dict:
    out = {"runs": 0, "runs_skipped": 0, "approvals": 0, "audit_days": 0, "audit_records": 0}
    root = paths.outputs_dir()
    if not root.exists():
        return out
    for f in sorted(root.glob("*/*/run.json")):
        meta = json.loads(f.read_text(encoding="utf-8"))
        rid = meta["run_id"]
        if repo.get_run(rid) is not None:
            out["runs_skipped"] += 1
            continue
        subject = rid.split("_")[1]
        repo.create_run(rid, meta.get("kind", "rebalancing"), date.fromisoformat(meta["asof"]), subject,
                        datetime.fromisoformat(meta["created_at"]), meta.get("code_version", "unknown"),
                        {k: v for k, v in meta.items() if k not in _COMMON}, meta.get("steps", {}))
        out["runs"] += 1
        a = f.parent / "approval.json"
        if a.exists():
            repo.save_approval(json.loads(a.read_text(encoding="utf-8")))
            out["approvals"] += 1
    have_days = set(repo.audit_days())
    for f in sorted(root.glob("*/audit.jsonl")):
        day = f.parent.name
        if day in have_days:
            continue
        asof = date.fromisoformat(day)
        n = 0
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                repo.add_audit(datetime.fromisoformat(r["ts"]), asof, r["tool"], r["actor"], r.get("inputs") or {},
                               r.get("result") or {})
                n += 1
        out["audit_days"] += 1
        out["audit_records"] += n
    return out
