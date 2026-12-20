"""DB 테이블 정의 (SQLAlchemy ORM). 설계: docs/fullstack_design.md 3장.

파이썬 클래스 하나 = 테이블 하나, 클래스 속성 하나 = 열(column) 하나.
테이블을 실제로 만들고 바꾸는 일은 Alembic 마이그레이션(migrations/versions/)이 한다.
여기를 고치면 반드시 마이그레이션도 새로 만든다:  uv run alembic revision --autogenerate -m "설명"

F1: run·단계·승인·승인 이력·실행 기록·공시 확인 목록.
F2: 사용자·로그인 세션·API 토큰, 결재·실행 기록에 "누가"(사용자 ID).
F3: 작업 큐(jobs), 산출 파일 목록(artifacts), run 상태(runs.status), 단계 상태·시각·오류(run_steps).
공시 저장 1단계: 회사(companies)·공시(disclosures)·수집 기록(disclosure_ingests).
공시 저장 2단계: 공시 원문(disclosure_documents).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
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
    # F3: 지금 상태 하나 (queued / running / refused / failed / done / pending_review / approved / rejected /
    # invalidated / exported / incomplete). 작업·결재·단계 기록에서 계산해 저장해 둔다 (repo.sync_run_status).
    # 목록을 상태로 거르고 커서로 넘길 때 DB 가 바로 쓸 수 있게 열로 둔다.
    status: Mapped[str] = mapped_column(String(24), index=True, default="incomplete", server_default="incomplete")
    # 15-2: 사용자가 "다시 실행"으로 만든 run 이면 원 run. 원 run 은 그대로 두고 새 run 으로 기록한다.
    # 유니크: 원 run 하나에서 다시 실행은 한 번만 (동시에 눌러도 DB 가 하나만 받는다). 또 실패하면 새 run 에서 다시 실행.
    rerun_of: Mapped[str | None] = mapped_column(ForeignKey("runs.run_id", ondelete="SET NULL"), unique=True)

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
    value: Mapped[object] = mapped_column(Json)  # 단계 결과 (API 에서는 result 로 보인다)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    # F3: 단계 진행 상태. pending(아직) / running(실행 중) / done(끝남) / refused(규칙상 멈춤) / failed(오류)
    # / skipped(앞 단계에서 멈춰 실행하지 않음). 워커가 시작·끝 시각과 함께 기록한다.
    status: Mapped[str] = mapped_column(String(16), default="done", server_default="done")
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    error: Mapped[str | None] = mapped_column(Text)  # 멈춘·실패한 이유 (사람이 읽는 문장)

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


class Company(Base):
    """DART 회사 (고유번호 기준). 공시 목록에 나온 회사를 넣고, 업종은 회사 개황(company.json)으로 채운다.

    sector_code: 업종 코드(KSIC) 앞 두 자리 = 한국표준산업분류 중분류. 이름은 rebal.disclosure.sectors 가 붙인다.
    info_fetched_at 이 비어 있으면 아직 업종을 받지 못한 회사 (다음 수집 때 다시 시도).
    """

    __tablename__ = "companies"

    corp_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    corp_name: Mapped[str] = mapped_column(String(200))
    stock_code: Mapped[str | None] = mapped_column(String(6), index=True)  # 상장사만
    corp_cls: Mapped[str | None] = mapped_column(String(1))  # Y 유가증권 / K 코스닥 / N 코넥스 / E 기타
    induty_code: Mapped[str | None] = mapped_column(String(10))
    sector_code: Mapped[str | None] = mapped_column(String(2), index=True)
    info_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    # 이 날짜부터의 공시 목록을 받아 두었다 (펀드 보유 종목의 과거 이력, 에이전트 A 단계). 없으면 매일 수집분만
    history_since: Mapped[date | None] = mapped_column(Date)


class Disclosure(Base):
    """DART 공시 한 건 (접수번호 기준). 매일 시장 전체 공시를 받아 쌓는다. 같은 접수번호는 한 줄만.

    분류(category·importance)는 config/disclosure_rules.yaml 규칙으로 코드가 정한다 (1단계는 LLM 을 쓰지 않음).
    """

    __tablename__ = "disclosures"
    __table_args__ = (Index("ix_disclosures_stock_code_rcept_dt", "stock_code", "rcept_dt"),)

    rcept_no: Mapped[str] = mapped_column(String(20), primary_key=True)
    corp_code: Mapped[str] = mapped_column(ForeignKey("companies.corp_code"), index=True)
    corp_name: Mapped[str] = mapped_column(String(200))  # 공시 당시 이름
    stock_code: Mapped[str | None] = mapped_column(String(6))
    corp_cls: Mapped[str | None] = mapped_column(String(1))
    report_nm: Mapped[str] = mapped_column(String(500))  # DART 원래 제목 ([기재정정] 등 포함)
    title: Mapped[str] = mapped_column(String(500))  # 접두어를 뗀 제목
    corrected: Mapped[bool] = mapped_column(Boolean, default=False)
    rcept_dt: Mapped[date] = mapped_column(Date, index=True)
    flr_nm: Mapped[str | None] = mapped_column(String(200))  # 공시 제출인
    rm: Mapped[str | None] = mapped_column(String(50))  # 비고 (유: 유가증권, 코: 코스닥, 정: 정정 등)
    category: Mapped[str] = mapped_column(String(40), index=True)
    importance: Mapped[str] = mapped_column(String(10))  # high / medium / low
    classified_by: Mapped[str] = mapped_column(String(20))  # rule / unclassified
    created_at: Mapped[datetime] = mapped_column(DateTime)


class DisclosureDocument(Base):
    """공시 원문 (2단계). 펀드 보유 종목의 공시만. 받은 원본(raw_zip)과 해석한 조각(blocks)을 함께 둔다.

    blocks 의 모양과 번호는 rebal.disclosure.document 참고. 해석 방법(parser_version)이 바뀌면 raw_zip 으로 다시 해석한다.
    """

    __tablename__ = "disclosure_documents"

    rcept_no: Mapped[str] = mapped_column(ForeignKey("disclosures.rcept_no", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))  # ok / unavailable(DART 에 원문 파일 없음) / failed(해석 실패)
    parser_version: Mapped[int] = mapped_column(Integer)
    blocks: Mapped[list] = mapped_column(Json, default=list)
    n_blocks: Mapped[int] = mapped_column(Integer, default=0)
    n_chars: Mapped[int] = mapped_column(Integer, default=0)
    raw_zip: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)  # 화면 조회 때는 읽지 않는다
    raw_sha256: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime)


class DisclosureSummary(Base):
    """공시 요약 (3단계). Claude 가 쓰고 코드가 검사한 문장만 둔다 (rebal.disclosure.summary).

    sentences: [{"text", "evidence": [{"ref", "quote", "start", "end"}]}]. ref 는 원문 조각의 자리(b3, b5.r2.c1).
    자리는 원문과 해석 버전에 따라 달라지므로 무엇으로 만들었는지(doc_sha256, parser_version)를 함께 적는다.
    """

    __tablename__ = "disclosure_summaries"

    rcept_no: Mapped[str] = mapped_column(ForeignKey("disclosures.rcept_no", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))  # ok / failed(통과한 문장 없음, 거절 등)
    sentences: Mapped[list] = mapped_column(Json, default=list)
    n_dropped: Mapped[int] = mapped_column(Integer, default=0)  # 검사에 걸려 뺀 문장 수
    model: Mapped[str | None] = mapped_column(String(64))
    prompt_version: Mapped[int] = mapped_column(Integer)
    doc_sha256: Mapped[str] = mapped_column(String(64))
    parser_version: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class DisclosureIngest(Base):
    """공시 수집 한 번의 기록 (예약 실행·CLI). 화면의 "마지막 업데이트"와 실패 확인에 쓴다."""

    __tablename__ = "disclosure_ingests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(32))  # scheduler / human-cli / script
    bgn_de: Mapped[date] = mapped_column(Date)
    end_de: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16))  # running / ok / partial / failed
    n_listed: Mapped[int] = mapped_column(Integer, default=0)  # DART 가 준 공시 수
    n_new: Mapped[int] = mapped_column(Integer, default=0)  # 새로 저장한 공시 수
    n_sector_filled: Mapped[int] = mapped_column(Integer, default=0)  # 이번에 업종을 채운 회사 수
    n_sector_pending: Mapped[int] = mapped_column(Integer, default=0)  # 아직 업종이 없는 회사 수
    n_docs_saved: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 이번에 저장한 원문 수 (2단계)
    n_docs_pending: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 아직 원문이 없는 펀드 종목 공시 수
    n_summaries_made: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 이번에 만든 요약 수 (3단계)
    n_summaries_pending: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 아직 요약이 없는 공시 수
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Job(Base):
    """작업 큐 (F3). "이 run 을 처음부터 끝까지 실행해 달라"는 요청 한 건.

    API 는 요청을 여기에 넣고 바로 응답한다(201). 워커가 하나씩 가져가(status queued → running) 단계를 실행한다.
    - 여러 워커가 같은 작업을 집지 않게: PostgreSQL 은 SELECT … FOR UPDATE SKIP LOCKED,
      SQLite 는 "status 가 queued 일 때만 바꾸기" 조건부 UPDATE (rebal.jobs.queue.claim).
    - run_after: 이 시각 이후에만 가져간다 (외부 호출 오류 뒤 다시 시도할 때 기다리는 시간).
    - locked_at: 워커가 살아 있다는 표시. 너무 오래 그대로면 워커가 죽은 것으로 보고 되살린다.
    - (요청자, Idempotency-Key) 가 같으면 같은 요청으로 본다 → 두 번 눌러도 run 이 하나만 생긴다.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("requested_by_id", "idempotency_key", name="uq_jobs_requested_by_id_idempotency_key"),
        Index("ix_jobs_status_run_after", "status", "run_after"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # rebalancing / disclosure
    payload: Mapped[dict] = mapped_column(Json, default=dict)  # 실행에 필요한 입력 (펀드, 기준일 …)
    status: Mapped[str] = mapped_column(String(16))  # queued / running / done / refused / failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)  # 지금까지 가져간 횟수
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    locked_by: Mapped[str | None] = mapped_column(String(128))  # 가져간 워커 이름
    locked_at: Mapped[datetime | None] = mapped_column(DateTime)
    run_after: Mapped[datetime] = mapped_column(DateTime)
    error: Mapped[str | None] = mapped_column(Text)
    # 누가 요청했나. 워커는 이 사람(또는 토큰의 서비스 계정 + 책임자)으로 단계를 실행한다 → 기록·4-eyes 가 정확
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    on_behalf_of_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # 토큰으로 들어온 요청이면 그 토큰 (F4). 실행할 때 토큰이 폐기됐으면 워커가 실행하지 않는다 (refused)
    token_id: Mapped[int | None] = mapped_column(ForeignKey("api_tokens.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Artifact(Base):
    """run 의 산출 파일 목록 (F3). 파일은 outputs/ 폴더에 그대로 두고, DB 에는 이름·위치·지문(sha256)·크기만.

    내려받기는 여기 등록된 파일만 허용한다 (폴더에 다른 파일이 있어도 못 가져감).
    """

    __tablename__ = "artifacts"
    __table_args__ = (UniqueConstraint("run_id", "name", name="uq_artifacts_run_id_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))  # 파일 이름 (order_sheet.xlsx …)
    path: Mapped[str] = mapped_column(String(512))  # 프로젝트 폴더 기준 상대 경로
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime)
