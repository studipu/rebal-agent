"""CLI 의 실행 명령이 웹과 같은 길로 일하게 하는 도우미 (F4).

CLI(`python -m rebal.cli run|brief`)는 단계를 직접 부르지 않는다. 웹 API 와 똑같이
  1) jobs.service.request_run(터미널의 주체) 으로 실행을 요청하고 (권한 검사·실행 기록·run 예약·큐에 넣기)
  2) 그 작업 **하나만** 그 자리에서 같은 pipeline 으로 처리한다 (worker.run_job → queue.claim_job).
웹 서버가 꺼져 있어도 끝나고, 켜져 있으면 둘 중 먼저 가져간 쪽이 처리한다 (다른 쪽은 기다렸다 결과만 읽음).
큐에 있는 남의 작업은 가져가지 않는다.
"""

from __future__ import annotations

from ..auth.principal import Principal, current
from ..db import repo
from . import service, worker


def actor_of(p: Principal | None) -> str:
    """실행 기록의 actor 칸: 터미널의 사람은 human-cli, 계정 없이 돌리면 script."""
    return "human-cli" if p is not None and not p.is_service else "script"


class WaitTimeout(Exception):
    """요청은 들어갔지만 timeout 안에 끝나지 않았다. run_id 로 상태를 확인하라고 안내한다."""

    def __init__(self, run_id: str, timeout: float):
        self.run_id, self.timeout = run_id, timeout
        super().__init__(f"{int(timeout)}초 안에 끝나지 않았습니다. run_id {run_id} 의 상태를 확인하세요 "
                         f"(웹 화면 또는 GET /api/v1/runs/{run_id}). 서버는 계속 처리 중일 수 있습니다.")


TIMEOUT = 900.0


def run_and_wait(kind: str, params: dict, timeout: float | None = None) -> dict:
    """요청하고 끝날 때까지 처리한다. 돌려주는 값: {run_id, job, status, steps: {단계 이름: 단계}}.

    권한이 없으면 PermissionDenied, 입력이 틀리면 ValueError (요청 단계에서, 실행 기록에 남음).
    timeout(기본 TIMEOUT 초) 안에 끝나지 않으면 WaitTimeout.
    """
    p = current()
    timeout = TIMEOUT if timeout is None else timeout
    body, _ = service.request_run(p, kind, params, actor=actor_of(p))
    try:
        job = worker.run_job(body["job_id"], worker_id=f"cli:{body['run_id']}", timeout=timeout)
    except TimeoutError as e:
        raise WaitTimeout(body["run_id"], timeout) from e
    steps = {s["step"]: s for s in repo.list_steps(body["run_id"])}
    return {"run_id": body["run_id"], "job": job, "status": repo.run_status(body["run_id"]), "steps": steps}


def stop_reason(r: dict) -> str | None:
    """멈춘 이유 (거절·실패 단계의 사유, 없으면 작업 오류). 끝까지 갔으면 None."""
    for s in r["steps"].values():
        if s["status"] in ("refused", "failed"):
            return f"{s['step']}: {s['error']}"
    if r["job"]["status"] in ("refused", "failed"):
        return r["job"]["error"]
    return None
