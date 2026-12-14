"""실패 원인과 복구 안내 (설계 15-2 1단계: 읽기 전용).

두 가지 일을 한다.
1. classify_error: 단계 실행 중 난 예외를 **원인 종류**와 **화면에 보여도 되는 문장**으로 바꾼다.
   외부 오류의 원문(str(e))은 저장·표시하지 않는다. 예: DART 호출의 HTTP 오류 원문에는 인증키가 든 주소가 들어간다.
2. diagnose: 이미 남아 있는 기록(작업·단계·초안 메타)만 읽어 "무슨 상태인지, 왜, 어디까지 됐는지, 무엇을 하면 되는지"를
   정리한다. 계산·재실행은 하지 않는다. 재실행 버튼은 2단계(부작용·조건을 정한 뒤)에 붙인다.

원인 종류(cause)
- external_temporary: 외부 서비스 일시 장애 (네트워크, 시간 초과, 요청 제한, 점검). 워커가 기다렸다 자동으로 다시 한다.
- external_auth: 외부 서비스 인증 문제 (DART 키·IP). 다시 해도 같다 → 설정을 고쳐야 한다.
- input: 요청 값 문제. 다시 해도 같다 → 입력을 고쳐 새로 요청.
- business_rule: 한도 위반·검증 실패 같은 업무 규칙 거절. 다시 시도로 우회하지 않는다.
- permission: 계정 정지·토큰 폐기·권한 없음.
- internal: 코드·데이터 문제. 서버 기록(로그)을 봐야 한다.
"""

from __future__ import annotations

import re

AUTH_STATUS = {"010", "011", "012", "901"}
INPUT_STATUS = {"100", "101"}

CAUSE_LABEL = {
    "external_temporary": "외부 서비스 일시 장애",
    "external_auth": "외부 서비스 인증 문제",
    "input": "입력 값 문제",
    "business_rule": "업무 규칙에 따른 거절",
    "permission": "권한·계정 문제",
    "worker_restart": "작업 처리기 중단",
    "internal": "처리 중 오류",
}

ACTION = {
    "external_temporary": "잠시 뒤 자동으로 다시 시도합니다. 시도 횟수를 다 쓰면 실패로 끝나니, 그때는 새로 요청하세요.",
    "external_auth": "다시 시도해도 같은 결과입니다. 관리자에게 DART 인증키·접속 IP 설정 확인을 요청하세요.",
    "input": "다시 시도해도 같은 결과입니다. 요청 값(기준일 등)을 확인해 새로 요청하세요.",
    "business_rule": ("다시 시도로 우회하지 않습니다. 사유를 담당자에게 보고하고, "
                      "입력을 바꾸면 새 요청으로 점검·결재를 다시 거칩니다."),
    "permission": "요청한 계정이나 토큰이 더 이상 쓸 수 없습니다. 쓸 수 있는 계정으로 새로 요청하세요.",
    "worker_restart": "작업 처리기가 멈췄던 작업입니다. 끝난 단계는 두고 멈춘 단계부터 자동으로 이어서 합니다.",
    "internal": "다시 시도해도 같을 가능성이 큽니다. 개발 담당자에게 실행 번호와 함께 서버 기록 확인을 요청하세요.",
}

# 자동 재시도를 다 쓰고 실패로 끝났을 때: "자동으로 다시 합니다" 라고 하면 안 된다
ACTION_EXHAUSTED = {
    "external_temporary": "자동 재시도를 모두 썼고 더 이상 다시 하지 않습니다. 외부 서비스가 회복된 뒤 새로 요청하세요.",
    "worker_restart": ("작업 처리기가 여러 번 멈춰 시도 횟수를 모두 썼습니다. "
                       "개발 담당자에게 서버 상태 확인을 요청한 뒤 새로 요청하세요."),
}

INTERNAL_MESSAGE = "처리 중 오류가 났습니다. 서버 기록을 확인하세요."

STEP_LABEL = {
    "computed": "주문 계산", "compliance": "한도 점검", "validation": "독립 재계산 검증",
    "order_sheet": "주문지 작성", "email_draft": "증권사 메일 초안",
    "fetched": "DART 공시 수집", "analyzed": "분류·핵심 수치 추출", "briefing_draft": "브리핑 초안 작성",
}

_SECRETS = [
    re.compile(r"((?:crtfc_key|api_key|apikey|key|token)=)[^&\s'\"]+", re.I),  # 주소에 붙은 키 (DART crtfc_key 등)
    re.compile(r"((?:authorization|x-api-key)[\"']?\s*[:=]\s*[\"']?(?:bearer\s+)?)[^\s'\",}]+", re.I),  # 헤더
    re.compile(r"(\b)rbl_[A-Za-z0-9_-]{8,}"),  # 이 앱의 API 토큰 원문
    re.compile(r"(\b)sk-ant-[A-Za-z0-9_-]{8,}"),  # Claude API 키
]


