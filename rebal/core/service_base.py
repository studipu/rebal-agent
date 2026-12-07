"""업무 기능(service) 공통: 거절 예외와 실행 로그 데코레이터."""

from __future__ import annotations

import functools

from . import audit, runs


class Refused(Exception):
    """규칙상 진행할 수 없음 (한도 위반, 검증 실패, 순서 위반 등). 에이전트가 우회하면 안 되는 거절."""


BRIEF_KEYS = ("run_id", "passed", "blocked_by", "warnings", "failed", "refused", "reason", "path", "source",
              "rejections", "status", "n_orders", "exported", "scaled", "n_disclosures", "n_important")


def brief(result: dict) -> dict:
    """로그에는 요약만 남긴다 (상세는 run 폴더에 있음)."""
    return {k: result[k] for k in BRIEF_KEYS if k in result}


def audited(tool: str):
    """도구 호출을 audit.jsonl 에 남긴다. Refused 는 {"refused": True, "reason": ...} 응답으로 바꾼다.

    호출 시 actor= 로 호출 주체를 지정한다 (기본 agent).
    """
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, actor: str = "agent", **kwargs):
            inputs = {**{f"arg{i}": a for i, a in enumerate(args)},
                      **{k: v for k, v in kwargs.items() if not callable(v)}}
            asof = kwargs.get("asof")
            run_id = kwargs.get("run_id") or (args[0] if args and isinstance(args[0], str)
                                               and runs.RUN_ID_RE.match(args[0]) else None)
            if run_id:
                inputs["run_id"] = run_id
                asof = asof or runs.asof_of(run_id)
            try:
                result = fn(*args, **kwargs)
            except Refused as e:
                result = {"refused": True, "reason": str(e)}
                if run_id:
                    result["run_id"] = run_id
            # 새 run 을 만든 도구는 결과의 run_id 날짜로 기록
            if not asof and isinstance(result, dict) and result.get("run_id"):
                asof = runs.asof_of(result["run_id"])
            audit.log(asof, tool, actor, inputs, brief(result))
            return result
        return wrapper
    return deco
