"""DB 테이블 정의 (SQLAlchemy ORM). 설계: docs/fullstack_design.md 3장.

파이썬 클래스 하나 = 테이블 하나, 클래스 속성 하나 = 열(column) 하나.
테이블을 실제로 만들고 바꾸는 일은 Alembic 마이그레이션(migrations/versions/)이 한다.
여기를 고치면 반드시 마이그레이션도 새로 만든다:  uv run alembic revision --autogenerate -m "설명"

F1: run·단계·승인·승인 이력·실행 기록·공시 확인 목록.
F2: 사용자·로그인 세션·API 토큰, 결재·실행 기록에 "누가"(사용자 ID).
작업 큐(F3), 산출 파일 목록(F3)은 해당 단계에서 추가한다.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# PostgreSQL 에서는 JSONB(검색·인덱스 가능한 이진 JSON), SQLite 에서는 일반 JSON
Json = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    # 제약조건(외래키 등)에 규칙적인 이름을 붙인다. SQLite 에서 표를 고칠 때(batch) 이름이 있어야 한다
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


class User(Base):
    """사용자. 사람과 서비스 계정(에이전트·스크립트·예약 실행)을 같은 표에 둔다 (is_service 로 구분)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16))  # viewer / preparer / approver / admin / agent / scheduler
    password_hash: Mapped[str | None] = mapped_column(String(255))  # 서비스 계정은 비밀번호 없음 (토큰으로만)
    is_service: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class UserSession(Base):
    """브라우저 로그인 세션. 쿠키에는 무작위 값을 주고 DB 에는 그 sha256 만 둔다 (DB 가 새어도 세션 탈취 불가)."""

    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))  # 상태를 바꾸는 요청마다 헤더로 다시 보내야 하는 값
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)


class ApiToken(Base):
    """프로그램용 출입증 (에이전트 MCP 등). 원문은 발급 때 한 번만 보여 주고 sha256 만 저장한다."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)  # 서비스 계정
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # 이 토큰으로 일을 시키는 책임자 (사람)
    name: Mapped[str] = mapped_column(String(64))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)


class Run(Base):
    """실행 한 건 (예전 run.json). 업무별 상세(입력 해시, 설정 스냅숏, 계획 요약…)는 meta 에 그대로 둔다."""

    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # 20261210_FUND-B_01 (사람이 읽는 ID 유지)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # rebalancing / disclosure
    asof: Mapped[date] = mapped_column(Date, index=True)
    subject: Mapped[str] = mapped_column(String(32))  # FUND-B, BRIEF …
    created_at: Mapped[datetime] = mapped_column(DateTime)
    code_version: Mapped[str] = mapped_column(String(40))
    meta: Mapped[dict] = mapped_column(Json, default=dict)
    # 이 run 을 만든 주체 (F2). 한도 위반으로 막힌 run 은 결재 기록이 없으니, 작성자는 여기서 알 수 있다.
    # F1 때 만든 run 은 누가 만들었는지 모르므로 비어 있을 수 있다 (nullable)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    steps: Mapped[list[RunStep]] = relationship(back_populates="run", order_by="RunStep.seq",
                                                cascade="all, delete-orphan")
    approval: Mapped[Approval | None] = relationship(back_populates="run", cascade="all, delete-orphan")


class RunStep(Base):
    """run 의 단계별 결과 (계산 → 한도 → 검증 → 주문지 → 메일, 수집 → 분석 → 초안)."""

    __tablename__ = "run_steps"
    # 한 run 에 같은 단계는 한 줄 (다시 하면 덮어씀). 이름은 0001 에서 PostgreSQL 이 붙인 기본 이름 그대로
    __table_args__ = (UniqueConstraint("run_id", "step", name="run_steps_run_id_step_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id", ondelete="CASCADE"), index=True)
    step: Mapped[str] = mapped_column(String(32))
    seq: Mapped[int] = mapped_column(Integer)  # 처음 기록된 순서
    value: Mapped[object] = mapped_column(Json)
    updated_at: Mapped[datetime] = mapped_column(DateTime)

    run: Mapped[Run] = relationship(back_populates="steps")


class Approval(Base):
    """결재 상태 (예전 approval.json). 검토 대상 파일의 sha256 을 고정해 두고, 바뀌면 무효로 만든다."""

    __tablename__ = "approvals"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), index=True)  # pending_review / approved / rejected / invalidated
    file_names: Mapped[dict] = mapped_column(Json)  # {이름: run 폴더 안 파일명}
    file_hashes: Mapped[dict] = mapped_column(Json)  # {이름: sha256}
    export_file: Mapped[str] = mapped_column(String(128))
    reviewer: Mapped[str | None] = mapped_column(String(64))  # 표시용 이름
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    comment: Mapped[str | None] = mapped_column(Text)
    # F2: 누가 요청했고 누가 결정했나 (4-eyes 규칙의 근거). F1 이전 기록은 비어 있다
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    on_behalf_of_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # 에이전트에게 시킨 사람
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    run: Mapped[Run] = relationship(back_populates="approval")
    events: Mapped[list[ApprovalEvent]] = relationship(order_by="ApprovalEvent.id", cascade="all, delete-orphan")


class ApprovalEvent(Base):
    """결재 이력: 초안 생성, 승인, 반려, 무효, 내보내기. 추가만 한다."""

    __tablename__ = "approval_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("approvals.run_id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime)
    event: Mapped[str] = mapped_column(String(24))
    actor: Mapped[str | None] = mapped_column(String(64))  # 표시용 이름
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # F2: 로그인한 사용자
    channel: Mapped[str | None] = mapped_column(String(16))  # cli / web
    detail: Mapped[dict] = mapped_column(Json, default=dict)  # comment, reason, to …


class AuditEvent(Base):
    """실행 기록 (예전 audit.jsonl). 모든 도구 호출과 결재를 한 줄씩. 추가만 한다."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime)
    asof: Mapped[date] = mapped_column(Date, index=True)
    tool: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str] = mapped_column(String(32))  # agent / human-cli / human-web / script
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # F2: 누구로 로그인한 호출인가
    # F2: 서비스 계정(에이전트)이 호출했다면 그 일을 시킨 사람 (API 토큰의 책임자). 4-eyes 판단에 쓴다
    on_behalf_of_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    run_id: Mapped[str | None] = mapped_column(String(64), index=True)  # FK 아님: 거절된 호출도 남겨야 해서
    inputs: Mapped[dict] = mapped_column(Json, default=dict)
    result: Mapped[dict] = mapped_column(Json, default=dict)


class DisclosureSeen(Base):
    """이미 브리핑에 올린 공시 접수번호 (예전 state/dart_seen.json)."""

    __tablename__ = "disclosure_seen"

    rcept_no: Mapped[str] = mapped_column(String(20), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(String(64))  # 어느 브리핑에 올렸나 (반려되면 다시 수집)