def redact(text: str | None) -> str | None:
    """키·토큰 값을 가린다 (예전 기록·로그용 안전장치)."""
    if not text:
        return text
    for pat in _SECRETS:
        text = pat.sub(r"\1***", text)
    return text


class RedactFilter:
    """로그 한 줄(연쇄 예외 traceback 포함)에서 키·토큰을 가리는 logging 필터."""

    def filter(self, record) -> bool:
        import logging

        record.msg, record.args = redact(record.getMessage()), None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


def setup_logging() -> None:
    """워커·웹 서버 실행 진입점의 로그 설정.

    - httpx·httpcore 는 요청마다 INFO 로 주소 전체를 남긴다. DART 는 인증키를 주소에 붙이므로 WARNING 이상만.
    - 모든 출력 핸들러에 RedactFilter 를 붙여, 다른 경로로 키가 든 문장이 와도 가린다.
    """
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for name in ("alembic", "httpx", "httpcore"):  # alembic: DB 구조 확인 기록은 생략
        logging.getLogger(name).setLevel(logging.WARNING)
    for h in logging.getLogger().handlers:
        if not any(isinstance(f, RedactFilter) for f in h.filters):
            h.addFilter(RedactFilter())


def classify_error(e: BaseException) -> tuple[str, str]:
    """예외 → (원인 종류, 화면에 보여도 되는 문장). 외부 오류의 원문은 문장에 넣지 않는다."""
    import httpx

    from ..disclosure.dart import STATUS, DartError

    if isinstance(e, DartError):
        label = STATUS.get(e.status, "알 수 없음")
        if e.status in AUTH_STATUS:
            return "external_auth", f"DART 인증 문제 ({e.status} {label})"
        if e.status in INPUT_STATUS:
            return "input", f"DART 요청 값 문제 ({e.status} {label})"
        return "external_temporary", f"DART 오류 ({e.status} {label})"
    if isinstance(e, httpx.TimeoutException | TimeoutError):
        return "external_temporary", "외부 서비스 응답 시간 초과"
    if isinstance(e, httpx.HTTPStatusError):
        return "external_temporary", f"외부 서비스가 HTTP {e.response.status_code} 로 응답"
    if isinstance(e, httpx.HTTPError | ConnectionError):
        return "external_temporary", "외부 서비스에 연결하지 못함"
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        anthropic = None
    if anthropic and isinstance(e, anthropic.APIConnectionError | anthropic.RateLimitError
                                | anthropic.InternalServerError):
        return "external_temporary", "Claude API 일시 오류"
    return "internal", INTERNAL_MESSAGE


# ---------------- 기록 읽어 안내 만들기 ----------------

ACTIVE = {"queued", "running"}
LLM_REASON = {
    "no_credentials": "Claude API 가 설정되지 않았거나 인증에 실패해",
    "api_error": "Claude API 호출이 실패해",
    "refusal": "Claude 가 문장 작성을 거절해",
    "incomplete": "Claude 응답이 끝까지 오지 않아",
    "rejected": "만든 문장에 표에 없는 숫자가 있어 쓰지 않고",
}


def _label(step: str) -> str:
    return STEP_LABEL.get(step, step)


def _attempts(draft_meta: dict) -> list[dict]:
    out = list(draft_meta.get("attempts") or [])
    for it in (draft_meta.get("items") or {}).values():
        out += list((it or {}).get("attempts") or [])
    return out


def _llm_reason(draft_meta: dict) -> str:
    """템플릿으로 대체된 이유 (가장 마지막 시도 기준). 원문 오류 문장은 쓰지 않는다."""
    for a in reversed(_attempts(draft_meta)):
        if a.get("result") == "rejected":
            return LLM_REASON["rejected"]
        if a.get("status") in LLM_REASON:
            return LLM_REASON[a["status"]]
    return "문장 생성이 되지 않아"


def _llm_off(draft_meta: dict) -> bool:
    """문장 생성(Claude)을 설정에서 끄거나 키를 넣지 않아서 템플릿만 쓴 경우 (실패가 아니라 설정)."""
    from ..core.llm import NOT_CONFIGURED

    tries = _attempts(draft_meta)
    return bool(tries) and all(a.get("status") == "no_credentials" and a.get("detail") == NOT_CONFIGURED
                               for a in tries)


