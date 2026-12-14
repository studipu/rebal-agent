# 풀스택 전환 설계 (v1, 2026-12-07)

> 목적: 지금의 "로컬 도구"를 **실제 서비스 구조의 풀스택 앱**으로 바꾼다. 포트폴리오에서 보여 줄 것은 화면이 아니라 구조다.
> 결정한 구성: **React + TypeScript** / **FastAPI + PostgreSQL** / **Docker Compose** / **GitHub Actions CI**. 클라우드 공개 배포는 범위 밖(나중에 따로 결정).
> 진행 기록은 `docs/DEVLOG.md` 17단계부터 쌓는다.

---

## 1. 무엇이 바뀌고 무엇이 그대로인가

| 그대로 | 바뀜 |
|---|---|
| 업무 로직: 주문 계산, 한도·검증, DART 수집·분류·추출, 문장 검사 루프 (`rebal/rebalancing`, `rebal/disclosure`, `rebal/core/drafts.py`) | 상태 저장: run 폴더의 json → **PostgreSQL** |
| 설정 파일(`config/*.yaml`), 가상 데이터, 산출 파일(xlsx·eml·md) | 승인: 이름을 아무나 입력 → **로그인한 사용자 + 역할 + 4-eyes**를 서버가 강제 |
| 기존 테스트 94개의 의미 (전환 중에도 계속 통과) | 파이프라인: 브라우저가 단계를 순서대로 호출 → **서버의 작업(Job) 워커**가 실행 |
| | 에이전트 차단: hook 문자열 검사 → **권한 없는 서비스 계정** (hook 은 보조로 남김) |
| | MCP 서버: 함수 직접 호출 → **API 클라이언트** (사람과 같은 길, 같은 권한 검사) |
| | 화면: 바닐라 JS → **React + TypeScript** (결재 데스크 디자인은 그대로 옮김) |

핵심 이야기 한 줄: **"에이전트가 할 수 없는 일을 프롬프트나 hook 이 아니라 서버 권한으로 막는다."**

---

## 2. 전체 구조

```
                        ┌──────────────── docker compose ────────────────┐
 브라우저 ──HTTPS(로컬)──▶ web (nginx: React 빌드 결과 + /api 프록시)       │
                        │        │                                       │
 Claude Code ── MCP ────┼──▶ api (FastAPI) ──── PostgreSQL (db)          │
   (서비스 계정 토큰)     │        │  ▲              ▲                     │
 CLI / 예약 실행 ────────┼────────┘  │              │                     │
                        │     worker (작업 실행 + 매일 07:30 브리핑 예약)  │
                        │        │                                       │
                        │   files 볼륨: 산출 파일 (xlsx·eml·md, sha256 참조) │
                        └────────────────────────────────────────────────┘
                                 │ 외부
                         DART OpenAPI, Claude API
```

### 저장소 구조 (모노레포)

```
fund_rebalancing/
├── rebal/                  파이썬 (기존 패키지 유지)
│   ├── core/  rebalancing/  disclosure/   ← 업무 로직 (유지)
│   ├── db/                 SQLAlchemy 모델, 세션, 저장소(repository)
│   ├── api/                FastAPI 앱: routers/, schemas/, deps.py(인증·권한)
│   ├── auth/               비밀번호 해시, 세션, 토큰, 역할·정책
│   └── jobs/               작업 큐(DB 기반), 워커, 예약
├── migrations/             Alembic
├── rebal_mcp/              MCP 서버 → API 클라이언트로 변경
├── frontend/               Vite + React + TS
├── docker/                 Dockerfile.api, Dockerfile.web, nginx.conf
├── docker-compose.yml
└── .github/workflows/ci.yml
```

`rebal/web/` 의 예전 바닐라 화면은 React 화면이 같은 기능을 갖춘 뒤 F8 에서 삭제했다 (`/` 는 `/app/` 으로 307).

### 계층 규칙

