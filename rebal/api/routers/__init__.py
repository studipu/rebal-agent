"""API v1 라우터 묶음. rebal.web.app 이 `/api/v1` 로 붙인다 (지금은 한 프로세스)."""

from fastapi import APIRouter

from . import auth, misc, runs, tokens

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router)
router.include_router(runs.router)
router.include_router(misc.router)
router.include_router(tokens.router)
