"""실행 로그 (SPEC 10장). 모든 도구 호출을 DB audit_events 테이블에 한 줄씩 남긴다 (예전 audit.jsonl).

"나중에 누가 왜 이 주문을 냈는지"를 run_id 하나로 추적하기 위한 기록이다.
actor: agent(MCP 도구 호출) / human-cli(사람이 승인 CLI 실행) / script
"""

from __future__ import annotations

import json
from datetime import date, datetime

from ..db import repo
from . import paths


def _jsonable(obj):
    """DB JSON 열에 넣을 수 있게 날짜·경로 같은 값을 글자로 바꾼다 (예전 json.dumps(default=str) 와 같은 결과)."""
    return json.loads(json.dumps(obj, ensure_ascii=False, default=str))


def log(asof: date | str | None, tool: str, actor: str, inputs: dict, result: dict) -> None:
    repo.add_audit(datetime.now().replace(microsecond=0), paths.parse_asof(asof), tool, actor,
                   _jsonable(inputs), _jsonable(result))


def read(asof: date | str | None) -> list[dict]:
    return repo.list_audit(paths.parse_asof(asof))


def days() -> list[str]:
    """기록이 있는 날짜 목록, 최근 것부터."""
    return repo.audit_days()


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