```
routers (HTTP 입출력만) → services (업무 규칙·권한 정책) → repositories (DB) / clients (DART·Claude)
```
- 라우터는 얇게: 요청 검증, 인증된 사용자 주입, 서비스 호출, 응답 변환.
- **권한 판단은 서비스 계층**에 둔다. 그래야 API·MCP·CLI·워커 어디로 들어와도 같은 규칙이 적용된다.
- 업무 로직(계산·검증)은 DB를 모른다. 지금처럼 순수 함수로 남겨 테스트가 빠르다.

---

## 3. 데이터 모델 (PostgreSQL)

```
users ─┬─< runs ──< run_steps
       │     ├──< artifacts
       │     ├──1 approvals ──< approval_events
       │     └──< disclosure_seen
       └─< audit_events   (모든 행위, 추가만)
api_tokens >── users (서비스 계정)
jobs (작업 큐)
```

| 테이블 | 주요 컬럼 | 비고 |
|---|---|---|
| `users` | id, email, name, role, password_hash, is_service, active | 역할: `viewer` / `preparer` / `approver` / `admin`, 서비스 계정은 `agent` |
| `api_tokens` | id, user_id, token_hash, name, last_used_at, revoked_at | MCP·예약 실행용. 원문은 발급 때 한 번만 보여 주고 해시만 저장 |
| `runs` | run_id(PK, 기존 형식 유지), kind, asof, subject(펀드/BRIEF), status, created_by, created_at, code_version, config_snapshot(jsonb), input_hashes(jsonb) | 기존 `run.json` 내용 |
| `run_steps` | run_id, step, seq, status(pending/running/done/refused/failed), started_at, finished_at, result(jsonb), error | 진행 표시와 재시도 단위 |
| `artifacts` | run_id, name, path, sha256, size, created_at | 파일은 볼륨에, DB에는 위치와 지문 |
| `approvals` | run_id(PK), status, requested_by, decided_by, decided_at, comment, file_hashes(jsonb), export_file | 기존 `approval.json` |
| `approval_events` | id, run_id, event, actor_id, channel(web/cli/api), at, detail(jsonb) | 결재 기록 |
| `audit_events` | id, ts, actor_id, actor_kind(human/agent/scheduler), action, run_id, inputs(jsonb), result(jsonb) | **추가만 허용** (DB 권한으로 UPDATE/DELETE 금지) |
| `disclosure_seen` | rcept_no(PK), run_id | 반려 시 다시 수집하는 규칙 유지 |
| `jobs` | id, run_id, kind, payload(jsonb), status, attempts, locked_by, locked_at, run_after, error | 작업 큐 |

- 스키마 변경은 **Alembic 마이그레이션**으로만.
- `run_id` 형식(`20261210_FUND-B_01`)은 그대로 둔다. 사람이 읽을 수 있는 ID가 업무에 유리하다.
- 파일 산출물은 지금처럼 `outputs/<날짜>/<run_id>/`에 쓰고 `artifacts`에 등록한다. 승인 지문은 이 표의 sha256과 비교한다.

---

## 4. 인증과 권한 (이 전환의 핵심)

### 4-1. 누가 어떻게 로그인하나

| 주체 | 방식 | 이유 |
|---|---|---|
| 사람 (브라우저) | 이메일·비밀번호 → **세션 쿠키** (HttpOnly, SameSite=Lax) + CSRF 토큰 | 브라우저에서 가장 안전한 기본값. 토큰을 JS에 두지 않음 |
| 에이전트 (MCP) | **API 토큰** (Bearer), 서비스 계정 `agent` | 사람 계정을 빌려 쓰지 않음. 언제든 폐기 가능 |
| 예약 실행 (worker) | 서비스 계정 `scheduler` | 기록에 "누가"가 남도록 |

- 비밀번호는 argon2 해시. 시연용 계정은 가상 인물로 시드한다 (실제 사람 이름 금지).
- 회사 SSO 연동은 범위 밖. 구조는 나중에 OIDC로 바꿀 수 있게 `auth/` 안에 가둔다.

### 4-2. 역할과 할 수 있는 일

