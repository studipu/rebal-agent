"""Principal = "지금 이 요청을 누가 하고 있나". 로그인한 사람이나 토큰을 쓴 서비스 계정을 나타낸다.

업무 함수(service)는 인자로 사용자를 받지 않고, 지금 실행 중인 요청의 Principal 을 current() 로 꺼낸다.
- 웹: 요청마다 로그인 세션·토큰으로 Principal 을 만들고 `acting_as(p)` 블록 안에서 업무 함수를 부른다.
- CLI·MCP 처럼 프로세스 하나가 한 주체로만 일하면 시작할 때 `set_process_principal(p)` 한 번.

contextvars 는 "요청(스레드·비동기 작업)마다 따로 보관되는 전역 변수"다. 동시에 두 사람이 요청해도 섞이지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Principal:
    user_id: int
    email: str
    name: str
    role: str
    is_service: bool = False
    on_behalf_of_id: int | None = None  # 서비스 계정에 일을 시킨 사람 (API 토큰의 책임자)
    on_behalf_of_name: str | None = None
    token_id: int | None = None  # API 토큰으로 들어왔으면 그 토큰 번호 (F4: 폐기되면 큐에 남은 작업도 멈춤)

    @property
    def actor_kind(self) -> str:
        """실행 기록의 actor 칸에 쓸 종류. 사람은 채널(web/cli)을 호출하는 쪽이 정한다."""
        if not self.is_service:
            return "human"
        return {"agent": "agent", "scheduler": "scheduler"}.get(self.role, "script")


_current: ContextVar[Principal | None] = ContextVar("principal", default=None)
_process: Principal | None = None


def current() -> Principal | None:
    return _current.get() or _process


@contextmanager
def acting_as(p: Principal) -> Iterator[Principal]:
    token = _current.set(p)
    try:
        yield p
    finally:
        _current.reset(token)


def set_process_principal(p: Principal | None) -> None:
    global _process
    _process = p
