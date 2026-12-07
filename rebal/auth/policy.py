"""권한 정책: 누가(역할) 무엇을(행위) 할 수 있나. 설계: docs/fullstack_design.md 4장.

이 파일 하나가 규칙의 원본이다. 웹·CLI·MCP 어디로 들어와도 업무 함수가 이 규칙으로 검사한다.
화면에서 버튼을 숨기는 것은 편의일 뿐이고, 막는 것은 여기다.

행위
- view   : 조회 (run, 문서, 실행 기록, 펀드 현황)
- run    : 초안 만들기 (리밸런싱 계산~메일 초안, 공시 수집~브리핑 초안)
- decide : 승인·반려
- export : 승인본을 보관함(outbox)으로 내보내기
- admin  : 사용자·토큰 관리
"""

from __future__ import annotations

from .principal import Principal

ROLES = ("viewer", "preparer", "approver", "admin", "agent", "scheduler")
HUMAN_ROLES = ("viewer", "preparer", "approver", "admin")
SERVICE_ROLES = ("agent", "scheduler")

PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"view"}),
    "preparer": frozenset({"view", "run", "export"}),
    "approver": frozenset({"view", "run", "decide", "export"}),
    "admin": frozenset({"view", "admin"}),
    "agent": frozenset({"view", "run", "export"}),  # 에이전트·스크립트: 초안까지만
    "scheduler": frozenset({"view", "run"}),  # 예약 실행: 아침 브리핑 초안
}

ROLE_LABEL = {"viewer": "열람자", "preparer": "작성자", "approver": "승인자", "admin": "관리자",
              "agent": "에이전트", "scheduler": "예약 실행"}


class PermissionDenied(Exception):
    """권한 없음 (HTTP 403)."""


class FourEyesViolation(Exception):
    """업무 규칙 위반: 초안을 요청한 사람이 스스로 승인하려 함 (HTTP 409)."""


def can(p: Principal | None, action: str) -> bool:
    return p is not None and action in PERMISSIONS.get(p.role, frozenset())


def deny_reason(p: Principal | None, action: str) -> str | None:
    if p is None:
        return "로그인이 필요합니다."
    if can(p, action):
        return None
    return f"{ROLE_LABEL.get(p.role, p.role)} 역할에는 이 권한({action})이 없습니다."


def require(p: Principal | None, action: str) -> None:
    reason = deny_reason(p, action)
    if reason:
        raise PermissionDenied(reason)


FOUR_EYES_REASON = "이 문서의 작성·수정에 참여한 사람(에이전트에게 시킨 사람 포함)은 결재할 수 없습니다 (4-eyes 원칙)."


def decide_check(p: Principal | None, appr: dict) -> tuple[str, str] | None:
    """결재할 수 있으면 None, 아니면 (종류, 사유). 종류: permission(403) / four_eyes(409).

    1. 서비스 계정(에이전트·스크립트·예약 실행)은 역할과 상관없이 결재할 수 없다.
    2. 승인 권한(decide)이 있어야 한다.
    3. 4-eyes: 이 run 에 손댄 사람은 결재할 수 없다. appr["participant_ids"] 는 approval.read 가
       실행 기록에서 모은 "작성·수정 참여자" 목록이다 (run 생성자, 각 단계 실행자, 에이전트에게 시킨 책임자).
       마지막 요청자만 보면, 다른 사람이 마지막 단계만 다시 눌러 요청자를 바꿔치기하는 빈틈이 생긴다.
    """
    if p is None:
        return "permission", "로그인이 필요합니다."
    if p.is_service:
        return "permission", "서비스 계정(에이전트·스크립트·예약 실행)은 결재할 수 없습니다. 담당자가 결재해야 합니다."
    if not can(p, "decide"):
        return "permission", f"{ROLE_LABEL.get(p.role, p.role)} 역할에는 결재 권한이 없습니다."
    involved = set(appr.get("participant_ids") or ()) | {appr.get("requested_by_id"), appr.get("on_behalf_of_id")}
    if p.user_id in involved:
        return "four_eyes", FOUR_EYES_REASON
    return None