| 행위 | viewer | preparer | approver | agent (서비스) | scheduler |
|---|---|---|---|---|---|
| 조회 (run, 문서, 기록) | ✓ | ✓ | ✓ | ✓ | ✓ |
| 리밸런싱·브리핑 실행 (초안 생성) | | ✓ | ✓ | ✓ | 브리핑만 (`run:disclosure`) |
| **승인·반려** | | | ✓ | **✗** | ✗ |
| 승인본 내보내기 | | ✓ | ✓ | ✓ (승인된 것만) | |
| 사용자·토큰 관리 | admin | | | | |

- 원본 규칙은 `rebal/auth/policy.py` 의 `PERMISSIONS` 표다. 이 표와 코드가 다르면 코드가 맞고 문서를 고친다.
- 실행 권한은 F3 에서 작업 종류별로 나눴다: `run:rebalancing`, `run:disclosure`. scheduler 는 `run:disclosure` 만 가진다. 화면 호환을 위해 둘 중 하나라도 있으면 묶음 이름 `run` 도 준다.

### 4-3. 서버가 강제하는 결재 규칙

1. **서비스 계정은 결재할 수 없다.** 요청이 어디서 오든 서비스 계층에서 거절하고 `audit_events`에 거절을 남긴다.
2. **4-eyes**: 초안을 요청한 사람(`requested_by`)은 그 초안을 승인할 수 없다. 에이전트가 만든 초안은 요청한 사람(에이전트에게 시킨 사람 = 토큰 소유 책임자)이 아닌 approver 가 승인한다.
   - 에이전트 실행 시 "누가 시켰는가"를 `on_behalf_of`로 함께 기록한다.
3. 한 초안은 한 번만 결정한다 (pending_review 에서만).
4. 승인 시점의 파일 지문을 고정하고, 바뀌면 무효 (현재 규칙 유지).
5. 한도·검증 실패 run 은 승인 대상이 아예 생기지 않는다 (현재 규칙 유지).

### 4-4. 지금과 비교

| 위협 | 지금 | 전환 후 |
|---|---|---|
| 에이전트가 승인 | MCP에 도구 없음 + settings deny + hook 문자열 검사 (스크립트 파일로 우회 가능) | **서비스 계정에 승인 권한 없음 → 서버가 거절** (+ 기존 장치는 보조) |
| 누가 승인했는지 | 입력한 이름 (아무 이름 가능) | 로그인한 사용자 ID |
| 같은 사람이 만들고 승인 | 막지 않음 | 4-eyes 규칙으로 거절 |
| 다른 사이트의 몰래 요청 | 시작 시 토큰 + Origin | 세션 + CSRF 토큰 + SameSite 쿠키 |

---

## 5. 작업(Job) 실행

### 흐름

```
POST /api/v1/runs {kind: "rebalancing", fund_id: "FUND-B"}
   → 201 {run_id, status: "queued"}         (요청은 바로 끝남)
worker: jobs 에서 하나 가져옴 (SELECT … FOR UPDATE SKIP LOCKED)
   → run_steps 를 순서대로 실행·기록 (계산 → 한도 → 검증 → 주문지 → 메일)
   → 한도·검증 실패면 refused 로 멈춤, 사유 기록
브라우저: GET /api/v1/runs/{id}/events  (SSE) 로 단계별 진행을 실시간 표시
```

- **큐는 PostgreSQL 로 만든다** (Redis·Celery 없이). 규모에 맞고, `SKIP LOCKED` 로 여러 워커가 같은 일을 집지 않게 하는 방법을 직접 구현해 보는 경험이 된다.
- 실패 시 재시도는 외부 호출 단계(DART, Claude)만, 지수 백오프로 최대 3회. 업무 거절(refused)은 재시도하지 않는다.
- **단계 순서는 서버가 소유한다.** 브라우저를 닫아도 작업은 끝까지 간다.
- 매일 07:30(KST, 평일) 브리핑은 worker 안의 예약으로 옮긴다. launchd 예시는 삭제.

---

## 6. API 설계 (v1)

