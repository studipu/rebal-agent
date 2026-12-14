"""오류 응답 형식 하나로: problem+json (RFC 9457).

    HTTP/1.1 409 Conflict
    Content-Type: application/problem+json
    {"type": "/problems/four-eyes", "title": "업무 규칙상 할 수 없습니다", "status": 409,
     "detail": "이 문서의 작성·수정에 참여한 사람은 결재할 수 없습니다 (4-eyes 원칙)."}

- type   : 오류 종류 (화면이 종류별로 다르게 보여 줄 때 쓰는 이름). 종류가 따로 없으면 /problems/<상태 이름>
- title  : 상태별 짧은 제목, detail: 이번 일에 대한 설명 (사람이 읽는 문장)
- 401 로그인 필요, 403 권한 없음, 404 없음, 409 업무 규칙상 불가(4-eyes·이미 결정됨·결재 대상 아님·한도 위반),
  422 입력값 오류, 500 서버 오류(내부 정보는 숨기고 서버 기록에만), 502 외부 서비스(DART) 오류.

이 형식은 /api/v1 아래에만 적용한다. 옛 /api 는 화면을 옮기는 동안 예전 모양({"detail": ...}) 그대로 둔다.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("rebal.api")
PROBLEM = "application/problem+json"
V1 = "/api/v1"

TITLES = {400: "잘못된 요청", 401: "로그인이 필요합니다", 403: "권한이 없습니다", 404: "찾을 수 없습니다",
          405: "허용되지 않는 방법", 409: "업무 규칙상 할 수 없습니다", 422: "입력값을 확인하세요",
          500: "서버에서 처리하지 못했습니다", 502: "외부 서비스 오류"}
SLUGS = {400: "bad-request", 401: "unauthorized", 403: "forbidden", 404: "not-found", 405: "method-not-allowed",
         409: "conflict", 422: "invalid-input", 500: "server-error", 502: "upstream-error"}


class Problem(HTTPException):
    """problem+json 으로 내보낼 오류. code 를 주면 type 이 /problems/<code> 가 된다 (예: four-eyes)."""

    def __init__(self, status: int, detail: str, code: str | None = None, **extra):
        super().__init__(status, detail)
        self.code = code
        self.extra = extra


def problem_response(status: int, detail: str, code: str | None = None, headers: dict | None = None,
                     **extra) -> JSONResponse:
    body = {"type": f"/problems/{code or SLUGS.get(status, 'error')}", "title": TITLES.get(status, "오류"),
            "status": status, "detail": detail, **extra}
    return JSONResponse(body, status_code=status, media_type=PROBLEM, headers=headers)


def install(app: FastAPI) -> None:
    """앱에 오류 처리기를 단다. /api/v1 요청만 problem+json, 나머지는 FastAPI 기본 모양."""

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if not request.url.path.startswith(V1):
            return await http_exception_handler(request, exc)
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return problem_response(exc.status_code, detail, getattr(exc, "code", None),
                                headers=getattr(exc, "headers", None), **getattr(exc, "extra", {}))

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError):
        if not request.url.path.startswith(V1):
            return await request_validation_exception_handler(request, exc)
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "")} for e in exc.errors()]
        msg = "; ".join(f"{'.'.join(str(x) for x in e['loc'][1:]) or '본문'}: {e['msg']}" for e in errors)
        return problem_response(422, msg or "입력값을 확인하세요", errors=errors)


def service_call(a, fn, *args, actor_kw: bool = True, **kwargs):
    """요청한 사람(또는 토큰의 서비스 계정)으로 업무 함수를 부르고, 업무 예외를 problem 오류로 바꾼다.

    a: deps.Auth. actor_kw=False 면 actor= 인자를 넘기지 않는다 (@audited 가 아닌 함수).
    권한 없음 403, 4-eyes·지금 상태에서 불가 409, 없는 run 404, 입력 오류 422, DART 오류 502,
    그 밖의 오류 500 (내부 정보는 화면에 내보내지 않고 서버 기록에만).
    """
    from ..auth import policy
    from ..auth.principal import acting_as
    from ..core import approval
    from ..disclosure.dart import DartError
    from ..jobs.service import RerunRefused
    from ..rebalancing.adapters.common import AdapterError

    try:
        with acting_as(a.principal):
            return fn(*args, **({"actor": a.actor} if actor_kw else {}), **kwargs)
    except policy.PermissionDenied as e:
        raise Problem(403, str(e), "forbidden") from e
    except policy.FourEyesViolation as e:
        raise Problem(409, str(e), "four-eyes") from e
    except approval.ApprovalError as e:
        raise Problem(409, str(e), "not-allowed-now") from e
    except FileNotFoundError as e:
        raise Problem(404, str(e)) from e
    except RerunRefused as e:  # ValueError 보다 먼저: 입력 오류(422)가 아니라 지금 상태에서 불가(409)
        raise Problem(409, str(e), "rerun-not-allowed", **({"existing_run_id": e.existing} if e.existing else {})) from e
    except (KeyError, ValueError, AdapterError) as e:
        raise Problem(422, str(e)) from e
    except DartError as e:  # 예상된 외부 오류 (DART 점검·한도 초과 등). 메시지에 키는 없다
        raise Problem(502, f"DART 오류: {e}") from e
    except Problem:
        raise
    except Exception as e:
        log.exception("처리 중 오류: %s", getattr(fn, "__name__", fn))
        raise Problem(500, "서버에서 처리하지 못했습니다. 잠시 뒤 다시 시도하고, 계속되면 서버 기록을 확인하세요.") from e
