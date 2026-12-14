"""복구 지표 (설계 15-2 완료 기준: "재시도·대체 처리 빈도, 복구 소요 시간을 측정한다").

이미 있는 기록(run·작업·단계·초안 메타)만 읽어 센다. 숫자는 여기서 계산하고, 화면·에이전트는 그대로 인용한다.
초기 측정값 없이 개선 수치를 주장하지 않기 위한 기준선이다.

측정하지 않는 것: "장애 원인 확인 시간" — 사람이 안내를 언제 읽었는지 기록하지 않으므로 잴 수 없다.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from statistics import median

from ..core import runs
from ..db import repo
from . import diagnosis, queue

DONE_OK = {"draft", "done", "pending_review", "approved", "rejected", "invalidated", "exported"}  # 만들어지기는 한 것
NOT_MEASURED = ["원인 확인 시간: 사람이 안내를 언제 읽었는지 기록하지 않아 측정하지 않습니다."]


def _draft_meta(run_id: str) -> dict | None:
    f = runs.run_dir(run_id) / "draft_meta.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def _outcome(run: dict, job: dict | None) -> tuple[str, str | None]:
    """(결과 종류, 원인). 결과: ok / info / fallback / retry_wait / failed / refused / in_progress."""
    missing = (run.get("steps", {}).get("fetched") or {}).get("missing", []) if run["kind"] == "disclosure" else []
    rec = diagnosis.diagnose(run["kind"], run["status"], repo.list_steps(run["run_id"]), job,
                             _draft_meta(run["run_id"]), missing)
    if rec:
        return rec["state"], rec["cause"]
    return ("in_progress" if run["status"] in diagnosis.ACTIVE else "ok"), None


def _minutes(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60, 1)


def recovery_stats(since: date | None = None, until: date | None = None) -> dict:
    """기간(run 을 만든 날짜 기준, 기본 최근 30일) 안의 실행을 결과·원인별로 센다.

    - outcomes: 결과 종류별 run 수. causes: 실패·멈춤·다시 시도 대기의 원인별 수.
    - auto_retry: 워커가 자동으로 다시 시도한 run (시도 2번 이상), 그중 결국 끝까지 간 수, 시도를 다 쓴 수.
    - reruns: 사람이 "다시 실행"한 수, 그 결과, 복구 소요 시간(분) — 원 run 이 실패로 끝난 시각부터
      다시 실행 사슬에서 처음으로 문서가 만들어진 run 이 끝난 시각까지.
    """
    until = until or queue.now().date()
    since = since or until - timedelta(days=29)
    items = [r for r in repo.list_runs() if since <= date.fromisoformat(r["created_at"][:10]) <= until]
    by_id = {r["run_id"]: r for r in items}
    jobs = {rid: queue.latest_for_run(rid) for rid in by_id}

    outcomes: dict[str, int] = {}
    causes: dict[str, int] = {}
    retried = recovered = exhausted = 0
    for r in items:
        state, cause = _outcome(r, jobs[r["run_id"]])
        outcomes[state] = outcomes.get(state, 0) + 1
        if cause:
            causes[cause] = causes.get(cause, 0) + 1
        j = jobs[r["run_id"]]
        if j and j["attempts"] > 1:
            retried += 1
            if r["status"] in DONE_OK or j["status"] == "done":
                recovered += 1
            elif j["status"] == "failed":
                exhausted += 1

    reruns = [r for r in items if r.get("rerun_of")]
    succeeded = sum(1 for r in reruns if r["status"] in DONE_OK)
    times = []
    for r in items:  # 사슬의 시작: 다시 실행된 run 중 그 자신은 다시 실행으로 만들어지지 않은 것
        if r.get("rerun_of") or not repo.rerun_child(r["run_id"]):
            continue
        failed_at = (jobs[r["run_id"]] or {}).get("finished_at")
        cur = repo.rerun_child(r["run_id"])
        while cur:
            c = repo.get_run(cur)
            if c and c["status"] in DONE_OK:
                t = _minutes(failed_at, (queue.latest_for_run(cur) or {}).get("finished_at"))
                if t is not None:
                    times.append(t)
                break
            cur = repo.rerun_child(cur)
    return {
        "since": since.isoformat(), "until": until.isoformat(), "n_runs": len(items),
        "outcomes": dict(sorted(outcomes.items())), "causes": dict(sorted(causes.items())),
        "auto_retry": {"runs": retried, "recovered": recovered, "exhausted": exhausted},
        "reruns": {"count": len(reruns), "succeeded": succeeded,
                   "recovered_chains": len(times),
                   "recovery_minutes_median": median(times) if times else None,
                   "recovery_minutes_max": max(times) if times else None},
        "not_measured": NOT_MEASURED,
    }
