"""사용자·비밀번호·로그인 세션·API 토큰.

보안 기본값
- 비밀번호는 argon2 로 해시해서 저장한다 (원문 저장 안 함, 같은 비밀번호도 매번 다른 해시).
- 세션 쿠키·API 토큰은 무작위 값(secrets)이고, DB 에는 그 sha256 만 둔다. DB 가 새어도 바로 쓸 수 없다.
- 로그인 실패 시 "이메일이 없는지 / 비밀번호가 틀린지" 구분해서 알려 주지 않는다 (계정 존재 여부 노출 방지).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from ..db import repo
from .policy import HUMAN_ROLES, ROLES, SERVICE_ROLES
from .principal import Principal

SESSION_HOURS = 8
MIN_PASSWORD = 10
TOKEN_PREFIX = "rbl_"

_ph = PasswordHasher()
_DUMMY_HASH = _ph.hash("dummy-password-for-timing")

# 기본 서비스 계정: (이메일, 이름, 역할). 처음 쓸 때 자동으로 만든다.
SYSTEM_ACCOUNTS = {
    "agent": ("agent@system.local", "에이전트", "agent"),  # Claude Code(MCP)
    "script": ("script@system.local", "스크립트", "agent"),  # 터미널 CLI (rebal.cli)
    "scheduler": ("scheduler@system.local", "예약 실행", "scheduler"),
}


class AccountError(ValueError):
    pass


def _sha(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def principal_of(user: dict, owner: dict | None = None, token_id: int | None = None) -> Principal:
    return Principal(user_id=user["id"], email=user["email"], name=user["name"], role=user["role"],
                     is_service=user["is_service"], on_behalf_of_id=owner["id"] if owner else None,
                     on_behalf_of_name=owner["name"] if owner else None, token_id=token_id)


# ---------------- 사용자 ----------------

def create_user(email: str, name: str, role: str, password: str) -> dict:
    email = email.strip().lower()
    if role not in HUMAN_ROLES:
        raise AccountError(f"사람 역할은 {', '.join(HUMAN_ROLES)} 중 하나 (서비스 계정은 별도)")
    if "@" not in email or not name.strip():
        raise AccountError("이메일과 이름을 확인하세요")
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"비밀번호는 {MIN_PASSWORD}자 이상")
    if repo.get_user_by_email(email):
        raise AccountError(f"이미 있는 이메일: {email}")
    return repo.create_user(email, name.strip(), role, _ph.hash(password), is_service=False)


def set_password(email: str, password: str) -> None:
    u = repo.get_user_by_email(email.strip().lower())
    if not u or u["is_service"]:
        raise AccountError("사람 계정이 아닙니다")
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"비밀번호는 {MIN_PASSWORD}자 이상")
    repo.update_user(u["id"], password_hash=_ph.hash(password))
    # 비밀번호를 바꾸는 이유는 대개 "누가 알았을지 모른다"이다. 이미 로그인된 브라우저도 모두 끊는다
    repo.revoke_user_sessions(u["id"])


def deactivate_user(email: str) -> dict:
    """계정 정지 (퇴사·휴직 등). 로그인·세션이 막히고, 이 사람이 책임자인 API 토큰도 쓸 수 없게 된다.

    기록(결재·실행)에 사용자 ID 가 남아 있어서 지우지 않고 정지만 한다.
    """
    u = repo.get_user_by_email(email.strip().lower())
    if not u or u["is_service"]:
        raise AccountError("사람 계정이 아닙니다")
    repo.update_user(u["id"], active=False)
    repo.revoke_user_sessions(u["id"])
    return u


def service_account(key: str) -> dict:
    """기본 서비스 계정을 찾고, 없으면 만든다."""
    email, name, role = SYSTEM_ACCOUNTS[key]
    u = repo.get_user_by_email(email)
    if u is None:
        assert role in SERVICE_ROLES
        u = repo.create_user(email, name, role, None, is_service=True)
    return u


def system_principal(key: str) -> Principal:
    return principal_of(service_account(key))


def authenticate(email: str, password: str) -> Principal | None:
    u = repo.get_user_by_email(email.strip().lower())
    if not u or u["is_service"] or not u["active"] or not u["password_hash"]:
        try:  # 없는 계정도 같은 시간이 걸리게 (응답 시간으로 계정 존재를 알아내지 못하게)
            _ph.verify(_DUMMY_HASH, password)
        except VerificationError:
            pass
        return None
    try:
        _ph.verify(u["password_hash"], password)
    except VerificationError:
        return None
    return principal_of(u)


# ---------------- 로그인 세션 (브라우저) ----------------

def login(email: str, password: str) -> tuple[str, str, Principal] | None:
    """성공하면 (쿠키에 넣을 세션 값, CSRF 토큰, Principal)."""
    p = authenticate(email, password)
    if p is None:
        return None
    return _start_session(p)


def _start_session(p: Principal) -> tuple[str, str, Principal]:
    raw, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    repo.create_session(_sha(raw), p.user_id, csrf, _now() + timedelta(hours=SESSION_HOURS))
    return raw, csrf, p


def guest_login(email: str) -> tuple[str, str, Principal] | None:
    """공개 시연의 "둘러보기": 정해 둔 계정이 활성 **열람자**일 때만 그 계정의 세션을 만든다 (비밀번호 없이).
    열람자가 아니면 None — 관리자·승인자 같은 계정을 둘러보기로 쓰지 못하게."""
    u = repo.get_user_by_email(email.strip().lower())
    if not u or u["is_service"] or not u["active"] or u["role"] != "viewer":
        return None
    return _start_session(principal_of(u))


def session_principal(raw: str | None) -> tuple[Principal, str] | None:
    """쿠키 값 → (Principal, CSRF 토큰). 없거나 만료·로그아웃·비활성 계정이면 None."""
    if not raw:
        return None
    s = repo.get_session(_sha(raw))
    if not s or s["revoked_at"] or s["expires_at"] < _now():
        return None
    u = repo.get_user(s["user_id"])
    if not u or not u["active"]:
        return None
    return principal_of(u), s["csrf_token"]


def logout(raw: str | None) -> None:
    if raw:
        repo.revoke_session(_sha(raw))


# ---------------- API 토큰 (프로그램) ----------------

def issue_token(service_key: str, owner_email: str | None, name: str) -> str:
    """서비스 계정용 토큰 발급. 원문은 지금 한 번만 돌려준다 (DB 에는 해시만).

    책임자(owner)는 반드시 있어야 한다. 에이전트가 한 일을 "누가 시켰는지" 알아야
    그 사람이 자기가 시킨 초안을 결재하지 못하게(4-eyes) 막을 수 있기 때문이다.
    """
    return issue_token_with_id(service_key, owner_email, name)[1]


def issue_token_with_id(service_key: str, owner_email: str | None, name: str) -> tuple[int, str]:
    """issue_token 과 같고, 토큰 번호도 함께 돌려준다 (API 가 발급 결과를 보여 줄 때). (번호, 원문)"""
    if service_key not in SYSTEM_ACCOUNTS:
        raise AccountError(f"서비스 계정은 {', '.join(SYSTEM_ACCOUNTS)} 중 하나")
    if not name or not name.strip():
        raise AccountError("토큰 이름을 적으세요")
    if not owner_email:
        raise AccountError("토큰에는 책임자(--owner, 사람 계정 이메일)가 꼭 있어야 합니다")
    svc = service_account(service_key)
    owner = repo.get_user_by_email(owner_email.strip().lower())
    if not owner or owner["is_service"] or not owner["active"]:
        raise AccountError(f"책임자는 사용 중인 사람 계정이어야 합니다: {owner_email}")
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    token_id = repo.create_token(svc["id"], owner["id"], name.strip(), _sha(raw))
    return token_id, raw


def token_principal(raw: str | None) -> Principal | None:
    if not raw or not raw.startswith(TOKEN_PREFIX):
        return None
    t = repo.use_token(_sha(raw))
    if not t or t["revoked_at"]:
        return None
    u = repo.get_user(t["user_id"])
    if not u or not u["active"]:
        return None
    owner = repo.get_user(t["owner_id"]) if t["owner_id"] else None
    if owner is not None and not owner["active"]:
        return None  # 책임자가 정지되면 그 사람이 시키던 토큰도 멈춘다
    return principal_of(u, owner, token_id=t["id"])


def token_revoked(token_id: int) -> bool:
    """토큰이 폐기됐거나 없어졌나 (워커가 큐에 남은 작업을 실행하기 전에 확인)."""
    t = repo.get_token(token_id)
    return t is None or t["revoked_at"] is not None


def revoke_token(token_id: int) -> bool:
    return repo.revoke_token(token_id)


def use_process_account(key: str, token_env: str | None = None) -> Principal:
    """CLI·MCP 처럼 한 주체로만 일하는 프로세스의 주체를 정한다.

    token_env 환경변수(.env 포함)에 API 토큰이 있으면 그 토큰의 서비스 계정과 책임자로,
    없으면 기본 서비스 계정(key)으로. 토큰이 있는데 무효면 조용히 넘어가지 않고 오류를 낸다.
    """
    import os

    from dotenv import load_dotenv

    from ..core import paths
    from .principal import set_process_principal

    load_dotenv(paths.root() / ".env", override=False)
    raw = os.environ.get(token_env) if token_env else None
    if raw:
        p = token_principal(raw)
        if p is None:
            raise AccountError(f"{token_env} 토큰이 무효이거나 폐기되었습니다")
    else:
        p = system_principal(key)
    set_process_principal(p)
    return p


__all__ = ["ROLES", "AccountError", "authenticate", "create_user", "deactivate_user", "issue_token", "login", "logout",
           "principal_of", "revoke_token", "service_account", "session_principal", "set_password",
           "system_principal", "token_principal", "use_process_account"]