def _note(state: str, title: str, message: str, impact: str, action: str) -> dict:
    return {"state": state, "title": title, "cause": None, "cause_label": None, "message": message,
            "impact": impact, "action": action, "step": None, "done_steps": [], "attempts": None,
            "max_attempts": None, "next_retry_at": None, "rerunnable": False, "rerun_note": None}


def _completed(kind: str, steps: list[dict], draft_meta: dict | None, missing: list[str]) -> dict | None:
    """끝난 run 의 안내. 일부 대체·누락(fallback)은 성공으로 숨기지도, 전체 실패로 보이지도 않게.
    설정에 따른 정상 결과(새 공시 0건, 문장 생성 꺼짐)는 덜 눈에 띄는 정보(info)로."""
    miss = (f"DART 연결에 실패한 종목이 있습니다: {', '.join(missing)}. 이 종목의 공시가 없다는 뜻이 아닙니다."
            if missing else None)
    fetched = next((s for s in steps if s["step"] == "fetched"), None)
    if kind == "disclosure" and fetched and isinstance(fetched.get("result"), dict) \
            and fetched["result"].get("n_new") == 0 and fetched["status"] == "done":
        msg = "새로 올라온 공시가 없어 브리핑을 만들지 않았습니다. 앞선 브리핑에서 이미 본 공시는 다시 넣지 않습니다."
        if miss:
            return _note("fallback", "완료 · 새 공시 없음 (일부 종목 확인 못 함)", f"{msg} {miss}",
                         "결재할 문서는 없습니다. 연결에 실패한 종목은 이번 수집에서 확인하지 못했습니다.",
                         "누락 종목은 DART 에서 직접 확인하세요.")
        return _note("info", "완료 · 새 공시 없음", msg, "결재할 문서는 없습니다.", "할 일은 없습니다. 다음 수집을 기다리세요.")

    notes = [miss] if miss else []
    src = (draft_meta or {}).get("source")
    templated = bool(draft_meta) and (bool(draft_meta.get("n_template")) or src == "template_fallback")
    off = templated and _llm_off(draft_meta)
    why = "문장 생성(Claude)이 꺼져 있어(키 없음 또는 설정)" if off else (_llm_reason(draft_meta) if templated else "")
    if kind == "disclosure" and templated and draft_meta.get("n_llm") is not None:
        n_t, n_l = draft_meta.get("n_template") or 0, draft_meta.get("n_llm") or 0
        notes.append(f"공시 {n_t + n_l}건 중 {n_t}건은 {why} 정해진 문장(템플릿)으로 작성했습니다.")
    elif templated:
        notes.append(f"{why} 메일 문장을 정해진 문장(템플릿)으로 작성했습니다.")
    if not notes:
        return None
    impact = ("수치와 원문 링크는 코드가 만든 그대로라 확인할 수 있습니다. 문장 표현만 단순합니다." if templated else
              "나머지 종목의 결과는 그대로 확인할 수 있습니다.")
    if off and not miss:
        return _note("info", "완료 · 정해진 문장으로 작성", " ".join(notes), impact,
                     "내용을 확인하고 평소처럼 검토하세요. 문장 생성을 쓰려면 관리자에게 Claude API 설정을 요청하세요.")
    return _note("fallback", "완료 · 일부는 대체 처리", " ".join(notes), impact,
                 "내용을 확인하고 평소처럼 검토하세요. 누락 종목은 DART 에서 직접 확인하세요." if miss else
                 "내용을 확인하고 평소처럼 검토하세요.")


def _cause_of(step: dict | None, job: dict | None, status: str) -> str:
    """기록에서 원인 종류를 읽는다. 새 기록은 단계 결과에 cause 가 있고, 예전 기록은 문장으로 추정한다."""
    if step and isinstance(step.get("result"), dict) and step["result"].get("cause") in CAUSE_LABEL:
        return step["result"]["cause"]
    if status == "refused":
        # 업무 거절은 업무 함수의 결과(점검표 등)가 함께 남고, 권한·계정 거절은 결과 없이 사유만 남는다.
        # 설정 문제(DART 키 없음 등)는 업무 함수가 Refused(cause=...) 로 원인을 실어 보낸다 (위 cause 분기)
        return "business_rule" if step and step.get("result") else "permission"
    err = (step or {}).get("error") or (job or {}).get("error") or ""
    if "되살림" in err:  # queue.reclaim_stale: 워커가 멈춰 작업을 되돌림 (실행 중이던 단계는 pending 으로)
        return "worker_restart"
    return "external_temporary" if "외부 서비스 오류" in err else "internal"


