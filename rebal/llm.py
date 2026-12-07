"""Claude API 호출 (SPEC 8-2). 문장만 받는다. 숫자는 받지 않는다.

- 응답은 structured output(Pydantic 스키마)으로 받아 JSON 파싱 실패 가능성을 없앤다.
- 자격 증명이 없거나 호출이 실패하면 None을 돌려주고, 호출한 쪽(drafts.py)이 템플릿으로 대체한다.
- 모델은 .env 의 REBAL_LLM_MODEL 로 바꿀 수 있다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from . import paths

DEFAULT_MODEL = "claude-opus-5-5"
# 거절(refusal) 시 서버가 다른 모델로 자동 재시도하는 기능을 지원하는 모델
FALLBACK_CAPABLE = ("claude-opus-5", "claude-fable-5", "claude-sonnet-5-5")


class EmailSentences(BaseModel):
    """주문 메일에서 LLM이 쓰는 세 문장 묶음. 숫자는 반드시 {key} placeholder로만 쓴다."""

    greeting: str = Field(description="인사말 1문장")
    summary: str = Field(description="주문 변경 요약 1~2문장. 숫자는 {key} placeholder로만")
    requests: str = Field(description="증권사에 대한 요청 사항 1~2문장. 숫자는 {key} placeholder로만")


@dataclass
class LLMResult:
    parsed: BaseModel | None
    status: str  # ok / no_credentials / api_error / refusal / incomplete
    detail: str = ""
    model: str = ""
    request_id: str = ""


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


def generate(system: str, user: str, schema: type[BaseModel]) -> LLMResult:
    model = model_name()
    if not _has_credentials():
        return LLMResult(None, "no_credentials", "ANTHROPIC_API_KEY 없음 또는 REBAL_LLM_DISABLED=1", model)

    import anthropic  # 자격 증명이 있을 때만 임포트 (테스트·오프라인 시연을 가볍게)

    client = anthropic.Anthropic(max_retries=2, timeout=60)
    kwargs = dict(
        model=model,
        max_tokens=2000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
        output_config={"effort": "low"},  # 짧은 문장 작성이라 낮은 effort로 충분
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
        return LLMResult(None, "api_error", f"API 오류 {e.status_code}: {e.message}", model)
    except anthropic.APIConnectionError as e:
        return LLMResult(None, "api_error", f"네트워크 오류: {e}", model)

    rid = getattr(resp, "_request_id", "") or ""
    if resp.stop_reason == "refusal":
        return LLMResult(None, "refusal", str(getattr(resp, "stop_details", "")), model, rid)
    if resp.stop_reason != "end_turn" or resp.parsed_output is None:
        return LLMResult(None, "incomplete", f"stop_reason={resp.stop_reason}", model, rid)
    return LLMResult(resp.parsed_output, "ok", "", model, rid)
