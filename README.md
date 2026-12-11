# rebal-agent

운용사 업무를 Claude Code 에이전트로 자동화한 사이드 프로젝트입니다. 서로 독립적인 두 기능이 하나의 공통 기반(`rebal/core`)을 공유합니다.

| 기능 | 데이터 | 하는 일 | 산출물 |
|---|---|---|---|
| **1. 리밸런싱 주문** | 가상 (펀드 보유내역은 공개되지 않음) | 제공사·사무관리사 원본 파일 정리 → 비중 계산 → 한도·검증 → 주문지·증권사 메일 | 주문지 xlsx, 주문 메일 초안 |
| **2. 공시 모니터링** | **실제 DART OpenAPI** | 관심 종목 새 공시 수집 → 규칙 분류 → 중요 공시 핵심 수치 추출 → 아침 브리핑 | 브리핑 초안 (markdown) |

두 기능 모두 마지막은 **사람의 승인**입니다. 에이전트는 초안까지만 만듭니다.

```
rebal/
├── core/          공통: LLM 호출, 숫자 대조·재생성, run 저장소, 실행 로그, 승인 게이트
├── rebalancing/   기능 1
└── disclosure/    기능 2
```

## 설계 원칙 (두 기능 공통)

| 원칙 | 구현 |
|---|---|
| 숫자는 코드가 계산한다 | 리밸런싱: `engine.py`, 검증은 엔진과 독립 재계산. 공시: DART 구조화 API 응답에서 추출, 희석률 등은 코드 계산 |
| LLM은 문장만 쓴다 | Claude는 `{total_buy_krw}`, `{fig_3}` 같은 placeholder로만 숫자를 언급하고 코드가 채움. 렌더링 후 숫자 대조로 없는 숫자가 있으면 반려·재생성(최대 2회), 실패·API 장애 시 템플릿 (`core/drafts.py`) |
| 판단 기준은 설정 파일에 | 한도 `config/constraints.yaml`, 공시 중요도 `config/disclosure_rules.yaml`, 관심 종목 `config/watchlist.yaml`. LLM은 규칙에 안 걸린 공시의 **범주 라벨만** 고르고 중요도는 규칙이 정함 |
| 에이전트는 데이터를 옮기지 않는다 | MCP 도구 사이에는 `run_id`만 오가고 결과는 run 폴더에 저장 |
| 외부로 나가는 단계는 사람이 승인 | **서버 권한**: 로그인한 사람만, 승인자 역할만, 서비스 계정(에이전트·스크립트)은 결재 불가, 문서 작성·수정에 참여한 사람은 결재 불가(4-eyes). 보조로 MCP 에 승인 도구 없음 + `.claude/settings.json` deny + PreToolUse hook. 승인 시 파일 해시 기록, 이후 변경되면 내보내기 거부 |
| 추적·재현 가능 | DB(`runs`)에 입력 해시·설정 스냅숏·코드 버전, 모든 도구 호출은 `audit_events` 테이블, DART 원본 응답은 `raw/`에 저장해 네트워크 없이 재분석 |

## 실행

```bash
uv sync
cp .env.example .env        # ANTHROPIC_API_KEY(선택), DART_API_KEY(기능 2) 입력
uv run pytest -q            # 테스트 (네트워크·API 키 없이 동작)
```

저장소: 기본은 SQLite 파일(`state/rebal.db`)이라 Docker 없이 동작합니다. PostgreSQL 을 쓰려면 `docker compose up -d db` 후 `.env` 에 `REBAL_DATABASE_URL=postgresql+psycopg://rebal:rebal@localhost:5432/rebal`. 테이블 구조는 Alembic 마이그레이션(`migrations/`)으로 관리하고, 처음 연결할 때 자동 적용됩니다. `uv run python -m rebal.db status` 로 확인.

### 기능 1: 리밸런싱

```bash
bash scripts/reset_demo.sh               # 가상 데이터 생성 (기준일 2026-12-10 고정) + 시연 계정
uv run python -m rebal.cli run all
```

