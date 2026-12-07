"""DB 테이블 정의 (SQLAlchemy ORM). 설계: docs/fullstack_design.md 3장.

파이썬 클래스 하나 = 테이블 하나, 클래스 속성 하나 = 열(column) 하나.
테이블을 실제로 만들고 바꾸는 일은 Alembic 마이그레이션(migrations/versions/)이 한다.
여기를 고치면 반드시 마이그레이션도 새로 만든다:  uv run alembic revision --autogenerate -m "설명"

F1 범위: run·단계·승인·승인 이력·실행 기록·공시 확인 목록.
사용자·토큰(F2), 작업 큐(F3), 산출 파일 목록(F3)은 해당 단계에서 추가한다.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# PostgreSQL 에서는 JSONB(검색·인덱스 가능한 이진 JSON), SQLite 에서는 일반 JSON
Json = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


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

    steps: Mapped[list[RunStep]] = relationship(back_populates="run", order_by="RunStep.seq",
                                                cascade="all, delete-orphan")
    approval: Mapped[Approval | None] = relationship(back_populates="run", cascade="all, delete-orphan")


class RunStep(Base):
    """run 의 단계별 결과 (계산 → 한도 → 검증 → 주문지 → 메일, 수집 → 분석 → 초안)."""

    __tablename__ = "run_steps"
    __table_args__ = (UniqueConstraint("run_id", "step"),)  # 한 run 에 같은 단계는 한 줄 (다시 하면 덮어씀)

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
    reviewer: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    comment: Mapped[str | None] = mapped_column(Text)

    run: Mapped[Run] = relationship(back_populates="approval")
    events: Mapped[list[ApprovalEvent]] = relationship(order_by="ApprovalEvent.id", cascade="all, delete-orphan")


class ApprovalEvent(Base):
    """결재 이력: 초안 생성, 승인, 반려, 무효, 내보내기. 추가만 한다."""

    __tablename__ = "approval_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("approvals.run_id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime)
    event: Mapped[str] = mapped_column(String(24))
    actor: Mapped[str | None] = mapped_column(String(64))  # 승인자 이름 (F2 에서 로그인 사용자 ID 로 바뀜)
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
    run_id: Mapped[str | None] = mapped_column(String(64), index=True)  # FK 아님: 거절된 호출도 남겨야 해서
    inputs: Mapped[dict] = mapped_column(Json, default=dict)
    result: Mapped[dict] = mapped_column(Json, default=dict)


class DisclosureSeen(Base):
    """이미 브리핑에 올린 공시 접수번호 (예전 state/dart_seen.json)."""

    __tablename__ = "disclosure_seen"

    rcept_no: Mapped[str] = mapped_column(String(20), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(String(64))  # 어느 브리핑에 올렸나 (반려되면 다시 수집)