| 메서드·경로 | 설명 | 권한 |
|---|---|---|
| `POST /api/v1/auth/login` / `logout`, `GET /me` | 세션 | 누구나 / 로그인 |
| `GET /api/v1/runs?kind=&status=&cursor=` | 목록 (커서 페이지네이션) | viewer+ |
| `POST /api/v1/runs` | 실행 요청 (리밸런싱·브리핑) | preparer+, agent |
| `GET /api/v1/runs/{id}` | 상세: 단계, 산출물, 결재 상태 | viewer+ |
| `GET /api/v1/runs/{id}/events` | 진행 상황 SSE | viewer+ |
| `GET /api/v1/runs/{id}/artifacts/{name}` | 파일 내려받기 (등록된 것만) | viewer+ |
| `GET /api/v1/runs/{id}/document` | 결재 대상 원문 (브리핑 md, 메일 본문) | viewer+ |
| `POST /api/v1/runs/{id}/approval` `{decision, comment}` | 승인·반려 | **approver, 4-eyes** |
| `POST /api/v1/runs/{id}/export` | 승인본 보관함으로 | preparer+, agent |
| `GET /api/v1/funds` | 펀드 현황 | viewer+ |
| `GET /api/v1/audit?date=&actor=` | 실행 기록 | viewer+ |
| `POST /api/v1/tokens`, `GET /tokens`, `DELETE /tokens/{id}` | 내 에이전트용 토큰 (책임자 = 발급자 본인 고정) | 발급: preparer·approver / 조회·폐기: 본인 것, admin 은 전체 |

- 오류 형식은 하나로: `application/problem+json` (RFC 9457) — `type`, `title`, `detail`, `status`. 업무 거절(한도 위반, 4-eyes 위반)은 **409**, 권한 없음 **403**, 인증 없음 **401**.
- FastAPI 가 만드는 OpenAPI 문서에서 **TypeScript 타입을 자동 생성**(`openapi-typescript`)해 프론트가 쓴다. API가 바뀌면 프론트 타입 검사에서 바로 드러난다.
- 같은 요청이 두 번 와도 run 이 두 개 생기지 않게 `Idempotency-Key` 헤더를 지원한다 (실행 요청). 키는 요청자·책임자별로 따로 관리하고, 예약 실행의 내부 키(`sys:` 접두사)와는 겹칠 수 없다.
- 관리자는 토큰을 발급하지 않는다 (F3 리뷰): 관리자가 토큰을 통해 실행 권한을 얻거나, 남을 책임자로 지정해 그 사람의 결재를 막는 길을 없앴다. 사람 대신 발급하는 일은 사람 전용 명령줄로만.

---

## 7. MCP 서버 → API 클라이언트

- 도구 이름과 순서는 그대로, 내부만 `httpx`로 API를 호출하도록 바꾼다. 토큰은 `.env`의 `REBAL_AGENT_TOKEN`.
- `.env` 에서는 `REBAL_AGENT_TOKEN`·`REBAL_API_URL`·`REBAL_API_URL_ALLOW_REMOTE` 세 값만 읽는다 (DART·LLM 키 등 다른 비밀은 MCP 프로세스에 올리지 않음). 접속 주소는 기본으로 127.0.0.1·localhost 만 허용하고, 그 밖의 주소는 https + `REBAL_API_URL_ALLOW_REMOTE=1` 일 때만 쓴다 — 토큰이 다른 서버로 나가지 않게 (F4 리뷰).
- 단계 순서는 서버가 정한다: `compute_rebalance`·`fetch_disclosures` 가 실행을 요청하고 끝날 때까지 기다리며, 나머지 단계 도구는 서버가 기록한 결과를 읽기만 한다. 토큰이 없으면 도구는 `NoToken` 안내를 돌려준다 (토큰 없는 기본 계정 모드는 없음).
- 승인 도구는 여전히 없고, 있어도 서버가 거절한다 (테스트로 보여 줌).
- 에이전트 요청은 `actor_kind=agent`, `on_behalf_of=<토큰 책임자>`로 기록된다.

---

## 8. 프론트엔드 (React + TypeScript)

