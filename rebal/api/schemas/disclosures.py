"""저장된 공시 조회 응답 모양 (공시 저장 1단계)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class IngestRecord(BaseModel):
    """공시 수집 한 번."""

    status: Literal["running", "ok", "partial", "failed"]
    actor: str
    bgn: str
    end: str
    n_listed: int
    n_new: int
    n_sector_pending: int
    n_docs_saved: int
    n_docs_pending: int
    n_summaries_made: int
    n_summaries_pending: int
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class IngestStatus(BaseModel):
    last: IngestRecord | None = None
    last_success: IngestRecord | None = None
    n_stored: int
    stored_from: str | None = None
    stored_to: str | None = None


class CompanyInfo(BaseModel):
    corp_code: str
    corp_name: str
    market: str | None = None
    sector_code: str | None = None
    sector_name: str | None = None
    induty_code: str | None = None


class DisclosureRef(BaseModel):
    rcept_no: str
    rcept_dt: str
    title: str


class CorrectionOf(BaseModel):
    """정정 공시가 고친 원래 공시. 원문의 최초제출일로 찾고, 하나로 정해질 때만 original 이 있다."""

    first_filed: str | None = Field(None, description="원문에 적힌 정정대상 공시서류의 최초제출일")
    original: DisclosureRef | None = None
    n_candidates: int = Field(description="같은 회사·제목·제출인으로 그날 낸 공시 수 (1 이 아니면 잇지 않음)")


class StoredDisclosure(BaseModel):
    rcept_no: str
    rcept_dt: str
    corp_name: str
    title: str
    report_nm: str
    corrected: bool
    flr_nm: str | None = None
    rm: str | None = None
    category: str
    category_name: str
    importance: Literal["high", "medium", "low"]
    classified_by: str
    url: str
    document_status: Literal["ok", "unavailable", "failed"] | None = Field(
        None, description="저장한 원문: ok / unavailable(DART 에 원문 파일 없음) / failed(해석 실패) / null(아직 받지 않음)")
    summary_status: Literal["ok", "failed", "periodic", "too_long"] | None = Field(
        None, description="요약: ok / failed(근거를 확인하지 못함) / periodic(정기보고서라 안 함) / too_long / null(아직)")
    summary_head: str | None = Field(None, description="요약 첫 문장")
    correction_of: CorrectionOf | None = Field(None, description="정정 공시면 원래 공시 (원문을 저장한 공시만)")
    corrected_by: list[DisclosureRef] = Field(default_factory=list, description="이 공시를 고친 정정 공시, 최근 것부터")


class StockDisclosures(BaseModel):
    stock_code: str
    items: list[StoredDisclosure]
    next_before: str | None = None


class DocumentCell(BaseModel):
    t: str
    cs: int = 1
    rs: int = 1
    h: bool = False


class DocumentBlock(BaseModel):
    """원문 조각. h 제목 · p 문단 · img 그림 자리 → text, table → rows."""

    id: str
    type: Literal["h", "p", "table", "img"]
    text: str | None = None
    rows: list[list[DocumentCell]] | None = None


class DocumentMeta(BaseModel):
    n_blocks: int
    n_chars: int
    sha256: str
    fetched_at: str


class SummaryEvidence(BaseModel):
    """요약 문장의 근거: 원문의 ref 자리(b3 또는 b5.r2.c1) 글자의 start~end 가 quote 다 (코드가 확인함)."""

    ref: str
    quote: str
    start: int
    end: int
    labels: list[str] = Field(description="그 자리를 읽는 데 필요한 이름표 (표의 항목 이름·머리칸, 글의 바로 앞 제목)")


class SummarySentence(BaseModel):
    text: str
    evidence: list[SummaryEvidence]


class DisclosureSummaryOut(BaseModel):
    sentences: list[SummarySentence]
    n_dropped: int
    model: str | None = None
    created_at: str


class PriorDisclosure(BaseModel):
    rcept_no: str
    rcept_dt: str
    title: str
    relation: str


class ValueChange(BaseModel):
    unit: str
    delta: str
    pct: str | None = None


class CorrectionItem(BaseModel):
    item: str
    reason: str | None = None
    before: str
    after: str
    refs: dict[str, str | None]
    change: ValueChange | None = Field(None, description="양쪽이 같은 단위의 숫자(또는 날짜) 하나일 때만 코드가 계산")


class CorrectionDiff(BaseModel):
    reason: str | None = None
    items: list[CorrectionItem]


class DisclosureContext(BaseModel):
    """이 공시의 맥락 (코드가 정한 후보). kind: correction·follow_up·series·related·routine·new·unknown"""

    kind: Literal["correction", "follow_up", "series", "related", "routine", "new", "unknown"]
    label: str
    history_since: str | None = Field(None, description="이 회사 공시를 이 날짜부터 받아 두었다 (찾아본 범위)")
    history_days: int
    prior: list[PriorDisclosure]
    correction_diff: CorrectionDiff | None = None


class DisclosureDocumentOut(BaseModel):
    disclosure: StoredDisclosure
    context: DisclosureContext | None = None
    stock_code: str | None = None
    summary: DisclosureSummaryOut | None = None
    document: DocumentMeta | None = None
    blocks: list[DocumentBlock]
    next_offset: int | None = None
