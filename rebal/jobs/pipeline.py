"""작업 하나를 단계 순서대로 실행한다. **단계 순서는 서버(워커)가 정한다** — 브라우저를 닫아도 끝까지 간다.

- 리밸런싱: 계산 → 한도 점검 → 독립 재계산 검증 → 주문지 → 메일 초안   (CLI 와 같은 순서, 같은 업무 함수)
- 공시 브리핑: 수집 → 분류·수치 추출 → 브리핑 초안   (새 공시가 0건이면 수집에서 끝)

누구로 실행하나
  워커는 권한 주체가 아니다. 작업을 요청한 사람(또는 토큰의 서비스 계정 + 책임자)으로 `acting_as` 해서
  업무 함수를 부른다. 그래서 실행 기록·결재 요청자·4-eyes 참여자가 "요청한 사람"으로 정확히 남는다.

멈추는 규칙
  - 한도 위반·검증 실패 같은 업무 거절(refused): 그 단계에서 멈추고 사유를 남긴다. **다시 시도하지 않는다**
    (같은 입력이면 다시 해도 같은 결과이고, 규칙을 우회하면 안 되므로).
  - 외부 호출(DART, Claude) 오류: 기다렸다 다시 (최대 3번, rebal.jobs.queue.retry_later).
  - 그 밖의 오류: failed 로 멈춘다 (코드·데이터 문제라 다시 해도 같다).

업무 함수는 모듈 속성으로 부른다 (예: rebalancing.service.write_order_sheet). 테스트가 바꿔 끼울 수 있게.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime

from ..auth import accounts, policy
from ..auth.principal import Principal, acting_as
from ..db import repo
from . import diagnosis, queue

log = logging.getLogger("rebal.jobs")

# 결과를 단계 기록에 남길 때 뺄 항목: 큰 표(주문 목록), 서버 안의 파일 경로, 에이전트용 다음 할 일 안내
_DROP = {"orders", "next", "path", "preview", "results"}


def _summary(result: dict) -> dict:
    return {k: v for k, v in result.items() if k not in _DROP}


# ---------------- 단계 정의 ----------------
# 각 단계 함수: (job) -> 업무 함수의 응답 dict. 단계 이름은 업무 함수가 run_steps 에 쓰는 이름과 같다.

def _actor(job: dict) -> str:
    return job["payload"].get("actor") or "unknown"


def _rb():
    from ..rebalancing import service

    return service


def _ds():
    from ..disclosure import service

    return service


def _compute(job):
    prm = job["payload"]["params"]
    return _rb().compute_rebalance(prm["fund_id"], asof=prm.get("asof"), run_id=job["run_id"], actor=_actor(job))


def _compliance(job):
    return _rb().check_compliance(job["run_id"], actor=_actor(job))


def _validation(job):
    return _rb().validate_orders(job["run_id"], actor=_actor(job))


def _sheet(job):
    return _rb().write_order_sheet(job["run_id"], actor=_actor(job))


def _email(job):
    return _rb().draft_order_email(job["run_id"], actor=_actor(job))


def _fetch(job):
    prm = job["payload"]["params"]
    return _ds().fetch_disclosures(date=prm["asof"], lookback_days=prm.get("lookback_days", 1), run_id=job["run_id"],
                                   actor=_actor(job))


def _analyze(job):
    return _ds().analyze_disclosures(job["run_id"], actor=_actor(job))


def _draft(job):
    kwargs = {"defer_review": job["payload"]["params"].get("defer_review", True)}
    return _ds().draft_briefing(job["run_id"], actor=_actor(job), **kwargs)


STEPS: dict[str, list[tuple[str, Callable[[dict], dict]]]] = {
    "rebalancing": [("computed", _compute), ("compliance", _compliance), ("validation", _validation),
                    ("order_sheet", _sheet), ("email_draft", _email)],
    "disclosure": [("fetched", _fetch), ("analyzed", _analyze), ("briefing_draft", _draft)],
}


def step_names(kind: str) -> list[str]:
    return [name for name, _ in STEPS[kind]]


# ---------------- 결과 해석 ----------------

def _refusal(step: str, result: dict) -> str | None:
    """업무 거절이면 사유 문장, 아니면 None."""
    if result.get("refused"):
        return str(result.get("reason") or "규칙상 진행할 수 없음")
    if step == "compliance" and result.get("passed") is False:
        return f"한도 위반 {', '.join(result.get('blocked_by') or [])}: 주문지를 만들 수 없음. 담당자에게 보고할 것"
    if step == "validation" and result.get("passed") is False:
        return f"검증 실패 {', '.join(result.get('failed') or [])}: 주문지를 만들 수 없음. 담당자에게 보고할 것"
    return None


def is_retryable(e: Exception) -> bool:
    """외부 호출 일시 오류인가 (다시 해 보면 될 수도 있는 오류). 키가 틀린 것처럼 다시 해도 같은 오류는 아니다.
    판단은 diagnosis.classify_error 한 곳에서 한다 (화면의 원인 안내와 어긋나지 않게)."""
    return diagnosis.classify_error(e)[0] == "external_temporary"


def principal_for(job: dict) -> Principal:
    """작업을 요청한 주체. 정지된 계정이면 실행하지 않는다 (PermissionDenied)."""
    u = repo.get_user(job["requested_by_id"]) if job["requested_by_id"] else None
    if not u or not u["active"]:
        raise policy.PermissionDenied("요청한 계정이 없거나 정지되어 실행하지 않습니다.")
    owner = repo.get_user(job["on_behalf_of_id"]) if job["on_behalf_of_id"] else None
    if job["on_behalf_of_id"] and (not owner or not owner["active"]):
        raise policy.PermissionDenied("이 작업을 시킨 책임자 계정이 정지되어 실행하지 않습니다.")
    if job.get("token_id") and accounts.token_revoked(job["token_id"]):
        raise policy.PermissionDenied(TOKEN_REVOKED)
    return accounts.principal_of(u, owner, token_id=job.get("token_id"))


# ---------------- 실행 ----------------

TOKEN_REVOKED = "토큰 폐기: 이 작업을 넣은 API 토큰이 폐기되어 실행하지 않습니다."

def _skip_rest(run_id: str, names: list[str]) -> None:
    """남은 단계를 '건너뜀'으로 (작업이 이미 끝난 뒤라 잠금 조건 없이)."""
    for name in names:
        repo.update_step_state(run_id, name, "skipped")


STEP_DELAY_MAX_MS = 5000
_delay_ignored_logged = False


def e2e_step_delay() -> float:
    """E2E 시험 전용: 단계마다 일부러 기다리는 초 (화면이 진행 알림(SSE)으로 단계가 하나씩 바뀌는 것을 보게).

    REBAL_E2E_STEP_DELAY_MS 가 있고, REBAL_E2E=1 이고, 시드가 만든 표시 파일($REBAL_HOME/state/e2e_home)이
    있을 때만 켜진다. 상한 STEP_DELAY_MAX_MS(5초). 운영(변수 없음)은 0. 조건이 빠지거나 값이 이상하면
    무시하고 로그를 한 번만 남긴다. 5초 × 단계 수는 heartbeat(60초)·잠금 만료(15분)보다 훨씬 짧다.
    """
    global _delay_ignored_logged
    import os

    raw = os.environ.get("REBAL_E2E_STEP_DELAY_MS", "").strip()
    if not raw:
        return 0.0
    from ..disclosure import e2e_fake

    why = None
    try:
        ms = int(raw)
    except ValueError:
        ms, why = 0, "숫자가 아님"
    if why is None and ms < 0:
        ms, why = 0, "음수"
    if why is None and not e2e_fake.e2e_home_ready():
        ms, why = 0, "E2E 시험 폴더가 아님 (REBAL_E2E=1 과 시드 표시 파일 필요)"
    if why:
        if not _delay_ignored_logged:
            log.warning("REBAL_E2E_STEP_DELAY_MS 무시: %s", why)
            _delay_ignored_logged = True
        return 0.0
    return min(ms, STEP_DELAY_MAX_MS) / 1000


HEARTBEAT_EVERY = 60.0  # 단계 실행 중 "살아 있음" 표시 간격(초). 잠금 만료(queue.LOCK_TIMEOUT, 15분)보다 훨씬 짧게


class _Lost(Exception):
    """작업이 되살려져 다른 워커에게 넘어갔다 (나는 옛 워커). 결과를 버리고 멈춘다."""


class _Heartbeat:
    """단계 함수가 도는 동안 따로 스레드에서 주기적으로 heartbeat 를 보낸다.

    단계 하나가 오래 걸려도(LLM·DART 호출) 잠금이 만료되어 다른 워커가 되살려 가는 일을 막는다.
    heartbeat 가 실패하면(이미 다른 워커에게 넘어감) lost 를 표시하고 멈춘다.
    """

    def __init__(self, job_id: int, worker_id: str, clock: Callable[[], datetime]):
        self.job_id, self.worker_id, self.clock = job_id, worker_id, clock
        self.lost = False
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, name=f"rebal-heartbeat-{job_id}", daemon=True)

    def _loop(self) -> None:
        while not self._stop.wait(HEARTBEAT_EVERY):
            try:
                if not queue.heartbeat(self.job_id, self.worker_id, self.clock()):
                    self.lost = True
                    return
            except Exception:  # DB 가 잠깐 안 될 때: 다음 차례에 다시
                log.warning("작업 %s heartbeat 실패 (다음에 다시)", self.job_id, exc_info=True)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(5)
        return False


def execute(job: dict, worker_id: str, clock: Callable[[], datetime]) -> dict:
    """가져온 작업 하나를 끝까지(또는 멈출 때까지) 실행한다. 결과 요약 dict 를 돌려준다.

    일반 오류(Exception)는 여기서 정리한다. 프로세스가 죽는 상황(BaseException: Ctrl+C 등)은 잡지 않는다 —
    그러면 작업이 running 으로 남고, 잠금이 오래되면 다른 워커가 되살린다 (queue.reclaim_stale).

    옛 워커 막기: 단계 기록은 "이 작업이 아직 running 이고 내가 잠근 것"일 때만 바뀐다 (repo.update_step_state 의
    job_id·worker_id 조건). 단계가 끝난 뒤에도 heartbeat 로 다시 확인해, 그 사이 되살려졌으면 결과를 버리고
    다음 단계로 가지 않는다 ({"status": "lost"}).
    """
    run_id, jid = job["run_id"], job["id"]
    lost = {"job_id": jid, "run_id": run_id, "status": "lost"}

    def mark(name: str, status: str, **kw) -> None:
        if repo.update_step_state(run_id, name, status, job_id=jid, worker_id=worker_id, **kw) is None:
            raise _Lost

    def skip_rest(names: list[str]) -> None:
        for name in names:
            mark(name, "skipped")

    def done(status: str, error: str | None = None) -> dict:
        if not queue.finish(jid, worker_id, status, error, clock()):
            return lost
        return {"job_id": jid, "run_id": run_id, "status": status, "error": error}

    try:
        try:
            p = principal_for(job)
        except policy.PermissionDenied as e:
            skip_rest([s["step"] for s in repo.list_steps(run_id) if s["status"] in ("pending", "running")])
            return done("refused", str(e))

        steps = STEPS[job["kind"]]
        state = {s["step"]: s["status"] for s in repo.list_steps(run_id)}
        with acting_as(p):
            for i, (name, fn) in enumerate(steps):
                rest = [n for n, _ in steps[i + 1:]]
                if state.get(name) in ("done", "skipped"):
                    continue  # 되살린 작업: 앞에서 끝낸 단계는 다시 하지 않는다
                if not queue.heartbeat(jid, worker_id, clock()):
                    return lost  # 그 사이 다른 워커가 가져감
                if job.get("token_id") and accounts.token_revoked(job["token_id"]):
                    # 실행 도중 토큰이 폐기됨 → 다음 단계부터 하지 않는다 (이미 끝난 단계 결과는 그대로)
                    mark(name, "refused", error=TOKEN_REVOKED, started=True, finished=True)
                    skip_rest(rest)
                    return done("refused", TOKEN_REVOKED)
                mark(name, "running", started=True)
                try:
                    with _Heartbeat(jid, worker_id, clock) as hb:
                        delay = e2e_step_delay()
                        if delay:  # E2E 시험 전용 (단계가 "실행 중"인 동안 기다림, heartbeat 스레드가 함께 돈다)
                            time.sleep(delay)
                        result = fn(job)
                except policy.PermissionDenied as e:
                    mark(name, "refused", error=str(e), finished=True)
                    skip_rest(rest)
                    return done("refused", str(e))
                except Exception as e:
                    # 외부 오류의 원문은 저장·표시하지 않는다 (DART HTTP 오류 원문에는 인증키가 든 주소가 있다)
                    cause, safe = diagnosis.classify_error(e)
                    if cause == "external_temporary":
                        msg = f"외부 서비스 오류: {safe}"
                        log.warning("작업 %s (%s) 단계 %s 외부 오류 (%s): %s", jid, run_id, name, type(e).__name__,
                                    diagnosis.redact(str(e)))
                        mark(name, "failed", error=msg, result={"cause": cause}, finished=True)
                        j = queue.retry_later(jid, worker_id, msg, clock())
                        if j.get("status") == "failed":
                            _skip_rest(run_id, rest)
                        return {"job_id": jid, "run_id": run_id, "status": j.get("status"), "error": msg}
                    if cause == "internal":
                        log.exception("작업 %s (%s) 단계 %s 처리 중 오류", jid, run_id, name)
                    else:
                        log.warning("작업 %s (%s) 단계 %s 실패: %s", jid, run_id, name, safe)
                    msg = safe
                    mark(name, "failed", error=msg, result={"cause": cause}, finished=True)
                    skip_rest(rest)
                    return done("failed", msg)

                # 단계가 끝난 뒤: 아직 내 작업인지 다시 확인. 아니면 결과를 반영하지 않고 멈춘다
                if hb.lost or not queue.heartbeat(jid, worker_id, clock()):
                    log.warning("작업 %s (%s): 단계 %s 도중 다른 워커에게 넘어가 결과를 버립니다", jid, run_id, name)
                    return lost
                reason = _refusal(name, result)
                summary = _summary(result)
                if reason:
                    mark(name, "refused", result=summary, error=reason, finished=True)
                    skip_rest(rest)
                    return done("refused", reason)
                mark(name, "done", result=summary, finished=True)
                if name == "fetched" and result.get("n_new") == 0:  # 새 공시 없음 → 브리핑을 만들지 않고 끝
                    skip_rest(rest)
                    return done("done")
        return done("done")
    except _Lost:
        log.warning("작업 %s (%s): 다른 워커에게 넘어가 멈춥니다", jid, run_id)
        return lost
