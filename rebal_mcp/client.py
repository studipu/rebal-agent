"""rebal API v1 클라이언트 (F4). MCP 서버는 이것만으로 서버와 이야기한다 — rebal.* (DB·업무 함수)를 직접 쓰지 않는다.

    c = ApiClient("http://127.0.0.1:8765", token)
    c.get("/runs/20261210_FUND-B_01")            # → dict (JSON)
    c.post("/runs", {"kind": "rebalancing", "fund_id": "FUND-B"}, headers={"Idempotency-Key": "…"})

- 경로는 /api/v1 아래 부분만 쓴다 ("/runs" → /api/v1/runs).
- 모든 요청에 `Authorization: Bearer <토큰>`. 토큰 요청은 쿠키가 아니라서 CSRF 대상이 아니다.
- 2xx 가 아니면 ApiError(status, problem). problem 은 서버의 problem+json 본문 ({type, title, status, detail}).
- http 를 주면 그 클라이언트로 보낸다 (테스트는 starlette TestClient 를 base_url="http://127.0.0.1:8765" 로 넘긴다.
  서버는 허용한 Host 만 받으므로 testserver 같은 기본 주소로는 400 이 난다).
"""

from __future__ import annotations

from typing import Any

import httpx

PREFIX = "/api/v1"
TIMEOUT = 30.0


class ApiError(Exception):
    """API 가 2xx 가 아닌 응답을 줬다. status: HTTP 상태, problem: problem+json 본문 (없으면 detail 만 채움)."""

    def __init__(self, status: int, problem: dict):
        self.status = status
        self.problem = problem
        super().__init__(f"{status} {problem.get('detail') or problem.get('title') or ''}".strip())


class ApiClient:
    def __init__(self, base_url: str, token: str, http: httpx.Client | None = None):
        if not token or not str(token).strip():
            raise ValueError("API 토큰이 비어 있습니다 (REBAL_AGENT_TOKEN)")
        self.base_url = base_url.rstrip("/")
        self._http = http if http is not None else httpx.Client(base_url=self.base_url, timeout=TIMEOUT)
        self._auth = {"Authorization": f"Bearer {str(token).strip()}"}

    def __repr__(self) -> str:  # 토큰이 기록·오류 메시지에 찍히지 않게
        return f"ApiClient({self.base_url!r})"

    def _send(self, method: str, path: str, *, params: dict | None = None, json: Any = None,
              headers: dict | None = None) -> Any:
        r = self._http.request(method, PREFIX + path, params=params, json=json,
                               headers={**self._auth, **(headers or {})})
        if r.status_code >= 400:
            try:
                problem = r.json()
                if not isinstance(problem, dict):
                    raise ValueError
            except ValueError:
                problem = {"status": r.status_code, "detail": r.text[:500]}
            raise ApiError(r.status_code, problem)
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    def get(self, path: str, **params) -> Any:
        return self._send("GET", path, params={k: v for k, v in params.items() if v is not None} or None)

    def post(self, path: str, json: Any = None, headers: dict | None = None) -> Any:
        return self._send("POST", path, json=json if json is not None else {}, headers=headers)
