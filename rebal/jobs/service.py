"""실행 요청 (API 의 POST /api/v1/runs, 예약 실행이 부른다).

요청은 여기서 바로 끝난다: 권한·입력을 확인하고, run 자리를 예약하고, 작업을 큐에 넣고, run_id 를 돌려준다.
실제 단계(계산 → … → 초안)는 워커가 나중에 요청자의 이름으로 실행한다 (rebal.jobs.pipeline).
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime

from ..auth import policy
from ..auth.principal import Principal, acting_as
from ..core import audit, paths
from ..db import repo
from . import pipeline, queue

EVENTS_URL = "/api/v1/runs/{run_id}/events"


class IdempotencyMismatch(ValueError):
    """같은 Idempotency-Key 로 내용이 다른 요청 (HTTP 422). 실수로 키를 재사용한 것일 가능성이 크다."""


def _params(kind: str, params: dict, at: datetime) -> tuple[dict, date, str, dict]:
    """입력 확인 → (작업에 넣을 입력, 기준일, run_id 대상 이름, run 에 미리 적어 둘 정보). 틀리면 ValueError."""
    if kind == "rebalancing":
        from ..rebalancing import portfolio

        fund_id = str(params.get("fund_id") or "").strip()
        md = portfolio.load_market_data(params.get("asof"))
        if fund_id not in md.fund_ids:
            raise ValueError(f"없는 펀드: {fund_id or '(비어 있음)'} ({', '.join(md.fund_ids)} 중 하나)")
        clean = {"fund_id": fund_id}
        if params.get("asof"):
            clean["asof"] = md.asof.isoformat()
        return clean, md.asof, fund_id, {"fund_id": fund_id}
    if kind == "disclosure":
        raw = params.get("asof")
        asof = paths.parse_asof(raw) if raw else at.astimezone(queue.KST).date()
        days = int(params.get("lookback_days") or 1)
        if not 1 <= days <= 31:
            raise ValueError("lookback_days 는 1~31")
        clean = {"asof": asof.isoformat(), "lookback_days": days}
        clean["defer_review"] = params.get("defer_review", True) is not False
        meta = {"lookback_days": days}
        if params.get("fund_id"):
            from ..disclosure.portfolios import snapshot

            fund = snapshot(params["fund_id"])
            if date.fromisoformat(fund["asof"]) > asof:
                raise ValueError("공시 기준일보다 미래의 보유 내역은 사용할 수 없습니다")
            clean["fund_snapshot"] = fund
            meta["fund_snapshot"] = fund
        return clean, asof, "BRIEF", meta
    raise ValueError(f"모르는 업무 종류: {kind}")


SYSTEM_KEY_PREFIX = "sys:"  # 서버 안(예약 실행)이 쓰는 키. API 로 들어온 키는 "obo:" 로 시작하므로 겹칠 수 없다
_KEY_MAX = 128  # jobs.idempotency_key 칸 길이


def scoped_key(p: Principal, key: str) -> str:
    """API 로 들어온 Idempotency-Key 를 저장할 모양: "obo:<책임자 ID 또는 0>:<원래 키>".

    유니크 제약은 (요청자, 키) 라서 같은 서비스 계정(에이전트)의 토큰끼리는 요청자가 같다.
    책임자를 키에 붙여 "책임자가 다른 토큰"의 같은 키가 서로 섞이지 않게 한다 (사람은 책임자 0).
    칸 길이를 넘으면 원래 키 대신 그 해시를 쓴다. 응답·헤더에는 원래 키 개념만 쓰고 이 모양은 밖에 내지 않는다.
    """
    out = f"obo:{p.on_behalf_of_id or 0}:{key}"
    if len(out) > _KEY_MAX:
        out = f"obo:{p.on_behalf_of_id or 0}:h:{hashlib.sha256(key.encode()).hexdigest()}"
    return out


def _body(job: dict) -> dict:
    return {"run_id": job["run_id"], "job_id": job["id"], "status": "queued",
            "events_url": EVENTS_URL.format(run_id=job["run_id"])}


def request_run(p: Principal | None, kind: str, params: dict, idempotency_key: str | None = None,
                at: datetime | None = None, actor: str | None = None,
                system_key: str | None = None, rerun_of: str | None = None,
                frozen: tuple[dict, date, str, dict] | None = None) -> tuple[dict, bool]:
    """실행을 요청한다. 돌려주는 값: (응답 본문 {run_id, job_id, status, events_url}, 새로 만들었나).

    - 권한: run:<종류> (예약 실행 계정은 공시 브리핑만). 없으면 PermissionDenied → 거절도 실행 기록에 남긴다.
    - 같은 사람이 같은 Idempotency-Key 로 다시 보내면 새 run 없이 처음 응답을 그대로 돌려준다.
      키가 같은데 내용이 다르면 IdempotencyMismatch. 키는 책임자 단위로도 나뉜다 (scoped_key).
    - system_key: 서버 안(예약 실행)만 쓰는 키. "sys:" 로 시작해야 하고 그대로 저장한다 (API 키와 겹치지 않음).
    """
    at = at or queue.now()
    actor = actor or (p.actor_kind if p else "unknown")
    action = policy.run_action(kind) if kind in policy.RUN_KINDS else None
    if action is None:
        raise ValueError(f"모르는 업무 종류: {kind} ({', '.join(policy.RUN_KINDS)} 중 하나)")
    denied = policy.deny_reason(p, action)
    if denied:
        if p is not None:
            with acting_as(p):  # 실행 기록의 "누가" 칸에 요청자가 남도록
                audit.log(None, "request_run", actor, {"kind": kind, **params},
                          {"refused": True, "denied": True, "reason": denied})
        raise policy.PermissionDenied(denied)

    # frozen: 다시 실행은 원 run 의 입력을 그대로 쓴다 (보유 스냅숏을 다시 찍거나 기준일을 새로 정하지 않게)
    clean, asof, subject, meta = frozen or _params(kind, params, at)
    if system_key is not None and not system_key.startswith(SYSTEM_KEY_PREFIX):
        raise ValueError(f"system_key 는 {SYSTEM_KEY_PREFIX} 로 시작해야 합니다")
    stored_key = system_key or (scoped_key(p, idempotency_key) if idempotency_key else None)
    if stored_key:
        found = queue.find_by_key(p.user_id, stored_key)
        if found:
            if found["kind"] != kind or found["payload"].get("params") != clean:
                raise IdempotencyMismatch("같은 Idempotency-Key 로 다른 내용의 요청이 이미 있습니다. 새 요청이면 새 키를 쓰세요")
            return _body(found), False

    job, created = queue.enqueue_run(
        kind=kind, asof=asof, subject=subject, meta=meta, steps=pipeline.step_names(kind),
        payload={"params": clean, "actor": actor}, requested_by_id=p.user_id, on_behalf_of_id=p.on_behalf_of_id,
        token_id=p.token_id,
        idempotency_key=stored_key, at=at, code_version=paths.code_version(), rerun_of=rerun_of)
    if not created and (job["kind"] != kind or job["payload"].get("params") != clean):
        raise IdempotencyMismatch("같은 Idempotency-Key 로 다른 내용의 요청이 이미 있습니다. 새 요청이면 새 키를 쓰세요")
    if created:
        with acting_as(p):
            audit.log(asof, "request_run", actor, {"kind": kind, **clean, "run_id": job["run_id"]},
                      {"run_id": job["run_id"], "status": "queued"})
    return _body(job), created


class RerunRefused(ValueError):
    """다시 실행할 수 없음 (HTTP 409). existing: 이미 다시 실행해 만든 run 이 있으면 그 ID."""

    def __init__(self, message: str, existing: str | None = None):
        super().__init__(message)
        self.existing = existing


def rerun_run(p: Principal | None, run_id: str, idempotency_key: str | None = None,
              at: datetime | None = None, actor: str | None = None) -> tuple[dict, bool]:
    """실패·멈춘 run 을 같은 입력으로 **새 run** 으로 다시 실행한다 (설계 15-2 2단계).

    - 원 run 의 기록·산출물·결재 기록은 바꾸지 않는다. 새 run 의 rerun_of 가 원 run 을 가리킨다.
    - 허용 조건은 diagnosis.rerun_check 한 곳: 다시 시도 대기·업무 규칙 거절·입력 문제는 막는다.
    - 권한은 일반 실행 요청과 같다 (request_run 의 run:<종류> 검사). 새 run 은 누른 사람의 요청으로 기록된다.
    - 원 run 하나에 다시 실행은 한 번 (runs.rerun_of 유니크). 같은 Idempotency-Key 로 다시 보내면 처음 응답을 준다.
    - 공시 브리핑: 실패한 run 은 "이미 본 공시"로 표시하지 않으므로(초안을 만든 뒤에만 표시) 새로 수집해도 빠지는 공시가 없다.
    """
    from sqlalchemy.exc import IntegrityError

    from . import diagnosis

    run = repo.get_run(run_id)
    job = queue.latest_for_run(run_id)
    if run is None or job is None:
        raise FileNotFoundError(f"run 이 없습니다: {run_id}")
    kind = run["kind"]
    denied = policy.deny_reason(p, policy.run_action(kind))  # 권한부터 (상태 안내보다 먼저 403)
    if denied:
        raise policy.PermissionDenied(denied)
    child = repo.rerun_child(run_id)
    if child:
        replay = queue.latest_for_run(child)
        if idempotency_key and p is not None and replay and replay["idempotency_key"] == scoped_key(p, idempotency_key):
            return _body(replay), False
        raise RerunRefused(f"이미 다시 실행했습니다: {child}", existing=child)
    rec = diagnosis.diagnose(kind, run["status"], repo.list_steps(run_id), job)
    ok, why = diagnosis.rerun_check(rec["state"], rec["cause"]) if rec else (False, None)
    if not ok:
        raise RerunRefused(why or "실패하거나 멈춘 실행만 다시 실행할 수 있습니다.")
    frozen = _frozen_input(run, job)
    try:
        body, created = request_run(p, kind, frozen[0], idempotency_key, at=at, actor=actor, rerun_of=run_id,
                                    frozen=frozen)
    except IntegrityError as e:  # 다른 요청이 한발 먼저 다시 실행함 (rerun_of 유니크)
        raise RerunRefused("이미 다시 실행했습니다.", existing=repo.rerun_child(run_id)) from e
    if not created and repo.get_run(body["run_id"])["rerun_of"] != run_id:
        # 원래 실행 요청에 쓴 키를 다시 실행에 쓰면 원 요청의 응답이 돌아온다 → 새 run 이 생긴 것처럼 보이지 않게
        raise RerunRefused("이 Idempotency-Key 는 다른 요청에 이미 쓰였습니다. 새 키로 다시 보내세요.")
    if created:
        with acting_as(p):
            audit.log(date.fromisoformat(run["asof"]), "rerun_run", actor or (p.actor_kind if p else "unknown"),
                      {"run_id": run_id}, {"new_run_id": body["run_id"], "status": "queued"})
    return body, created


def _frozen_input(run: dict, job: dict) -> tuple[dict, date, str, dict]:
    """원 run 의 입력을 그대로: (작업 입력, 기준일, 대상 이름, run 정보).

    - 리밸런싱: 원 요청에 기준일이 없었어도 원 run 의 기준일로 고정한다 (그 사이 새 시장 데이터가 생겨도 같은 입력).
    - 공시 브리핑: 펀드 보유 스냅숏은 원 run 이 얼려 둔 것을 쓴다. 새로 찍으면 다른 문서가 되고,
      스냅숏이 빠지면 관심 종목 브리핑이 되어 "이미 본 공시"를 남겨 다음 아침 브리핑의 공시를 가져간다.
    """
    clean = dict(job["payload"]["params"])
    asof = date.fromisoformat(run["asof"])
    if run["kind"] == "rebalancing":
        clean["asof"] = asof.isoformat()
        return clean, asof, clean["fund_id"], {"fund_id": clean["fund_id"]}
    meta = {"lookback_days": clean.get("lookback_days", 1)}
    if clean.get("fund_snapshot"):
        meta["fund_snapshot"] = clean["fund_snapshot"]
    return clean, asof, "BRIEF", meta
