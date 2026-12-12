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
                system_key: str | None = None) -> tuple[dict, bool]:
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

    clean, asof, subject, meta = _params(kind, params, at)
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
        idempotency_key=stored_key, at=at, code_version=paths.code_version())
    if not created and (job["kind"] != kind or job["payload"].get("params") != clean):
        raise IdempotencyMismatch("같은 Idempotency-Key 로 다른 내용의 요청이 이미 있습니다. 새 요청이면 새 키를 쓰세요")
    if created:
        with acting_as(p):
            audit.log(asof, "request_run", actor, {"kind": kind, **clean, "run_id": job["run_id"]},
                      {"run_id": job["run_id"], "status": "queued"})
    return _body(job), created
