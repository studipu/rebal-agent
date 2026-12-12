"""rebal MCP 서버 (SPEC 13장, 23장 → F4: API 클라이언트). 두 업무 기능과 공통 도구를 MCP 도구로 노출한다.

- 기능 1 리밸런싱: read_portfolio … draft_order_email
- 기능 2 공시 모니터링: fetch_disclosures, analyze_disclosures, draft_briefing
- 공통: get_run_status, export_approved, get_audit_log

실행: uv run python -m rebal_mcp.server   (stdio)
등록: 저장소 루트의 .mcp.json (Claude Code가 프로젝트를 열 때 자동 인식)

F4 부터 이 서버는 **API v1 의 순수 클라이언트**다 (rebal_mcp.client.ApiClient). DB·업무 함수(rebal.*)를 직접 부르지 않는다.
- 설정: REBAL_API_URL (기본 http://127.0.0.1:8765), REBAL_AGENT_TOKEN. 프로세스 환경 변수가 먼저, 없으면 .env.
  .env 는 이 두 값(과 REBAL_API_URL_ALLOW_REMOTE)만 골라 읽는다 — DART·Claude 키 같은 다른 비밀을 이 프로세스에 올리지 않는다.
  웹 서버(워커 포함)가 떠 있어야 한다.
- 접속 주소는 이 컴퓨터(http://127.0.0.1, http://localhost)만 기본 허용. 다른 곳은 https 이고
  REBAL_API_URL_ALLOW_REMOTE=1 일 때만 (토큰을 엉뚱한 곳에 보내지 않게). 아니면 도구가 BadApiUrl 오류 — 토큰을 보내기 전에.
- run_id 는 서버와 같은 형식(20261210_FUND-B_01)만 받는다. 아니면 BadRunId (주소에 넣기 전에 막음).
- 토큰은 필수다. 웹 화면의 '내 에이전트 토큰'에서 발급한다 → 책임자가 발급한 본인으로 기록되어,
  그 사람은 이 에이전트가 만든 초안을 결재할 수 없다 (4-eyes). 토큰 없는 기본 에이전트 모드는 없앴다.
- 단계 순서는 서버(워커)가 정한다. compute_rebalance / fetch_disclosures 가 실행을 요청하고 끝날 때까지 기다리면,
  서버가 한도 점검 → 검증 → 주문지 → 메일 초안(공시: 분류 → 브리핑)까지 이미 순서대로 실행해 둔다.
  check_compliance 같은 나머지 도구는 **다시 실행하지 않고** 서버가 기록한 그 단계 결과를 돌려준다.
  그래서 에이전트가 단계를 건너뛰거나 순서를 바꿔도 결과가 달라지지 않는다.

의도적으로 없는 도구: approve. 승인은 로그인한 승인자가 웹 화면에서 한다. 이 토큰으로 결재 주소를 불러도 서버가 403 으로 거절하고 기록한다.
"""

from __future__ import annotations

import os
import re
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from mcp.server.mcpserver import MCPServer

from .client import ApiClient, ApiError

INSTRUCTIONS = """운용사 업무 도구: 리밸런싱 주문(가상 데이터), 관심 종목 공시 모니터링(실제 DART).
- 도구가 돌려준 숫자만 인용하고, 직접 계산·반올림·합산하지 말 것.
- 업무 데이터는 run_id로 연결된다. 주문·공시 내용을 다음 도구에 직접 넘기지 말 것.
- refused=true 응답(한도 위반·검증 실패)은 우회하지 말고 사유를 그대로 보고할 것. 목표 비중이나 설정을 고쳐 다시 돌리지 말 것.
- 승인·발송은 사람의 일이다. 승인 도구는 없다."""

mcp = MCPServer(name="rebal", instructions=INSTRUCTIONS)

DEFAULT_API_URL = "http://127.0.0.1:8765"
WAIT_TIMEOUT = 180.0  # 실행 요청 뒤 run 이 끝나기를 기다리는 최대 시간(초)
POLL_SECONDS = 1.0  # 기다리는 동안 상태를 다시 묻는 간격(초)
POLL_HOOK: Callable[[], None] | None = None  # 기다리는 동안 매번 부르는 함수 (테스트: lambda: worker.run_once())
ACTIVE = ("queued", "running")
RUN_ID_RE = re.compile(r"^\d{8}_[A-Z0-9-]+_\d{2}$")  # rebal.core.runs.RUN_ID_RE 와 같은 형식 (import 하지 않고 맞춤)
LOCAL_HOSTS = ("127.0.0.1", "localhost")
_SETTING_KEYS = ("REBAL_AGENT_TOKEN", "REBAL_API_URL", "REBAL_API_URL_ALLOW_REMOTE")
NO_TOKEN = {"error": True, "type": "NoToken",
            "message": "웹 화면 '내 에이전트 토큰'에서 발급해 .env 의 REBAL_AGENT_TOKEN 에 넣으세요"}
