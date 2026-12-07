"""로컬 웹 화면 (사람용 결재 데스크).

CLI·MCP와 같은 service 함수를 부르므로 결과가 같다. 다른 점은 두 가지다.
- 실행 로그의 actor 가 human-web 으로 남는다 (사람이 화면에서 누른 것).
- 승인·반려를 화면에서 할 수 있다. 이 서버는 사람이 쓰는 도구이고, 에이전트는 MCP에 승인 도구가 없고
  hook 이 이 서버의 결정 주소 호출을 막는다 (`.claude/hooks/guard_approval.py`).

보안 경계
- 127.0.0.1 에만 연다 (같은 컴퓨터에서만 접속).
- 상태를 바꾸는 요청(POST)은 서버 시작 때 만든 토큰(X-Rebal-Token)과 Origin 을 확인한다.
  다른 웹사이트가 브라우저를 통해 몰래 승인 요청을 보내는 것(CSRF)을 막는다.
- 파일 내려받기는 run 폴더 안의 정해진 파일 이름만 허용한다.
"""

from __future__ import annotations

import csv
import json
import re
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..core import approval, audit, paths, runs, tools
from ..disclosure import service as disclosure
from ..rebalancing import service as rebalancing
from ..rebalancing.adapters.common import AdapterError

STATIC = Path(__file__).parent / "static"
ACTOR = "human-web"
DOWNLOADABLE = {"order_sheet.xlsx", "order_email.eml", "briefing.md", "compliance_report.csv", "orders.csv"}
TOKEN = secrets.token_urlsafe(24)

app = FastAPI(title="rebal 결재 데스크", docs_url=None, redoc_url=None, openapi_url=None)


# ---------------- 공통 ----------------

def _check_write(request: Request) -> None:
    if request.headers.get("x-rebal-token") != TOKEN:
        raise HTTPException(403, "화면에서 보낸 요청이 아닙니다. 페이지를 새로 고친 뒤 다시 시도하세요.")
    origin = request.headers.get("origin")
    host = request.headers.get("host", "")
    if origin and origin.split("://", 1)[-1] != host:
        raise HTTPException(403, "다른 사이트에서 온 요청은 받지 않습니다.")


def _run_or_404(run_id: str) -> dict:
    if not runs.RUN_ID_RE.match(run_id):
        raise HTTPException(400, f"run_id 형식이 아닙니다: {run_id}")
    try:
        return runs.read_meta(run_id)
    except FileNotFoundError:
        raise HTTPException(404, f"run 이 없습니다: {run_id}") from None


