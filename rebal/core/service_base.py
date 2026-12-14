"""업무 기능(service) 공통: 거절 예외와 실행 로그 데코레이터."""

from __future__ import annotations

import functools

from ..auth import policy, principal
from . import audit, runs


class Refused(Exception):
    """규칙상 진행할 수 없음 (한도 위반, 검증 실패, 순서 위반 등). 에이전트가 우회하면 안 되는 거절.

    cause: 업무 규칙이 아니라 설정 문제 같은 다른 원인일 때 원인 종류(rebal.jobs.diagnosis 의 cause).
    응답에 함께 실려 실행 결과 안내가 "규칙에 따라 멈춤" 대신 맞는 안내를 하게 한다.
    """

    def __init__(self, message: str, cause: str | None = None):
        super().__init__(message)
        self.cause = cause


BRIEF_KEYS = ("run_id", "passed", "blocked_by", "warnings", "failed", "refused", "reason", "path", "source",
              "rejections", "status", "n_orders", "exported", "scaled", "n_disclosures", "n_important")


def brief(result: dict) -> dict:
    """로그에는 요약만 남긴다 (상세는 run 폴더에 있음)."""
    return {k: result[k] for k in BRIEF_KEYS if k in result}


# 도구 이름 → 행위(view/run/export). @audited 가 붙는 순간 채워진다.
# approval.NOT_EDITING(문서를 바꾸지 않는 도구 목록)과 맞는지 테스트가 확인한다.
TOOL_ACTIONS: dict[str, str] = {}


def audited(tool: str, action: str = "run"):
    """업무 함수의 공통 입구: 권한 검사 → 실행 → 실행 기록.

    - 권한: 지금 요청한 주체(auth.principal.current)가 action(view/run/export)을 할 수 있어야 한다.
      없으면 거절을 기록하고 PermissionDenied 를 올린다 (웹은 403, MCP 는 오류 응답).
    - Refused(한도 위반 등 업무 거절)는 {"refused": True, "reason": ...} 응답으로 바꾼다.
    - actor= 로 호출 경로(human-web, script …)를 적을 수 있다. 생략하면 주체의 종류로 정한다.
    """
    TOOL_ACTIONS[tool] = action

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, actor: str | None = None, **kwargs):
            p = principal.current()
            actor = actor or (p.actor_kind if p else "unknown")
            inputs = {**{f"arg{i}": a for i, a in enumerate(args)},
                      **{k: v for k, v in kwargs.items() if not callable(v)}}
            asof = kwargs.get("asof")
            run_id = kwargs.get("run_id") or (args[0] if args and isinstance(args[0], str)
                                               and runs.RUN_ID_RE.match(args[0]) else None)
            if run_id:
                inputs["run_id"] = run_id
                asof = asof or runs.asof_of(run_id)
            denied = policy.deny_reason(p, action)
            if denied:
                audit.log(asof, tool, actor, inputs, {"refused": True, "denied": True, "reason": denied})
                raise policy.PermissionDenied(denied)
            try:
                result = fn(*args, **kwargs)
            except Refused as e:
                result = {"refused": True, "reason": str(e)}
                if e.cause:
                    result["cause"] = e.cause
                if run_id:
                    result["run_id"] = run_id
            # 새 run 을 만든 도구는 결과의 run_id 날짜로 기록
            if not asof and isinstance(result, dict) and result.get("run_id"):
                asof = runs.asof_of(result["run_id"])
            audit.log(asof, tool, actor, inputs, brief(result))
            return result
        return wrapper
    return deco
