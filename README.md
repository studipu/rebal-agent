# rebal-agent

자산운용사 업무 두 가지를 **에이전트가 초안까지, 결재는 사람이** 하도록 만든 풀스택 사이드 프로젝트입니다.

| 기능 | 데이터 | 하는 일 | 산출물 |
|---|---|---|---|
| **1. 리밸런싱 주문** | 가상 펀드 FUND-A·B·C | 제공사·사무관리사 원본 파일 정리 → 목표 비중 계산 → 한도 점검 → 독립 재계산 검증 → 주문지·증권사 메일 | 주문지 xlsx, 주문 메일 초안 |
| **2. 공시 모니터링** | **실제 DART OpenAPI** + 학습용 펀드 | 매일 시장 전체 공시를 DB 에 저장(종목·업종·규칙 분류) → 펀드 보유 종목별 최신순 조회. 에이전트·터미널로는 중요 공시 핵심 수치를 붙인 브리핑 초안 | 공시 목록 화면, 브리핑 초안 (markdown) |

- 두 기능 모두 외부로 나가기 전에는 **사람의 결재**(승인자 역할, 4-eyes)를 거칩니다. 에이전트(Claude Code)에게는 결재 수단이 없습니다.
- **모든 운용 데이터는 가상입니다.** 리밸런싱 펀드·종목·가격은 지어낸 것입니다. 공시 학습용 펀드(`config/disclosure_funds.yaml`)는 실제 DART 공시를 보려고 **공개 상장 종목코드·종목명만** 실제를 쓰고, 보유 수량·평가가격·현금은 가상입니다 (파일과 화면에 표시).
- 기술: Python 3.12 · FastAPI · SQLAlchemy/Alembic · PostgreSQL(기본은 SQLite) · React + TypeScript (Vite) · nginx · Docker Compose · GitHub Actions · MCP.

![시연: 주문 만들기, 점검 결과와 비중 변화 확인, 공시 요약의 원문 근거, 다른 승인자의 승인 도장](docs/demo.gif)

시연 순서 (가짜 계정, 가상 데이터, 가짜 DART·요약):

1. 작성자가 리밸런싱 주문을 만들면 계산 → 한도 점검 → 독립 재계산 검증 → 주문지 → 메일 초안이 차례로 진행됩니다.
2. 결재 화면은 **점검 결과 → 종목별 비중 변화(전·후·목표) → 보낼 메일 원문** 순서입니다. 작성자 본인은 결재할 수 없습니다 (4-eyes).
3. 펀드 공시에서 요약 문장의 근거를 누르면 저장된 원문의 그 칸으로 이동합니다.
4. 다른 승인자가 점검 결과를 확인하고 승인하면 도장이 찍히고, 그때부터 보관함으로 내보낼 수 있습니다.

## 구조

```mermaid
flowchart LR
    subgraph host["이 컴퓨터 (127.0.0.1)"]
        browser["브라우저<br/>React 화면 /app/"]
        cc["Claude Code<br/>+ MCP 서버 rebal_mcp"]
    end

    subgraph compose["docker compose (로컬 개발은 python -m rebal.web 한 프로세스)"]
        web["web: nginx<br/>127.0.0.1:8080<br/>/app/ 정적 파일 · 보안 헤더"]
        api["api: FastAPI<br/>/api/v1 · 로그인 · 권한 · 결재"]
        worker["worker<br/>작업 실행 · 매일 07:30·18:30 공시 수집"]
        db[("PostgreSQL<br/>runs · 결재 · 실행 기록<br/>작업 큐 jobs · 계정")]
        files[("REBAL_HOME 볼륨<br/>config · 가상 데이터<br/>산출 파일 · outbox")]
    end

    dart["DART OpenAPI<br/>(외부)"]
    claude["Claude API<br/>(외부, 선택)"]

    browser -->|"세션 쿠키 + CSRF"| web
    cc -->|"에이전트 토큰 (Bearer)<br/>REBAL_API_URL"| web
    web -->|"/api, /"| api
    api <--> db
    worker <-->|"작업 집기·단계 기록"| db
    api -->|"내려받기·내보내기"| files
    worker -->|"주문지·메일·브리핑"| files
    worker --> dart
    worker -.->|"문장만 (숫자는 코드)"| claude
    browser ==>|"승인·반려 (사람만)"| web
```

결재 흐름 (두 기능 공통):

