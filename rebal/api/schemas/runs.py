"""run(실행 한 건)·단계·작업·결재 응답 모양. OpenAPI 문서에 그대로 나와 F5 에서 TypeScript 타입이 된다.

run 상태 (status)
  queued 대기 / running 실행 중 / refused 규칙상 멈춤(한도·검증) / failed 오류 / done 끝남(결재할 초안 없음, 예: 새 공시 0건)
  / pending_review 결재 대기 / approved 승인 / rejected 반려 / invalidated 무효(파일이 바뀜) / exported 내보냄
  / incomplete 미완료(CLI·MCP 로 단계를 직접 부르다 멈춘 run)
단계 상태: pending / running / done / refused / failed / skipped(앞에서 멈춰 실행 안 함)
작업 상태: queued / running / done / refused / failed
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, Field

from .common import PersonRef

RunStatus = Literal["queued", "running", "refused", "failed", "done", "pending_review", "approved", "rejected",
                    "invalidated", "exported", "incomplete"]
StepStatus = Literal["pending", "running", "done", "refused", "failed", "skipped"]
JobStatus = Literal["queued", "running", "done", "refused", "failed"]


class RunRequest(BaseModel):
    """실행 요청. 리밸런싱은 fund_id, 공시 브리핑은 asof(또는 date)·lookback_days (둘 다 없어도 됨: 오늘, 1일)."""

    kind: Literal["rebalancing", "disclosure"]
    fund_id: str | None = Field(None, examples=["FUND-B"])
    asof: date | None = Field(None, validation_alias=AliasChoices("asof", "date"),
                              description="기준일. 공시 브리핑: 기본 오늘(한국 시각), 리밸런싱: 기본 시연 데이터 기준일. "
                                          "'date' 로 보내도 된다")
    lookback_days: int | None = Field(None, ge=1, le=31)


class RunAccepted(BaseModel):
    run_id: str
    job_id: int
    status: Literal["queued"]
    events_url: str


class CanDecide(BaseModel):
    """지금 로그인한 사람이 결재할 수 있나 (결재 대기일 때만). reason: 못 하는 이유, warning: 알림(막지는 않음)."""

    allowed: bool
    reason: str | None = None
    warning: str | None = None


class RunItem(BaseModel):
    run_id: str
    kind: str
    asof: str
    status: RunStatus
    created_at: str | None = None
    created_by: PersonRef | None = None
    reviewer: str | None = None
    decided_at: str | None = None
    can_decide: CanDecide | None = None
    title: str
    facts: dict[str, Any]


class RunPage(BaseModel):
    items: list[RunItem]
    next_cursor: str | None = None


class RunInfo(RunItem):
    code_version: str | None = None
    meta: dict[str, Any]


class StepOut(BaseModel):
    """단계 한 줄. name 은 step 과 같은 값. result 는 업무 함수가 남긴 결과 요약 (단계마다 모양이 다름)."""

    step: str
    name: str
    seq: int
    status: StepStatus
    started_at: str | None = None
    finished_at: str | None = None
    result: Any = None
    error: str | None = None


class JobOut(BaseModel):
    """작업 상태. run_after: 다시 시도 대기 중이면 그 시각 이후에 다시 한다."""

    id: int
    status: JobStatus
    attempts: int
    max_attempts: int
    error: str | None = None
    run_after: str | None = None
    created_at: str | None = None
    finished_at: str | None = None


class ArtifactOut(BaseModel):
    name: str
    size: int
    sha256: str
    created_at: str | None = None
    url: str


class DocumentOut(BaseModel):
    """결재 대상 원문. kind: order_email(주문 메일 본문) / briefing(브리핑 마크다운). file: 내려받을 산출 파일 이름."""

    kind: Literal["order_email", "briefing"]
    title: str
    text: str
    file: str


class RebalancingDetail(BaseModel):
    orders: list[dict[str, Any]]
    positions_after: list[dict[str, Any]]
    compliance: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None


class DisclosureDetail(BaseModel):
    analysis: dict[str, Any] | None = None


class RunDetail(BaseModel):
    run_id: str
    kind: str
    status: RunStatus
    run: RunInfo
    steps: list[StepOut]
    job: JobOut | None = None
    approval: dict[str, Any] | None = None
    can_decide: CanDecide | None = None
    created_by: PersonRef | None = None
    artifacts: list[ArtifactOut]
    document: DocumentOut | None = None
    draft_meta: dict[str, Any] | None = None
    audit: list[dict[str, Any]]
    rebalancing: RebalancingDetail | None = None
    disclosure: DisclosureDetail | None = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str = Field("", max_length=2000)


class DecisionOut(BaseModel):
    run_id: str
    status: str
    reviewer: str | None = None
    decided_at: str | None = None
    comment: str | None = None


class ExportOut(BaseModel):
    run_id: str
    exported: bool
    file: str | None = None
    reviewer: str | None = None
