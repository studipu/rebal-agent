"""/api/v1/auth — 로그인·로그아웃·나는 누구인가."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ...auth import accounts
from ..deps import COOKIE, Auth, check_origin, user_json, viewer, writer
from ..errors import Problem
from ..schemas.common import PROBLEM_RESPONSES, OkOut
from ..schemas.misc import LoginIn, LoginOut, MeOut

router = APIRouter(prefix="/auth", tags=["auth"], responses=PROBLEM_RESPONSES)


@router.post("/login", response_model=LoginOut)
def login(req: LoginIn, request: Request):
    """이메일·비밀번호 → 세션 쿠키(HttpOnly) + CSRF 토큰. 틀리면 이메일이 없는지·비밀번호가 틀린지 구분하지 않고 401."""
    check_origin(request)
    found = accounts.login(req.email, req.password)
    if found is None:
        raise Problem(401, "이메일 또는 비밀번호가 맞지 않습니다.", "login-failed")
    raw, csrf, p = found
    res = JSONResponse({"user": user_json(p), "csrf": csrf})
    res.set_cookie(COOKIE, raw, httponly=True, samesite="lax", max_age=accounts.SESSION_HOURS * 3600, path="/")
    return res


@router.post("/logout", response_model=OkOut)
def logout(request: Request, a: Auth = Depends(writer)):
    accounts.logout(request.cookies.get(COOKIE))
    res = JSONResponse({"ok": True})
    res.delete_cookie(COOKIE, path="/")
    return res


@router.get("/me", response_model=MeOut)
def me(a: Auth = Depends(viewer)):
    return {"user": user_json(a.principal), "csrf": a.csrf, "via": a.via}
