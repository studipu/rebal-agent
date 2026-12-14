"""/api/v1/funds · /audit · /status · /recovery-stats — 조회 전용."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends

from ...core import audit as audit_log
from ...rebalancing import service as rebalancing
from ..deps import Auth, viewer
from ..errors import Problem, service_call
from ..schemas.common import PROBLEM_RESPONSES
from ..schemas.misc import AuditOut, FundsOut, RecoveryStats, StatusOut
from ..schemas.runs import DisclosureFund
from ..views import with_tz

router = APIRouter(tags=["misc"], responses=PROBLEM_RESPONSES)


@router.get("/funds", response_model=FundsOut)
def funds(a: Auth = Depends(viewer), fund_id: str = "all", asof: str | None = None):
    """펀드별 현황 (비중 차이 등). 숫자는 업무 함수가 계산한 그대로.

    fund_id: FUND-A 같은 코드 또는 all (기본). asof: YYYY-MM-DD (기본: 시연 기준일). MCP 의 read_portfolio 가 쓴다.
    """
    return service_call(a, rebalancing.read_portfolio, fund_id, asof)


@router.get("/audit", response_model=AuditOut)
def audit(date: str | None = None, actor: str | None = None, a: Auth = Depends(viewer)):
    """실행 기록 (그날 것, 최근 것부터). actor 를 주면 actor 칸(human-web / agent / scheduler / script …)
    또는 사용자 이름이 같은 줄만."""
    days = audit_log.days()
    day = date or (days[0] if days else None)
    records = list(reversed(audit_log.read(day))) if day else []
    if actor:
        records = [r for r in records if actor in (r.get("actor"), r.get("user"))]
    return {"days": days, "date": day, "records": with_tz(records)}


@router.get("/status", response_model=StatusOut)
def status(a: Auth = Depends(viewer)):
    """외부 연결 준비 상태: DART 키가 있나, Claude 를 쓸 수 있나 (키 값은 내보내지 않음)."""
    from ...core import llm
    from ...disclosure import dart, e2e_fake

    # E2E 시험의 가짜 DART(rebal/disclosure/e2e_fake.py)가 켜져 있으면 화면이 공시 실행 단추를 열 수 있게 true
    return {"dart_key": bool(dart.api_key()) or e2e_fake.active(), "llm": llm._has_credentials(), "model": llm.model_name()}


@router.get("/disclosure-funds", response_model=list[DisclosureFund])
def disclosure_funds(a: Auth = Depends(viewer)):
    """실제 종목 식별자를 쓰는 공시 검토용 학습 펀드 목록."""
    from ...disclosure.portfolios import list_funds

    return service_call(a, list_funds, actor_kw=False)


@router.get("/recovery-stats", response_model=RecoveryStats)
def recovery_stats(a: Auth = Depends(viewer), since: date | None = None, until: date | None = None):
    """복구 지표: 기간(run 을 만든 날짜, 기본 최근 30일) 안의 실행을 결과·원인별로 센다.
    자동 재시도·다시 실행 횟수와 복구 소요 시간(분) 포함. 조회 권한이면 볼 수 있다."""
    from ...jobs import metrics

    if since and until and since > until:
        raise Problem(422, "since 는 until 보다 늦을 수 없습니다")
    return metrics.recovery_stats(since, until)
