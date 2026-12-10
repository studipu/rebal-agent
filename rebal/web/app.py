"""웹 화면 서버 (결재 데스크). 화면 파일과 API v1(/api/v1)을 한 프로세스에서 함께 낸다.

- API 는 rebal/api 에 있다 (라우터·응답 모양·인증·오류 형식). 여기서는 `/api/v1` 로 붙이기만 한다.
  응답 모양 문서(OpenAPI)는 /api/v1/openapi.json. 프론트의 TypeScript 타입은 scripts/export_openapi.py 로 만든 파일에서.
- 화면 두 개 (F5 전환 기간):
  - `/`      예전 바닐라 화면 (static/). F8 에서 지운다.
  - `/app/`  React 화면 (frontend/dist, `npm run build` 결과). 없으면 "빌드하세요" 안내 404.
             파일이 아닌 경로(/app/runs/…)는 index.html 을 준다 (화면 안 주소는 React 가 처리 — SPA fallback).

보안 경계
- 127.0.0.1 에만 연다 (같은 컴퓨터에서만 접속). Host 헤더도 허용 목록만 받는다 (DNS rebinding 방어).
  Docker(F6)에서는 --host 0.0.0.0 으로 컨테이너 내부망에만 열고, 호스트에는 nginx(127.0.0.1:8080)만 연다.
  nginx 는 Host 를 그대로 넘기고(127.0.0.1/localhost), Origin 허용 목록은 REBAL_PUBLIC_ORIGINS 로 공개 주소를 준다.
- /healthz 는 로그인 없이 {status, db} 만 답한다 (내부 정보·오류 내용 없음). Host 검사는 똑같이 받는다:
  컨테이너 헬스 체크는 같은 컨테이너 안에서 http://127.0.0.1:8000/healthz 로 부른다.
- 로그인·CSRF·Origin 검사는 rebal/api/deps.py, 권한은 업무 함수(auth.policy)가 검사한다.
- 파일 내려받기는 등록된 산출 파일(artifacts)만 허용한다.
- /app/ 은 dist 폴더 안의 파일만 낸다 (경로 조작·심볼릭 링크로 밖의 파일이 나가지 않게, 숨김 파일 제외).
  응답에 CSP 등 보안 헤더를 붙인다: 스크립트·스타일은 같은 출처 파일만 (인라인 <script>/<style> 금지).
- gzip 압축은 /app/ (화면 파일)에만 한다. API 응답에는 하지 않는다:
  CSRF 토큰 같은 비밀과 사용자 입력이 한 응답에 섞이면 압축 크기로 비밀을 추측하는 공격(BREACH)이 가능하고,
  진행 알림(SSE)은 압축하면 버퍼링으로 늦게 도착할 수 있어서다.
- /api/v1 응답은 모두 `Cache-Control: no-store` (브라우저·프록시가 저장하지 않게). 토큰 발급 응답의 토큰 원문,
  로그인·/auth/me 의 CSRF 토큰, 결재 정보·산출 파일이 디스크 캐시에 남지 않도록 경로별로 고르지 않고 한 번에 건다.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from ..api import errors as api_errors
from ..api.deps import ALLOWED_HOSTS
from ..api.routers import router as v1_router

STATIC = Path(__file__).parent / "static"
REPO_ROOT = Path(__file__).resolve().parents[2]

# React 화면에 붙이는 보안 헤더. connect-src 'self': API 는 같은 출처(/api/v1)만 부른다.
APP_SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; "
                                "form-action 'self'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
NOT_BUILT = ("<!doctype html><meta charset=utf-8><title>프론트 빌드 필요</title>"
             "<p>React 화면이 아직 빌드되지 않았습니다. <code>cd frontend &amp;&amp; npm ci &amp;&amp; npm run build</code> "
             "후 다시 여세요. 예전 화면은 <a href=\"/\">/</a> 에 있습니다.</p>")

class ApiNoStore:
    """/api/v1 아래 응답에 Cache-Control: no-store 를 붙인다 (이미 있던 값도 no-store 로 바꾼다)."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/v1"):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_no_store)


