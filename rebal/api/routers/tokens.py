"""/api/v1/tokens — "내 에이전트용" API 토큰 관리 (F3 리뷰 반영).

규칙
- 발급(POST): 책임자(owner)는 **발급자 본인으로 고정**. 업무를 실행할 수 있는 사람(작성자·승인자)만 발급할 수 있다.
  관리자·열람자, 그리고 토큰으로 들어온 프로그램은 발급할 수 없다 (403).
  → 관리자가 토큰으로 실행 권한을 얻거나, 남을 책임자로 지정해 그 사람의 결재를 막는 일을 막는다.
- 서비스는 에이전트(agent)만. 예약 실행(scheduler)은 워커 안의 계정이라 토큰을 발급하지 않는다.
- 목록(GET): 내가 책임자인 토큰. 관리자는 전체.
- 폐기(DELETE): 내가 책임자인 토큰, 또는 관리자.
- 남을 책임자로 하는 토큰은 사람(운영자)이 CLI 로만 만든다: `python -m rebal.auth create-token --owner`.

토큰 원문은 발급 응답에 **한 번만** 나온다. 서버에는 해시만 남아서 다시 보여 줄 수 없다.
실행 기록(감사 로그)에는 이메일을 남기지 않는다 (책임자 ID·이름만).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from ...auth import accounts, policy
from ...auth.principal import acting_as
from ...core import audit
from ...db import repo
from ..deps import Auth, viewer, writer
from ..errors import Problem
from ..schemas.common import PROBLEM_RESPONSES
from ..schemas.misc import TokenCreated, TokenIn, TokenOut
from ..views import with_tz

router = APIRouter(prefix="/tokens", tags=["tokens"], responses=PROBLEM_RESPONSES)


def _is_admin(a: Auth) -> bool:
    return policy.can(a.principal, "admin")


def _person_only(a: Auth) -> None:
    """토큰(프로그램)으로는 토큰을 다루지 못한다. 사람이 로그인해서만."""
    if a.principal.is_service:
        raise Problem(403, "프로그램(API 토큰)으로는 토큰을 발급·조회·폐기할 수 없습니다.", "forbidden")


def _person(user_id: int | None) -> dict | None:
    u = repo.get_user(user_id) if user_id else None
    return {"id": u["id"], "name": u["name"], "role": u["role"], "is_service": u["is_service"]} if u else None


def _token_view(t: dict) -> dict:
    return with_tz({"id": t["id"], "name": t["name"], "service": _person(t["user_id"]), "owner": _person(t["owner_id"]),
                    "created_at": t["created_at"], "last_used_at": t["last_used_at"], "revoked_at": t["revoked_at"]})


def _log(a: Auth, tool: str, inputs: dict, result: dict) -> None:
    with acting_as(a.principal):
        audit.log(None, tool, a.actor, inputs, result)


@router.get("", response_model=list[TokenOut])
def list_tokens(a: Auth = Depends(viewer)):
    """내가 책임자인 토큰 목록. 관리자는 전체."""
    _person_only(a)
    mine = None if _is_admin(a) else a.principal.user_id
    return [_token_view(t) for t in repo.list_tokens() if mine is None or t["owner_id"] == mine]


@router.post("", status_code=201, response_model=TokenCreated)
def issue(req: TokenIn, a: Auth = Depends(writer)):
    """내 에이전트용 토큰 발급. 책임자 = 나. 응답의 token 은 지금 한 번만 보인다.

    이 토큰으로 에이전트가 만든 초안은 내가 시킨 것으로 기록되어, 나는 그 초안을 결재할 수 없다 (4-eyes).
    """
    _person_only(a)
    p = a.principal
    if not policy.can(p, "run"):
        raise Problem(403, f"{policy.ROLE_LABEL.get(p.role, p.role)} 역할은 에이전트 토큰을 발급할 수 없습니다 "
                           "(업무를 실행할 수 있는 사람만, 자기 이름으로).", "forbidden")
    try:
        token_id, raw = accounts.issue_token_with_id(req.service, p.email, req.name)
    except accounts.AccountError as e:
        raise Problem(422, str(e)) from e
    _log(a, "tokens.issue", {"service": req.service, "owner_id": p.user_id, "owner_name": p.name, "name": req.name},
         {"token_id": token_id})
    t = next(t for t in repo.list_tokens() if t["id"] == token_id)
    return {**_token_view(t), "token": raw}


@router.delete("/{token_id}", status_code=204, response_class=Response)
def revoke(token_id: int, a: Auth = Depends(writer)):
    """폐기. 내가 책임자인 토큰, 또는 관리자."""
    _person_only(a)
    t = next((t for t in repo.list_tokens() if t["id"] == token_id), None)
    if t is None:
        raise Problem(404, f"없는 토큰입니다: {token_id}")
    if not _is_admin(a) and t["owner_id"] != a.principal.user_id:
        raise Problem(403, "내가 책임자인 토큰만 폐기할 수 있습니다 (관리자는 전체).", "forbidden")
    if not accounts.revoke_token(token_id):
        raise Problem(404, f"없는 토큰입니다: {token_id}")
    owner = _person(t["owner_id"])
    _log(a, "tokens.revoke", {"token_id": token_id, "owner_id": t["owner_id"], "owner_name": owner and owner["name"]},
         {"revoked": True})
    return Response(status_code=204)
