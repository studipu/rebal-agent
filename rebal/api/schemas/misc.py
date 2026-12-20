"""로그인·펀드·실행 기록·상태·토큰 응답 모양."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import AuditRecord, PersonRef, UserOut


class LoginIn(BaseModel):
    email: str
    password: str


class LoginOut(BaseModel):
    user: UserOut
    csrf: str


class AuthModeOut(BaseModel):
    public_demo: bool


class MeOut(BaseModel):
    user: UserOut
    csrf: str | None = None
    via: Literal["session", "token"]


class OffTarget(BaseModel):
    """목표 비중에서 기준 이상 벗어난 종목."""

    model_config = ConfigDict(extra="allow")

    ticker: str
    name: str
    weight: float | int
    target_weight: float | int
    drift: float | int


class FundSummary(BaseModel):
    """펀드 한 개 현황 (숫자는 업무 함수가 계산한 그대로)."""

    model_config = ConfigDict(extra="allow")

    fund_id: str
    asof: str
    nav_krw: int | float
    cash_krw: int | float
    cash_weight: float | int
    n_positions: int
    n_off_target: int
    off_target: list[OffTarget]


class FundsOut(BaseModel):
    asof: str
    drift_threshold: float | int
    funds: list[FundSummary]


class AuditOut(BaseModel):
    days: list[str]
    date: str | None = None
    records: list[AuditRecord]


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


class AutoRetryStats(BaseModel):
    runs: int = Field(..., description="워커가 자동으로 다시 시도한 run (시도 2번 이상)")
    recovered: int = Field(..., description="그중 결국 문서까지 간 run")
    exhausted: int = Field(..., description="그중 시도를 다 쓰고 실패로 끝난 run")


class RerunStats(BaseModel):
    count: int = Field(..., description="사람이 '다시 실행'으로 만든 run")
    succeeded: int = Field(..., description="그중 문서까지 간 run")
    recovered_chains: int = Field(..., description="복구 소요 시간을 잴 수 있었던 사슬 수")
    recovery_minutes_median: float | None = Field(
        None, description="원 run 실패 → 다시 실행으로 문서가 만들어질 때까지 (분, 중앙값)")
    recovery_minutes_max: float | None = None


class RecoveryStats(BaseModel):
    """복구 지표 (설계 15-2). 기간 안에 만든 run 을 결과·원인별로 센 기준선. 숫자는 서버가 계산한다.

    outcomes 키: ok / info / fallback / retry_wait / failed / refused / in_progress.
    causes 키: diagnosis 의 원인 종류 (external_temporary 등)."""

    since: str
    until: str
    n_runs: int
    outcomes: dict[str, int]
    causes: dict[str, int]
    auto_retry: AutoRetryStats
    reruns: RerunStats
    not_measured: list[str]