LEGACY_SCREEN_HEADERS = [  # 예전 화면(/, /static): 스크립트를 깨지 않게 CSP 는 frame-ancestors 만
    (b"x-frame-options", b"DENY"),
    (b"x-content-type-options", b"nosniff"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
]


class LegacyScreenHeaders:
    """예전 바닐라 화면(/ 와 /static/…)에 최소 보안 헤더: 다른 사이트의 iframe 에 못 넣게(클릭재킹), MIME 추측 금지."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not (path == "/" or path == "/static" or path.startswith("/static/")):
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k for k, _ in LEGACY_SCREEN_HEADERS}
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                message = {**message, "headers": headers + LEGACY_SCREEN_HEADERS}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class AppOnlyGZip:
    """경로가 /app/ 로 시작하는 응답만 gzip (화면 파일: js·css·html). 나머지(API·SSE·예전 화면)는 그대로."""

    def __init__(self, app: ASGIApp, minimum_size: int = 500):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").startswith("/app/"):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app = FastAPI(title="rebal API", version="1", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json")
app.add_middleware(AppOnlyGZip)
app.add_middleware(ApiNoStore)
app.add_middleware(LegacyScreenHeaders)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)  # 나중에 붙인 것이 바깥: Host 검사가 먼저
api_errors.install(app)
app.include_router(v1_router)


@app.get("/healthz", include_in_schema=False)
def healthz():
    """살아 있는지 + DB 에 연결되는지. 로그인 없이 부르므로 내부 정보(DB 주소·오류 내용·버전)는 내지 않는다."""
    import logging

    from sqlalchemy import text

    from ..db import session

    headers = {"Cache-Control": "no-store"}
    try:
        with session.engine().connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 — 어떤 오류든 "DB 안 됨"으로만 답하고, 내용은 서버 기록에만 남긴다
        logging.getLogger(__name__).warning("healthz: DB 연결 실패", exc_info=True)
        return JSONResponse({"status": "error", "db": "error"}, status_code=503, headers=headers)
    return JSONResponse({"status": "ok", "db": "ok"}, headers=headers)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------- React 화면 (/app/) ----------------

def frontend_dist() -> Path:
    """React 빌드 폴더. REBAL_FRONTEND_DIST 로 바꿀 수 있다 (테스트·배포), 기본은 저장소의 frontend/dist."""
    return Path(os.environ.get("REBAL_FRONTEND_DIST") or REPO_ROOT / "frontend" / "dist")


def _dist_file(dist: Path, path: str) -> Path | None:
    """dist 안의 실제 파일이면 그 경로, 아니면 None. 경로 조작(..)·숨김 파일·dist 밖을 가리키는 링크는 None."""
    parts = [p for p in path.split("/") if p]
    if not parts or any(p.startswith(".") or "\\" in p or "\x00" in p for p in parts):
        return None
    try:
        root = dist.resolve(strict=True)
        target = root.joinpath(*parts).resolve(strict=True)
    except (OSError, ValueError, RuntimeError):
        return None
    if not target.is_relative_to(root) or not target.is_file():
        return None
    return target


@app.get("/app", include_in_schema=False)
def app_root_redirect():
    return RedirectResponse("/app/", status_code=307)


@app.get("/app/{path:path}", include_in_schema=False)
def react_app(path: str = ""):
    dist = frontend_dist()
    index_html = dist / "index.html"
    if not index_html.is_file():
        return HTMLResponse(NOT_BUILT, status_code=404, headers=APP_SECURITY_HEADERS)
    f = _dist_file(dist, path)
    if f is not None:
        cache = {"Cache-Control": "no-cache"} if f.name == "index.html" else {}
        return FileResponse(f, headers={**APP_SECURITY_HEADERS, **cache})
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if "." in last:  # 파일처럼 생긴 주소인데 없음 (예: 지워진 assets/x.js) → index.html 이 아니라 404
        return Response("없는 파일입니다", status_code=404, media_type="text/plain; charset=utf-8",
                        headers=APP_SECURITY_HEADERS)
    return FileResponse(index_html, headers={**APP_SECURITY_HEADERS, "Cache-Control": "no-cache"})