SERVER_RAN = "서버(워커)가 단계를 순서대로 이미 실행했다. 이 도구는 다시 실행하지 않고 서버가 기록한 결과를 돌려준다."
APPROVE_NEXT = "승인자가 웹 화면에서 결재한다 (에이전트는 결재할 수 없음). 결재 뒤 내보내기 요청이 있으면 export_approved(run_id)."
DRAFT_NEXT = ("내부 검토용 초안. 웹에서 공시별 검토를 기록하세요. 공식 배포가 필요할 때만 결재 요청 "
              "(브리핑을 요청한 사람이 웹에서 올린다. 에이전트는 제출·결재할 수 없음).")

_client: ApiClient | None = None


def set_client(c: ApiClient | None) -> None:
    """쓸 API 클라이언트를 정한다 (테스트용). None 이면 다음 호출 때 환경 설정으로 다시 만든다."""
    global _client
    _client = c


def _root() -> Path:
    """.env 를 찾을 폴더: REBAL_HOME 이 있으면 그곳, 없으면 저장소 루트 (rebal.core.paths.root 와 같은 규칙)."""
    home = os.environ.get("REBAL_HOME")
    return Path(home) if home else Path(__file__).resolve().parent.parent


def settings() -> dict:
    """접속 설정. 프로세스 환경 변수가 먼저, 없으면 .env 에서 — .env 는 필요한 세 값만 골라 읽는다 (os.environ 에 올리지 않음)."""
    from dotenv import dotenv_values

    f = _root() / ".env"
    file_vals = dotenv_values(f) if f.is_file() else {}
    out = {k: (os.environ.get(k) or file_vals.get(k) or "").strip() for k in _SETTING_KEYS}
    out["REBAL_API_URL"] = out["REBAL_API_URL"] or DEFAULT_API_URL
    return out


def api_url_problem(url: str, allow_remote: bool) -> str | None:
    """접속 주소가 허용되지 않으면 그 이유, 괜찮으면 None."""
    try:
        u = urlsplit(url)
        host = u.hostname
    except ValueError:
        return f"주소 형식이 올바르지 않습니다: {safe_url(url)}"
    if u.scheme not in ("http", "https") or not host:
        return f"http(s) 주소여야 합니다: {safe_url(url)}"
    if u.username or u.password:
        return "주소에 계정 정보(user:pass@)를 넣지 마세요"
    if host in LOCAL_HOSTS:
        return None
    if u.scheme == "https" and allow_remote:
        return None
    return (f"이 컴퓨터가 아닌 주소({safe_url(url)})는 https 이고 REBAL_API_URL_ALLOW_REMOTE=1 일 때만 씁니다 "
            "(토큰을 엉뚱한 곳에 보내지 않게)")


def safe_url(url: str) -> str:
    """기록·오류 메시지에 쓸 주소: scheme://host[:port] 만 (계정 정보·경로·쿼리는 뺀다)."""
    try:
        u = urlsplit(url)
        port = f":{u.port}" if u.port else ""
        return f"{u.scheme}://{u.hostname}{port}" if u.hostname else "(형식 오류)"
    except ValueError:
        return "(형식 오류)"


class _BadUrl(Exception):
    pass


class _BadRunId(Exception):
    pass


def _get_client() -> ApiClient | None:
    """설정으로 클라이언트를 만든다. 토큰이 없으면 None, 주소가 허용되지 않으면 _BadUrl (토큰은 아직 안 보냄)."""
    global _client
    if _client is None:
        cfg = settings()
        if not cfg["REBAL_AGENT_TOKEN"]:
            return None
        problem = api_url_problem(cfg["REBAL_API_URL"], cfg["REBAL_API_URL_ALLOW_REMOTE"] == "1")
        if problem:
            raise _BadUrl(problem)
        _client = ApiClient(cfg["REBAL_API_URL"], cfg["REBAL_AGENT_TOKEN"])
    return _client


