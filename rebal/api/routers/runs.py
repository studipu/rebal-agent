"""/api/v1/runs — 실행 요청, 목록, 상세, 진행 알림(SSE), 산출 파일, 결재, 내보내기.

라우터는 얇게: 입력 확인 → 누구인지(deps) → 업무 함수 호출 → 응답 모양으로 바꾸기. 권한은 업무 함수가 검사한다.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse

from ...core import approval, paths, runs, tools
from ...db import repo
from ...disclosure import review as disclosure_review
from ...jobs import service as jobs
from .. import views
from ..deps import Auth, viewer, writer
from ..errors import Problem, service_call
from ..schemas.common import PROBLEM_RESPONSES
from ..schemas.runs import DecisionIn, DecisionOut, DisclosureReviewIn, ExportOut, RunAccepted, RunDetail, RunPage, RunRequest

router = APIRouter(prefix="/runs", tags=["runs"], responses=PROBLEM_RESPONSES)

# 진행 알림(SSE) 설정. 테스트가 바꿔 끼울 수 있게 모듈 변수로 둔다.
SSE_POLL_SECONDS = 0.5  # DB 를 다시 볼 간격
SSE_HEARTBEAT_SECONDS = 15.0  # 바뀐 게 없어도 이 간격으로 주석 한 줄 (중간 프록시가 연결을 끊지 않게)
SSE_MAX_SECONDS = 600.0  # 한 연결의 최대 길이. 넘으면 닫는다 → 브라우저(EventSource)가 알아서 다시 연결


def _exists_or_404(run_id: str) -> None:
    if not runs.RUN_ID_RE.match(run_id) or repo.run_status(run_id) is None:
        raise Problem(404, f"run 이 없습니다: {run_id}")


# ---------------- 실행 요청 ----------------

@router.post("", status_code=201, response_model=RunAccepted)
def request_run(req: RunRequest, response: Response, a: Auth = Depends(writer),
                idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128)):
    """실행 요청. 바로 201 로 끝나고, 단계는 워커가 요청자의 이름으로 실행한다.

    같은 사람이 같은 Idempotency-Key 로 다시 보내면 새 run 없이 처음 응답을 그대로 준다 (Idempotent-Replayed: true).
    키가 같은데 내용이 다르면 422.
    """
    if req.kind == "rebalancing":
        params = {"fund_id": req.fund_id, **({"asof": req.asof.isoformat()} if req.asof else {})}
    else:
        params = {"asof": req.asof.isoformat() if req.asof else None, "lookback_days": req.lookback_days,
                  "defer_review": req.defer_review is not False, "fund_id": req.fund_id}
    body, created = service_call(a, jobs.request_run, a.principal, req.kind, params, idempotency_key,
                                 actor=a.actor, actor_kw=False)
    if not created:
        response.headers["Idempotent-Replayed"] = "true"
    return body


@router.post("/{run_id}/rerun", status_code=201, response_model=RunAccepted)
def rerun(run_id: str, response: Response, a: Auth = Depends(writer),
          idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128)):
    """실패·멈춘 run 을 같은 입력으로 새 run 으로 다시 실행한다. 원 run 은 바꾸지 않는다.

    업무 규칙 거절·입력 문제·다시 시도 대기 중이거나 이미 다시 실행했으면 409 (이미 있으면 existing_run_id).
    권한은 실행 요청과 같다 (403). 같은 Idempotency-Key 로 다시 보내면 처음 응답 (Idempotent-Replayed: true).
    """
    _exists_or_404(run_id)
    body, created = service_call(a, jobs.rerun_run, a.principal, run_id, idempotency_key, actor=a.actor,
                                 actor_kw=False)
    if not created:
        response.headers["Idempotent-Replayed"] = "true"
    return body


# ---------------- 목록·상세 ----------------

def _encode_cursor(c: tuple[datetime, str]) -> str:
    return base64.urlsafe_b64encode(json.dumps([c[0].isoformat(), c[1]]).encode()).decode()


def _decode_cursor(s: str) -> tuple[datetime, str]:
    try:
        ts, rid = json.loads(base64.urlsafe_b64decode(s.encode()))
        return datetime.fromisoformat(ts), str(rid)
    except (ValueError, TypeError) as e:
        raise Problem(422, "cursor 값이 올바르지 않습니다. 앞 응답의 next_cursor 를 그대로 보내세요") from e


@router.get("", response_model=RunPage)
def list_runs(a: Auth = Depends(viewer), kind: str | None = None, status: str | None = None,
              cursor: str | None = None, limit: int = Query(50, ge=1, le=200)):
    """run 목록 (최신순). 다음 묶음은 응답의 next_cursor 를 cursor 로 보낸다 (더 없으면 null)."""
    if status and status not in repo.RUN_STATUSES:
        raise Problem(422, f"status 는 {', '.join(repo.RUN_STATUSES)} 중 하나")
    items, nxt = repo.list_runs_page(kind, status, _decode_cursor(cursor) if cursor else None, limit)
    return {"items": views.with_tz([views.run_item(a.principal, m) for m in items]),
            "next_cursor": _encode_cursor(nxt) if nxt else None}


@router.get("/{run_id}", response_model=RunDetail)
def run_detail(run_id: str, a: Auth = Depends(viewer)):
    _exists_or_404(run_id)
    return views.with_tz(views.run_detail(a.principal, run_id))


# ---------------- 진행 알림 (SSE) ----------------

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _snapshot(run_id: str) -> tuple[list[dict], str | None]:
    """단계 목록과 run 상태를 같은 시점에서 (한 세션) 읽는다. 따로 읽으면 그 사이에 상태가 바뀌어 섞일 수 있다."""
    steps, status = repo.run_progress(run_id)
    return views.with_tz([views.step_view(s) for s in steps]), status


def _step_changes(steps: list[dict], sent_steps: dict[str, dict]) -> list[str]:
    out = []
    for s in steps:
        if sent_steps.get(s["step"]) != s:
            sent_steps[s["step"]] = s
            out.append(_sse("step", s))
    return out


async def run_events(request: Request, run_id: str):
    """진행 알림 생성기. 처음에 지금 상태 전부(새로 고침 대응), 그다음엔 바뀐 것만, 끝나면 done 을 보내고 닫는다.

    DB 를 SSE_POLL_SECONDS 마다 다시 읽어 비교하는 단순한 방식이다 (워커가 다른 프로세스여도 동작).
    그래서 아주 빨리 끝나는 작업은 "실행 중"을 한 번도 못 볼 수 있다. 화면이 대기 → 실행 중 → 끝 순서를
    믿고 그릴 수 있게, 대기(queued)에서 곧바로 끝난 상태로 바뀌면 그 사이에 running 을 한 번 끼워 보낸다
    (끝난 작업은 반드시 실행을 거쳤으므로 사실과 다르지 않다).
    """
    sent_steps: dict[str, dict] = {}
    sent_status = None
    start = last_out = time.monotonic()
    yield "retry: 3000\n\n"  # 연결이 끊기면 3초 뒤 다시 연결하라고 브라우저에 알림
    while True:
        steps, status = await run_in_threadpool(_snapshot, run_id)
        out = _step_changes(steps, sent_steps)
        if status != sent_status:
            if sent_status == "queued" and status not in repo.ACTIVE_STATUSES:
                out.append(_sse("run", {"run_id": run_id, "status": "running"}))
            sent_status = status
            out.append(_sse("run", {"run_id": run_id, "status": status}))
        for chunk in out:
            yield chunk
        if out:
            last_out = time.monotonic()
        if status not in repo.ACTIVE_STATUSES:
            # 닫기 직전에 단계 목록을 한 번 더 읽어, 그 사이 바뀐 단계가 있으면 먼저 보낸다 (화면이 마지막 상태를 갖도록)
            latest, _ = await run_in_threadpool(_snapshot, run_id)
            for chunk in _step_changes(latest, sent_steps):
                yield chunk
            yield _sse("done", {"run_id": run_id, "status": status})
            return
        now = time.monotonic()
        if now - start > SSE_MAX_SECONDS or await request.is_disconnected():
            return
        if now - last_out > SSE_HEARTBEAT_SECONDS:
            last_out = now
            yield ": ping\n\n"
        await asyncio.sleep(SSE_POLL_SECONDS)


@router.get("/{run_id}/events", response_class=StreamingResponse,
            responses={200: {"content": {"text/event-stream": {}},
                             "description": "SSE. 이벤트: step(단계 객체), run({run_id, status}), done({run_id, status})"}})
async def events(request: Request, run_id: str, a: Auth = Depends(viewer)):
    await run_in_threadpool(_exists_or_404, run_id)
    return StreamingResponse(run_events(request, run_id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- 산출 파일 ----------------

@router.get("/{run_id}/artifacts/{name}", response_class=FileResponse,
            responses={200: {"content": {"application/octet-stream": {}}}})
def artifact(run_id: str, name: str, a: Auth = Depends(viewer)):
    """등록된 산출 파일만 내려준다. 등록 뒤 파일이 바뀌었으면(지문이 다르면) 409."""
    _exists_or_404(run_id)
    art = repo.get_artifact(run_id, name)
    if art is None:
        raise Problem(404, "내려받을 수 없는 파일입니다.")
    d = runs.run_dir(run_id).resolve()
    p = (paths.root() / art["path"]).resolve()
    if p.parent != d or not p.is_file():  # 등록된 경로라도 run 폴더 밖이면 주지 않는다
        raise Problem(404, "파일이 없습니다.")
    if paths.sha256_file(p) != art["sha256"]:
        raise Problem(409, "등록된 뒤 파일이 바뀌었습니다. 다시 만들어야 합니다.", "artifact-changed")
    return FileResponse(p, filename=f"{run_id}_{Path(name).name}")


# ---------------- 결재·내보내기 ----------------

@router.post("/{run_id}/approval", response_model=DecisionOut)
def decide(run_id: str, req: DecisionIn, a: Auth = Depends(writer)):
    """승인·반려. 승인 권한(approver)이 있는 사람만, 그리고 이 run 에 손대지 않은 사람만 (4-eyes → 409)."""
    _exists_or_404(run_id)
    data = service_call(a, approval.decide, run_id, req.decision, a.principal, req.comment,
                        channel="web" if a.via == "session" else "api", actor_kw=False)
    return views.with_tz({"run_id": run_id, "status": data["status"], "reviewer": data.get("reviewer"),
                          "decided_at": data.get("decided_at"), "comment": data.get("comment")})


@router.post("/{run_id}/export", response_model=ExportOut)
def export(run_id: str, a: Auth = Depends(writer)):
    """승인된 초안을 보관함(outbox)으로 내보낸다. 승인 전이거나 파일이 바뀌었으면 409."""
    _exists_or_404(run_id)
    r = service_call(a, tools.export_approved, run_id)
    if not r.get("exported"):
        raise Problem(409, r.get("reason") or "내보낼 수 없습니다.", "not-approved")
    return {"run_id": run_id, "exported": True, "file": Path(r["path"]).name, "reviewer": r.get("reviewer")}


@router.post("/{run_id}/submit-review", response_model=DecisionOut)
def submit_review(run_id: str, a: Auth = Depends(writer)):
    """작성자가 검토한 공시 초안을 결재 대기로 제출한다. 승인과는 별도 동작이다."""
    from ...disclosure.service import submit_briefing

    _exists_or_404(run_id)
    return service_call(a, submit_briefing, run_id)


@router.post("/{run_id}/disclosures/{rcept_no}/review", response_model=DecisionOut)
def review_disclosure(run_id: str, rcept_no: str, req: DisclosureReviewIn, a: Auth = Depends(writer)):
    """공시 하나의 내부 검토 상태를 기록한다. 기록을 남기는 요청이라 CSRF 토큰·Origin 확인(writer)을 거친다."""
    _exists_or_404(run_id)
    return service_call(a, disclosure_review.record, run_id, rcept_no=rcept_no, status=req.status, comment=req.comment)
