"""공개 시연 모드 (배포 계획 B안 1단계): 인터넷에 올려 누구나 둘러보게 하되, 아무것도 바꾸지 못하게 한다.

REBAL_PUBLIC_DEMO=1 일 때만 켜진다 (기본 꺼짐 → 지금까지와 똑같이 동작).
켜지면
- 비밀번호 로그인을 끄고, "둘러보기"(POST /api/v1/auth/guest)로만 들어온다. 둘러보기는 정해 둔 **열람자** 계정의 세션을 만든다.
  그 계정이 없거나 열람자가 아니면 들어오지 못한다 (계정을 새로 만들거나 역할을 바꾸지 않는다 — 계정 관리는 사람의 일).
- 상태를 바꾸는 요청은 전부 403 (로그아웃·둘러보기만 예외). 열람자는 원래 권한이 없지만 한 겹 더 둔다.
- API 토큰(에이전트)을 받지 않는다.
매일 공시 수집·요약 예약은 그대로 돈다 (보여 줄 내용이 매일 갱신되도록).
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

from ..core import paths

GUEST_EMAIL_DEFAULT = "yeollam@demo.local"  # 시연 계정의 열람자 (rebal.auth seed-demo)
# 공개 시연에서도 받는 쓰기 요청
ALLOWED_WRITES = frozenset({"/api/v1/auth/logout", "/api/v1/auth/guest"})
READ_ONLY = "공개 시연은 둘러보기 전용입니다. 실행·결재·내보내기·토큰 발급은 할 수 없습니다."


def _env(name: str, default: str = "") -> str:
    load_dotenv(paths.root() / ".env", override=False)
    return os.environ.get(name, default)


def enabled() -> bool:
    return _env("REBAL_PUBLIC_DEMO") == "1"


def guest_email() -> str:
    return _env("REBAL_GUEST_EMAIL", GUEST_EMAIL_DEFAULT).strip().lower()


def secure_cookie() -> bool:
    """HTTPS 로 공개할 때 세션 쿠키에 Secure 표시 (REBAL_COOKIE_SECURE=1). 로컬 http 에서는 켜면 로그인이 안 된다."""
    return _env("REBAL_COOKIE_SECURE") == "1"
