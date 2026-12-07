"""실행 로그 (SPEC 10장). 모든 도구 호출을 outputs/<asof>/audit.jsonl 에 한 줄씩 남긴다.

"나중에 누가 왜 이 주문을 냈는지"를 run_id 하나로 추적하기 위한 기록이다.
actor: agent(MCP 도구 호출) / human-cli(사람이 승인 CLI 실행) / script
"""

from __future__ import annotations

import json
from datetime import date, datetime

from . import paths


def log(asof: date | str | None, tool: str, actor: str, inputs: dict, result: dict) -> None:
    d = paths.parse_asof(asof)
    f = paths.outputs_dir() / d.isoformat() / "audit.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "tool": tool,
        "actor": actor,
        "inputs": inputs,
        "result": result,
    }
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def read(asof: date | str | None) -> list[dict]:
    d = paths.parse_asof(asof)
    f = paths.outputs_dir() / d.isoformat() / "audit.jsonl"
    if not f.exists():
        return []
    return [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(asof: date | str | None) -> dict:
    recs = read(asof)
    by_tool: dict[str, int] = {}
    blocked = []
    for r in recs:
        by_tool[r["tool"]] = by_tool.get(r["tool"], 0) + 1
        res = r.get("result") or {}
        if res.get("passed") is False or res.get("refused"):
            blocked.append({"ts": r["ts"], "tool": r["tool"], "run_id": r["inputs"].get("run_id"),
                            "reason": res.get("reason") or res.get("blocked_by") or res.get("failed")})
    return {"asof": paths.parse_asof(asof).isoformat(), "n_calls": len(recs), "by_tool": by_tool,
            "blocked_or_failed": blocked, "recent": recs[-10:]}