# 다시 실행(새 run)을 막는 원인: 같은 입력이면 같은 결과이고, 업무 규칙은 우회하면 안 된다
NO_RERUN = {
    "business_rule": ("업무 규칙에 따른 거절은 다시 실행으로 우회할 수 없습니다. "
                      "입력을 바꾸려면 새로 요청해 점검·결재를 다시 거치세요."),
    "input": "같은 입력으로 다시 실행해도 결과가 같습니다. 요청 값을 고쳐 새로 요청하세요.",
}


RERUN_OK = {"external_temporary", "external_auth", "permission", "worker_restart", "internal"}


def rerun_check(state: str, cause: str | None) -> tuple[bool, str | None]:
    """이 상태·원인이면 "다시 실행"(같은 입력으로 새 run)을 허용하나. (허용, 막는 이유).

    - 다시 시도 대기: 워커가 이어서 하고 있으니 새 run 을 만들지 않는다 (중복 실행 방지).
    - 실패·멈춤: 업무 규칙·입력 문제만 막는다. 외부 장애·설정·계정 문제는 고친 뒤 다시 실행할 수 있다.
    권한(누가 다시 실행할 수 있나)은 여기서 보지 않는다 — 실행 요청과 같은 권한 검사(run:<종류>)를 서버가 한다.
    """
    if state == "retry_wait":
        return False, "자동으로 이어서 하는 중이라 다시 실행할 필요가 없습니다."
    if state not in ("failed", "refused"):
        return False, None
    if cause in RERUN_OK:  # 허용 목록: 새 원인 종류가 생기면 기본은 막힌다
        return True, None
    return False, NO_RERUN.get(cause, "이 원인으로 멈춘 실행은 다시 실행할 수 없습니다. 새로 요청하세요.")


def diagnose(kind: str, status: str, steps: list[dict], job: dict | None,
             draft_meta: dict | None = None, missing: list[str] | None = None) -> dict | None:
    """run 하나의 상태 안내. 문제가 없으면 None.

    state: retry_wait(다시 시도 대기) / failed / refused / fallback(완료 · 일부 대체)
           / info(완료 · 참고: 새 공시 없음, 문장 생성 꺼짐)
    진행 중(queued·running, 다시 시도 대기 아님)은 진행 화면이 보여 주므로 None.
    """
    order = {s["step"]: i for i, s in enumerate(steps)}
    done = [_label(s["step"]) for s in sorted(steps, key=lambda s: order[s["step"]]) if s["status"] == "done"]
    problem = next((s for s in steps if s["status"] in ("failed", "refused")), None)
    retry_wait = status in ACTIVE and job and job.get("status") == "queued" and job.get("attempts") and job.get("error")
    if not (retry_wait or status in ("failed", "refused")):
        return None if status in ACTIVE else _completed(kind, steps, draft_meta, missing or [])

    cause = _cause_of(problem, job, "refused" if status == "refused" else "failed")
    where = _label(problem["step"]) if problem else None
    reason = (problem or {}).get("error") or (job or {}).get("error") or ""
    reason = redact(reason)
    if retry_wait:
        title = "다시 시도 대기"
        msg = f"{where} 단계에서 {CAUSE_LABEL[cause]}가 있었습니다: {reason}" if where else reason
    elif status == "refused":
        title = "규칙에 따라 멈춤" if cause == "business_rule" else "실행하지 않음"
        msg = f"{where} 단계에서 멈췄습니다. 사유: {reason}" if where else f"사유: {reason}"
    else:
        title = "실패"
        msg = f"{where} 단계에서 실패했습니다 ({CAUSE_LABEL[cause]}). {reason}" if where else reason
    impact = (f"완료된 단계: {', '.join(done)}. 그 뒤 단계는 실행하지 않았고, 결재할 문서는 만들어지지 않았습니다."
              if done else "완료된 단계가 없고, 결재할 문서는 만들어지지 않았습니다.")
    if retry_wait:
        impact = f"완료된 단계({', '.join(done) or '없음'})는 다시 하지 않고, 멈춘 단계부터 이어서 합니다."
    rerunnable, note = rerun_check("retry_wait" if retry_wait else status, cause)
    return {"state": "retry_wait" if retry_wait else status, "title": title, "cause": cause,
            "rerunnable": rerunnable, "rerun_note": note,
            "cause_label": CAUSE_LABEL[cause], "message": msg, "impact": impact,
            "action": ACTION_EXHAUSTED.get(cause, ACTION[cause]) if status == "failed" else ACTION[cause],
            "step": problem["step"] if problem else None, "done_steps": done,
            "attempts": (job or {}).get("attempts"), "max_attempts": (job or {}).get("max_attempts"),
            "next_retry_at": (job or {}).get("run_after") if retry_wait else None}