def _rid(run_id: str) -> str:
    """run_id 형식 검사 → 주소에 넣을 수 있게 인코딩한 값."""
    if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
        raise _BadRunId(run_id)
    return quote(run_id, safe="")


class _Timeout(Exception):
    def __init__(self, run_id: str, status: str | None):
        self.run_id, self.status = run_id, status


def _safe(fn: Callable[[ApiClient], dict]) -> dict:
    try:
        c = _get_client()
    except _BadUrl as e:
        return {"error": True, "type": "BadApiUrl", "message": str(e)}
    if c is None:
        return dict(NO_TOKEN)
    try:
        return fn(c)
    except ApiError as e:
        p = e.problem
        return {"error": True, "status": e.status, "type": p.get("type") or "about:blank",
                "message": p.get("detail") or p.get("title") or str(e)}
    except _BadRunId as e:
        return {"error": True, "type": "BadRunId",
                "message": f"run_id 형식이 아닙니다: {str(e)[:80]!r} (예: 20261210_FUND-B_01)"}
    except _Timeout as e:
        return {"error": True, "type": "Timeout", "run_id": e.run_id, "run_status": e.status,
                "message": f"{int(WAIT_TIMEOUT)}초 안에 끝나지 않았습니다. 서버는 계속 실행 중일 수 있으니 "
                           "get_run_status(run_id)로 확인하세요. 웹 서버(워커)가 떠 있는지도 확인하세요."}
    except httpx.HTTPError as e:
        return {"error": True, "type": "ConnectionError",
                "message": f"API 서버에 연결할 수 없습니다 ({c.base_url}). 웹 서버를 켜세요: "
                           f"uv run python -m rebal.web ({type(e).__name__})"}


# ---------------- 공통 도우미 ----------------

def _wait(c: ApiClient, run_id: str) -> dict:
    """run 이 끝날 때까지(상태가 queued/running 이 아닐 때까지) 기다렸다가 상세를 돌려준다."""
    deadline = time.monotonic() + WAIT_TIMEOUT
    while True:
        d = c.get(f"/runs/{_rid(run_id)}")
        if d["status"] not in ACTIVE:
            return d
        if time.monotonic() >= deadline:
            raise _Timeout(run_id, d["status"])
        if POLL_HOOK is not None:
            POLL_HOOK()
        if POLL_SECONDS > 0:
            time.sleep(POLL_SECONDS)


def _request(c: ApiClient, body: dict) -> dict:
    """실행 요청 (같은 요청을 실수로 두 번 보내도 run 하나: Idempotency-Key) → 끝날 때까지 기다린 상세."""
    acc = c.post("/runs", body, headers={"Idempotency-Key": str(uuid.uuid4())})
    return _wait(c, acc["run_id"])


def _step(d: dict, name: str) -> dict | None:
    return next((s for s in d["steps"] if s["step"] == name), None)


def _artifact_url(c: ApiClient, d: dict, name: str) -> str | None:
    a = next((a for a in d.get("artifacts") or [] if a["name"] == name), None)
    return c.base_url + a["url"] if a else None


def _stopped_at(d: dict) -> dict | None:
    """멈춘 단계 (refused / failed) 가 있으면 그 단계."""
    return next((s for s in d["steps"] if s["status"] in ("refused", "failed")), None)


def _step_result(c: ApiClient, run_id: str, name: str, next_ok: str) -> tuple[dict, dict]:
    """서버가 기록한 단계 결과 → 도구 응답. (응답, run 상세)."""
    d = _wait(c, run_id)
    s = _step(d, name)
    if s is None:
        return {"error": True, "type": "WrongKind", "run_id": run_id,
                "message": f"이 run({d['kind']})에는 {name} 단계가 없습니다"}, d
    out = {"run_id": run_id, "step": name, "step_status": s["status"], "run_status": d["status"],
           **(s["result"] if isinstance(s["result"], dict) else {}), "executed_by": "server", "note": SERVER_RAN}
    if s["status"] in ("refused", "failed"):
        out.update(refused=True, reason=s["error"],
                   next="중단: 사유를 그대로 담당자에게 보고할 것 (설정·데이터를 고쳐 다시 돌리지 말 것)")
    elif s["status"] == "skipped":
        stop = _stopped_at(d)
        reason = f"앞 단계({stop['step']})에서 멈춤: {stop['error']}" if stop else "앞 단계에서 끝남"
        out.update(refused=True, skipped=True, reason=reason, next="중단: 앞 단계의 사유를 보고할 것")
    elif s["status"] != "done":
        out.update(refused=True, reason=f"단계가 끝나지 않음 ({s['status']})", next="get_run_status(run_id)로 확인")
    else:
        out["next"] = next_ok
    return out, d