def _read_csv(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _json(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _call(fn, *args, **kwargs) -> dict:
    """service 함수 호출. 업무상 거절(refused)은 그대로 돌려주고, 입력 오류는 400으로."""
    try:
        return fn(*args, actor=ACTOR, **kwargs)
    except (FileNotFoundError, KeyError, ValueError, AdapterError) as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # DART 오류 등. 화면에 원인을 보여 준다
        raise HTTPException(502, f"{type(e).__name__}: {e}") from e


def _summary(meta: dict) -> dict:
    """결재함 목록 한 줄에 쓸 요약."""
    steps = meta.get("steps", {})
    kind = meta.get("kind")
    if kind == "disclosure":
        an = steps.get("analyzed") or {}
        counts = an.get("counts") or {}
        fetched = steps.get("fetched") if isinstance(steps.get("fetched"), dict) else {}
        return {"title": f"관심 종목 공시 브리핑 {meta['asof']}",
                "facts": {"중요": counts.get("high"), "참고": counts.get("medium"),
                          "새 공시": fetched.get("n_new")}}
    comp = steps.get("compliance") or {}
    orders = _read_csv(runs.run_dir(meta["run_id"]) / "orders.csv")
    return {"title": f"{meta.get('fund_id', '')} 리밸런싱 주문 {meta['asof']}",
            "facts": {"주문": len(orders),
                      "한도": None if not comp else ("통과" if comp.get("passed") else "위반 " + ", ".join(comp["blocked_by"])),
                      "축소": "있음" if any(o.get("scaled") == "True" for o in orders) else None}}


def _status(run_id: str, meta: dict) -> str:
    a = approval.read(run_id)
    if a:
        return a["status"]
    steps = meta.get("steps", {})
    comp, val = steps.get("compliance") or {}, steps.get("validation") or {}
    if comp.get("passed") is False or val.get("passed") is False:
        return "blocked"
    return "in_progress"


# ---------------- 화면 ----------------

@app.get("/", response_class=HTMLResponse)
def index():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return html.replace("__REBAL_TOKEN__", TOKEN)


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------- 조회 ----------------

@app.get("/api/runs")
def list_runs():
    out = []
    root = paths.outputs_dir()
    for f in sorted(root.glob("*/*/run.json")):
        meta = json.loads(f.read_text(encoding="utf-8"))
        rid = meta["run_id"]
        a = approval.read(rid)
        out.append({"run_id": rid, "kind": meta.get("kind"), "asof": meta["asof"],
                    "created_at": meta.get("created_at"), "status": _status(rid, meta),
                    "reviewer": a.get("reviewer") if a else None,
                    "decided_at": a.get("decided_at") if a else None, **_summary(meta)})
    out.sort(key=lambda r: r["created_at"] or "", reverse=True)
    return {"runs": out}


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    meta = _run_or_404(run_id)
    d = runs.run_dir(run_id)
    a = approval.read(run_id)
    if a and a["status"] == "approved":
        a = {**a, **{"verify": approval.verify(run_id)}}
        a["status"] = a["verify"]["status"]
    body = {"run_id": run_id, "kind": meta.get("kind"), "asof": meta["asof"], "meta": meta,
            "status": _status(run_id, meta), "approval": a,
            "audit": [r for r in audit.read(meta["asof"]) if (r.get("inputs") or {}).get("run_id") == run_id
                      or (r.get("result") or {}).get("run_id") == run_id],
            "files": sorted(p.name for p in d.iterdir() if p.is_file())}
    if meta.get("kind") == "disclosure":
        body["briefing"] = (d / "briefing.md").read_text(encoding="utf-8") if (d / "briefing.md").exists() else None
        an = _json(d / "analysis.json")
        body["analysis"] = {"meta": an["meta"], "counts": an["counts"]} if an else None
        body["draft_meta"] = _json(d / "draft_meta.json")
    else:
        body["orders"] = _read_csv(d / "orders.csv")
        body["positions_after"] = _read_csv(d / "positions_after.csv")
        body["compliance"] = _json(d / "compliance.json")
        body["validation"] = _json(d / "validation.json")
        body["draft_meta"] = _json(d / "draft_meta.json")
        email = d / "order_email.md"
        if email.exists():
            m = re.search(r"```\n(.*?)\n```", email.read_text(encoding="utf-8"), re.S)
            body["email"] = {"subject": email.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip(),
                             "text": m.group(1) if m else ""}
    return body


@app.get("/api/runs/{run_id}/files/{name}")
def run_file(run_id: str, name: str):
    _run_or_404(run_id)
    if name not in DOWNLOADABLE:
        raise HTTPException(404, "내려받을 수 없는 파일입니다.")
    p = runs.run_dir(run_id) / name
    if not p.exists():
        raise HTTPException(404, "파일이 없습니다.")
    return FileResponse(p, filename=f"{run_id}_{name}")


@app.get("/api/funds")
def funds():
    return _call(rebalancing.read_portfolio, "all")


@app.get("/api/audit")
def audit_log(date: str | None = None):
    days = sorted((p.name for p in paths.outputs_dir().glob("*") if (p / "audit.jsonl").exists()), reverse=True)
    day = date or (days[0] if days else None)
    return {"days": days, "date": day, "records": list(reversed(audit.read(day))) if day else []}


@app.get("/api/status")
def status():
    from ..core import llm
    from ..disclosure import dart

    return {"dart_key": bool(dart.api_key()), "llm": llm._has_credentials(), "model": llm.model_name()}


# ---------------- 실행 (사람이 버튼으로) ----------------

class FetchReq(BaseModel):
    date: str | None = None
    lookback_days: int = 1


@app.post("/api/disclosure/fetch")
def disclosure_fetch(req: FetchReq, request: Request):
    _check_write(request)
    return _call(disclosure.fetch_disclosures, date=req.date or None, lookback_days=req.lookback_days)


@app.post("/api/disclosure/{run_id}/{step}")
def disclosure_step(run_id: str, step: str, request: Request):
    _check_write(request)
    _run_or_404(run_id)
    fn = {"analyze": disclosure.analyze_disclosures, "draft": disclosure.draft_briefing}.get(step)
    if not fn:
        raise HTTPException(404, f"없는 단계: {step}")
    return _call(fn, run_id)


@app.post("/api/rebalancing/compute/{fund_id}")
def rebalancing_compute(fund_id: str, request: Request):
    _check_write(request)
    return _call(rebalancing.compute_rebalance, fund_id)


@app.post("/api/rebalancing/{run_id}/{step}")
def rebalancing_step(run_id: str, step: str, request: Request):
    _check_write(request)
    _run_or_404(run_id)
    fn = {"compliance": rebalancing.check_compliance, "validate": rebalancing.validate_orders,
          "sheet": rebalancing.write_order_sheet, "email": rebalancing.draft_order_email}.get(step)
    if not fn:
        raise HTTPException(404, f"없는 단계: {step}")
    return _call(fn, run_id)


# ---------------- 결재 (사람만) ----------------

class DecisionReq(BaseModel):
    decision: str
    by: str
    comment: str = ""


@app.post("/api/runs/{run_id}/decision")
def decide(run_id: str, req: DecisionReq, request: Request):
    _check_write(request)
    _run_or_404(run_id)
    try:
        return approval.decide(run_id, req.decision, req.by, req.comment, channel="web")
    except approval.ApprovalError as e:
        return JSONResponse({"error": str(e)}, status_code=409)


@app.post("/api/runs/{run_id}/export")
def export(run_id: str, request: Request):
    _check_write(request)
    _run_or_404(run_id)
    return tools.export_approved(run_id, actor=ACTOR)
