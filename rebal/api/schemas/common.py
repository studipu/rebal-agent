"""여러 응답에 같이 쓰는 모양."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ProblemOut(BaseModel):
    """오류 응답 (application/problem+json). errors 는 입력값 오류(422)일 때만."""

    type: str
    title: str
    status: int
    detail: str
    errors: list[dict[str, Any]] | None = None


class PersonRef(BaseModel):
    """사람·서비스 계정 요약 (이메일은 넣지 않는다)."""

    id: int
    name: str
    role: str
    is_service: bool


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    role_label: str
    is_service: bool
    permissions: list[str]


class OkOut(BaseModel):
    ok: bool = True


# 오류 응답을 OpenAPI 문서에 보이게 (라우터의 responses= 에 쓴다)
PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    code: {"model": ProblemOut, "content": {"application/problem+json": {}}}
    for code in (401, 403, 404, 409, 422)
}