# ---------------- 기능 1: 리밸런싱 ----------------

@mcp.tool()
def read_portfolio(fund_id: str = "all", asof: str | None = None) -> dict:
    """펀드의 보유·현금·NAV와 목표 비중 대비 이탈(drift) 종목을 요약한다. fund_id는 FUND-A 같은 코드 또는 all. asof는 YYYY-MM-DD (생략 시 시연 기준일)."""
    return _safe(lambda c: c.get("/funds", fund_id=fund_id or "all", asof=asof))


@mcp.tool()
def compute_rebalance(fund_id: str, asof: str | None = None) -> dict:
    """리밸런싱 실행을 서버에 요청하고 끝날 때까지 기다린다. 서버가 계산 → 한도 점검 → 검증 → 주문지 → 메일 초안을 순서대로 실행한다. 응답: run_id, 계산 결과(주문 요약), run 상태. 이후 도구는 이 run_id를 쓴다."""
    def go(c: ApiClient) -> dict:
        body = {"kind": "rebalancing", "fund_id": fund_id, **({"asof": asof} if asof else {})}
        d = _request(c, body)
        out, _ = _step_result(c, d["run_id"], "computed", "check_compliance(run_id)")
        out["orders"] = (d.get("rebalancing") or {}).get("orders") or []
        out["pipeline"] = {s["step"]: s["status"] for s in d["steps"]}
        return out
    return _safe(go)


def _check(c: ApiClient, run_id: str, name: str, detail_key: str, next_ok: str) -> dict:
    out, d = _step_result(c, run_id, name, next_ok)
    full = ((d.get("rebalancing") or {}).get(detail_key)) or {}
    if "results" in full:  # 규칙별 상세 (위반 시 종목·실제값·한도)
        out["results"] = full["results"]
    if "metrics" in full and "metrics" not in out:
        out["metrics"] = full["metrics"]
    return out


@mcp.tool()
def check_compliance(run_id: str) -> dict:
    """한도 점검(C1 단일종목 비중, C2 회전율, C3 매매금지 종목) 결과. 서버가 이미 실행한 결과를 돌려준다."""
    return _safe(lambda c: _check(c, run_id, "compliance", "compliance", "validate_orders(run_id)"))


@mcp.tool()
def validate_orders(run_id: str) -> dict:
    """주문 검증 V1~V6(보유 초과 매도, 수량 단위, 결제일 현금, 금액 재계산, NAV 보존, 이탈 방향)과 효과 지표. 서버가 이미 실행한 결과를 돌려준다."""
    return _safe(lambda c: _check(c, run_id, "validation", "validation", "write_order_sheet(run_id)"))


@mcp.tool()
def write_order_sheet(run_id: str) -> dict:
    """주문지 xlsx 결과 (한도·검증을 모두 통과했을 때만 서버가 만든다). 실패면 refused와 사유."""
    def go(c: ApiClient) -> dict:
        out, d = _step_result(c, run_id, "order_sheet", "draft_order_email(run_id)")
        if not out.get("refused"):
            out["path"] = _artifact_url(c, d, "order_sheet.xlsx")
        return out
    return _safe(go)


@mcp.tool()
def draft_order_email(run_id: str) -> dict:
    """증권사 주문 메일 초안(.eml, 주문지 첨부) 결과. 서버가 승인 상태를 pending_review로 둔다. 발송하지 않는다."""
    def go(c: ApiClient) -> dict:
        out, d = _step_result(c, run_id, "email_draft", APPROVE_NEXT)
        if not out.get("refused"):
            out["path"] = _artifact_url(c, d, "order_email.eml")
            doc = d.get("document") or {}
            out["subject"] = doc.get("title")
            out["status"] = (d.get("approval") or {}).get("status")
        return out
    return _safe(go)


# ---------------- 기능 2: 공시 모니터링 ----------------

