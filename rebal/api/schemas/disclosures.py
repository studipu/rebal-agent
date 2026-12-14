"""저장된 공시 조회 응답 모양 (공시 저장 1단계)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class IngestRecord(BaseModel):
    """공시 수집 한 번."""

    status: Literal["running", "ok", "partial", "failed"]
    actor: str
    bgn: str
    end: str
    n_listed: int
    n_new: int
    n_sector_pending: int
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


class StockDisclosures(BaseModel):
    stock_code: str
    items: list[StoredDisclosure]
    next_before: str | None = None
