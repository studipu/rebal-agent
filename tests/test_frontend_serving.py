"""F5: React 화면(/app/) 서빙과 OpenAPI 문서 내보내기.

- frontend/dist 가 있으면 /app/ 아래로 정적 파일 + SPA fallback (파일이 아닌 경로는 index.html)
- 없으면 "빌드하세요" 안내 404. / 는 /app/ 으로 307 (F8: 예전 바닐라 화면 삭제). /api 는 그대로
- dist 밖의 파일은 경로 조작·심볼릭 링크로도 나가지 않는다. 숨김 파일도 안 낸다
- 보안 헤더(CSP: 같은 출처 스크립트·스타일만)
- scripts/export_openapi.py: 정렬된 JSON, --check 로 커밋된 파일과 비교
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BASE = "http://127.0.0.1:8765"
SECRET = "TOP-SECRET-OUTSIDE-DIST"


@pytest.fixture
def client(home):
    from rebal.web import app as webapp

    return TestClient(webapp.app, base_url=BASE)


@pytest.fixture
def dist(tmp_path, monkeypatch):
    """가짜 빌드 결과: dist/index.html, dist/assets/*. dist 밖에 비밀 파일, dist 안에 밖을 가리키는 링크·숨김 파일."""
    d = tmp_path / "site" / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text('<!doctype html><div id="root"></div><script type="module" src="/app/assets/main.js">'
                                  "</script>", encoding="utf-8")
    (d / "assets" / "main.js").write_text("console.log('app')", encoding="utf-8")
    (d / "assets" / "style.css").write_text("body{}", encoding="utf-8")
    (d / ".env").write_text(SECRET, encoding="utf-8")
    (tmp_path / "site" / "secret.txt").write_text(SECRET, encoding="utf-8")
    (d / "link.txt").symlink_to(tmp_path / "site" / "secret.txt")
    monkeypatch.setenv("REBAL_FRONTEND_DIST", str(d))
    return d


def test_app_not_built_shows_build_hint(client, monkeypatch, tmp_path):
    monkeypatch.setenv("REBAL_FRONTEND_DIST", str(tmp_path / "no-dist"))
    for path in ("/app/", "/app/runs/x"):
        r = client.get(path)
        assert r.status_code == 404 and "npm run build" in r.text
        assert "Content-Security-Policy" in r.headers
    # 빌드가 없어도 / 는 /app/ 으로 보내고, 따라가면 같은 안내 404 (F8)
    r = client.get("/")
    assert r.status_code == 404 and "npm run build" in r.text and str(r.url).endswith("/app/")
    assert client.get("/api/v1/auth/me").status_code == 401


def test_app_redirects_to_trailing_slash(client, dist):
    r = client.get("/app", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/app/"


def test_app_serves_index_assets_and_spa_fallback(client, dist):
    r = client.get("/app/")
    assert r.status_code == 200 and 'id="root"' in r.text and r.headers["cache-control"] == "no-cache"
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"

    js = client.get("/app/assets/main.js")
    assert js.status_code == 200 and js.text == "console.log('app')" and "javascript" in js.headers["content-type"]
    assert client.get("/app/assets/style.css").headers["content-type"].startswith("text/css")

    for spa_path in ("/app/runs", "/app/runs/20261210_FUND-B_01", "/app/tokens/"):
        r = client.get(spa_path)
        assert r.status_code == 200 and 'id="root"' in r.text, spa_path  # 화면 안 주소는 React 가 처리
    assert client.get("/app/assets/missing.js").status_code == 404  # 없는 파일은 index.html 로 덮지 않음


@pytest.mark.parametrize("path", [
    "/app/..%2fsecret.txt",
    "/app/%2e%2e/secret.txt",
    "/app/%2e%2e%2fsecret.txt",
    "/app/assets/..%2f..%2fsecret.txt",
    "/app/assets/%2e%2e/%2e%2e/secret.txt",
    "/app/..%5csecret.txt",
    "/app/link.txt",  # dist 안에 있지만 밖을 가리키는 링크
    "/app/.env",  # 숨김 파일
    "/app/%2Fetc%2Fpasswd",
])
def test_app_never_serves_files_outside_dist(client, dist, path):
    r = client.get(path)
    assert SECRET not in r.text, path
    assert "root:" not in r.text
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert 'id="root"' in r.text  # 최악이어도 index.html (fallback)


def test_api_paths_are_not_swallowed_by_app(client, dist):
    assert client.get("/api/v1/no-such").headers["content-type"].startswith("application/problem+json")
    assert client.get("/api/v1/openapi.json").status_code == 200


# ---------------- OpenAPI ----------------

def test_openapi_operation_ids_and_typed_responses(client):
    spec = client.get("/api/v1/openapi.json").json()
    ops = {o["operationId"]: (path, method, o) for path, p in spec["paths"].items() for method, o in p.items()}
    assert len(ops) == sum(len(p) for p in spec["paths"].values())  # 중복 없음
    for name in ("getMe", "listRuns", "getRun", "createRun", "listFunds", "getAudit", "listTokens", "createToken",
                 "revokeToken", "exportRun", "decideRun", "login", "logout", "streamRunEvents", "downloadArtifact"):
        assert name in ops, name
    for name in ("getMe", "listRuns", "getRun", "createRun", "listFunds", "getAudit", "listTokens", "createToken",
                 "exportRun", "decideRun"):
        path, method, o = ops[name]
        ok = next(v for k, v in o["responses"].items() if k.startswith("2"))
        schema = ok["content"]["application/json"]["schema"]
        assert "$ref" in schema or "$ref" in schema.get("items", {}), (name, schema)  # any 가 아님
    schemas = spec["components"]["schemas"]
    assert {"FundSummary", "AuditRecord", "ApprovalOut", "RunDetail"} <= set(schemas)
    assert schemas["RunDetail"]["properties"]["approval"]["anyOf"][0]["$ref"].endswith("/ApprovalOut")


def test_typed_models_keep_extra_fields(client):
    """응답 모델을 붙여도 JSON 모양은 그대로 (모델에 없는 칸도 내보낸다: 예 approved 의 verify)."""
    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.jobs import worker

    set_process_principal(None)

    def login(email):
        c = TestClient(client.app, base_url=BASE)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        c.headers["X-CSRF-Token"] = r.json()["csrf"]
        return c

    prep, appr = login("prep@test.local"), login("appr@test.local")
    rid = prep.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-B"}).json()["run_id"]
    while worker.run_once("t"):
        pass
    assert appr.post(f"/api/v1/runs/{rid}/approval", json={"decision": "approve"}).status_code == 200
    d = prep.get(f"/api/v1/runs/{rid}").json()
    assert d["approval"]["verify"]["status"] == "approved"  # ApprovalOut 에 없는 칸도 그대로
    assert {"by", "channel"} & set(d["approval"]["history"][-1])
    f = prep.get("/api/v1/funds").json()["funds"][0]
    assert {"fund_id", "nav_krw", "off_target"} <= set(f)
    rec = prep.get("/api/v1/audit", params={"date": "2026-12-10"}).json()["records"][0]
    assert {"ts", "tool", "actor", "user", "inputs", "result"} <= set(rec)


def test_export_openapi_writes_sorted_json_and_check(home, tmp_path, capsys):
    import export_openapi

    out = tmp_path / "api" / "openapi.json"
    assert export_openapi.main(["--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert text.endswith("}\n") and json.loads(text)["openapi"].startswith("3.")
    assert text == json.dumps(json.loads(text), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert export_openapi.main(["--out", str(out), "--check"]) == 0

    out.write_text(text.replace('"listRuns"', '"listRunsOld"'), encoding="utf-8")
    assert export_openapi.main(["--out", str(out), "--check"]) == 1
    assert "다름" in capsys.readouterr().err
    assert export_openapi.main(["--out", str(tmp_path / "none.json"), "--check"]) == 1


def test_export_openapi_does_not_open_db(tmp_path):
    """서버를 띄우지 않고, DB 도 열지 않는다. REBAL_HOME 이 없으면 임시 폴더를 쓴다 (실제 state/ 를 건드리지 않음)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = {k: v for k, v in os.environ.items() if not k.startswith("REBAL_")}
    out = tmp_path / "o.json"
    r = subprocess.run([sys.executable, str(root / "scripts" / "export_openapi.py"), "--out", str(out)],
                       env=env, capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    assert out.is_file() and "경로" in r.stdout


def test_committed_openapi_matches_code(home):
    """frontend/src/api/openapi.json 이 지금 코드와 같은가 (API 를 바꾸면 export_openapi.py 를 다시 돌릴 것)."""
    import export_openapi

    if not export_openapi.DEFAULT_OUT.is_file():
        pytest.skip("frontend/src/api/openapi.json 없음")
    assert export_openapi.main(["--check"]) == 0


# ---------------- 응답 모양: 문서에 적어도 JSON 은 그대로 ----------------

def test_optional_fields_are_not_added_as_null(client):
    """Loose 모델: '있을 때만 오는' 칸을 문서에 적어도, 원래 없던 칸이 null 로 새로 생기지 않는다."""
    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.jobs import worker

    set_process_principal(None)
    c = TestClient(client.app, base_url=BASE)
    c.headers["X-CSRF-Token"] = c.post("/api/v1/auth/login",
                                       json={"email": "prep@test.local", "password": PASSWORD}).json()["csrf"]
    ok = c.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-B"}).json()["run_id"]
    bad = c.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-C"}).json()["run_id"]
    while worker.run_once("t"):
        pass
    d = c.get(f"/api/v1/runs/{ok}").json()
    first = d["approval"]["history"][0]
    assert first["event"] == "draft_created" and not {"by", "by_id", "channel", "comment", "to", "reason"} & set(first)
    dm = d["draft_meta"]
    assert {"source", "rejections", "attempts", "number_check"} <= set(dm)
    assert not {"items", "n_llm", "n_template"} & set(dm)  # 브리핑용 칸이 null 로 생기지 않음
    assert isinstance(d["rebalancing"]["orders"][0]["quantity"], str)  # CSV 값 그대로 (문자열)
    m = d["rebalancing"]["validation"]["metrics"]
    assert set(m) == {"M1_off_target_before", "M1_off_target_after", "M2_abs_drift_sum_before",
                      "M2_abs_drift_sum_after", "M3_est_cost_krw"}
    assert all("severity" not in r for r in d["rebalancing"]["validation"]["results"])  # 검증 규칙엔 없음

    b = c.get(f"/api/v1/runs/{bad}").json()["rebalancing"]
    assert b["validation"] is None and b["compliance"]["passed"] is False
    c1 = next(r for r in b["compliance"]["results"] if r["rule"] == "C1")
    assert c1["severity"] and {"ticker", "value", "limit"} <= set(c1["details"][0])


def test_openapi_documents_detail_shapes(client):
    s = client.get("/api/v1/openapi.json").json()["components"]["schemas"]
    for name in ("OrderRow", "PositionAfterRow", "ComplianceOut", "ValidationOut", "ValidationMetrics", "RuleResult",
                 "AnalysisSummary", "DraftMeta", "ApprovalEventOut"):
        assert name in s, name
        assert s[name].get("additionalProperties") is True  # 모르는 칸도 받아들임
    assert {"by", "channel", "comment", "reason", "to"} <= set(s["ApprovalEventOut"]["properties"])
    assert s["ApprovalEventOut"]["required"] == ["at", "event"]


# ---------------- gzip: /app 에만, SSE 는 그대로 ----------------

def test_gzip_only_for_app_files(client, dist):
    big = "console.log('x');\n" * 200
    (dist / "assets" / "big.js").write_text(big, encoding="utf-8")
    r = client.get("/app/assets/big.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip" and r.text == big
    assert "accept-encoding" in r.headers.get("vary", "").lower()
    assert "Content-Security-Policy" in r.headers  # 압축해도 보안 헤더는 그대로
    # API 응답은 압축하지 않는다 (CSRF 토큰 등 비밀 + 사용자 입력 → BREACH 방지)
    from conftest import PASSWORD

    r = client.post("/api/v1/auth/login", json={"email": "prep@test.local", "password": PASSWORD},
                    headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "content-encoding" not in r.headers
    r = client.get("/api/v1/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert len(r.content) > 500 and "content-encoding" not in r.headers


def test_sse_is_not_compressed_and_streams(client, monkeypatch):
    """진행 알림(SSE)은 압축·버퍼링 없이 바로 흘러나온다 (작업이 끝나기 전에 첫 이벤트가 온다)."""
    from conftest import PASSWORD

    from rebal.api.routers import runs as runs_router
    from rebal.auth.principal import set_process_principal

    set_process_principal(None)
    monkeypatch.setattr(runs_router, "SSE_POLL_SECONDS", 0.05)
    monkeypatch.setattr(runs_router, "SSE_MAX_SECONDS", 0.5)
    c = TestClient(client.app, base_url=BASE)
    c.headers["X-CSRF-Token"] = c.post("/api/v1/auth/login",
                                       json={"email": "prep@test.local", "password": PASSWORD}).json()["csrf"]
    rid = c.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-B"}).json()["run_id"]
    with c.stream("GET", f"/api/v1/runs/{rid}/events", headers={"Accept-Encoding": "gzip"}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in r.headers
        seen = []
        for line in r.iter_lines():
            seen.append(line)
            if line.startswith("data:") and '"status": "queued"' in line:
                break  # 워커가 돌지 않았는데도 첫 상태가 도착했다 (버퍼링 없음)
    assert any(x.startswith("retry:") for x in seen) and any("event: run" == x for x in seen)


# ---------------- 캐시 금지: /api/v1 응답은 모두 no-store ----------------

def test_api_responses_are_no_store(client, monkeypatch):
    """비밀이 담긴 응답(토큰 원문, CSRF 토큰)을 포함해 /api/v1 응답은 브라우저·프록시가 저장하지 않는다.
    오류 응답·내려받기·SSE 도 마찬가지이고, 내려받기와 SSE 는 그대로 동작한다."""
    from conftest import PASSWORD

    from rebal.api.routers import runs as runs_router
    from rebal.auth.principal import set_process_principal
    from rebal.jobs import worker

    set_process_principal(None)
    c = TestClient(client.app, base_url=BASE)
    r = c.post("/api/v1/auth/login", json={"email": "prep@test.local", "password": PASSWORD})
    assert r.headers["cache-control"] == "no-store" and r.json()["csrf"]
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    assert c.get("/api/v1/auth/me").headers["cache-control"] == "no-store"

    t = c.post("/api/v1/tokens", json={"name": "캐시 시험"})
    assert t.status_code == 201 and t.headers["cache-control"] == "no-store" and "token" in t.json()
    assert c.get("/api/v1/tokens").headers["cache-control"] == "no-store"

    assert TestClient(client.app, base_url=BASE).get("/api/v1/runs").headers["cache-control"] == "no-store"  # 401
    assert c.get("/api/v1/no-such").headers["cache-control"] == "no-store"  # 404 problem

    rid = c.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-B"}).json()["run_id"]
    while worker.run_once("t"):
        pass
    f = c.get(f"/api/v1/runs/{rid}/artifacts/order_sheet.xlsx")
    assert f.status_code == 200 and f.content[:2] == b"PK" and f.headers["cache-control"] == "no-store"

    monkeypatch.setattr(runs_router, "SSE_POLL_SECONDS", 0.05)
    with c.stream("GET", f"/api/v1/runs/{rid}/events") as s:
        assert s.headers["cache-control"] == "no-store" and s.headers["content-type"].startswith("text/event-stream")
        assert len([h for h in s.headers.raw if h[0].lower() == b"cache-control"]) == 1  # 헤더가 겹치지 않음
        lines = list(s.iter_lines())
    assert "event: done" in lines


def test_screen_files_are_not_forced_no_store(client, dist):
    """화면 파일(/app/)은 그대로 (index.html 만 no-cache). no-store 는 API 에만."""
    assert client.get("/app/").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/app/assets/main.js").headers


# ---------------- F5 리뷰: 예전 run·숫자 표기 / F8: 첫 주소 / ----------------

def test_old_format_run_detail_is_200(client, home):
    """칸 일부가 없는 예전 형식 파일(F1 이전 run 등)이어도 상세가 응답 검증 500 없이 200 으로 그대로 나온다."""
    import json as _json

    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.core import runs
    from rebal.jobs import worker

    set_process_principal(None)
    c = TestClient(client.app, base_url=BASE)
    c.headers["X-CSRF-Token"] = c.post("/api/v1/auth/login",
                                       json={"email": "prep@test.local", "password": PASSWORD}).json()["csrf"]
    rid = c.post("/api/v1/runs", json={"kind": "rebalancing", "fund_id": "FUND-B"}).json()["run_id"]
    while worker.run_once("t"):
        pass
    d = runs.run_dir(rid)
    old = {
        "compliance.json": {"passed": True, "results": [{"rule": "C1", "passed": True}]},  # blocked_by·warnings 없음
        "validation.json": {"passed": True, "metrics": {"M2_abs_drift_sum_before": 1, "M3_est_cost_krw": 12.5}},
        "draft_meta.json": {"source": "template_fallback"},  # rejections·attempts 없음
    }
    for name, data in old.items():
        (d / name).write_text(_json.dumps(data), encoding="utf-8")
    (d / "orders.csv").write_text("ticker,side,quantity\nA005930,BUY,10\n", encoding="utf-8")  # 칸이 적은 예전 CSV
    r = c.get(f"/api/v1/runs/{rid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rebalancing"]["compliance"] == old["compliance.json"]  # 없는 칸이 null 로 생기지 않음
    assert body["rebalancing"]["validation"] == old["validation.json"]
    assert body["draft_meta"] == old["draft_meta.json"]
    assert body["rebalancing"]["orders"] == [{"ticker": "A005930", "side": "BUY", "quantity": "10"}]


def test_old_format_analysis_is_200(client, home):
    from conftest import PASSWORD

    from rebal.auth.principal import set_process_principal
    from rebal.core import runs

    set_process_principal(None)
    rid, d = runs.create(__import__("datetime").date(2026, 12, 7), "BRIEF", "disclosure", {})
    (d / "analysis.json").write_text('{"meta": {"range": "2026-12-04 ~ 2026-12-07"}, "counts": {"high": 1}}',
                                     encoding="utf-8")
    c = TestClient(client.app, base_url=BASE)
    c.post("/api/v1/auth/login", json={"email": "view@test.local", "password": PASSWORD})
    r = c.get(f"/api/v1/runs/{rid}")
    assert r.status_code == 200, r.text
    assert r.json()["disclosure"]["analysis"] == {"meta": {"range": "2026-12-04 ~ 2026-12-07"}, "counts": {"high": 1}}


def test_numbers_keep_int_or_float_as_given():
    """float 로 적은 칸에 정수가 와도 1.0 으로 바뀌지 않는다 (그리고 그 반대도)."""
    from rebal.api.schemas.misc import FundsOut
    from rebal.api.schemas.runs import ValidationMetrics

    m = ValidationMetrics.model_validate({"M2_abs_drift_sum_before": 1, "M2_abs_drift_sum_after": 0.25,
                                          "M3_est_cost_krw": 1200})
    assert m.model_dump(mode="json") == {"M2_abs_drift_sum_before": 1, "M2_abs_drift_sum_after": 0.25,
                                         "M3_est_cost_krw": 1200}
    f = FundsOut.model_validate({"asof": "2026-12-10", "drift_threshold": 0, "funds": [
        {"fund_id": "F", "asof": "2026-12-10", "nav_krw": 100, "cash_krw": 5, "cash_weight": 0, "n_positions": 1,
         "n_off_target": 1, "off_target": [{"ticker": "A", "name": "a", "weight": 1, "target_weight": 0.5,
                                            "drift": 0.5}]}]})
    out = _json_roundtrip(f.model_dump_json())
    assert out["drift_threshold"] == 0 and isinstance(out["drift_threshold"], int)
    fund = out["funds"][0]
    assert isinstance(fund["cash_weight"], int) and isinstance(fund["off_target"][0]["weight"], int)
    assert isinstance(fund["off_target"][0]["target_weight"], float)


def _json_roundtrip(text: str):
    return json.loads(text)


def test_root_redirects_to_app_with_security_headers(client, dist):
    """F8: 예전 화면을 지웠다. / 는 /app/ 으로 307 (308 은 브라우저가 오래 기억해서 쓰지 않음).
    리다이렉트 응답에도 /app 과 같은 보안 헤더(CSP frame-ancestors 'none'·X-Frame-Options 등)를 붙인다."""
    from rebal.web.app import APP_SECURITY_HEADERS

    for method in ("get", "head"):
        r = getattr(client, method)("/", follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == "/app/", method
        for k, v in APP_SECURITY_HEADERS.items():
            assert r.headers[k] == v, (method, k)
    r = client.get("/")  # 따라가면 React 화면
    assert r.status_code == 200 and 'id="root"' in r.text
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "x-frame-options" not in client.get("/api/v1/auth/me").headers  # API 는 그대로


def test_legacy_static_files_are_gone(client):
    """예전 화면 파일 주소는 더 이상 없다 (404). 패키지에도 static/ 폴더가 없다."""
    from rebal.web import app as webapp

    for path in ("/static", "/static/app.js", "/static/index.html", "/static/app.css"):
        assert client.get(path).status_code == 404, path
    assert not (Path(webapp.__file__).parent / "static").exists()
    assert not any(r.path.startswith("/static") for r in webapp.app.routes if hasattr(r, "path"))