| 펀드 | 상황 | 결과 |
|---|---|---|
| FUND-A | 3종목이 목표에서 크게 이탈 (한 종목은 현재 12.5%) | 주문 3건, 이탈 종목 3 → 0 |
| FUND-B | 현금 빠듯함 | 매수를 비율 0.60으로 축소, 남은 현금을 부족 비중 큰 종목부터 배정 |
| FUND-C | 목표 비중 12%로 잘못 입력 | C1(단일종목 10%) 위반 → 주문지 생성 거부 |

### 기능 2: 공시 브리핑

```bash
uv run python -m rebal.cli brief                        # 오늘, 어제부터
uv run python -m rebal.cli brief --date 2026-12-07 --lookback 3
```

- 관심 종목은 `config/watchlist.yaml`에서 관리합니다.
- 유상증자·전환사채는 DART 구조화 API에서 수치(신주 수, 희석률, 전환가액 등)를 가져옵니다. 구조화 API가 없는 유형(잠정실적 등)은 수치 없이 원문 링크만 붙입니다.
- 매일 아침 브리핑: 웹 서버(또는 `python -m rebal.jobs worker`) 안의 예약이 평일 07:30 KST 에 `scheduler` 계정으로 초안을 만든다 (하루 한 번). 결재는 출근 후 사람이.

### 웹 화면 (결재 데스크)

```bash
uv run python -m rebal.auth seed-demo     # 가상 시연 계정 5개 (처음 한 번, reset_demo.sh 도 만들어 줌)
uv run python -m rebal.web                # http://127.0.0.1:8765 이 브라우저로 열린다
```

로그인이 필요합니다. 시연 계정 비밀번호는 `state/demo_credentials.txt`(권한 600, git 에 안 올라감)에 있습니다.

| 계정 | 역할 | 할 수 있는 일 |
|---|---|---|
| 김준비 `junbi@demo.local` | 작성자 | 실행(초안 만들기), 내보내기 |
| 이승인 `seungin@demo.local`, 박검토 `geomto@demo.local` | 승인자 | 실행, **결재**, 내보내기 |
| 최열람 `yeollam@demo.local` | 열람자 | 보기만 |
| 정관리 `admin@demo.local` | 관리자 | 계정 관리 (결재 권한 없음) |


자세한 사용법: `docs/web_guide.md`

**새 화면 (React, F5)**: `http://127.0.0.1:8765/app/` — 처음 한 번 빌드가 필요하다.

```bash
cd frontend && npm ci && npm run build && cd ..   # frontend/dist 생성
uv run python -m rebal.web                        # → /app/ 에서 새 화면, / 에는 지금 화면(F8 까지)
```

화면 개발: `cd frontend && npm run dev` (시험 서버 8766 에 연결), 시험 `npm test`, 타입 검사 `npm run typecheck`. 서버 API 를 바꿨다면 `uv run python scripts/export_openapi.py` 후 `npm run gen:api`.

| 화면 | 하는 일 |
|---|---|
| 결재함 | 두 기능의 초안을 한곳에서. 결재 대기·승인·반려·차단 상태 |
| 공시 브리핑 | 기준일·수집 범위를 고르고 버튼 하나로 수집 → 분류 → 초안. 단계별 결과가 바로 보임 |
| 리밸런싱 주문 | 펀드별 이탈 현황, "주문 만들기"로 계산 → 한도 → 검증 → 주문지 → 메일. 차단되면 사유 표시 |
| 문서 상세 | 결재 대상 **원문 그대로**(브리핑 markdown, 주문 메일) + 결재란(승인 시 도장) + 결재 기록·파일 지문 |
| 실행 기록 | DB 실행 기록(`audit_events`). 에이전트·스크립트·사람(터미널/화면) 구분 |

