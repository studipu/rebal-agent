"""인증 의존성: "이 요청은 누가 보냈나"를 알아내서 라우터에 넘긴다 (옛 /api 와 새 /api/v1 이 같이 쓴다).

- 사람(브라우저): 로그인 때 받은 **세션 쿠키**. 상태를 바꾸는 요청은 CSRF 토큰(X-CSRF-Token 헤더)과
  Origin(요청을 보낸 페이지 주소)도 확인한다 → 다른 웹사이트가 내 브라우저를 이용해 몰래 요청하는 것(CSRF)을 막음.
- 프로그램(에이전트·예약 실행): `Authorization: Bearer <API 토큰>`. 쿠키가 아니라서 CSRF 걱정이 없다.

권한(무엇을 할 수 있나)은 여기서 판단하지 않는다. 업무 함수가 auth.policy 로 검사한다.
여기는 "누구인지"만 정한다. 모르면 401.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass

from fastapi import HTTPException, Request

from ..auth import accounts, policy, public_demo
from ..auth.principal import Principal

COOKIE = "rebal_session"
# 받아 줄 Host 헤더. 127.0.0.1 로만 열어도, 공격자 도메인을 127.0.0.1 로 돌려 대는 공격(DNS rebinding)은
# Host 가 evil.example 로 온다 → TrustedHostMiddleware 가 400 으로 거절. (테스트는 base_url 을 http://127.0.0.1:8765 로 둔다)
LOCAL_HOSTS = ["127.0.0.1", "localhost"]


def allowed_hosts() -> list[str]:
    """받아 줄 Host: 이 컴퓨터 + REBAL_PUBLIC_ORIGINS 에 적은 공개 주소의 호스트 (공개 시연 배포용).
    공개 주소를 적지 않으면 지금처럼 이 컴퓨터만."""
    from urllib.parse import urlsplit

    raw = os.environ.get("REBAL_PUBLIC_ORIGINS", "")
    public = [h for o in raw.split(",") if (h := (urlsplit(o.strip()).hostname or "").lower())]
    return LOCAL_HOSTS + [h for h in public if h not in LOCAL_HOSTS]


ALLOWED_HOSTS = allowed_hosts()  # 서버를 켤 때 한 번 정한다 (TrustedHostMiddleware)


@dataclass
class Auth:
    principal: Principal
    via: str  # session(브라우저) / token(프로그램)
    csrf: str | None = None

    @property
    def actor(self) -> str:
        """실행 기록의 actor 칸: 사람은 human-web, 서비스 계정은 agent / scheduler."""
        return "human-web" if not self.principal.is_service else self.principal.actor_kind


def authenticate(request: Request) -> Auth | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        if public_demo.enabled():
            raise HTTPException(403, "공개 시연에서는 API 토큰(에이전트)을 받지 않습니다.")
        p = accounts.token_principal(h[7:].strip())
        return Auth(p, "token") if p else None
    found = accounts.session_principal(request.cookies.get(COOKIE))
    return Auth(found[0], "session", found[1]) if found else None


def allowed_origins() -> set[str]:
    """이 화면 자신의 주소(브라우저 주소창에 보이는 주소).

    - REBAL_PUBLIC_ORIGINS (F6): 쉼표로 구분한 공개 주소. 예) http://127.0.0.1:8080,http://localhost:8080
      Docker 에서는 api 가 내부 포트(8000)로 돌고 브라우저는 nginx(8080)를 보므로 이걸로 알려 준다.
      값은 글자 그대로 비교한다 (* 같은 와일드카드 없음). 끝의 / 는 떼고 소문자로 맞춘다.
    - 없으면 지금처럼 python -m rebal.web 이 REBAL_WEB_PORT 로 알려 주는 포트 기준 (기본 8765).
    """
    raw = os.environ.get("REBAL_PUBLIC_ORIGINS", "")
    public = {o.strip().rstrip("/").lower() for o in raw.split(",") if o.strip().rstrip("/")}
    if public:
        return public
    port = os.environ.get("REBAL_WEB_PORT", "8765")
    return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}


def check_origin(request: Request) -> None:
    """브라우저가 붙여 보내는 Origin 이 이 화면 자신인지 확인한다.

    Host 와 같은지만 보면 안 된다: DNS rebinding 이면 Host 도 Origin 도 evil.example 이 된다.
    그래서 정해 둔 허용 목록과 비교한다. Origin 이 없으면(curl 같은 프로그램) CSRF 토큰 검사가 막는다.
    """
    origin = request.headers.get("origin")
    if origin and origin not in allowed_origins():
        raise HTTPException(403, "다른 사이트에서 온 요청은 받지 않습니다.")


def viewer(request: Request) -> Auth:
    """조회 요청: 로그인만 되어 있으면 된다 (조회 권한은 모든 역할에 있음)."""
    a = authenticate(request)
    if a is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    return a


def writer(request: Request) -> Auth:
    """상태를 바꾸는 요청: 로그인 + (브라우저면) CSRF 토큰과 Origin 확인."""
    a = viewer(request)
    if a.via == "session":
        check_origin(request)
        sent = request.headers.get("x-csrf-token", "")
        # bytes 로 비교: 문자열 compare_digest 는 한글 같은 비ASCII 문자가 오면 오류(500)를 낸다
        if not secrets.compare_digest(sent.encode("utf-8", "surrogateescape"), (a.csrf or "").encode()):
            raise HTTPException(403, "화면에서 보낸 요청이 아닙니다. 페이지를 새로 고친 뒤 다시 시도하세요.")
    if public_demo.enabled() and request.url.path not in public_demo.ALLOWED_WRITES:
        raise HTTPException(403, public_demo.READ_ONLY)
    return a


def user_json(p: Principal) -> dict:
    """로그인한 사람 정보 (화면 표시용). permissions 에는 세분된 run:* 와 묶음 이름 run 이 함께 있다."""
    return {"id": p.user_id, "name": p.name, "email": p.email, "role": p.role,
            "role_label": policy.ROLE_LABEL.get(p.role, p.role), "is_service": p.is_service,
            "permissions": policy.permissions_of(p.role)}