| 항목 | 선택 | 이유 |
|---|---|---|
| 빌드 | Vite | 표준, 빠름 |
| 라우팅 | React Router | 문서별 주소 유지 (`/runs/:runId`) |
| 서버 상태 | TanStack Query | 캐시·재조회·로딩/오류 상태를 일관되게 |
| 진행 표시 | EventSource (SSE) | 서버 단계 진행을 실시간으로 |
| 스타일 | CSS 변수 + CSS Modules | 지금의 결재 데스크 토큰(먹·괘선·인주)을 그대로 이식. UI 키트는 쓰지 않음 |
| 폼 | 기본 폼 + zod 검증 | 결재·로그인 정도라 가벼운 쪽 |
| 테스트 | Vitest + Testing Library, E2E 는 Playwright | |

화면은 지금과 같다 (결재함, 공시 브리핑, 리밸런싱, 문서 상세, 실행 기록) + **로그인**, **사용자 메뉴(내 역할 표시)**, **관리(토큰)**. 결재 버튼은 역할이 없으면 보이지 않고, 4-eyes 에 걸리면 "직접 요청한 초안은 다른 승인자가 결재해야 합니다"로 이유를 보여 준다. 단, **화면에서 숨기는 것은 편의일 뿐이고 막는 것은 서버**다.

---

## 9. 테스트 전략

| 층 | 도구 | 무엇 |
|---|---|---|
| 업무 로직 | pytest (기존 94개) | 계산·검증·분류. DB 없이 빠르게 |
| API·권한 | pytest + httpx, **PostgreSQL** (CI는 서비스 컨테이너, 로컬은 Docker) | 역할별 허용·거절 표 전부, 4-eyes, 서비스 계정 승인 거절, 지문 무효, 거절 기록 |
| 작업 | pytest | 큐 잠금(동시 워커 2개가 같은 작업을 안 집음), 재시도, 거절 시 멈춤 |
| 마이그레이션 | alembic upgrade/downgrade | 빈 DB에서 최신까지 |
| 프론트 | Vitest + Testing Library | 결재 패널 상태별 표시, 폼 검증 |
| E2E | Playwright (compose 위에서) | 로그인 → 리밸런싱 실행 → 다른 승인자로 승인 → 내보내기 / 같은 사람 승인 시 거절 |

---

## 10. Docker Compose

| 서비스 | 이미지 | 역할 |
|---|---|---|
| `db` | postgres:17 | 데이터, 볼륨 `pgdata` |
| `api` | Dockerfile.api (uv, python 3.12) | 시작 시 `alembic upgrade head` |
| `worker` | 같은 이미지, 다른 명령 | 작업·예약 실행 |
| `web` | Dockerfile.web (node 빌드 → nginx) | React 정적 파일 + `/api` 프록시 |

- `docker compose up` 한 번이면 `http://127.0.0.1:8080`에서 시연 가능. 가상 펀드 데이터는 api 시작 때 `python -m rebal.db bootstrap-home` 이 만든다. **시연 계정은 자동으로 만들지 않는다** — 계정 관리는 사람 전용이라, 사람이 처음 한 번 `seed-demo` 를 컨테이너에서 실행한다 (README Docker 절).
- 구현(F6)에서 정한 것: 호스트에는 web 만 `127.0.0.1:8080`, api 는 내부망 전용(Host 검사는 그대로, 공개 Origin 은 `REBAL_PUBLIC_ORIGINS`), 시연 DB 는 pgdata 안의 `rebal_demo`, 데이터 볼륨 `rebal_home`, 컨테이너는 비루트, `.env` 는 필요한 값만 골라 전달.
- 개발할 때는 `db`만 컨테이너로 띄우고 api(uvicorn --reload)·프론트(vite dev, `/api` 프록시)는 로컬에서.
- 비밀값(DART·Claude 키, 세션 비밀키)은 `.env`로만 주입. 이미지에 넣지 않는다.

---

## 11. CI (GitHub Actions)

```
push / PR
 ├─ backend: ruff → pytest (postgres 서비스 컨테이너) → alembic 검사
 ├─ frontend: tsc → eslint → vitest → vite build (OpenAPI 타입이 최신인지 검사 포함)
 ├─ docker: 이미지 빌드 → compose 스모크
 └─ e2e: 새 빈 PG(rebal_e2e) + 서버(8767) → playwright
```
- 구현(F7)에서 정한 것: e2e 는 1~2분이라 main 만이 아니라 **PR 마다** 돈다 (다른 job 과 동시에 돌아 전체 시간은 늘지 않음). compose 대신 로컬 서버 프로세스로 띄운다 — 시드가 이미지에 들어가지 않게. 계정은 시험 코드가 임시 DB 안에서만 만들고(사용자 결정), CI 는 trace 를 끄고 실패 시 스크린숏·보고서만 3일 보관.

