"""웹 화면 서버 (결재 데스크).

CLI·MCP와 같은 service 함수를 부르므로 결과가 같다.

누가 무엇을 할 수 있나 (F2)
- 모든 /api 요청은 로그인이 필요하다. 사람은 이메일·비밀번호로 로그인해 **세션 쿠키**를 받고,
  프로그램(에이전트)은 `Authorization: Bearer <API 토큰>` 헤더를 쓴다.
- 권한은 화면이 아니라 업무 함수가 검사한다 (auth.policy). 이 파일은 "누구인지"만 알아내서 넘긴다.
  권한 없음 → 403, 업무 규칙 위반(4-eyes, 이미 결정된 초안 등) → 409.

보안 경계
- 127.0.0.1 에만 연다 (같은 컴퓨터에서만 접속).
- 세션 쿠키: HttpOnly(자바스크립트가 못 읽음), SameSite=Lax(다른 사이트에서 보낸 POST 에 안 붙음).
- 상태를 바꾸는 요청은 로그인 때 받은 CSRF 토큰(X-CSRF-Token 헤더)과 Origin 을 확인한다.
  다른 웹사이트가 내 브라우저를 이용해 몰래 승인 요청을 보내는 것(CSRF)을 막는다.
- 파일 내려받기는 run 폴더 안의 정해진 파일 이름만 허용한다.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..auth import accounts, policy
from ..auth.principal import Principal, acting_as
from ..core import approval, audit, runs, tools
from ..disclosure import service as disclosure
from ..disclosure.dart import DartError
from ..rebalancing import service as rebalancing
from ..rebalancing.adapters.common import AdapterError

log = logging.getLogger("rebal.web")
STATIC = Path(__file__).parent / "static"
COOKIE = "rebal_session"
# 받아 줄 Host 헤더. 127.0.0.1 로만 열어도, 공격자 도메인을 127.0.0.1 로 돌려 대는 공격(DNS rebinding)은
# Host 가 evil.example 로 온다 → 여기서 400 으로 거절. (테스트는 base_url 을 http://127.0.0.1:8765 로 둔다)
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
UNATTRIBUTED_WARNING = ("에이전트·스크립트에게 누가 시켰는지 기록이 없어 4-eyes 를 확인할 수 없습니다. "
                        "직접 시킨 일이면 다른 승인자에게 맡기세요.")
DOWNLOADABLE = {"order_sheet.xlsx", "order_email.eml", "briefing.md", "compliance_report.csv", "orders.csv"}

app = FastAPI(title="rebal 결재 데스크", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


# ---------------- 인증: 누구인가 ----------------

@dataclass
class Auth:
    principal: Principal
    via: str  # session(브라우저) / token(프로그램)
    csrf: str | None = None


def _auth(request: Request) -> Auth | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        p = accounts.token_principal(h[7:].strip())
        return Auth(p, "token") if p else None
    found = accounts.session_principal(request.cookies.get(COOKIE))
    return Auth(found[0], "session", found[1]) if found else None


def allowed_origins() -> set[str]:
    """이 화면 자신의 주소. 실행 포트는 python -m rebal.web 이 REBAL_WEB_PORT 로 알려 준다 (기본 8765)."""
    port = os.environ.get("REBAL_WEB_PORT", "8765")
    return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}


def _check_origin(request: Request) -> None:
    """브라우저가 붙여 보내는 Origin(요청을 보낸 페이지의 주소)이 이 화면 자신인지 확인한다.

    예전에는 Origin 과 Host 헤더가 같은지만 봤는데, Host 는 공격자 사이트가 정할 수 있다
    (DNS rebinding: evil.example 이 127.0.0.1 을 가리키게 바꾸면 Host 도 Origin 도 evil.example:8765).
    그래서 정해 둔 허용 목록과 비교한다. Origin 이 없으면(curl 같은 프로그램) CSRF 토큰 검사가 막는다.
    """
    origin = request.headers.get("origin")
    if origin and origin not in allowed_origins():
        raise HTTPException(403, "다른 사이트에서 온 요청은 받지 않습니다.")


def viewer(request: Request) -> Auth:
    """조회 요청: 로그인만 되어 있으면 된다 (조회 권한은 모든 역할에 있음)."""
    a = _auth(request)
    if a is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    return a


def writer(request: Request) -> Auth:
    """상태를 바꾸는 요청: 로그인 + (브라우저면) CSRF 토큰과 Origin 확인."""
    a = viewer(request)
    if a.via == "session":
        _check_origin(request)
        sent = request.headers.get("x-csrf-token", "")
        # bytes 로 비교: 문자열 compare_digest 는 한글 같은 비ASCII 문자가 오면 오류(500)를 낸다
        if not secrets.compare_digest(sent.encode("utf-8", "surrogateescape"), (a.csrf or "").encode()):
            raise HTTPException(403, "화면에서 보낸 요청이 아닙니다. 페이지를 새로 고친 뒤 다시 시도하세요.")
    return a


def _user_json(p: Principal) -> dict:
    return {"id": p.user_id, "name": p.name, "email": p.email, "role": p.role,
            "role_label": policy.ROLE_LABEL.get(p.role, p.role), "is_service": p.is_service,
            "permissions": sorted(policy.PERMISSIONS.get(p.role, ()))}


# ---------------- 공통 ----------------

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


def _call(a: Auth, fn, *args, **kwargs) -> dict:
    """요청한 사람(또는 토큰의 서비스 계정)으로 service 함수를 부른다.

    업무상 거절(refused)은 그대로 돌려주고, 권한 없음은 403, 입력 오류는 400.
    """
    actor = "human-web" if not a.principal.is_service else a.principal.actor_kind
    try:
        with acting_as(a.principal):
            return fn(*args, actor=actor, **kwargs)
    except policy.PermissionDenied as e:
        raise HTTPException(403, str(e)) from e
    except approval.ApprovalError as e:  # 업무 규칙상 지금 할 수 없음 (이미 승인된 초안 등)
        raise HTTPException(409, str(e)) from e
    except (FileNotFoundError, KeyError, ValueError, AdapterError) as e:
        raise HTTPException(400, str(e)) from e
    except DartError as e:  # 예상된 외부 오류 (DART 점검·한도 초과 등). 메시지에 키는 없다
        raise HTTPException(502, f"DART 오류: {e}") from e
    except Exception as e:
        # 예상하지 못한 오류: 내부 정보(경로·설정 등)가 화면에 새지 않게 일반 문구만 돌려주고, 자세한 내용은 서버 로그에
        log.exception("처리 중 오류: %s", getattr(fn, "__name__", fn))
        raise HTTPException(500, "서버에서 처리하지 못했습니다. 잠시 뒤 다시 시도하고, 계속되면 서버 기록을 확인하세요.") from e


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


def _can_decide(p: Principal, appr: dict | None) -> dict | None:
    """지금 로그인한 사람이 이 초안을 결재할 수 있나 (화면 표시용). 결재 대기가 아니면 None.

    실제 거절은 결재 요청 때 approval.decide 가 같은 규칙(policy.decide_check)으로 다시 검사한다.
    화면은 버튼을 보여 줄지·이유를 알려 줄지만 정한다.
    """
    if not appr or appr["status"] != "pending_review":
        return None
    denied = policy.decide_check(p, appr)
    # 경고는 결재를 막지 않는다. 토큰 없는 에이전트·스크립트가 만든 초안이면 "누가 시켰는지" 기록이 없어서
    # 서버가 4-eyes 를 확인할 수 없다는 사실을 승인자에게 알려 준다 (근본 해결: 토큰 필수화, F4)
    warning = UNATTRIBUTED_WARNING if appr.get("unattributed_service") else None
    return {"allowed": denied is None, "reason": denied[1] if denied else None, "warning": warning}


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
    return (STATIC / "index.html").read_text(encoding="utf-8")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------- 로그인 ----------------

class LoginReq(BaseModel):
    email: str
    password: str


@app.post("/api/auth/login")
def login(req: LoginReq, request: Request):
    _check_origin(request)
    found = accounts.login(req.email, req.password)
    if found is None:
        return JSONResponse({"detail": "이메일 또는 비밀번호가 맞지 않습니다."}, status_code=401)
    raw, csrf, p = found
    res = JSONResponse({"user": _user_json(p), "csrf": csrf})
    res.set_cookie(COOKIE, raw, httponly=True, samesite="lax", max_age=accounts.SESSION_HOURS * 3600, path="/")
    return res


@app.post("/api/auth/logout")
def logout(request: Request, a: Auth = Depends(writer)):
    accounts.logout(request.cookies.get(COOKIE))
    res = JSONResponse({"ok": True})
    res.delete_cookie(COOKIE, path="/")
    return res


@app.get("/api/auth/me")
def me(a: Auth = Depends(viewer)):
    return {"user": _user_json(a.principal), "csrf": a.csrf, "via": a.via}


# ---------------- 조회 ----------------

@app.get("/api/runs")
def list_runs(a: Auth = Depends(viewer)):
    out = []
    for meta in runs.list_all():
        rid = meta["run_id"]
        appr = approval.read(rid)
        out.append({"run_id": rid, "kind": meta.get("kind"), "asof": meta["asof"],
                    "created_at": meta.get("created_at"), "status": _status(rid, meta),
                    "reviewer": appr.get("reviewer") if appr else None,
                    "decided_at": appr.get("decided_at") if appr else None,
                    "can_decide": _can_decide(a.principal, appr),  # 결재함에서 "내가 결재할 문서" 구분용
                    **_summary(meta)})
    out.sort(key=lambda r: r["created_at"] or "", reverse=True)
    return {"runs": out}


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str, a: Auth = Depends(viewer)):
    meta = _run_or_404(run_id)
    d = runs.run_dir(run_id)
    appr = approval.read(run_id)
    if appr and appr["status"] == "approved":
        appr = {**appr, **{"verify": approval.verify(run_id)}}
        appr["status"] = appr["verify"]["status"]
    body = {"run_id": run_id, "kind": meta.get("kind"), "asof": meta["asof"], "meta": meta,
            "created_by": meta.get("created_by"),  # 차단된 run(결재 기록 없음)도 작성자를 보여 주려고
            "status": _status(run_id, meta), "approval": appr, "can_decide": _can_decide(a.principal, appr),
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
def run_file(run_id: str, name: str, a: Auth = Depends(viewer)):
    _run_or_404(run_id)
    if name not in DOWNLOADABLE:
        raise HTTPException(404, "내려받을 수 없는 파일입니다.")
    p = runs.run_dir(run_id) / name
    if not p.exists():
        raise HTTPException(404, "파일이 없습니다.")
    return FileResponse(p, filename=f"{run_id}_{name}")


@app.get("/api/funds")
def funds(a: Auth = Depends(viewer)):
    return _call(a, rebalancing.read_portfolio, "all")


@app.get("/api/audit")
def audit_log(date: str | None = None, a: Auth = Depends(viewer)):
    days = audit.days()
    day = date or (days[0] if days else None)
    return {"days": days, "date": day, "records": list(reversed(audit.read(day))) if day else []}


@app.get("/api/status")
def status(a: Auth = Depends(viewer)):
    from ..core import llm
    from ..disclosure import dart

    return {"dart_key": bool(dart.api_key()), "llm": llm._has_credentials(), "model": llm.model_name()}


# ---------------- 실행 (사람이 버튼으로, 또는 토큰을 가진 프로그램) ----------------

class FetchReq(BaseModel):
    date: str | None = None
    lookback_days: int = 1


@app.post("/api/disclosure/fetch")
def disclosure_fetch(req: FetchReq, a: Auth = Depends(writer)):
    return _call(a, disclosure.fetch_disclosures, date=req.date or None, lookback_days=req.lookback_days)


@app.post("/api/disclosure/{run_id}/{step}")
def disclosure_step(run_id: str, step: str, a: Auth = Depends(writer)):
    _run_or_404(run_id)
    fn = {"analyze": disclosure.analyze_disclosures, "draft": disclosure.draft_briefing}.get(step)
    if not fn:
        raise HTTPException(404, f"없는 단계: {step}")
    return _call(a, fn, run_id)


@app.post("/api/rebalancing/compute/{fund_id}")
def rebalancing_compute(fund_id: str, a: Auth = Depends(writer)):
    return _call(a, rebalancing.compute_rebalance, fund_id)


@app.post("/api/rebalancing/{run_id}/{step}")
def rebalancing_step(run_id: str, step: str, a: Auth = Depends(writer)):
    _run_or_404(run_id)
    fn = {"compliance": rebalancing.check_compliance, "validate": rebalancing.validate_orders,
          "sheet": rebalancing.write_order_sheet, "email": rebalancing.draft_order_email}.get(step)
    if not fn:
        raise HTTPException(404, f"없는 단계: {step}")
    return _call(a, fn, run_id)


# ---------------- 결재 (로그인한 승인자만, 4-eyes) ----------------

class DecisionReq(BaseModel):
    decision: str
    comment: str = ""


@app.post("/api/runs/{run_id}/decision")
def decide(run_id: str, req: DecisionReq, a: Auth = Depends(writer)):
    _run_or_404(run_id)
    try:
        return approval.decide(run_id, req.decision, a.principal, req.comment, channel="web")
    except policy.PermissionDenied as e:
        return JSONResponse({"detail": str(e)}, status_code=403)
    except (policy.FourEyesViolation, approval.ApprovalError) as e:
        return JSONResponse({"detail": str(e)}, status_code=409)


@app.post("/api/runs/{run_id}/export")
def export(run_id: str, a: Auth = Depends(writer)):
    _run_or_404(run_id)
    return _call(a, tools.export_approved, run_id)
