"""로그인·펀드·실행 기록·상태·토큰 응답 모양."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import PersonRef, UserOut


class LoginIn(BaseModel):
    email: str
    password: str


class LoginOut(BaseModel):
    user: UserOut
    csrf: str


class MeOut(BaseModel):
    user: UserOut
    csrf: str | None = None
    via: Literal["session", "token"]


class FundsOut(BaseModel):
    asof: str
    drift_threshold: float
    funds: list[dict[str, Any]]


class AuditOut(BaseModel):
    days: list[str]
    date: str | None = None
    records: list[dict[str, Any]]


class StatusOut(BaseModel):
    dart_key: bool
    llm: bool
    model: str


class TokenIn(BaseModel):
    """내 에이전트용 토큰 발급 요청. 책임자는 발급자 본인으로 고정이라 받지 않는다 (owner_email 등 다른 칸은 422)."""

    model_config = ConfigDict(extra="forbid")

    service: Literal["agent"] = Field("agent", description="에이전트만. 예약 실행(scheduler)은 서버 안 계정이라 발급하지 않는다")
    name: str = Field(..., min_length=1, max_length=64)


class TokenOut(BaseModel):
    id: int
    name: str
    service: PersonRef | None = None
    owner: PersonRef | None = None
    created_at: str | None = None
    last_used_at: str | None = None
    revoked_at: str | None = None


class TokenCreated(TokenOut):
    token: str = Field(..., description="토큰 원문. 지금 한 번만 보인다 (서버에는 해시만 남음)")