- GitHub 저장소 생성과 push 는 **외부로 공개되는 행위라 진행 전에 확인을 받는다** (비공개 저장소 권장). 개인 참고 자료(PDF), `.env`, 산출물은 `.gitignore`로 계속 제외.

---

## 12. 단계 계획

각 단계는 DEVLOG 기록 + 커밋으로 끝내고, **기존 테스트가 계속 통과**해야 다음으로 간다.

| 단계 | 내용 | 끝났다는 기준 |
|---|---|---|
| **F1** DB 기반 | SQLAlchemy 모델, Alembic, 저장소 계층. runs·steps·artifacts·approvals·audit 를 DB로 (파일 산출물은 유지) | 기존 94개 + 저장소 테스트 통과, 빈 DB 마이그레이션 성공 |
| **F2** 인증·권한 | 사용자·역할, 세션 로그인, API 토큰, 결재 정책(서비스 계정 금지, 4-eyes) | 역할×행위 허용표 테스트 전부 통과 |
| **F3** API v1 + 작업 워커 | 라우터, problem+json, 작업 큐·워커·SSE, 예약 | 실행 요청 후 브라우저 없이 작업 완료, 동시 워커 테스트 |
| **F4** MCP → API 클라이언트 | 서비스 토큰으로 호출 | 에이전트 승인 시도 → 403 + 기록 |
| **F5** React 프론트 | 화면 이식 + 로그인·역할 표시, OpenAPI 타입 생성 | Vitest 통과, 화면 스크린숏 확인 |
| **F6** Docker Compose | 4개 서비스, 시드, 개발 모드 | `docker compose up` 한 번에 시연 |
| **F7** CI + E2E | Actions, Playwright | 녹색 CI (저장소 생성은 확인 후) |
| **F8** 정리 | 바닐라 화면 삭제, README·시연 GIF, 아키텍처 그림 | 문서만 보고 처음부터 실행 가능 |

---

## 13. 결정과 고르지 않은 대안

| 결정 | 고르지 않은 것 | 이유 |
|---|---|---|
| PostgreSQL 기반 작업 큐 | Celery + Redis | 구성 요소를 늘리지 않음. `SKIP LOCKED` 로 충분한 규모이고 원리를 직접 보여 줄 수 있음 |
| 세션 쿠키 (브라우저) | JWT 를 localStorage 에 | XSS 시 토큰 탈취 위험. 같은 도메인 앱이라 세션이 단순하고 안전 |
| React + Vite | Next.js | 백엔드가 FastAPI 라 Next 의 서버 기능을 쓰지 않음 |
| SSE | WebSocket | 서버→브라우저 한 방향 진행 알림이면 충분, 프록시 설정 단순 |
| 산출 파일은 볼륨에 | DB에 바이너리 저장 | 파일은 파일 저장소가 맞음. DB에는 지문과 위치 |
| CSS Modules + 기존 토큰 | Tailwind·UI 키트 | 이미 만든 고유 디자인(결재란·인주)을 유지 |
| run_id 사람이 읽는 형식 유지 | UUID | 업무에서 대화·메일로 주고받는 ID |

## 14. 열어 둔 것

- 클라우드 배포 (Render/Fly.io 등) — F8 이후 따로 결정. 공개 배포는 로그인·비용·DART 키 관리가 필요.
- 회사 SSO(OIDC) — 구조만 열어 둠.
- 리밸런싱 2단계(회신 메일·체결 대조), 공시 (B) 증권신고서 분석 — 풀스택 전환 이후.

## 15. 추가 구현 계획: 공시와 포트폴리오 연결, 실패 복구 화면

