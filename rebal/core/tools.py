"""기능 공통 도구: run 상태 조회, 승인본 내보내기, 실행 로그 요약.

리밸런싱 run 이든 공시 브리핑 run 이든 같은 함수로 다룬다.
"""

from __future__ import annotations

from . import approval, audit, runs
from .service_base import audited


@audited("get_run_status", action="view")
def get_run_status(run_id: str) -> dict:
    meta = runs.read_meta(run_id)
    appr = approval.read(run_id)
    files = sorted(p.name for p in runs.run_dir(run_id).iterdir())
    return {"run_id": run_id, "kind": meta.get("kind"), "asof": meta["asof"], "steps": meta.get("steps", {}),
            "status": appr["status"] if appr else "no_draft",
            "reviewer": appr.get("reviewer") if appr else None, "files": files}


@audited("export_approved", action="export")
def export_approved(run_id: str) -> dict:
    return {"run_id": run_id, **approval.export_approved(run_id)}


@audited("get_audit_log", action="view")
def get_audit_log(asof: str | None = None) -> dict:
    return audit.summarize(asof)