- 이 컴퓨터에서만 열린다 (127.0.0.1·localhost 주소만 받음). 로그인 세션 쿠키(HttpOnly) + 세션별 CSRF 토큰 + Origin 검사로 다른 사이트의 몰래 요청을 막는다. `uvicorn` 으로 직접 띄우면 허용할 포트를 모르니 `python -m rebal.web --port N` 을 쓴다.
- 결재할 수 없는 사람에게는 버튼 대신 이유가 보인다. 막는 것은 서버이고 화면은 안내다.
- 화면에서 한 승인은 실행 기록에 `human-web` + 이름으로 남는다. 거절된 시도도 남는다.
- 실행 버튼은 일을 **서버의 작업 대기열**에 넣고, 화면은 단계 진행을 실시간(SSE)으로 받는다. 창을 닫아도 서버가 끝까지 처리하고, 버튼을 두 번 눌러도 run 은 하나만 생긴다. 일시적인 외부 오류(DART 등)는 서버가 30·60초 뒤 두 번 더 시도한다.
- 웹 서버 안에서 작업 워커가 함께 돈다. 평일 07:30 에 아침 공시 브리핑을 자동으로 만든다 (`--no-schedule` 로 끄기, `--no-worker` 로 워커를 따로: `uv run python -m rebal.jobs worker`).
- API 는 `/api/v1` (명세: `/api/v1/openapi.json`). 에이전트용 토큰은 작성자·승인자가 자기 이름으로 발급한다 (`POST /api/v1/tokens`, 원문은 한 번만 보임).
- F3 이전에 만든 run 의 파일을 내려받으려면 한 번: `uv run python -m rebal.db backfill-artifacts` (승인 뒤 바뀐 파일은 등록하지 않는다).

### Docker 로 한 번에 실행 (시연 인스턴스, F6)

로컬 개발과 따로 떨어진 시연용 묶음이다. 실제 작업 폴더(`state/`, `state/rebal.db`)는 쓰지 않고, 데이터는 Docker 볼륨(`rebal_home`, DB 는 pgdata 안의 `rebal_demo`)에 새로 생긴다. 모든 데이터는 가상이다.

```bash
REBAL_CODE_VERSION=$(git rev-parse HEAD) docker compose up -d --build   # 처음엔 빌드로 몇 분
```
→ `http://127.0.0.1:8080/app/` (이 컴퓨터에서만). `REBAL_CODE_VERSION` 을 빼면 run 기록의 코드 버전이 "unknown" 이 된다. 상태 `docker compose ps`, 로그 `docker compose logs -f api worker`.

| 서비스 | 하는 일 |
|---|---|
| `db` | PostgreSQL 17 (개발용 DB 와 같은 컨테이너, 시연은 `rebal_demo` 데이터베이스) |
| `api` | 시작 때 DB 구조를 최신으로(`alembic upgrade head`), 가상 데이터 준비(`python -m rebal.db bootstrap-home`), 서버. 호스트에 포트를 열지 않음 |
| `worker` | 작업 처리 + 평일 07:30 브리핑 예약 |
| `web` | nginx: React 화면(`/app/`, 보안 헤더·gzip) + `/api`·`/` 를 api 로 전달. `127.0.0.1:8080` 만 열림 |

- `.env` 에서는 `DART_API_KEY`, `ANTHROPIC_API_KEY`, `REBAL_LLM_MODEL`, `REBAL_LLM_DISABLED` 만 컨테이너로 넘어간다 (`REBAL_AGENT_TOKEN` 등 다른 값은 안 넘어감). 키가 없어도 가상 데이터 리밸런싱은 동작한다.
- **시연 계정은 사람이 직접, 처음 한 번** (compose 는 계정을 자동으로 만들지 않는다): `docker compose run --rm api python -m rebal.auth seed-demo`. 비밀번호는 화면에 나오지 않고 볼륨 안 `/data/state/demo_credentials.txt` 에만 적힌다 (확인: `docker compose run --rm api cat /data/state/demo_credentials.txt`).
- Claude Code(MCP) 를 시연 인스턴스에 붙이려면 `.env` 에 `REBAL_API_URL=http://127.0.0.1:8080` 과, `8080/app/` 의 "내 에이전트 토큰"에서 발급한 `REBAL_AGENT_TOKEN`. (8765 로컬 서버에서 발급한 토큰은 DB 가 달라 쓸 수 없다.)
- 멈춤: `docker compose down` (데이터는 남음). 시연 데이터만 지우기: `docker compose down && docker volume rm fund_rebalancing_rebal_home` (DB 까지 비우려면 `docker compose up -d db && docker compose exec db dropdb -U rebal rebal_demo` — db 가 떠 있어야 한다).
- ⚠ `docker compose down -v` 는 **개발용 pgdata(개발 DB `rebal` 과 개인 시험 DB 들)까지 지운다.**
- 개발할 때는 지금처럼 `docker compose up -d db` 만 띄우고 앱은 로컬(`uv run ...`).
- 자동 점검: `bash scripts/compose_smoke.sh --down` (따로 떨어진 프로젝트로 빌드·기동·50개 확인·정리. 로그인이 필요한 확인은 하지 않음). CI 의 `docker` job 이 같은 스크립트를 돌린다.

