"""웹 화면 서버 (결재 데스크). 화면 파일(static/)과 API v1(/api/v1)을 한 프로세스에서 함께 낸다.

- API 는 rebal/api 에 있다 (라우터·응답 모양·인증·오류 형식). 여기서는 `/api/v1` 로 붙이기만 한다.
  응답 모양 문서(OpenAPI)는 /api/v1/openapi.json → F5 에서 TypeScript 타입을 만든다.
- F3 마무리에서 옛 /api/* 주소를 지웠다. 화면(static/app.js)은 /api/v1 만 쓴다.

보안 경계
- 127.0.0.1 에만 연다 (같은 컴퓨터에서만 접속). Host 헤더도 허용 목록만 받는다 (DNS rebinding 방어).
- 로그인·CSRF·Origin 검사는 rebal/api/deps.py, 권한은 업무 함수(auth.policy)가 검사한다.
- 파일 내려받기는 등록된 산출 파일(artifacts)만 허용한다.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..api import errors as api_errors
from ..api.deps import ALLOWED_HOSTS
from ..api.routers import router as v1_router

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="rebal API", version="1", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
api_errors.install(app)
app.include_router(v1_router)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
