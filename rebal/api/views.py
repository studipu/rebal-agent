"""조회 화면에 줄 내용 조립 (읽기 전용). 라우터를 얇게 두려고 "여러 곳에서 읽어 한 덩어리로 묶는 일"을 여기 모았다.

숫자는 여기서 계산하지 않는다. 업무 함수가 저장해 둔 결과(DB 단계 기록, run 폴더의 csv·json)를 그대로 옮긴다.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from ..auth import policy
from ..auth.principal import Principal
from ..core import approval, audit, runs
from ..db import repo
from ..jobs import diagnosis, queue

UNATTRIBUTED_WARNING = ("에이전트·스크립트에게 누가 시켰는지 기록이 없어 4-eyes 를 확인할 수 없습니다. "
                        "직접 시킨 일이면 다른 승인자에게 맡기세요.")


_NAIVE_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$")
KST_OFFSET = "+09:00"


def with_tz(obj):
    """응답 안의 시각 글자에 시간대를 붙인다: 2026-12-08T09:30:00 → 2026-12-08T09:30:00+09:00.

    DB 에는 한국 시각을 시간대 표시 없이 저장한다 (저장 방식은 그대로). 받는 쪽(브라우저)이 다른 시간대로
    잘못 읽지 않게, API 로 내보낼 때만 "+09:00" 을 붙인다. 날짜만 있는 값(2026-12-10)은 그대로 둔다.
    """
    if isinstance(obj, str):
        return obj + KST_OFFSET if _NAIVE_TS.match(obj) else obj
    if isinstance(obj, dict):
        return {k: with_tz(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [with_tz(v) for v in obj]
    return obj


def read_csv(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def summary(meta: dict) -> dict:
    """목록 한 줄에 쓸 제목과 몇 가지 사실 (title, facts)."""
    steps = meta.get("steps", {})
    if meta.get("kind") == "disclosure":
        an = steps.get("analyzed") if isinstance(steps.get("analyzed"), dict) else {}
        counts = an.get("counts") or {}
        fetched = steps.get("fetched") if isinstance(steps.get("fetched"), dict) else {}
        target = (meta.get("fund_snapshot") or {}).get("name", "관심 종목")
        return {"title": f"{target} 공시 브리핑 {meta['asof']}",
                "facts": {"중요": counts.get("high"), "참고": counts.get("medium"), "새 공시": fetched.get("n_new")}}
    comp = steps.get("compliance") if isinstance(steps.get("compliance"), dict) else {}
    orders = read_csv(runs.run_dir(meta["run_id"]) / "orders.csv")
    return {"title": f"{meta.get('fund_id', '')} 리밸런싱 주문 {meta['asof']}",
            "facts": {"주문": len(orders) if orders or comp else None,
                      "한도": None if not comp else ("통과" if comp.get("passed") else "위반 " + ", ".join(comp["blocked_by"])),
                      "축소": "있음" if any(o.get("scaled") == "True" for o in orders) else None}}


def can_decide(p: Principal, appr: dict | None) -> dict | None:
    """지금 로그인한 사람이 이 초안을 결재할 수 있나 (화면 표시용). 결재 대기가 아니면 None.

    실제 거절은 결재 요청 때 approval.decide 가 같은 규칙(policy.decide_check)으로 다시 검사한다.
    """
    if not appr or appr["status"] != "pending_review":
        return None
    denied = policy.decide_check(p, appr)
    # 경고는 결재를 막지 않는다. 토큰 없는 에이전트·스크립트가 만든 초안이면 "누가 시켰는지" 기록이 없다
    warning = UNATTRIBUTED_WARNING if appr.get("unattributed_service") else None
    return {"allowed": denied is None, "reason": denied[1] if denied else None, "warning": warning}


def run_item(p: Principal, meta: dict) -> dict:
    """목록 한 줄."""
    rid = meta["run_id"]
    appr = approval.read(rid)
    return {"run_id": rid, "kind": meta.get("kind"), "asof": meta["asof"], "status": meta.get("status"),
            "created_at": meta.get("created_at"), "created_by": meta.get("created_by"),
            "reviewer": appr.get("reviewer") if appr else None,
            "decided_at": appr.get("decided_at") if appr else None,
            "can_decide": can_decide(p, appr), **summary(meta)}


def step_view(s: dict) -> dict:
    """단계 한 줄. name 은 step 과 같은 값 (부르기 편한 쪽을 쓰도록 둘 다 둔다)."""
    return {**s, "name": s["step"], "error": diagnosis.redact(s.get("error"))}


def job_view(j: dict | None) -> dict | None:
    if not j:
        return None
    out = {k: j[k] for k in ("id", "status", "attempts", "max_attempts", "error", "run_after", "created_at",
                             "finished_at")}
    out["error"] = diagnosis.redact(out["error"])  # 예전 기록에 남은 외부 오류 원문의 키 가리기
    return out


def artifact_view(run_id: str, a: dict) -> dict:
    return {"name": a["name"], "size": a["size"], "sha256": a["sha256"], "created_at": a["created_at"],
            "url": f"/api/v1/runs/{run_id}/artifacts/{a['name']}"}


def _document(kind: str, d: Path) -> dict | None:
    """결재 대상 원문: 주문 메일 본문 또는 브리핑 문서."""
    if kind == "disclosure":
        f = d / "briefing.md"
        if not f.exists():
            return None
        text = f.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip() if text else ""
        return {"kind": "briefing", "title": title, "text": text, "file": "briefing.md"}
    f = d / "order_email.md"
    if not f.exists():
        return None
    raw = f.read_text(encoding="utf-8")
    m = re.search(r"```\n(.*?)\n```", raw, re.S)
    return {"kind": "order_email", "title": raw.splitlines()[0].lstrip("# ").strip(), "text": m.group(1) if m else "",
            "file": "order_email.eml"}


def run_detail(p: Principal, run_id: str) -> dict:
    """run 상세 (GET /api/v1/runs/{id}). 예전 /api/runs/{id} 가 주던 정보를 빠짐없이 담는다."""
    meta = runs.read_meta(run_id)
    d = runs.run_dir(run_id)
    appr = approval.read(run_id)
    if appr and appr["status"] == "approved":
        appr = {**appr, "verify": approval.verify(run_id)}  # 승인 후 파일이 바뀌었으면 여기서 무효가 된다
        appr["status"] = appr["verify"]["status"]
        meta["status"] = repo.run_status(run_id)
    kind = meta.get("kind")
    item = run_item(p, meta)
    info = {**item, "code_version": meta.get("code_version"),
            "meta": {k: v for k, v in meta.items() if k not in ("steps", "created_by", "created_by_id", "status")}}
    body = {"run_id": run_id, "kind": kind, "status": meta.get("status"), "run": info,
            "steps": [step_view(s) for s in repo.list_steps(run_id)],
            "job": job_view(queue.latest_for_run(run_id)),
            "approval": appr, "can_decide": can_decide(p, appr), "created_by": meta.get("created_by"),
            "artifacts": [artifact_view(run_id, a) for a in repo.list_artifacts(run_id)],
            "document": _document(kind, d) if d.exists() else None,
            "draft_meta": read_json(d / "draft_meta.json"),
            "audit": [r for r in audit.read(meta["asof"]) if (r.get("inputs") or {}).get("run_id") == run_id
                      or (r.get("result") or {}).get("run_id") == run_id],
            "rebalancing": None, "disclosure": None, "recovery": None,
            "rerun_of": meta.get("rerun_of"), "rerun": repo.rerun_child(run_id)}
    if kind == "disclosure":
        an = read_json(d / "analysis.json")
        from ..disclosure.review import items

        body["disclosure"] = {"analysis": {"meta": an["meta"], "counts": an["counts"]} if an else None,
                              "fund": meta.get("fund_snapshot"), "items": items(run_id),
                              "missing_companies": (meta.get("steps", {}).get("fetched") or {}).get("missing", [])}
    else:
        body["rebalancing"] = {"orders": read_csv(d / "orders.csv"),
                               "positions_after": read_csv(d / "positions_after.csv"),
                               "compliance": read_json(d / "compliance.json"),
                               "validation": read_json(d / "validation.json")}
    missing = (meta.get("steps", {}).get("fetched") or {}).get("missing", []) if kind == "disclosure" else []
    body["recovery"] = diagnosis.diagnose(kind, body["status"], repo.list_steps(run_id), body["job"],
                                          body["draft_meta"], missing)
    return body
