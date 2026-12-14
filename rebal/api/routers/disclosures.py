"""/api/v1/disclosures — 저장된 공시 조회 (공시 저장 1단계). 조회 전용, 로그인만 되어 있으면 된다.

공시는 예약 실행(매일 07:30·18:30)이나 터미널 `python -m rebal.cli ingest` 가 DB 에 쌓는다. 이 경로는 읽기만 한다.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query

from ...disclosure import store
from ..deps import Auth, viewer
from ..errors import Problem, service_call
from ..schemas.common import PROBLEM_RESPONSES
from ..schemas.disclosures import CompanyInfo, DisclosureDocumentOut, IngestStatus, StockDisclosures

router = APIRouter(prefix="/disclosures", tags=["disclosures"], responses=PROBLEM_RESPONSES)

STOCK = r"^\d{6}$"


@router.get("/status", response_model=IngestStatus)
def ingest_status(a: Auth = Depends(viewer)):
    """마지막 수집과 마지막 성공 수집, 저장된 공시 수·기간."""
    return service_call(a, store.last_ingest, actor_kw=False)


@router.get("/companies", response_model=dict[str, CompanyInfo])
def companies(a: Auth = Depends(viewer), codes: str = Query(..., description="종목코드를 쉼표로 (최대 100개)")):
    """종목코드별 회사·시장·업종. 저장된 공시에 한 번이라도 나온 회사만 들어 있다."""
    import re

    lst = [c.strip() for c in codes.split(",") if c.strip()]
    if not lst or len(lst) > 100 or not all(re.fullmatch(STOCK, c) for c in lst):
        raise Problem(422, "codes 는 6자리 종목코드를 쉼표로 1~100개")
    return service_call(a, store.company_info, lst, actor_kw=False)


@router.get("", response_model=StockDisclosures)
def stock_disclosures(a: Auth = Depends(viewer), stock_code: str = Query(..., pattern=STOCK),
                      limit: int = Query(50, ge=1, le=200),
                      before: str | None = Query(None, pattern=r"^\d{14}$", description="앞 쪽의 마지막 접수번호 (next_before)")):
    """한 종목의 저장된 공시, 최신순."""
    return service_call(a, store.for_stock, stock_code, limit, before, actor_kw=False)


@router.get("/{rcept_no}", response_model=DisclosureDocumentOut)
def disclosure_document(a: Auth = Depends(viewer), rcept_no: str = Path(..., pattern=r"^\d{14}$"),
                        offset: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=500)):
    """공시 하나와 저장된 원문 조각 (펀드 보유 종목만 원문이 있다). next_offset 으로 이어 받는다."""
    return service_call(a, store.document_page, rcept_no, offset, limit, actor_kw=False)
