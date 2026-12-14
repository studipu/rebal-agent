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


class DisclosureDocumentOut(BaseModel):
    disclosure: StoredDisclosure
    stock_code: str | None = None
    document: DocumentMeta | None = None
    blocks: list[DocumentBlock]
    next_offset: int | None = None