**상태: 15-1 첫 구현 완료(2026-12-12), 15-2 1단계(읽기 전용 안내)·2단계(다시 실행)·복구 지표 구현(2026-12-14). 원인 확인 시간은 기록이 없어 측정하지 않음.** 사용자와 논의해 다음 두 기능을 후속 개발 대상으로 선정했다. 기존 F1~F8과 구분하며, 아래 데이터·API 구성은 구현 전 상세 설계에서 확정한다. 목표는 공시 초안 생성 이후의 검토 업무를 연결하고, 자동화가 실패했을 때 사용자가 원인을 이해하고 복구할 수 있게 하는 것이다.

### 15-1. 보유 종목과 관련 공시를 연결하는 검토함

**현재 구현**: 학습용 펀드 2개, 요청 시 보유 스냅숏, 종목코드 기준 공시 수집, 수량·평가 비중·기준일, 중요도/비중 정렬, 공시별 미확인·확인 완료·추가 검토 필요와 메모/이력, 상태 필터. 내부 검토는 결재 없이 수행하며 공식 배포 요청만 선택적으로 제출한다. 기록은 기존 감사 이벤트에 추가하므로 DB 구조 변경은 없다.

**후속 범위**: 아래 계획 중 담당자·기한 지정, 실행 간 검토 상태 통합, 정정 원문 연결, 후속 조치 완료 추적과 효과 측정은 아직 미구현이다. 현재 검토 기록 키는 실행 ID와 접수번호이며, 재수집 시 새 실행의 미확인 항목으로 표시한다.

**해결할 업무**: 사용자가 공시 목록을 읽고 보유 종목과 일일이 대조한 뒤, 검토 여부를 별도로 관리하는 작업.

**사용 흐름**: 보유 내역 등록 → 종목 식별자 확인 → 관련 공시 표시 → 검토 담당자가 확인 → 검토 결과와 후속 조치 기록.

- 공시 상세에 해당 종목을 보유한 포트폴리오, 보유 수량·비중, 보유 내역 기준일을 표시한다. 비중은 코드가 계산하며 계산에 사용한 가격·평가 기준을 함께 남긴다.
- 검토 상태는 `검토 필요 → 검토 중 → 검토 완료`로 관리한다. 완료 시 `조치 없음` 또는 `후속 조치 필요`와 사유를 기록한다. 후속 조치 필요 항목은 별도 진행 상태로 추적해 검토 완료와 조치 완료를 구분한다.
- 원문 링크, 공시 분류 근거, 담당자, 상태 변경 시각·사유를 보존한다. AI 설명을 추가하는 경우에도 수치와 연결 관계는 저장된 데이터에 근거한다.
- 검토 기록은 주문 결재와 별도다. 검토 완료가 주문 승인이나 자동 매매로 이어지지 않는다.

**데이터와 권한**
- 현재 가상 리밸런싱 종목을 실제 DART 기업에 임의로 연결하지 않는다. 실제 종목 식별자를 사용하는 별도 학습용 포트폴리오부터 도입하며, 보유 수량이 가상이면 화면에 명시한다. 실제 계좌 연결은 별도 범위다.
- 종목코드와 DART 고유번호의 연결 정보, 출처·갱신 시각, 보유 내역 스냅숏을 관리한다. 연결 불가·중복·오래된 보유 내역은 정상 일치와 구분해 표시한다.
- 공시 접수번호와 포트폴리오를 기준으로 중복 검토 항목 생성을 막는다. 정정 공시는 원 공시와 연결하고 다시 검토할 필요가 있음을 표시한다.
- 조회·담당자 지정·검토 변경 권한을 서버에서 검사하고 변경 이력을 남긴다. 기존 결재 권한과 4-eyes 규칙은 유지한다.

**첫 구현 범위**: 실제 종목코드와 가상 보유 수량으로 구성한 학습용 포트폴리오 하나를 등록하고, 관련 공시·보유 비중·기준일을 조회하는 화면. 이후 담당자·검토 상태·후속 조치 기록을 붙인다.

**완료 기준**
- 보유·미보유·식별 실패 종목을 구분하고, 여러 포트폴리오에 보유한 종목은 각각 정확히 연결한다.
- 재수집해도 검토 항목이 중복되지 않으며, 정정 공시와 보유 내역 변경을 추적할 수 있다.
- 권한 없는 변경은 거절되고, 검토·후속 조치의 변경 이력이 남는다.
- 연결 정확도와 공시 한 건의 검토 소요 시간을 측정한다. 개선 목표치는 초기 사용 결과를 기준으로 정한다.