@mcp.tool()
def fetch_disclosures(date: str | None = None, lookback_days: int = 1) -> dict:
    """관심 종목 DART 공시 브리핑 실행을 서버에 요청하고 끝날 때까지 기다린다. 서버가 수집 → 분류·수치 추출 → 브리핑 초안을 순서대로 실행한다. date는 YYYY-MM-DD(생략 시 오늘), lookback_days일 전부터. 이미 브리핑한 공시는 제외한다. 응답: run_id와 수집 결과."""
    def go(c: ApiClient) -> dict:
        body = {"kind": "disclosure", "lookback_days": lookback_days, **({"asof": date} if date else {})}
        d = _request(c, body)
        out, _ = _step_result(c, d["run_id"], "fetched", "analyze_disclosures(run_id)")
        if out.get("n_new") == 0:
            out["next"] = "새 공시 없음: 보고하고 멈출 것"
        out["pipeline"] = {s["step"]: s["status"] for s in d["steps"]}
        return out
    return _safe(go)


@mcp.tool()
def analyze_disclosures(run_id: str) -> dict:
    """공시 분류(규칙, 미분류만 LLM 라벨)와 중요 공시의 핵심 수치(희석률 등) 결과. 서버가 이미 실행한 결과를 돌려준다."""
    return _safe(lambda c: _step_result(c, run_id, "analyzed", "draft_briefing(run_id)")[0])


@mcp.tool()
def draft_briefing(run_id: str) -> dict:
    """내부 검토용 브리핑 결과. 공시별 검토는 웹에서, 공식 배포 결재는 필요할 때만 요청한다."""
    def go(c: ApiClient) -> dict:
        out, d = _step_result(c, run_id, "briefing_draft", DRAFT_NEXT)
        if not out.get("refused"):
            out["path"] = _artifact_url(c, d, "briefing.md")
            out["status"] = (d.get("approval") or {}).get("status")
        return out
    return _safe(go)


# ---------------- 공통 ----------------

@mcp.tool()
def get_run_status(run_id: str) -> dict:
    """run의 단계별 진행 상태와 승인 상태를 돌려준다."""
    def go(c: ApiClient) -> dict:
        d = c.get(f"/runs/{_rid(run_id)}")
        appr = d.get("approval") or {}
        job = d.get("job") or {}
        out = {"run_id": run_id, "kind": d["kind"], "asof": d["run"]["asof"], "status": d["status"],
               "steps": [{"step": s["step"], "status": s["status"], "error": s["error"]} for s in d["steps"]],
               "approval_status": appr.get("status") or "no_draft", "reviewer": appr.get("reviewer"),
               "job": {"status": job.get("status"), "attempts": job.get("attempts"), "error": job.get("error")},
               "files": [a["name"] for a in d.get("artifacts") or []]}
        if d["status"] == "pending_review":
            out["next"] = APPROVE_NEXT
        elif d["status"] == "draft":
            out["next"] = DRAFT_NEXT
        elif d["status"] in ACTIVE:
            out["next"] = "서버가 실행 중: 잠시 뒤 다시 확인"
        return out
    return _safe(go)


@mcp.tool()
def export_approved(run_id: str) -> dict:
    """사람이 승인한 초안만, 승인 후 파일이 바뀌지 않았을 때 outbox/로 복사한다. 실제 발송은 하지 않는다."""
    return _safe(lambda c: c.post(f"/runs/{_rid(run_id)}/export"))


@mcp.tool()
def get_audit_log(asof: str | None = None) -> dict:
    """해당 기준일의 도구 호출 기록(누가, 언제, 무엇을, 결과)을 돌려준다 (최근 것부터, 최대 100건)."""
    def go(c: ApiClient) -> dict:
        r = c.get("/audit", date=asof)
        records = r.get("records") or []
        return {"date": r.get("date"), "days": r.get("days"), "n": len(records), "records": records[:100]}
    return _safe(go)


def startup_line() -> str:
    """시작할 때 stderr 에 찍는 한 줄: 접속 주소(scheme://host:port)와 준비 상태. 토큰은 절대 넣지 않는다."""
    cfg = settings()
    problem = api_url_problem(cfg["REBAL_API_URL"], cfg["REBAL_API_URL_ALLOW_REMOTE"] == "1")
    return (f"rebal MCP: API {safe_url(cfg['REBAL_API_URL'])}"
            + (f" (사용 불가: {problem})" if problem else "")
            + ("" if cfg["REBAL_AGENT_TOKEN"] else " (토큰 없음: REBAL_AGENT_TOKEN)"))


def main() -> None:
    print(startup_line(), file=sys.stderr, flush=True)  # stdout 은 MCP 통신용이라 stderr 로
    mcp.run("stdio")


if __name__ == "__main__":
    main()
