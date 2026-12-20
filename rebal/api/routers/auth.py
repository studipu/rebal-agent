"""/api/v1/auth — 로그인·로그아웃·나는 누구인가, 그리고 공개 시연의 둘러보기."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ...auth import accounts, public_demo
from ..deps import COOKIE, Auth, check_origin, user_json, viewer, writer
from ..errors import Problem
from ..schemas.common import PROBLEM_RESPONSES, OkOut
from ..schemas.misc import AuthModeOut, LoginIn, LoginOut, MeOut

router = APIRouter(prefix="/auth", tags=["auth"], responses=PROBLEM_RESPONSES)


def _session_response(found) -> JSONResponse:
    raw, csrf, p = found
    res = JSONResponse({"user": user_json(p), "csrf": csrf})
    res.set_cookie(COOKIE, raw, httponly=True, samesite="lax", secure=public_demo.secure_cookie(),
                   max_age=accounts.SESSION_HOURS * 3600, path="/")
    return res


@router.get("/mode", response_model=AuthModeOut)
def mode():
    """로그인 전에 화면이 알아야 할 것: 공개 시연(둘러보기 전용)인지. 로그인 없이 볼 수 있다."""
    return {"public_demo": public_demo.enabled()}


@router.post("/login", response_model=LoginOut)
def login(req: LoginIn, request: Request):
    """이메일·비밀번호 → 세션 쿠키(HttpOnly) + CSRF 토큰. 틀리면 이메일이 없는지·비밀번호가 틀린지 구분하지 않고 401.
    공개 시연에서는 비밀번호 로그인을 받지 않는다 (403, 둘러보기로)."""
    check_origin(request)
    if public_demo.enabled():
        raise Problem(403, "공개 시연에서는 비밀번호 로그인을 쓰지 않습니다. '둘러보기'로 들어와 주세요.", "public-demo")
    found = accounts.login(req.email, req.password)
    if found is None:
        raise Problem(401, "이메일 또는 비밀번호가 맞지 않습니다.", "login-failed")
    return _session_response(found)


@router.post("/guest", response_model=LoginOut)
def guest(request: Request):
    """공개 시연의 둘러보기: 정해 둔 열람자 계정으로 세션을 연다. 공개 시연이 아니면 없는 주소(404)."""
    if not public_demo.enabled():
        raise Problem(404, "없는 주소입니다.")
    check_origin(request)
    found = accounts.guest_login(public_demo.guest_email())
    if found is None:
        raise Problem(503, "둘러보기 계정이 준비되지 않았습니다. 운영자가 열람자 계정을 만들어야 합니다.", "guest-unavailable")
    return _session_response(found)


@router.post("/logout", response_model=OkOut)
def logout(request: Request, a: Auth = Depends(writer)):
    accounts.logout(request.cookies.get(COOKIE))
    res = JSONResponse({"ok": True})
    res.delete_cookie(COOKIE, path="/", secure=public_demo.secure_cookie(), httponly=True, samesite="lax")
    return res


@router.get("/me", response_model=MeOut)
def me(a: Auth = Depends(viewer)):
    return {"user": user_json(a.principal), "csrf": a.csrf, "via": a.via}