### 15-2. 실패 원인과 복구 방법을 보여 주는 운영 화면

**해결할 업무**: 실행이 멈추거나 일부 기능이 대체 처리됐을 때, 사용자가 로그를 직접 해석해야 하는 문제.

**사용 흐름**: 실행 상태 확인 → 완료된 단계와 문제 단계 확인 → 원인·결과에 미친 영향 확인 → 필요한 입력 수정 또는 재시도 → 복구 결과 확인.

- 기존 job·단계·감사 기록을 활용해 `진행 중`, `재시도 대기`, `실패`, `대체 처리로 완료`를 구분해 보여 준다. 화면 표시와 기존 run 상태의 대응은 상세 설계에서 정한다.
- 외부 API의 일시 장애, 인증·크레딧 문제, 입력 오류, 업무 규칙에 따른 거절을 구분한다. 다음 재시도 시각·시도 횟수와 사용자가 할 일을 안내한다.
- 예: “공시 수집은 완료됐습니다. 문장 생성에 실패해 템플릿으로 작성했습니다. 수치와 원문 링크는 확인할 수 있습니다.” 대체 처리는 성공으로 숨기거나 전체 실패로 오인시키지 않는다.
- 사용자 화면에는 필요한 원인과 해결 방법을 표시하고, 개발용 상세 기록은 별도로 조회한다. API 키·토큰·비밀번호와 외부 오류의 민감한 원문은 노출하지 않는다.

**복구 동작의 원칙**
- 먼저 조회·안내 화면을 구현한다. 재실행 버튼은 단계별 부작용과 재실행 가능 조건을 정한 뒤 추가한다.
- 기존 실행·승인 산출물을 덮어쓰지 않는다. 사용자 재실행은 원 실행을 참조하는 새 실행으로 기록하는 것을 기본안으로 하며, 기존 워커의 자동 재시도와 구분한다.
- 실행 중인 작업의 중복 재실행을 막고, 같은 재실행 요청의 반복 전송은 한 번만 처리한다. 재실행 권한과 서비스 계정 토큰의 유효성을 서버에서 확인한다.
- 한도 위반·검증 실패·결재 거절은 재시도로 우회하지 않는다. 변경된 입력으로 새 실행을 만들 경우에도 검증과 결재 절차를 다시 거친다.
- 공시 중복 제외 기록 때문에 재실행 결과가 달라질 수 있다. 저장된 원본 재사용과 신규 수집 중 무엇을 할지 명시하고, 기존 검토·결재 기록을 보존한다.

**완료 기준**
- 외부 API 일시 장애, 잘못된 입력, LLM 실패 후 템플릿 대체, 업무 규칙 거절을 각각 재현하고 화면의 안내가 실제 처리 결과와 일치함을 확인한다.
- 재실행 중복 요청·권한 없는 요청을 차단하고, 원 실행과 복구 실행의 관계·행위자를 추적할 수 있다.
- 승인된 산출물과 기존 감사 기록이 복구 과정에서 바뀌지 않는다.
- 장애 원인 확인 시간, 복구 소요 시간, 재시도·대체 처리 빈도를 측정한다. 초기 측정 없이 개선 수치를 주장하지 않는다.

### 15-3. 권장 개발 순서

1. 공시 연결에 필요한 식별자·보유 내역 기준을 정의하고 읽기 전용 상세 화면을 만든다.
2. 기존 실행 기록으로 실패·대체 처리의 원인과 영향을 보여 준다.
3. 검토 담당자·상태·후속 조치와 변경 이력을 구현한다.
4. 단계별 재실행 조건을 검증한 뒤 복구 동작을 추가한다.

각 단계는 화면 요구사항 → 데이터·API 계약 → 구현 → 실패 사례 검증 순으로 진행한다. 테스트와 시연은 임시 `REBAL_HOME` 및 별도 테스트 DB에서 수행한다.