| 문제 | 해결 |
|---|---|
| 8080 이 이미 사용 중 | 다른 프로그램을 끈다. 포트를 바꾸려면 compose 의 web 포트와 `REBAL_PUBLIC_ORIGINS` 를 함께 (안 그러면 로그인 등이 403) |
| 5432 가 이미 사용 중 | `.env` 에 `REBAL_DB_PORT=55432` |
| 화면에서 400 | 주소를 `http://127.0.0.1:8080` 또는 `http://localhost:8080` 으로 (다른 이름은 막음) |
| api 가 healthy 가 안 됨 | `docker compose logs api` (DB 연결·마이그레이션 오류) |
| 진행 표시가 안 움직임 | `docker compose ps` 로 worker 가 healthy 인지 |

### Claude Code에서

프로젝트 루트에서 Claude Code를 열면 `.mcp.json`으로 `rebal` MCP 서버(도구 12개)가 등록됩니다.

```
> FUND-B 리밸런싱해줘
> 오늘 관심 종목 공시 브리핑 만들어줘
```

### 승인 (사람만, 터미널에서)

```bash
uv run python -m rebal.approval status  <run_id>
uv run python -m rebal.approval approve <run_id> --email seungin@demo.local --comment "확인"   # 비밀번호를 묻는다
```

계정 관리(사람·관리자만): `uv run python -m rebal.auth users | create-user | set-password | deactivate-user | create-token --owner <이메일> | tokens | revoke-token`.
에이전트(MCP)는 웹 API 를 부르는 클라이언트다 (F4). 웹 화면 **"내 에이전트 토큰"**(작성자·승인자)에서 발급한 값을 `.env` 의 `REBAL_AGENT_TOKEN` 에 넣고 Claude Code 를 다시 연다. 웹 서버(`python -m rebal.web`)가 켜져 있어야 하고, 토큰이 없으면 MCP 도구는 안내 오류를 돌려준다. MCP 는 `.env` 에서 토큰·접속 주소 관련 세 값(`REBAL_AGENT_TOKEN`, `REBAL_API_URL`, `REBAL_API_URL_ALLOW_REMOTE`)만 읽고, 접속 주소는 기본으로 이 컴퓨터(127.0.0.1·localhost)만 허용한다 (다른 주소는 https + `REBAL_API_URL_ALLOW_REMOTE=1`). 에이전트가 만든 초안은 토큰을 발급한 사람이 "시킨 사람"으로 기록되어, 그 사람은 결재할 수 없다(다른 승인자가 결재).

터미널 실행도 같은 작업 대기열을 거친다: `uv run python -m rebal.cli --email <내 이메일> run FUND-B` (비밀번호를 묻고 그 사람으로 기록). `--email` 없이 실행하면 "스크립트" 계정으로 기록된다.

## 테스트가 확인하는 것 (`tests/`, CI 에서 SQLite·PostgreSQL 둘 다)

