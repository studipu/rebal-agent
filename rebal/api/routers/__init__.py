"""API v1 라우터 묶음. rebal.web.app 이 `/api/v1` 로 붙인다 (지금은 한 프로세스)."""

from fastapi import APIRouter
from fastapi.routing import APIRoute

from . import auth, disclosures, misc, runs, tokens

# 함수 이름 → operationId. 생성되는 TypeScript 함수 이름이 되므로 동사+대상으로 읽기 좋게 (F5).
OPERATION_IDS = {
    "login": "login", "logout": "logout", "me": "getMe", "mode": "getAuthMode", "guest": "loginAsGuest",
    "request_run": "createRun", "list_runs": "listRuns", "run_detail": "getRun", "events": "streamRunEvents",
    "artifact": "downloadArtifact", "decide": "decideRun", "export": "exportRun",
    "funds": "listFunds", "audit": "getAudit", "status": "getStatus",
    "list_tokens": "listTokens", "issue": "createToken", "revoke": "revokeToken",
    "ingest_status": "getDisclosureIngestStatus", "companies": "getDisclosureCompanies",
    "stock_disclosures": "listStockDisclosures", "disclosure_document": "getDisclosureDocument",
}


def operation_id(route: APIRoute) -> str:
    """정해 둔 이름이 없으면 함수 이름을 camelCase 로 (새 경로를 만들면 OPERATION_IDS 에 넣을 것)."""
    if route.name in OPERATION_IDS:
        return OPERATION_IDS[route.name]
    head, *rest = route.name.split("_")
    return head + "".join(w.title() for w in rest)


router = APIRouter(prefix="/api/v1", generate_unique_id_function=operation_id)
router.include_router(auth.router)
router.include_router(runs.router)
router.include_router(misc.router)
router.include_router(tokens.router)
router.include_router(disclosures.router)