```mermaid
flowchart TD
    req["실행 요청<br/>웹(작성자·승인자) · 에이전트 토큰 · CLI · 예약"] --> q["작업 큐 (DB)"]
    q --> w["워커가 단계 실행<br/>리밸런싱: 계산 → 한도 → 검증 → 주문지 → 메일<br/>공시: 수집 → 분류 → 브리핑"]
    w -->|"한도 위반 · 검증 실패"| stop["중단 (차단 사유 표시, 결재 불가)"]
    w -->|"리밸런싱"| pend["결재 대기"]
    w -->|"공시"| draft["내부 초안 · 공시별 검토"]
    draft -->|"작성자가 제출"| pend
    pend --> human{{"사람의 결재<br/>승인자 역할 · 작성·수정·제출·지시한 사람은 불가(4-eyes)<br/>서비스 계정(에이전트·예약·스크립트) 불가"}}
    human -->|"반려 (사유 필수)"| rej["반려"]
    human -->|"승인 (파일 지문 기록)"| ok["승인"]
    ok -->|"지문이 같을 때만"| out["내보내기 → outbox/"]
```

- 화면은 안내일 뿐이고 막는 것은 서버입니다 (`rebal/auth/policy.py`, `rebal/api/deps.py`).
- 메일·브리핑을 실제로 발송하지는 않습니다. `outbox/` 는 승인된 파일을 보관하는 곳입니다.

## 빠른 시작 ① Docker (시연 인스턴스)

필요한 것: Docker Desktop (Compose v2). 로컬 개발 데이터(`state/`)와 따로 떨어진 시연용 묶음입니다.

```bash
git clone <저장소 주소> rebal-agent && cd rebal-agent
cp .env.example .env            # 선택: DART_API_KEY(공시), ANTHROPIC_API_KEY(문장). 없어도 리밸런싱은 동작
REBAL_CODE_VERSION=$(git rev-parse HEAD) docker compose up -d --build    # 처음엔 빌드로 몇 분
docker compose ps               # db·api·worker·web 이 healthy 가 될 때까지
```

시연 계정은 자동으로 만들어지지 않습니다. **사람이 직접, 처음 한 번** 만듭니다:

```bash
docker compose run --rm api python -m rebal.auth seed-demo
```

비밀번호는 화면에 나오지 않고 볼륨 안 파일 `/data/state/demo_credentials.txt` 에만 적힙니다. 그 파일을 직접 열어 확인한 뒤 `http://127.0.0.1:8080/app/` 에서 로그인합니다 (이 컴퓨터에서만 열립니다).

| 시연 계정 | 역할 | 할 수 있는 일 |
|---|---|---|
| 김준비 `junbi@demo.local` | 작성자 | 실행(초안 만들기), 공시 초안 제출, 내보내기 |
| 이승인 `seungin@demo.local`, 박검토 `geomto@demo.local` | 승인자 | 실행, **결재**, 내보내기 |
| 최열람 `yeollam@demo.local` | 열람자 | 보기만 |
| 정관리 `admin@demo.local` | 관리자 | 토큰 목록 보기 (발급·결재 불가). 계정 만들기·비활성화는 터미널(`python -m rebal.auth`)에서 사람이 |

| 서비스 | 하는 일 |
|---|---|
| `db` | PostgreSQL 17. 시연은 `rebal_demo` 데이터베이스 (개발용 `rebal` 과 같은 컨테이너, 다른 DB) |
| `api` | 시작 때 DB 구조를 최신으로(`alembic upgrade head`), 가상 데이터 준비(`python -m rebal.db bootstrap-home`), 서버. 호스트에 포트를 열지 않음 |
| `worker` | 작업 처리 + 매일 07:30·18:30 시장 전체 공시 수집 예약 |
| `web` | nginx: React 화면(`/app/`, 보안 헤더·gzip) + `/api` 를 api 로 전달. `127.0.0.1:8080` 만 열림 |

- `.env` 에서는 `DART_API_KEY`, `ANTHROPIC_API_KEY`, `REBAL_LLM_MODEL`, `REBAL_LLM_DISABLED` 만 컨테이너로 넘어갑니다.
- 로그: `docker compose logs -f api worker`. 멈춤: `docker compose down` (데이터는 남음).
- 시연 데이터만 지우기: `docker compose down && docker volume rm <프로젝트>_rebal_home` (프로젝트 이름은 기본으로 폴더 이름, `docker volume ls` 로 확인). DB 까지: `docker compose up -d db && docker compose exec db dropdb -U rebal rebal_demo`.
- ⚠ `docker compose down -v` 는 **개발용 DB 볼륨(pgdata)까지** 지웁니다.
- 자동 점검: `bash scripts/compose_smoke.sh --down` (별도 프로젝트로 빌드·기동·확인·정리, 로그인이 필요한 확인은 하지 않음. 8080 이 비어 있어야 함). CI 의 `docker` job 이 같은 스크립트를 돌립니다.

