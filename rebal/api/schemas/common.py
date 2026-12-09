"""여러 응답에 같이 쓰는 모양."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, model_serializer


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


class Loose(BaseModel):
    """모양을 문서에 적되 응답 JSON 은 그대로 두는 모델의 바탕 (F5: TypeScript 타입용).

    - 모델에 적지 않은 칸도 그대로 내보낸다 (extra="allow").
    - "있을 때만 오는" 칸은 기본값 None 으로 적고, 원래 없던 칸은 내보내지 않는다 (null 칸이 새로 생기지 않게).
    """

    model_config = ConfigDict(extra="allow")

    @model_serializer(mode="wrap")
    def _only_given(self, handler):
        data = handler(self)
        keep = self.model_fields_set | set(self.model_extra or {})
        return {k: v for k, v in data.items() if k in keep}


class AuditRecord(BaseModel):
    """실행 기록 한 줄. inputs·result 는 도구마다 모양이 다르다. 그 밖의 칸이 더 있으면 그대로 내보낸다."""

    model_config = ConfigDict(extra="allow")

    ts: str
    tool: str
    actor: str
    user: str | None
    inputs: dict[str, Any]
    result: dict[str, Any]


class OkOut(BaseModel):
    ok: bool = True


# 오류 응답을 OpenAPI 문서에 보이게 (라우터의 responses= 에 쓴다)
PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    code: {"model": ProblemOut, "content": {"application/problem+json": {}}}
    for code in (401, 403, 404, 409, 422)
}
