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

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from .common import AuditRecord, Loose, PersonRef

RunStatus = Literal["draft", "queued", "running", "refused", "failed", "done", "pending_review", "approved", "rejected",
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
    defer_review: bool | None = Field(None, description="공시 브리핑을 제출 전 초안으로 저장")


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


# ---- run 상세의 중첩 모양 (Loose) ----
# 필수는 "어느 때 만든 run 이든 늘 있는" 칸만. 예전 run(F1 이전에 파일에서 가져온 것 등)은 칸이 빠질 수 있어,
# 그런 칸은 선택으로 둔다 (필수로 두면 응답 검증에서 500 이 난다). 숫자는 받은 그대로 (정수가 1.0 이 되지 않게 float | int).

Num = float | int


class OrderRow(Loose):
    """주문 한 줄 (orders.csv 그대로라 값은 모두 문자열)."""

    ticker: str
    side: str
    quantity: str
    fund_id: str | None = None
    name: str | None = None
    ref_price: str | None = None
    est_amount: str | None = None
    est_cost: str | None = None
    weight_before: str | None = None
    weight_after: str | None = None
    target_weight: str | None = None
    drift_before: str | None = None
    drift_after: str | None = None
    scaled: str | None = None


class PositionAfterRow(Loose):
    """주문 후 보유 한 줄 (positions_after.csv 그대로라 값은 모두 문자열)."""

    ticker: str
    name: str | None = None
    qty_before: str | None = None
    order_qty: str | None = None
    qty_after: str | None = None
    price_krw: str | None = None
    weight_before: str | None = None
    weight_after: str | None = None
    target_weight: str | None = None
    drift_before: str | None = None
    drift_after: str | None = None


class RuleResult(Loose):
    """규칙 하나의 결과. details: 위반·경고 항목 (규칙마다 칸이 다름, 예: ticker·name·value·limit). severity 는 한도 규칙만."""

    rule: str
    passed: bool
    desc: str | None = None
    details: list[dict[str, Any]] | None = None
    severity: str | None = None


class ComplianceOut(Loose):
    """한도 점검 (C1 단일종목 비중, C2 회전율, C3 매매금지). blocked_by: 막은 규칙들."""

    passed: bool
    blocked_by: list[str] | None = None
    warnings: list[Any] | None = None
    results: list[RuleResult] | None = None


class ValidationMetrics(Loose):
    """효과 지표: 목표 이탈 종목 수·이탈 합 (전 → 후), 예상 비용."""

    M1_off_target_before: int | None = None
    M1_off_target_after: int | None = None
    M2_abs_drift_sum_before: Num | None = None
    M2_abs_drift_sum_after: Num | None = None
    M3_est_cost_krw: Num | None = None


class ValidationOut(Loose):
    """주문 검증 V1~V6. failed: 실패한 규칙들."""

    passed: bool
    failed: list[str] | None = None
    results: list[RuleResult] | None = None
    metrics: ValidationMetrics | None = None


class RebalancingDetail(BaseModel):
    orders: list[OrderRow]
    positions_after: list[PositionAfterRow]
    compliance: ComplianceOut | None = None
    validation: ValidationOut | None = None


class ClassifyStats(Loose):
    """분류 방식별 건수. llm_status: LLM 을 썼나 (꺼짐·오류 등)."""

    n_rule: int | None = None
    n_llm: int | None = None
    n_unclassified: int | None = None
    llm_status: str | None = None


class AnalysisMeta(Loose):
    n_companies: int | None = None
    range: str | None = None
    classify: ClassifyStats | None = None
    rules_sha256: str | None = None
    rules_changed_since_fetch: bool | None = None


class ImportanceCounts(Loose):
    high: int | None = None
    medium: int | None = None
    low: int | None = None


class AnalysisSummary(Loose):
    meta: AnalysisMeta | None = None
    counts: ImportanceCounts | None = None


class FundHolding(BaseModel):
    stock_code: str
    name: str
    quantity: int
    valuation_price_krw: int
    value_krw: int
    weight: float


class DisclosureFund(BaseModel):
    fund_id: str
    name: str
    asof: str
    cash_krw: int
    nav_krw: int
    is_demo: bool
    source: str
    positions: list[FundHolding]


class ReviewState(BaseModel):
    status: Literal["unreviewed", "reviewed", "follow_up"]
    comment: str
    by: str | None = None
    at: str | None = None


class DisclosureReviewItem(BaseModel):
    rcept_no: str
    corp_name: str
    title: str
    rcept_dt: str
    url: str
    importance: str
    category_name: str
    classified_by: str
    corrected: bool
    holding: FundHolding | None = None
    review: ReviewState
    history: list[ReviewState]


class DisclosureReviewIn(BaseModel):
    status: Literal["unreviewed", "reviewed", "follow_up"]
    comment: str = Field("", max_length=2000)


class DisclosureDetail(BaseModel):
    analysis: AnalysisSummary | None = None
    fund: DisclosureFund | None = None
    items: list[DisclosureReviewItem] = Field(default_factory=list)
    missing_companies: list[str] = Field(default_factory=list)


class DraftAttempt(Loose):
    """초안 문장 만들기 시도 한 번 (LLM 호출 또는 템플릿)."""

    attempt: int | None = None
    result: str | None = None
    status: str | None = None
    detail: str | None = None
    model: str | None = None
    request_id: str | None = None


class DraftItemMeta(Loose):
    source: str | None = None
    rejections: int | None = None
    attempts: list[DraftAttempt] | None = None


class DraftMeta(Loose):
    """초안 만든 과정. 주문 메일: source·attempts·number_check. 브리핑: 공시별 items·n_llm·n_template.
    rejections: 숫자 대조에서 반려된 횟수."""

    rejections: int | None = None
    source: str | None = None
    attempts: list[DraftAttempt] | None = None
    number_check: str | None = None
    items: dict[str, DraftItemMeta] | None = None
    n_llm: int | None = None
    n_template: int | None = None


class ApprovalEventOut(Loose):
    """결재 이력 한 줄 (requested / approved / rejected / invalidated / exported …). 나머지 칸은 있을 때만 온다.
    by·by_id: 결재한 사람, channel: web / api / cli, comment: 결재 의견, to: 내보낸 파일, reason: 무효가 된 이유."""

    at: str
    event: str
    by: str | None = None
    by_id: int | None = None
    channel: str | None = None
    comment: str | None = None
    to: str | None = None
    reason: str | None = None


class ApprovalOut(BaseModel):
    """결재 기록. files: 이름 → 결재 요청 때 고정한 sha256. participant_ids: 이 run 에 손댄 사람(결재 불가).
    unattributed_service: 누가 시켰는지 모르는 서비스 계정이 손댐(화면 경고). 승인된 run 이면 verify 가 붙는다."""

    model_config = ConfigDict(extra="allow")

    run_id: str
    status: str
    file_names: dict[str, str]
    export_file: str | None
    files: dict[str, str]
    reviewer: str | None
    decided_at: str | None
    comment: str | None
    history: list[ApprovalEventOut]
    requested_by_id: int | None
    on_behalf_of_id: int | None
    decided_by_id: int | None
    requested_by: PersonRef | None
    on_behalf_of: PersonRef | None
    participant_ids: list[int]
    unattributed_service: bool


class RecoveryOut(BaseModel):
    """실패·다시 시도 대기·일부 대체 처리의 안내 (읽기 전용). 문제가 없으면 RunDetail.recovery 는 null.

    state: retry_wait / failed / refused / fallback(완료 · 일부 대체) / info(완료 · 참고. 새 공시 없음, 문장 생성 꺼짐)
    cause: external_temporary / external_auth / input / business_rule / permission / worker_restart / internal
           (fallback 은 null)
    message: 무슨 일이 있었나, impact: 결과에 미친 영향(어디까지 됐나), action: 사용자가 할 일.
    rerunnable: 같은 입력으로 새 run 을 만들 수 있나(상태·원인 기준. 권한은 따로), rerun_note: 막는 이유.
    외부 서비스의 오류 원문·키·토큰은 담지 않는다."""

    state: Literal["retry_wait", "failed", "refused", "fallback", "info"]
    title: str
    cause: Literal["external_temporary", "external_auth", "input", "business_rule", "permission", "worker_restart",
                   "internal"] | None
    cause_label: str | None
    message: str
    impact: str
    action: str
    step: str | None
    done_steps: list[str]
    attempts: int | None
    max_attempts: int | None
    next_retry_at: str | None
    rerunnable: bool = False
    rerun_note: str | None = None


class RunDetail(BaseModel):
    run_id: str
    kind: str
    status: RunStatus
    run: RunInfo
    steps: list[StepOut]
    job: JobOut | None = None
    approval: ApprovalOut | None = None
    can_decide: CanDecide | None = None
    created_by: PersonRef | None = None
    artifacts: list[ArtifactOut]
    document: DocumentOut | None = None
    draft_meta: DraftMeta | None = None
    audit: list[AuditRecord]
    rebalancing: RebalancingDetail | None = None
    disclosure: DisclosureDetail | None = None
    recovery: RecoveryOut | None = None
    rerun_of: str | None = None  # 이 run 이 "다시 실행"으로 만들어졌으면 원 run
    rerun: str | None = None  # 이 run 을 다시 실행해 만든 run (있으면)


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