- 리밸런싱: 원본 파일 함정(cp949, `A001230`, 앞자리 0), 현금 부족 시 축소·잉여 배정 순서, 한도·검증 실패 시 주문지 없음, 에이전트가 점검을 건너뛰어도 차단
- 공시: DART 상태 코드(013 빈 결과, 020·010 오류), 페이지 넘김, 이미 본 공시 제외, 규칙 분류·정정 접두어, 미분류만 LLM·범주 밖 답은 other, 희석률 손 계산 비교, 저장된 원본으로 네트워크 없이 재분석
- 문장: 표에 없는 숫자(`약 2.4억`, `30% 하락`) 반려 → 재생성 → 템플릿, 없는 placeholder 반려, API 키 없을 때 템플릿
- 승인: 승인 전 내보내기 거부, 승인 후 파일 변조 시 invalidated, hook이 승인 CLI·결재 기록(DB) 직접 수정·DB 초기화·웹 결재 주소 호출 차단
- DB: 마이그레이션 올리기·되돌리기, 트랜잭션 롤백, 결재 이력은 추가만, 예전 파일 기록 이전(원본 파일은 안 고침, 두 번 실행해도 중복 없음)
- 인증·권한: 비밀번호 해시, 세션 만료·로그아웃·비밀번호 변경 시 폐기, 토큰 발급·폐기·책임자 필수, 역할 × 행위 권한표, 서비스 계정 결재 불가(함수를 직접 불러도), 4-eyes(작성·수정 참여자, 에이전트에게 시킨 사람), 동시 결재, 거절 시도 기록
- 웹: 비로그인 401, CSRF·Origin·Host 검사, 열람자 실행·결재 403, 4-eyes 409, 에이전트 토큰은 실행만, 차단된 펀드는 승인 불가, 내려받기는 등록된 파일만, 옛 `/api` 는 404
- 작업 워커: 두 워커가 같은 일을 집지 않음, 죽은 워커의 일은 15분 뒤 되살려 끝낸 단계는 건너뜀, 되살려진 일을 옛 워커가 덮어쓰지 않음, 업무 거절은 재시도 안 함·외부 오류는 총 3번, 같은 키는 같은 run(책임자별), 예약 브리핑은 평일 하루 한 번
- 사용자 흐름 시나리오(`tests/scenarios/`, 계획은 `docs/test_plan.md`): 실행 → 진행 알림 → 결재 → 내보내기를 사람 역할별로 끝까지
- 브라우저 E2E(`frontend/e2e/`, Playwright, CI 의 `e2e` job): 매번 새 임시 DB·가짜 계정으로 로그인 → 실행 → 단계별 진행 표시 → 본인 결재 불가 → 다른 승인자 승인 → 내려받기, 반려·한도 차단·열람자·로그아웃·토큰 원문 1회, 모든 화면 CSP 위반 0·접근성(axe) 점검. 실행: `cd frontend && npm run build && npm run e2e`

## 가정과 한계

- 리밸런싱의 한도(단일종목 10%, 회전율 30%)와 거래세율은 가정입니다. 가격·종목·펀드는 가상이고 실제 OMS·증권사 양식은 반영하지 않았습니다.
- 공시 분류 키워드는 직접 정한 규칙이고, 실제 DART 응답을 보고 보정했습니다 (`docs/DEVLOG.md` 14단계). 규칙에 없는 공시는 브리핑의 '미분류' 절에 제목이 그대로 나옵니다. 주요사항보고서 구조화 API는 유상증자·전환사채 두 개만 연결했습니다.
- 같은 컴퓨터·같은 OS 사용자로 도는 에이전트는 파이썬으로 DB 를 직접 열 수 있어서, 서버 권한을 완전히 피하지 못하게 하려면 서버 분리가 필요합니다 (풀스택 단계 F4·F6).
- 메일·브리핑은 발송·배포하지 않습니다. `outbox/`는 승인된 파일의 보관 위치일 뿐입니다.

## 문서

- `SPEC.md` — 설계 문서 (기능 1: 1~20장, 기능 2: 21~29장)
- `docs/DEVLOG.md` — 개발 과정 기록 (무엇을 왜, 어떻게 확인했는지)
- `docs/disclosure_design.md` — 공시 모니터링 기능 설계 (구현 기준, 한계 포함)
- `docs/web_guide.md` — 웹 화면(결재 데스크) 사용법