| 문제 | 해결 |
|---|---|
| 8080 이 이미 사용 중 | 쓰는 프로그램을 끕니다. 포트를 바꾸려면 compose 의 web 포트와 `REBAL_PUBLIC_ORIGINS` 를 함께 (안 그러면 로그인이 403) |
| 5432 가 이미 사용 중 | `.env` 에 `REBAL_DB_PORT=55432` |
| 화면에서 400 | 주소를 `http://127.0.0.1:8080` 또는 `http://localhost:8080` 으로 (다른 이름은 막음) |
| api 가 healthy 가 안 됨 | `docker compose logs api` (DB 연결·마이그레이션 오류) |
| 진행 표시가 안 움직임 | `docker compose ps` 로 worker 가 healthy 인지 |

## 빠른 시작 ② 로컬 개발

필요한 것: [uv](https://docs.astral.sh/uv/) (Python 3.12 는 uv 가 준비), Node.js 22. Docker 는 PostgreSQL 을 쓸 때만.

```bash
uv sync                                     # 파이썬 패키지 (uv.lock 그대로)
cp .env.example .env                        # 선택 (위와 같음). 비워 두면 DB 는 SQLite state/rebal.db
uv run python scripts/make_data.py          # 가상 데이터 data/ (기준일 2026-12-10 고정)
cd frontend && npm ci && npm run build && cd ..   # React 화면 → frontend/dist (서버가 /app/ 에서 냄)
uv run python -m rebal.auth seed-demo       # 시연 계정 — 사람이 직접, 처음 한 번 (비밀번호는 state/demo_credentials.txt)
uv run python -m rebal.web                  # http://127.0.0.1:8765/app/ 이 열림 (/ 는 /app/ 으로)
```

- 서버 한 프로세스 안에서 작업 워커가 같이 돕니다. `--no-schedule`: 아침 예약 끄기, `--no-worker`: 워커를 따로(`uv run python -m rebal.jobs worker`), `--port N`: 다른 포트(허용 Origin 도 그 포트로 맞춰짐 — `uvicorn` 으로 직접 띄우지 말 것).
- 시연을 처음 상태로: `bash scripts/reset_demo.sh` (사람이 실행. `state/`·`outputs/`·`outbox/` 를 비우고 데이터·계정을 다시 만듦).
  ⚠ 결재 기록·계정·토큰을 포함해 DB 를 모두 지웁니다. `.env` 의 `REBAL_DATABASE_URL` 이 PostgreSQL 을 가리키면 그 DB 도 지웁니다.
- **데이터 폴더 `REBAL_HOME`**: 설정·데이터·산출 파일·SQLite DB 는 모두 이 폴더 기준입니다 (기본: 저장소 폴더). 시험 삼아 따로 돌릴 때는 빈 폴더를 주고 준비합니다:
  ```bash
  export REBAL_HOME=/tmp/rebal-sandbox
  uv run python -m rebal.db bootstrap-home    # config 복사 + 가상 데이터 (계정은 만들지 않음)
  uv run python -m rebal.web --port 8766 --no-schedule
  ```
- PostgreSQL 로: `docker compose up -d db` 후 `.env` 에 `REBAL_DATABASE_URL=postgresql+psycopg://rebal:rebal@localhost:5432/rebal`. 테이블은 처음 연결할 때 Alembic 마이그레이션으로 자동 적용 (`uv run python -m rebal.db status`).
- 화면 개발: `cd frontend && npm run dev` → `http://localhost:5173/app/` (API 는 8766 의 샌드박스 서버로 전달). 서버 API 를 바꿨다면 `uv run python scripts/export_openapi.py` 후 `npm run gen:api`.
- 화면 없이 터미널로:
  ```bash
  uv run python -m rebal.cli run all                           # 리밸런싱 FUND-A·B·C ("스크립트" 계정으로 기록)
  uv run python -m rebal.cli brief --date 2026-12-07 --lookback 3   # 공시 브리핑 (DART_API_KEY 필요)
  uv run python -m rebal.cli ingest --days 7                         # 시장 전체 공시 7일치 + 펀드 종목 원문·요약을 DB 에 저장 (DART_API_KEY 필요, 요약은 Claude 키가 있을 때)
  uv run python -m rebal.cli --email junbi@demo.local run FUND-B    # 그 사람으로 실행 (비밀번호를 물음)
  ```

| 펀드 | 상황 | 결과 |
|---|---|---|
| FUND-A | 3종목이 목표에서 크게 이탈 (한 종목은 현재 12.5%) | 주문 3건 → 결재 대기 |
| FUND-B | 현금이 빠듯함 | 매수를 약 0.60 비율로 축소, 남은 현금은 부족 비중 큰 종목부터 → 결재 대기 |
| FUND-C | 목표 비중이 12%로 잘못 입력됨 | 한도 C1(단일종목 10%) 위반 → 주문지를 만들지 않고 중단 |

화면별 사용법: `docs/web_guide.md`

## 시험

```bash
uv run pytest -q                       # 백엔드 (SQLite, 임시 폴더 사용, 네트워크·API 키 불필요)
uvx ruff check .                       # 린트
cd frontend
npm test                               # 화면 단위 시험 (Vitest)
npm run lint && npm run typecheck
npx playwright install chromium        # E2E 브라우저 (처음 한 번)
npm run build && npm run e2e           # 브라우저 E2E (Playwright)
```

- **PostgreSQL 로 백엔드 시험**: 시험은 시작할 때 DB 를 비우므로 개발 DB(`rebal`)가 아닌 **시험 전용 DB** 를 씁니다.
  ```bash
  docker compose up -d db && docker compose exec db createdb -U rebal rebal_test
  REBAL_DATABASE_URL=postgresql+psycopg://rebal:rebal@localhost:5432/rebal_test uv run pytest -q
  ```
- **E2E** 는 매번 새 임시 폴더·빈 DB 에 시험 코드가 가짜 계정을 만들고 포트 8767 에 서버를 띄운 뒤, 끝나면 지웁니다 (실제 `state/`·8765 는 쓰지 않음). PostgreSQL 로 돌리려면 이름이 `rebal_…_e2e` 인 빈 DB 를 `E2E_DATABASE_URL` 로 줍니다.
- CI(`.github/workflows/ci.yml`, push·PR 마다): backend(SQLite·PostgreSQL), frontend(타입·lint·Vitest·빌드), docker(이미지 빌드 + compose 스모크), e2e(Playwright, PostgreSQL).
- 무엇을 확인하는지: `docs/test_plan.md`.

## Claude Code(MCP) 연결

프로젝트 폴더에서 Claude Code 를 열면 `.mcp.json` 으로 `rebal` MCP 서버(도구 12개)가 등록됩니다. MCP 서버는 업무 코드를 직접 부르지 않고 **웹 API 를 부르는 클라이언트**라서 서버가 켜져 있어야 합니다.

1. 웹 화면(작성자·승인자로 로그인) → **"내 에이전트 토큰"** 에서 토큰 발급 (원문은 한 번만 보임).
2. `.env` 에 넣고 Claude Code 를 다시 엽니다.
   ```
   REBAL_AGENT_TOKEN=<발급한 토큰>
   REBAL_API_URL=http://127.0.0.1:8765     # Docker 시연이면 http://127.0.0.1:8080
   ```
3. 대화로 시킵니다.
   ```
   > FUND-B 리밸런싱해줘
   > 오늘 관심 종목 공시 브리핑 만들어줘
   ```

- 토큰은 발급한 서버의 DB 에만 있습니다 (8765 에서 발급한 토큰은 8080 에서 쓸 수 없음).
- MCP 는 `.env` 에서 이 세 값(`REBAL_AGENT_TOKEN`, `REBAL_API_URL`, `REBAL_API_URL_ALLOW_REMOTE`)만 읽고, 접속 주소는 이 컴퓨터(127.0.0.1·localhost)만 허용합니다.
- 에이전트가 만든 초안은 토큰을 발급한 사람이 "시킨 사람"으로 기록되어, 그 사람은 결재할 수 없습니다 (다른 승인자가 결재). 업무 순서는 `.claude/skills/` 의 두 스킬이 안내합니다.

## 폴더 구조

```
rebal/
├── core/          공통: 경로(REBAL_HOME), LLM 호출과 숫자 대조, run·결재 기록, 실행 기록
├── rebalancing/   기능 1 (계산 engine, 한도, 검증, 주문지, 메일)
├── disclosure/    기능 2 (DART 수집, 규칙 분류, 수치 추출, 브리핑, 공시별 검토)
├── db/            SQLAlchemy 모델·저장소, python -m rebal.db (status·bootstrap-home 등)
├── auth/          비밀번호·세션·토큰, 역할 권한표(policy)
├── api/           FastAPI /api/v1 라우터·응답 모양·인증 의존성
├── jobs/          DB 작업 큐, 워커, 아침 예약
└── web/           앱 조립(app.py: 보안 헤더, /app/ 서빙), python -m rebal.web
rebal_mcp/         MCP 서버 (API 클라이언트)
frontend/          React + TypeScript (src/, e2e/ Playwright)
migrations/        Alembic
config/            한도·공시 규칙·관심 종목·학습용 펀드 (yaml)
scripts/           가상 데이터, 시연 초기화, OpenAPI 내보내기, compose 스모크, E2E 시드
docker/            Dockerfile.api·web, nginx.conf, 시작 스크립트
tests/             pytest (tests/scenarios: 사용자 흐름)
.claude/           Claude Code 설정·hook(사람 전용 명령 차단)·스킬
```

실행하면 생기는 폴더 (git 에 올라가지 않음): `data/`(가상 원본 파일), `outputs/`(run 별 산출물), `outbox/`(승인 후 내보낸 파일), `state/`(SQLite DB, 시연 계정 파일).

## 문서

| 문서 | 내용 |
|---|---|
| `SPEC.md` | 업무 설계 (기능 1: 1~20장, 기능 2: 21~29장) |
| `docs/fullstack_design.md` | 풀스택 전환 설계: 구조, DB, 인증·권한, 작업 큐, API, 프론트, Docker, CI |
| `docs/disclosure_design.md` | 공시 모니터링 설계 (구현 기준, 한계) |
| `docs/web_guide.md` | 웹 화면 사용법 |
| `docs/deploy_plan.md` | 공개 시연 배포 계획과 공개 시연 모드 설정 (`REBAL_PUBLIC_DEMO` 등) |
| `docs/deploy.md` | 공개 시연 서버(Lightsail) 운영 안내: 서버 준비, HTTPS, 시연 데이터, 백업·업데이트 |
| `docs/test_plan.md` | 시험 계획 (자동·수동) |
| `docs/DEVLOG.md` | 개발 과정 기록: 무엇을 왜 했고 어떻게 확인했는지 |
| `docs/fullstack_learning.md` | 단계별 학습 노트 |

## 보안 원칙 요약

| 원칙 | 구현 |
|---|---|
| 숫자는 코드가 계산한다 | 리밸런싱 계산과 검증은 서로 독립 재계산. 공시 수치는 DART 구조화 API 응답에서. LLM 은 `{total_buy_krw}` 같은 자리 표시로만 숫자를 언급하고, 없는 숫자가 나오면 반려·재생성(최대 2회) → 템플릿 |
| 판단 기준은 설정 파일에 | 한도 `config/constraints.yaml`, 공시 중요도 `config/disclosure_rules.yaml`. LLM 은 규칙에 안 걸린 공시의 범주 라벨만 고름 |
| 에이전트는 데이터를 옮기지 않는다 | MCP 도구 사이에는 `run_id` 만 오가고 결과는 서버에 저장 |
| 결재는 사람만, 서버가 강제 | 로그인한 승인자만, 서비스 계정(에이전트·예약·스크립트) 불가, 작성·수정·제출·지시한 사람 불가(4-eyes). MCP 에 결재 도구 없음 + `.claude/settings.json` deny + hook. 승인 때 파일 지문 기록, 이후 바뀌면 내보내기 거부 |
| 이 컴퓨터에서만 | 서버·nginx 는 127.0.0.1 에만 열고 Host 허용 목록(DNS rebinding 방어). 세션 쿠키 HttpOnly + CSRF 토큰 + Origin 검사. API 응답 `no-store`, 화면 CSP(인라인 스크립트 금지) |
| 비밀값은 이미지·저장소 밖 | `.env` 는 git·Docker 이미지에 넣지 않고 compose 가 필요한 값만 골라 넘김. 컨테이너는 비루트·특수 권한 없음 |
| 추적·재현 | run 에 입력 해시·설정 스냅숏·코드 버전, 모든 도구 호출은 `audit_events`, DART 원본 응답 저장(네트워크 없이 재분석) |

## 가정과 한계

- 리밸런싱의 한도(단일종목 10%, 회전율 30%)와 거래세율은 가정입니다. 실제 OMS·증권사 양식은 반영하지 않았습니다.
- 공시 분류 키워드는 직접 정한 규칙을 실제 DART 응답으로 보정한 것입니다. 규칙에 없는 공시는 '미분류' 절에 제목 그대로 나옵니다. 주요사항보고서 구조화 API 는 유상증자·전환사채만 연결했습니다.
- 같은 컴퓨터·같은 OS 사용자로 도는 에이전트는 로컬 개발 모드에서 DB 파일에 직접 접근할 수 있습니다. 서버 권한을 완전히 분리하려면 Docker 시연처럼 서버를 따로 띄웁니다.
