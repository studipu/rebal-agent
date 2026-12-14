"""Claude API 호출 — 공통 (SPEC 8-2). 업무별 응답 스키마(Pydantic)를 받아 문장만 돌려받는다.

- 응답은 structured output(Pydantic 스키마)으로 받아 JSON 파싱 실패 가능성을 없앤다.
- 자격 증명이 없거나 호출이 실패하면 None을 돌려주고, 호출한 쪽(drafts.py)이 템플릿으로 대체한다.
- 모델은 .env 의 REBAL_LLM_MODEL 로 바꿀 수 있다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel

from . import paths

DEFAULT_MODEL = "claude-opus-5-5"
# 거절(refusal) 시 서버가 다른 모델로 자동 재시도하는 기능을 지원하는 모델
FALLBACK_CAPABLE = ("claude-opus-5", "claude-fable-5", "claude-sonnet-5-5")


@dataclass
class LLMResult:
    parsed: BaseModel | None
    status: str  # ok / no_credentials / api_error / refusal / incomplete
    detail: str = ""
    model: str = ""
    request_id: str = ""
    usage: dict = field(default_factory=dict)  # input_tokens / output_tokens


# 자격 증명이 없거나 일부러 끈 경우의 detail. 실행 결과 안내가 "실패"가 아니라 "꺼짐"으로 구분하는 데 쓴다
NOT_CONFIGURED = "ANTHROPIC_API_KEY 없음 또는 REBAL_LLM_DISABLED=1"


def _has_credentials() -> bool:
    load_dotenv(paths.root() / ".env", override=False)
    if os.environ.get("REBAL_LLM_DISABLED") == "1":
        return False
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    # `ant auth login` 으로 저장된 프로필이 있으면 SDK가 자동으로 사용한다
    return (Path.home() / ".config" / "anthropic").exists()


def model_name() -> str:
    load_dotenv(paths.root() / ".env", override=False)
    return os.environ.get("REBAL_LLM_MODEL", DEFAULT_MODEL)


def generate(system: str, user: str, schema: type[BaseModel], *, max_tokens: int = 2000, effort: str = "low") -> LLMResult:
    model = model_name()
    if not _has_credentials():
        return LLMResult(None, "no_credentials", NOT_CONFIGURED, model)

    import anthropic  # 자격 증명이 있을 때만 임포트 (테스트·오프라인 시연을 가볍게)

    client = anthropic.Anthropic(max_retries=2, timeout=60)
    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
        output_config={"effort": effort},  # 기본 low: 짧은 문장 작성이라 충분
    )
    try:
        if model.startswith(FALLBACK_CAPABLE):
            resp = client.beta.messages.parse(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        else:
            resp = client.messages.parse(**kwargs)
    except anthropic.AuthenticationError as e:
        return LLMResult(None, "no_credentials", f"인증 실패: {e.message}", model)
    except anthropic.RateLimitError as e:
        return LLMResult(None, "api_error", f"요청 한도 초과: {e.message}", model)
    except anthropic.APIStatusError as e:
        if "credit balance" in str(e.message):
            return LLMResult(None, "api_error", "Claude API 사용 잔액 부족 (Claude Console 결제 화면에서 충전 필요)", model)
        return LLMResult(None, "api_error", f"API 오류 {e.status_code}: {e.message}", model)
    except anthropic.APIConnectionError as e:
        return LLMResult(None, "api_error", f"네트워크 오류: {e}", model)

    rid = getattr(resp, "_request_id", "") or ""
    used = getattr(resp, "usage", None)
    usage = {k: getattr(used, k, None) or 0 for k in ("input_tokens", "output_tokens")}
    if resp.stop_reason == "refusal":
        return LLMResult(None, "refusal", str(getattr(resp, "stop_details", "")), model, rid, usage)
    if resp.stop_reason != "end_turn" or resp.parsed_output is None:
        return LLMResult(None, "incomplete", f"stop_reason={resp.stop_reason}", model, rid, usage)
    return LLMResult(resp.parsed_output, "ok", "", model, rid, usage)
