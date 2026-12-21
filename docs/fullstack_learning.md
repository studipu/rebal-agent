# 풀스택 따라가기 가이드

> 코드를 직접 짜 본 경험이 없어도 이 프로젝트의 풀스택 전환 과정을 **이해하고, 직접 돌려 보고, 남에게 설명할 수 있게** 만드는 문서입니다.
>
> - 무엇을 만들지(설계): `docs/fullstack_design.md`
> - 무엇을 했는지(작업 기록): `docs/DEVLOG.md` 17단계부터
> - **왜 그렇게 하는지, 어떻게 따라 하는지(이 문서)**: 개념 → 이 프로젝트의 어느 파일 → 직접 해 보기 → 스스로 확인 질문
>
> 단계(F1~F8)를 하나 끝낼 때마다 6장에 그 단계의 학습 노트를 채웁니다.

---

## 0. 읽는 순서

1. **1장 큰 그림**을 먼저 읽습니다. 버튼 하나를 눌렀을 때 무슨 일이 일어나는지 한 번 따라가면 나머지가 다 이 그림의 부품입니다.
2. **2장 용어**는 처음부터 외우지 말고, 모르는 단어가 나올 때 찾아봅니다.
3. **3장 준비**대로 환경을 맞춥니다 (한 번만).
4. F8 이후의 기능(공시 내부 검토, 실패 안내, 다시 실행, pytest 속도, 복구 지표, 실제 DB 마이그레이션)은 **8장**에 날짜별로 있습니다.
5. 단계가 끝날 때마다 **6장 해당 단계**를 읽고 "직접 해 보기"를 따라 합니다. 실제로 명령을 쳐 보고 결과를 눈으로 확인하는 것이 핵심입니다.
6. 코드가 낯설면 **5장 코드 읽는 법**을 옆에 펴 둡니다.

---

## 1. 큰 그림: "FUND-B 주문 만들기" 버튼 하나가 지나가는 길

전환이 끝나면 이렇게 동작합니다. 각 칸이 풀스택의 한 부품입니다.

```
① 브라우저 (React)          사용자가 [주문 만들기] 클릭
      │  HTTP 요청: POST /api/v1/runs  {"kind":"rebalancing","fund_id":"FUND-B"}
      │  (로그인 쿠키가 함께 감 → 서버가 "누가" 보냈는지 앎)
      ▼
② nginx (web 컨테이너)       /api 로 시작하면 api 서버로 넘김, 나머지는 화면 파일을 줌
      ▼
③ API 서버 (FastAPI)         • 이 사람 로그인했나? (인증)
      │                       • 실행할 권한이 있나? (권한: preparer 이상)
      │                       • DB에 run 한 줄, 작업(job) 한 줄 기록
      │  응답: 201 {"run_id":"20261210_FUND-B_03","status":"queued"}   ← 여기서 바로 끝남
      ▼
④ DB (PostgreSQL)            runs, jobs 테이블에 저장
      ▲
⑤ 워커 (worker 컨테이너)      jobs 에서 할 일을 하나 꺼냄 → 기존 업무 로직 실행
      │                       계산 → 한도 → 검증 → 주문지 → 메일, 단계마다 DB에 기록
      ▼
⑥ 브라우저                    "진행 상황 알려줘" 연결(SSE)을 열어 두고 단계가 끝날 때마다 화면 갱신
      ▼
⑦ 결재                        다른 사람(approver)이 로그인해 [승인] → 서버가 규칙 검사
                              (서비스 계정인가? 요청한 본인인가? 파일이 바뀌었나?) → 통과하면 기록
```

지금(전환 전)과 다른 점 세 가지만 기억하면 됩니다.
- **③에서 바로 응답하고, 실제 일은 ⑤ 워커가 한다.** 오래 걸리는 일을 요청과 분리하는 것이 실무 백엔드의 기본입니다.
- **"누가"를 서버가 안다.** 로그인 쿠키(사람)나 토큰(에이전트)으로 식별하고, 권한 판단도 서버가 합니다.
- **상태가 파일이 아니라 DB에 있다.** 여러 사람·여러 프로세스가 동시에 써도 안전합니다.

---

## 2. 용어 (이 프로젝트 기준)

| 용어 | 한 줄 설명 | 비유 | 이 프로젝트에서 |
|---|---|---|---|
| **프론트엔드** | 사용자가 보는 화면. 브라우저에서 실행 | 은행 창구 | `frontend/` (React) |
| **백엔드** | 화면 뒤에서 규칙을 지키고 데이터를 저장하는 서버 | 창구 뒤 사무실 | `rebal/api/`, `rebal/jobs/` |
| **API** | 프론트와 백엔드가 주고받는 약속된 주소·형식 | 창구에 내는 신청서 양식 | `/api/v1/runs` 등 |
| **HTTP 메서드** | GET(조회), POST(생성·실행), DELETE(삭제) | 신청서 종류 | `POST /runs` = 실행 요청 |
| **상태 코드** | 응답 결과 번호. 200 성공, 201 생성됨, 401 로그인 필요, 403 권한 없음, 404 없음, 409 규칙 위반 | 접수증 도장 | 4-eyes 위반 → 409 |
| **JSON** | 데이터를 글자로 주고받는 형식 `{"fund_id":"FUND-B"}` | 신청서 내용 | 요청·응답 본문 |
| **FastAPI** | 파이썬으로 API 서버를 만드는 도구 | 사무실 운영 매뉴얼 | `rebal/api/app.py` |
| **라우터** | "이 주소로 오면 이 함수 실행" 연결표 | 안내 데스크 | `rebal/api/routers/` |
| **스키마 (pydantic)** | 요청·응답 모양의 정의. 틀리면 자동 거절 | 양식의 필수 칸 | `rebal/api/schemas/` |
| **DB (PostgreSQL)** | 표(테이블) 형태로 데이터를 안전하게 저장 | 장부 보관실 | `db` 컨테이너 |
| **테이블·행·열** | 엑셀 시트·줄·칸과 같음 | | `runs` 테이블의 한 행 = run 하나 |
| **SQL** | DB에 묻고 쓰는 언어 `SELECT * FROM runs` | 장부 조회 요청서 | 대부분 ORM이 대신 씀 |
| **ORM (SQLAlchemy)** | 파이썬 객체로 DB를 다루게 해 주는 도구 | 장부 담당 비서 | `rebal/db/models.py` |
| **마이그레이션 (Alembic)** | DB 표 구조를 바꾸는 이력. 코드처럼 버전 관리 | 장부 양식 변경 기록 | `migrations/versions/` |
| **트랜잭션** | 여러 변경을 "전부 성공 아니면 전부 취소"로 묶음 | 결재 서류 묶음 | 승인 + 기록을 함께 저장 |
| **인증 (Authentication)** | 너 누구니? | 신분증 확인 | 로그인 |
| **권한 (Authorization)** | 너 이거 해도 되니? | 결재권 확인 | 역할(approver 등) |
| **세션·쿠키** | 로그인 후 브라우저가 들고 다니는 출입증 | 방문증 | HttpOnly 쿠키 |
| **API 토큰** | 프로그램용 출입증 | 업무용 출입 카드 | 에이전트 서비스 계정 |
| **해시** | 원문을 되돌릴 수 없는 지문으로 바꿈 | 지문 | 비밀번호, 파일 sha256 |
| **CSRF** | 다른 사이트가 내 브라우저로 몰래 요청 보내는 공격 | 위조 신청서 | CSRF 토큰으로 막음 |
| **작업 큐 (Job queue)** | 할 일 목록. 워커가 하나씩 꺼내 처리 | 접수 대기표 | `jobs` 테이블 |
| **워커** | 큐의 일을 처리하는 별도 프로그램 | 처리 담당자 | `worker` 컨테이너 |
| **SSE** | 서버가 브라우저에 진행 상황을 계속 보내는 연결 | 진행 상황 안내 방송 | `/runs/{id}/events` |
| **React** | 화면을 부품(컴포넌트) 단위로 만드는 도구 | 레고 블록 | `frontend/src/` |
| **컴포넌트** | 화면 부품. 함수 하나가 화면 한 조각 | 레고 한 개 | `ApprovalPanel.tsx` |
| **TypeScript** | 자바스크립트 + 타입. 실행 전에 실수를 잡음 | 맞춤법 검사기 | `.ts`, `.tsx` 파일 |
| **Vite** | 프론트 개발 서버·빌드 도구 | 공방 작업대 | `npm run dev` |
| **Docker 이미지·컨테이너** | 프로그램과 실행 환경을 통째로 묶은 상자 / 그 상자를 실행한 것 | 이삿짐 상자 / 풀어 놓은 방 | `docker/Dockerfile.*` |
| **Docker Compose** | 여러 컨테이너를 한 번에 띄우는 설정 | 이사 계획표 | `docker-compose.yml` |
| **CI** | 코드를 올릴 때마다 자동으로 검사·테스트 | 자동 품질 검사 라인 | `.github/workflows/ci.yml` |
| **SQLite** | 파일 하나로 된 가벼운 DB. 서버 없이 동작 | 개인 수첩 | 로컬 기본 `state/rebal.db` |
| **기본키 (PK)** | 행을 하나로 특정하는 열 | 주민번호 | `runs.run_id` |
| **외래키 (FK)** | 다른 테이블의 행을 가리키는 열. 없는 대상을 가리키지 못하게 막음 | 소속 부서 코드 | `run_steps.run_id → runs` |
| **인덱스** | 특정 열로 빨리 찾기 위한 색인 | 책 뒤 찾아보기 | `approvals.status` |
| **JSONB** | PostgreSQL 의 검색 가능한 JSON 저장 형식 | 구조가 자유로운 메모 칸 | `runs.meta` |
| **저장소 (Repository)** | DB 읽기·쓰기 코드를 모아 둔 계층 | 장부 담당 창구 | `rebal/db/repo.py` |
| **데이터 이전 (Migration of data)** | 예전 저장소의 데이터를 새 저장소로 옮기는 일 | 이사 짐 옮기기 | `python -m rebal.db import-files` |
| **역할 기반 권한 (RBAC)** | 사람마다가 아니라 역할마다 할 수 있는 일을 정하고, 사람에게 역할을 줌 | 직급별 결재 권한표 | `rebal/auth/policy.py` 의 `PERMISSIONS` |
| **4-eyes 원칙** | 중요한 일은 두 사람이 본다. 요청한 사람이 스스로 승인하지 못함 | 기안자와 결재자는 다른 사람 | `decide_check` → 409 |
| **서비스 계정** | 사람이 아니라 프로그램용 계정. 사람 비밀번호가 없고 토큰으로만 들어옴 | 무인 출입 카드 | `agent@system.local` (결재 불가) |
| **Principal (주체)** | "지금 이 일을 하는 게 누구인가"를 담은 값 | 결재 서류의 기안자 칸 | `rebal/auth/principal.py` |
| **contextvars** | 요청마다 따로 기억하는 파이썬 변수. 동시에 온 두 요청이 섞이지 않음 | 창구별 번호표 | `acting_as(p)` |
| **argon2** | 비밀번호 전용 해시. 일부러 느리고 메모리를 많이 써서 무작위 대입을 어렵게 함 | 여러 겹 금고 | `accounts.py` 의 `PasswordHasher` |
| **HttpOnly 쿠키** | 자바스크립트가 읽을 수 없는 쿠키. 화면 코드가 해킹돼도 출입증을 훔치기 어려움 | 지갑 안쪽 주머니 | `rebal_session` |
| **Origin 검사** | 요청이 어느 사이트에서 왔는지 확인해 다른 사이트의 요청을 거절 | 신청서의 발신처 확인 | 웹 서버의 `writer` 검사 |
| **비동기 작업** | 요청은 접수만 하고 바로 끝내고, 실제 일은 나중에 다른 곳에서 처리 | 세탁소 접수증 | `POST /runs` → 201, 워커가 처리 |
| **SKIP LOCKED** | PostgreSQL 에서 "남이 잠근 줄은 건너뛰고 가져가기" | 이미 다른 직원이 집은 서류는 건너뜀 | `queue.claim` |
| **지수 백오프** | 다시 시도할 때마다 기다리는 시간을 두 배로 | 전화가 안 되면 점점 길게 쉬었다가 다시 | 30초 → 60초 |
| **멱등성 (Idempotency)** | 같은 요청을 여러 번 보내도 결과가 한 번 보낸 것과 같음 | 엘리베이터 버튼을 여러 번 눌러도 한 번 | `Idempotency-Key` 헤더 |
| **problem+json** | HTTP 오류 응답의 표준 형식 (RFC 9457) | 반려 사유서 양식 | `{type, title, status, detail}` |
| **OpenAPI** | API 의 주소·입력·응답 모양을 기계가 읽을 수 있게 적은 문서 | 신청서 양식 모음집 | `/api/v1/openapi.json` (F5 에서 TS 타입 생성) |
| **최소 권한 원칙** | 꼭 필요한 권한만 준다. 에이전트는 실행은 되지만 결재는 안 됨 | 심부름꾼에게 도장은 안 맡김 | 권한표의 `agent` 행 |
| **Bearer 토큰** | "이 값을 가진 사람(프로그램)이 들어온다"는 출입증. 요청 머리말 `Authorization: Bearer …` 로 보냄 | 출입 카드 | `REBAL_AGENT_TOKEN` |
| **토큰 폐기 (Revocation)** | 발급한 토큰을 무효로 만들기. 이미 맡겨 둔 일도 실행 직전에 다시 확인 | 분실 카드 정지 | `DELETE /tokens/{id}`, `jobs.token_id` |
| **API 클라이언트** | 서버의 API 를 불러 쓰는 쪽 프로그램. 서버 안의 함수에 직접 손대지 않음 | 창구 앞 손님 | `rebal_mcp/client.py` |
| **컴포넌트** | 화면 조각을 함수 하나로 만든 것. 같은 조각을 여러 화면에서 다시 씀 | 서식 도장 | `ApprovalPanel.tsx` |
| **SPA (단일 페이지 앱)** | 페이지를 새로 받지 않고 주소에 맞춰 화면만 바꾸는 웹 앱 | 한 권짜리 바인더에서 탭만 넘김 | `/app/` |
| **캐시 (서버 상태)** | 서버에서 받은 데이터를 잠시 기억해 다시 쓰기 | 자주 보는 서류 사본 | TanStack Query |
| **타입 자동 생성** | API 명세에서 화면 코드용 타입을 만들어 서버·화면 불일치를 검사로 잡기 | 양식이 바뀌면 작성 칸도 같이 바뀜 | `npm run gen:api` |
| **CSP** | 화면이 쓸 수 있는 스크립트·글꼴·접속 출처를 브라우저에 알려 주는 보안 헤더 | 출입 허가 명단 | `/app` 응답 헤더 |
| **XSS** | 남이 넣은 글자가 화면에서 스크립트로 실행되는 공격 | 서류에 숨겨 둔 지시문 | `lib/Briefing.tsx` 가 막음 |
| **E2E 테스트** | 실제 브라우저로 사용자처럼 처음부터 끝까지 눌러 보는 테스트 | 모의 고객 | Playwright |
| **이미지 / 컨테이너** | 실행 준비가 끝난 읽기 전용 틀 / 그 틀로 띄운 실행 중인 하나 | 붕어빵 틀 / 붕어빵 | `rebal-api:local` 로 api·worker 두 컨테이너 |
| **Docker Compose** | 여러 컨테이너의 구성(포트·볼륨·순서)을 파일 하나로 적고 한 번에 띄우기 | 행사 진행표 | `docker-compose.yml` |
| **볼륨** | 컨테이너를 지워도 남는 데이터 저장소 | 사물함 | `pgdata`, `rebal_home` |
| **리버스 프록시** | 바깥 요청을 받아 안쪽 서버로 전달하는 문지기 | 안내 데스크 | nginx (`web`) |
| **헬스 체크** | "살아서 일할 수 있나"를 주기적으로 묻는 확인 | 출근 확인 | `/healthz`, compose `healthcheck` |
| **비루트 실행** | 컨테이너 안 프로그램을 관리자(root)가 아닌 일반 사용자로 | 손님용 출입증 | uid 10001 |
| **스모크 테스트** | 띄운 뒤 핵심만 빠르게 확인하는 점검 (전원 넣고 연기 안 나는지) | 개점 전 점검표 | `scripts/compose_smoke.sh` |
| **E2E (Playwright)** | 진짜 서버·DB·브라우저를 이어 붙여 사용자처럼 처음부터 끝까지 눌러 보는 시험 | 모의 고객 | `frontend/e2e/` |
| **시드 (seed)** | 시험·시연에 필요한 처음 데이터를 넣는 것 | 개점 전 진열 | `scripts/e2e_seed.py` |
| **flaky 시험** | 코드가 같은데 돌릴 때마다 결과가 달라지는 시험 | 가끔 울리는 화재 경보 | 고정 대기 대신 `expect` 자동 대기 |
| **trace** | 실패한 시험의 화면·클릭·네트워크를 시간순으로 담은 기록 | 블랙박스 | `test-results/` |
| **린트 (ESLint)** | 실행 전에 코드의 위험한 습관을 찾아 주는 검사 | 맞춤법 검사기 | `npm run lint` |
| **접근성 (a11y, axe)** | 화면 낭독기·키보드 사용자도 쓸 수 있는지. axe 는 그걸 자동 점검하는 도구 | 경사로·점자 안내 | `e2e/a11y.spec.ts` |

---

## 3. 준비 (한 번만)

| 도구 | 확인 명령 | 이 컴퓨터 상태 (2026-12-07) |
|---|---|---|
| uv (파이썬) | `uv --version` | 설치됨 |
| Node.js (프론트) | `node --version` | v22 설치됨 |
| Docker | `docker --version`, `docker compose version` | 설치됨 |
| GitHub CLI | `gh --version` | 설치됨 (저장소는 아직 없음) |

터미널은 프로젝트 폴더에서 엽니다.

```bash
cd ~/Desktop/project/fund_rebalancing
uv sync                 # 파이썬 패키지 설치
uv run pytest -q        # 지금 상태 확인: 모두 통과해야 함
```

에디터는 VS Code 를 권합니다. 파일 왼쪽 목록에서 열고, `Cmd+클릭`으로 함수 정의로 이동하면 코드 따라가기가 훨씬 쉽습니다.

---

## 4. 코드를 따라가는 방법

각 단계에서 아래 순서로 보면 됩니다.

1. **DEVLOG 해당 단계**를 읽는다 → 무엇을 왜 했는지.
2. **변경된 파일 목록**을 본다.
   ```bash
   git show --stat <커밋>        # 어떤 파일이 바뀌었나
   git show <커밋> -- <파일>      # 그 파일에서 무엇이 바뀌었나 (+ 추가, - 삭제)
   ```
3. **테스트부터** 읽는다. 테스트는 "이 코드가 무엇을 보장하는가"를 예시로 적어 둔 것이라, 본 코드보다 읽기 쉽습니다.
4. 직접 돌려 본다 (6장 각 단계의 "직접 해 보기").
5. 일부러 망가뜨려 본다 (각 단계에 하나씩 제안). 테스트가 빨갛게 실패하는 것을 보면 그 테스트가 무엇을 지키는지 체감됩니다. 끝나면 `git checkout -- <파일>`로 되돌립니다.

---

## 5. 코드 읽는 법 (필요한 만큼만)

### 5-1. 파이썬

```python
from rebal.core import runs            # 다른 파일(모듈)의 기능을 가져옴

def create_run(fund_id: str) -> dict:   # 함수 정의. ": str" 은 입력 타입, "-> dict" 는 결과 타입 (힌트)
    """설명 문장 (docstring)"""
    if not fund_id:                     # 조건
        raise ValueError("펀드 없음")    # 오류를 일으켜 멈춤
    return {"run_id": "...", "fund": fund_id}   # 결과 돌려줌

class Run(Base):                        # 클래스: 데이터와 기능의 묶음. 여기선 DB 테이블 한 개
    run_id: Mapped[str] = mapped_column(primary_key=True)   # 테이블의 열(column)

@router.post("/runs")                   # 데코레이터: 아래 함수에 기능을 덧붙임. 여기선 "POST /runs 가 오면 이 함수 실행"
def post_run(body: RunCreate, user: User = Depends(current_user)):   # Depends: 로그인 사용자를 자동으로 넣어 줌
    ...

async def events(...):                  # async: 기다리는 동안 다른 요청을 처리할 수 있는 함수 (SSE 등)
    await something()
```

### 5-2. TypeScript / React

```tsx
type Run = { runId: string; status: "queued" | "running" | "done" };   // 데이터 모양 정의

export function RunRow({ run }: { run: Run }) {     // 컴포넌트 = 화면 조각을 돌려주는 함수. { run } 은 받은 값(props)
  return <a href={`/runs/${run.runId}`}>{run.runId}</a>;   // HTML 처럼 보이는 JSX. {} 안은 자바스크립트 값
}

const { data, isLoading } = useQuery({ queryKey: ["runs"], queryFn: fetchRuns });  // 훅: 서버 데이터 가져오기 + 로딩 상태
const [name, setName] = useState("");               // 상태: 바뀌면 화면이 다시 그려짐
```

### 5-3. 자주 보는 파일 종류

| 파일 | 내용 |
|---|---|
| `pyproject.toml` | 파이썬 패키지 목록과 설정 |
| `package.json` | 프론트 패키지 목록과 명령 (`npm run dev` 등) |
| `alembic.ini`, `migrations/` | DB 구조 변경 이력 |
| `Dockerfile` | 이미지 만드는 순서 |
| `docker-compose.yml` | 컨테이너 묶음 |
| `.env` | 비밀값 (git에 안 올라감) |
| `*.yml` (`.github/workflows`) | CI 순서 |

---

## 6. 단계별 학습 노트

각 단계가 끝나면 아래 형식으로 채웁니다. 지금은 **무엇을 배우게 될지**만 적혀 있습니다.

```
### Fn. 제목
- 이 단계에서 배우는 것
- 지도: 열어 볼 파일 (읽는 순서대로)
- 직접 해 보기: 명령과 기대 결과
- 망가뜨려 보기: 하나 바꿔서 테스트가 잡는지
- 스스로 확인 질문 (설명할 수 있어야 하는 것) + 답
```

### F0. 저장소와 CI — *완료 (DEVLOG 17단계)*

**이 단계에서 배우는 것**
- **git**: 내 컴퓨터 안의 변경 이력 장부. 커밋 = "이 시점의 파일 상태 + 왜 바꿨는지 메모".
- **GitHub**: 그 장부의 온라인 사본. 백업이자 협업·공유 장소. 이 프로젝트는 비공개 저장소 `studipu/rebal-agent`.
- **브랜치**: 원본(main)을 건드리지 않고 따로 작업하는 갈래. 다 되면 main 에 합친다.
- **PR (Pull Request)**: "이 브랜치를 main 에 합쳐 주세요" 요청서. 무엇이 왜 바뀌었는지 설명이 붙고, CI 결과가 함께 표시된다. **F1부터 단계마다 PR 하나**로 진행한다.
- **CI (GitHub Actions)**: 코드를 올리면 GitHub 서버가 자동으로 린트(코드 규칙 검사)와 테스트를 돌린다. 내 컴퓨터에서만 되는 코드를 막는다.
- **린트 (ruff)**: 실행하지 않고 코드를 읽어 실수·규칙 위반을 찾는 도구. 예: 쓰지 않는 import, 예외를 감추는 패턴.

**지도 (읽는 순서)**
1. `.github/workflows/ci.yml` — CI가 하는 일이 위에서 아래로 적혀 있다: 코드 받기 → uv 설치 → 패키지 설치 → 린트 → 테스트.
2. `pyproject.toml` 아래쪽 `[tool.ruff]` — 어떤 규칙으로 검사하는지와, 일부러 끈 규칙과 그 이유.
3. GitHub 저장소 화면의 **Actions** 탭 — 실행 기록과 각 단계 로그.

**직접 해 보기**
```bash
git log --oneline | head          # 최근 커밋 목록
git remote -v                     # 온라인 사본 주소 (origin)
uvx ruff check .                  # 린트: "All checks passed!" 가 나와야 함
gh run list --limit 3             # GitHub 에서 돈 CI 결과 (success)
gh repo view --web                # 브라우저로 저장소 열기
```

**망가뜨려 보기**
- 아무 파이썬 파일 맨 위에 `import os` 한 줄을 추가하고 `uvx ruff check .` → `F401 'os' imported but unused`. 되돌리기: `git checkout -- <파일>`.

**스스로 확인 질문**
- Q. 테스트가 내 컴퓨터에서 통과하는데 CI가 왜 필요한가?
  A. 내 컴퓨터에만 있는 파일·설정·설치 상태에 기대는 코드를 잡아낸다. CI는 매번 깨끗한 환경에서 처음부터 설치해 돌리므로 "다른 사람 컴퓨터에서도 된다"는 증거가 된다. 실제로 이 프로젝트에서 `httpx`가 직접 의존성에 빠져 있던 문제(14단계)가 이런 종류다.
- Q. 왜 main 에 바로 올리지 않고 브랜치·PR 로 하나?
  A. main 은 항상 동작하는 상태로 두고, 변경은 PR 에서 설명·검사(CI)를 거친 뒤 합친다. 무엇이 왜 바뀌었는지 단위로 이력이 남아 나중에 추적하기 쉽다.
- Q. 린트 규칙을 일부 끈 이유는?
  A. 규칙은 팀의 합의다. FastAPI 관례(`Depends`)와 충돌하는 B008, 이 코드에선 소음인 B905 는 끄고, 이유를 설정 파일에 주석으로 남겼다.

### F1. DB 기반 — *완료 (DEVLOG 19단계, 브랜치 `f1-db`)*

**한 문장 요약**: run·결재·실행 기록을 **파일(run.json, approval.json, audit.jsonl)에서 DB 테이블로** 옮겼다. 주문지·메일 같은 산출 파일은 그대로 폴더에 있다.

**왜 옮기나 (파일 vs DB)**

| | 파일 (전) | DB (후) |
|---|---|---|
| 동시에 둘이 쓰면 | 나중에 쓴 쪽이 앞의 내용을 덮어씀 | 트랜잭션이 한 건씩 안전하게 처리 |
| "승인 대기인 것만" 찾기 | 모든 폴더를 열어 보며 찾음 | `WHERE status='pending_review'` 한 줄 |
| 중간에 실패하면 | 반쯤 쓴 파일이 남을 수 있음 | 전부 취소(rollback) |
| 구조가 바뀌면 | 옛 파일과 새 파일 모양이 섞임 | 마이그레이션으로 버전 관리 |
| 여러 서버(api·worker)가 같이 쓰기 | 같은 디스크가 필요 | 네트워크로 같은 DB 에 접속 |

**구조: 3층으로 나눴다**

```
업무 코드 (core/runs.py, core/approval.py, core/audit.py, disclosure/service.py)
   │  "run 하나 읽어 줘" — SQL 을 모른다. 예전과 같은 모양의 dict 를 주고받는다
   ▼
저장소 (rebal/db/repo.py)          ← DB 를 만지는 코드는 전부 여기
   │  ORM 객체로 읽고 쓰기
   ▼
모델·연결 (rebal/db/models.py, session.py) → SQLite 파일 또는 PostgreSQL
```
이렇게 나눈 덕에 **업무 코드와 기존 테스트 94개를 거의 고치지 않고** 저장 위치만 바꿀 수 있었다. 이것이 계층을 나누는 이유다.

**지도 (읽는 순서)**
1. `rebal/db/models.py` — 테이블 6개. 클래스 = 테이블, 속성 = 열. 각 클래스 설명에 "예전 어느 파일이었는지"가 적혀 있다.
2. `migrations/versions/0001_initial_tables.py` — 위 모델로부터 Alembic 이 자동으로 만든 "테이블 만들기(upgrade)/지우기(downgrade)" 명령.
3. `rebal/db/session.py` — 어느 DB 에 붙는지(`database_url`), 트랜잭션(`session_scope`), 처음 연결할 때 마이그레이션 적용(`ensure_schema`).
4. `rebal/db/repo.py` — 저장소 함수들. `save_approval` 은 **이력을 뒤에 추가만** 하는 점을 보자.
5. `rebal/core/runs.py` 의 `create`, `read_meta` — 파일 대신 저장소를 부르게 바뀐 곳 (`git show` 로 전후 비교 추천).
6. `rebal/db/importer.py` — 예전 파일 기록을 DB 로 옮기는 일회성 이전.
7. `tests/test_db.py` — 이 단계가 무엇을 보장하는지.

**직접 해 보기**
```bash
uv run python -m rebal.db status                 # 어느 DB 인지, 테이블별 행 수
uv run pytest -q                                 # 111 passed (SQLite)

# PostgreSQL 로 같은 테스트 돌리기 (Docker Desktop 이 켜져 있어야 함)
docker compose up -d db
REBAL_DATABASE_URL=postgresql+psycopg://rebal:rebal@localhost:5432/rebal_test uv run pytest -q   # 111 passed (F8 부터 시험 DB 는 _test 로 끝나야 함)

# DB 안을 직접 들여다보기 (읽기만)
docker compose exec db psql -U rebal -c '\dt'                      # 테이블 목록
sqlite3 state/rebal.db "select run_id, status from approvals"     # 내 컴퓨터 SQLite 의 결재 상태

# 마이그레이션 되돌리기/다시 적용 (빈 DB 에서 연습)
REBAL_HOME=/tmp/mig uv run alembic upgrade head
REBAL_HOME=/tmp/mig uv run alembic downgrade base
```

**망가뜨려 보기**
- `rebal/db/repo.py` 의 `save_approval` 에서 `[len(a.events):]` 를 지우고 `uv run pytest tests/test_db.py -q` → 이력이 중복 저장되어 `test_approval_history_is_append_only` 가 실패한다.
- `rebal/db/models.py` 의 `Run` 에 `memo: Mapped[str | None] = mapped_column(String(100))` 를 추가하고 (Postgres 켠 상태에서) `REBAL_DATABASE_URL=... uv run alembic check` → "새 변경이 있는데 마이그레이션이 없다"고 실패한다. 모델을 바꾸면 마이그레이션도 만들어야 한다는 규칙을 CI 가 강제하는 방법이다.

**스스로 확인 질문**
- Q. 왜 결재 정보를 파일이 아니라 DB 에 두나?
  A. 동시에 여러 사람·프로세스가 쓰면 파일은 덮어쓰기가 생기고, "승인 대기 목록" 같은 조회가 느리다. DB 는 트랜잭션으로 한 건씩 안전하게 처리하고, 조건 조회가 빠르다. 다음 단계에서 api 서버와 워커가 동시에 쓰게 되므로 필수다.
- Q. 결재 이력과 실행 기록을 "추가만" 하는 이유는?
  A. 감사(audit) 기록은 나중에 "누가 언제 무엇을 했나"의 증거다. 고칠 수 있으면 증거가 되지 못한다. 지금은 코드로 추가만 하고, 이후에는 DB 권한으로 UPDATE/DELETE 자체를 막을 수 있다.
- Q. 마이그레이션은 왜 필요한가? 테이블을 그냥 만들면 안 되나?
  A. 운영 중인 DB 에는 데이터가 있어서 지우고 다시 만들 수 없다. 구조 변경을 "버전별 명령"으로 남기면 어느 DB 든 같은 순서로 최신 상태가 되고, 문제가 있으면 되돌릴 수 있다. 코드와 함께 git 으로 관리된다.
- Q. 트랜잭션이란?
  A. 여러 변경을 "전부 반영 아니면 전부 취소"로 묶는 단위. `session_scope()` 블록 안에서 오류가 나면 그 안의 변경이 하나도 남지 않는다 (`test_transaction_rolls_back_on_error`).
- Q. 로컬은 SQLite, 운영은 PostgreSQL — 괜찮은가?
  A. 차이가 있을 수 있어서 **CI 가 같은 테스트를 두 DB 에서 모두 돌린다.** SQLite 는 Docker 없이 빠르게 개발·시연하기 위한 선택이다. JSON 열은 PostgreSQL 에서 JSONB(검색 가능한 형식)로 저장된다.
- Q. 저장소(repository) 계층을 따로 둔 이유는?
  A. DB 를 만지는 코드를 한곳에 모으면, 저장 방식이 바뀌어도 업무 코드는 그대로다. 이번에 파일 → DB 로 바꿀 때 실제로 그 효과를 봤다.

**이번 단계에서 하지 않은 것 (다음 단계로)**
- 사용자·로그인·역할 (F2), 작업 큐와 산출 파일 목록 테이블 (F3).
- 결재 테이블을 직접 고치는 우회는 아직 hook 문자열 검사로만 막는다 (스크립트 파일을 쓰면 못 막음 — 테스트에 한계로 적어 둠). F2 에서 서버 권한으로 바꾼다.

### F2. 인증·권한 — *완료 (DEVLOG 20단계, 브랜치 `f2-auth`)*

**한 문장 요약**: 로그인을 만들고, "누가 무엇을 할 수 있나"를 **서버가 검사**하게 했다. 특히 에이전트(서비스 계정)는 결재할 수 없고, 초안을 요청한 사람은 자기 초안을 결재할 수 없다(4-eyes).

**두 질문으로 나눠 생각하기**

| | 인증 (Authentication) | 권한 (Authorization) |
|---|---|---|
| 묻는 것 | 너 누구니? | 너 이거 해도 되니? |
| 이 프로젝트에서 | 비밀번호 로그인 → 세션 쿠키 / 에이전트는 API 토큰 | 역할별 권한표 + 결재 규칙(`decide_check`) |
| 실패하면 | **401** (로그인 필요) | **403** (권한 없음) 또는 **409** (규칙 위반: 4-eyes) |
| 코드 | `rebal/auth/accounts.py` | `rebal/auth/policy.py` |

**요청 하나가 지나가는 길 (승인 버튼을 눌렀을 때)**
```
브라우저: POST /api/runs/{id}/decision  {decision:"approve", comment}
          + 쿠키 rebal_session (자동으로 따라감) + 헤더 X-CSRF-Token
   │
웹 서버 (rebal/web/app.py)
   ├─ 쿠키 → 세션 표에서 지문으로 찾기 → 만료·로그아웃·비활성 아니면 "이승인(승인자)"   …없으면 401
   ├─ 쓰기 요청이니 Origin 이 이 사이트인지, CSRF 토큰이 세션 것과 같은지          …다르면 403
   └─ acting_as(이승인) 안에서 approval.decide(...) 호출
        │
결재 규칙 (rebal/core/approval.py → policy.decide_check)
   ├─ 서비스 계정인가? → 403 "서비스 계정은 결재할 수 없습니다"
   ├─ 결재 권한(decide)이 있는 역할인가? → 403
   ├─ 이 문서의 작성·수정에 내가 참여했나? → 409 (4-eyes)
   │    참여자 = 문서를 만든 사람 + 단계를 실행한 사람 + 에이전트에게 시킨 사람
   │    (실행 기록에서 매번 다시 모은다. 마지막 요청자만 보면 다른 사람이 마지막 단계만
   │     다시 눌러 바꿔치기할 수 있다 — 리뷰어 경훈이 찾은 빈틈)
   └─ 통과 → 결정 기록 (결정자 ID, 실행 기록에 "human-web / 이승인")
   ※ 거절된 시도도 실행 기록에 남는다 (누가 무엇을 하려다 막혔는지)
```

**역할과 권한표** (원본: `rebal/auth/policy.py`)

| 역할 | view | run | decide | export | admin |
|---|---|---|---|---|---|
| 열람자 viewer | ✓ | | | | |
| 작성자 preparer | ✓ | ✓ | | ✓ | |
| 승인자 approver | ✓ | ✓ | ✓ | ✓ | |
| 관리자 admin | ✓ | | | | ✓ |
| 에이전트 agent (서비스) | ✓ | ✓ | **✗** | ✓ | |
| 예약 실행 scheduler (서비스) | ✓ | ✓ | ✗ | | |

관리자도 결재 권한이 없다는 점을 보자. "관리자 = 뭐든 할 수 있음"이 아니라 **계정 관리만** 한다. 계정을 만드는 사람과 돈이 나가는 주문을 승인하는 사람을 나누는 것도 같은 원칙이다.

**비밀은 원문을 저장하지 않는다**

| 무엇 | DB 에 저장하는 것 | 이유 |
|---|---|---|
| 비밀번호 | argon2 해시 | DB 가 유출돼도 원문을 알 수 없게. 일부러 느린 해시라 대입 공격이 어려움 |
| 세션 | sha256 지문 | 쿠키 원문은 브라우저만 가짐. DB 를 봐도 남의 세션으로 들어올 수 없음 |
| API 토큰 | sha256 지문 | 발급할 때 한 번만 원문을 보여 줌 (`rbl_…`) |

**화면이 막는 것 vs 서버가 막는 것**: 홍택이 만든 화면은 결재할 수 없는 사람에게 버튼 대신 사유를 보여 준다. 하지만 이건 **안내**일 뿐이다. 브라우저 개발자 도구나 curl 로 요청을 직접 보내면 화면은 아무것도 못 막는다. 그래서 같은 규칙을 서버(`decide_check`)가 매번 검사하고, 화면은 서버가 알려 준 `can_decide` 를 그대로 보여 주기만 한다 (규칙을 두 군데에 따로 쓰지 않음).

**지도 (읽는 순서)**
1. `rebal/auth/policy.py` — 권한표와 `decide_check`. 40줄 정도라 전부 읽을 만하다.
2. `rebal/auth/principal.py` — Principal 과 `acting_as`. "지금 누가"를 함수마다 인자로 넘기지 않고 요청 단위로 기억하는 방법.
3. `rebal/auth/accounts.py` — `authenticate`(비밀번호 확인), `login`, `session_principal`, `issue_token`, `token_principal`.
4. `rebal/core/service_base.py` 의 `audited` — 모든 도구가 실행 전에 권한을 검사하는 한 곳.
5. `rebal/core/approval.py` 의 `decide` — 결재 규칙 적용과 거절 기록.
6. `rebal/web/app.py` — `_auth`(쿠키·토큰 → 사람), `writer`(CSRF·Origin), 로그인·로그아웃·me 엔드포인트.
7. `rebal/web/static/app.js` — 로그인 화면, `api()` 의 CSRF 헤더와 401 처리, 결재 패널의 `can_decide`.
8. `tests/test_auth.py`, `tests/test_web.py` — 이 단계가 보장하는 것의 목록. 테스트 이름만 훑어도 규칙이 보인다.
9. `migrations/versions/0002_users_sessions_tokens.py` — 새 테이블.

**직접 해 보기**
```bash
uv run pytest -q tests/test_auth.py tests/test_web.py    # 인증·권한 테스트만
uv run pytest -q                                         # 전체 250 passed

# 시연 계정 만들기 (사람만 하는 명령 — 에이전트는 hook 으로 막혀 있다)
uv run python -m rebal.auth seed-demo        # 비밀번호는 state/demo_credentials.txt 에만
uv run python -m rebal.auth users            # 계정 목록 (비밀번호는 안 나옴)

# 화면에서 확인
uv run python -m rebal.web                   # http://127.0.0.1:8765
#  ① 김준비(작성자)로 로그인 → 리밸런싱 FUND-B 주문 만들기 → 문서에 "작성자 역할에는 결재 권한이 없습니다"
#  ② 로그아웃 → 이승인(승인자)으로 로그인 → 같은 문서에 승인 버튼이 보임 → 승인
#  ③ 이승인으로 FUND-A 주문을 직접 만들고 열어 보기 → "이 문서의 작성·수정에 참여한 사람은 결재할 수 없습니다" (4-eyes)
#  ④ 박검토(다른 승인자)로 로그인 → ③ 문서를 승인할 수 있음
#  ⑤ 실행 기록 화면 → "누가" 열에 사람 이름, 거절된 시도도 남아 있음

# 로그인 없이 API 를 부르면?
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8765/api/runs   # 401
```

**망가뜨려 보기**
- `rebal/auth/policy.py` 의 `decide_check` 에서 4-eyes 검사(`if p.user_id in involved:` 두 줄)를 주석 처리하고 `uv run pytest -q tests/test_auth.py tests/test_web.py` → 4-eyes 테스트들이 실패한다. 규칙을 지키는 건 테스트라는 걸 확인.
- `PERMISSIONS` 에서 `"agent"` 에 `"decide"` 를 넣어 보기 → `decide_check` 의 "서비스 계정" 검사가 먼저 막으므로 에이전트는 **여전히 결재 못 한다.** 권한표 실수 하나로 뚫리지 않게 두 겹으로 막은 것이다 (`test_service_account_cannot_decide_even_directly`).
- `rebal/web/app.py` 의 `writer` 에서 CSRF 비교를 지우고 웹 테스트 → CSRF 없는 요청이 통과해서 실패.

**스스로 확인 질문**
- Q. 인증과 권한의 차이는?
  A. 인증은 "누구인가"(로그인), 권한은 "그 사람이 이 일을 해도 되는가"(역할·규칙). 로그인했어도 열람자는 실행·결재를 못 한다. 응답 코드도 다르다: 인증 실패 401, 권한 없음 403.
- Q. 화면에서 버튼을 숨기는 것만으로 부족한 이유는?
  A. 화면은 사용자 컴퓨터에서 돌아가서 마음대로 바꾸거나 건너뛸 수 있다(개발자 도구, curl). 규칙은 사용자가 손댈 수 없는 서버에서 검사해야 한다. 화면은 친절한 안내용이다.
- Q. 4-eyes 원칙이란, 왜 409 인가?
  A. 요청한 사람이 스스로 승인하지 못하게 해서 실수·부정을 한 사람이 혼자 완결하지 못하게 하는 원칙. 권한(역할)은 있지만 "이 건에 대해서는" 규칙 위반이라 403(권한 없음)이 아니라 409(현재 상태와 충돌)로 구분했다.
- Q. 에이전트에게 토큰을 시킨 사람(책임자)도 그 초안을 결재 못 하는 이유는?
  A. 에이전트는 시킨 사람의 손이다. 내가 에이전트에게 주문을 만들게 하고 내가 승인하면 결국 혼자 다 한 것이다. 그래서 토큰의 책임자를 "대리 요청자"로 기록하고 4-eyes 검사에 포함했다.
- Q. 비밀번호를 해시로 저장하는데, 왜 sha256 이 아니라 argon2 인가?
  A. sha256 은 빨라서 공격자가 초당 수십억 개의 후보를 시험할 수 있다. argon2 는 일부러 느리고 메모리를 많이 써서 대입 공격을 비싸게 만든다. 세션·토큰은 원래 무작위 긴 문자열이라 빠른 sha256 지문으로 충분하다.
- Q. CSRF 공격은 어떻게 막았나?
  A. 다른 사이트가 내 브라우저를 시켜 결재 요청을 보내면 쿠키는 자동으로 따라간다. 그래서 쿠키만으로는 부족하고, ① 세션마다 다른 CSRF 토큰을 헤더로 보내야 하고(다른 사이트는 이 값을 모름), ② Origin 이 이 사이트여야 하며, ③ 쿠키가 SameSite=Lax 라 다른 사이트의 POST 에는 아예 실리지 않는다. 세 겹이다.
- Q. 이번 단계로 에이전트가 승인을 "절대" 못 하게 됐나?
  A. 아니다. 같은 컴퓨터·같은 OS 사용자로 도는 에이전트는 파이썬으로 Principal 을 직접 만들거나 DB 파일을 열 수 있다. 서버 규칙은 만들었고, 에이전트가 서버를 거치지 않을 수 없게 만드는 건 F4(MCP 가 API 클라이언트가 됨)·F6(서버를 컨테이너로 분리)에서 한다. 한계를 알고 단계적으로 막는 것이 이 단계의 요점이다.

**이번 단계에서 하지 않은 것 (다음 단계로)**
- 에이전트를 서버 밖으로 분리하기 (F4·F6). 예약 실행 계정의 권한을 "브리핑만"으로 좁히기 (F3, 작업 종류별 권한).
- 비밀번호 변경 화면, 계정 관리 화면 (지금은 명령줄). 로그인 시도 횟수 제한.
- 화면은 아직 바닐라 JS. React 로는 F5 에서 다시 만든다.

### F3. API v1 + 작업 워커 — *완료 (DEVLOG 21단계, 브랜치 `f3-api-jobs`)*

**한 문장 요약**: 화면이 단계를 하나씩 부르던 방식을 버리고, **"이 일 해 줘"를 한 번 요청하면 서버의 작업 워커가 순서대로 끝까지 처리**하게 했다. 화면은 진행 상황을 실시간(SSE)으로 받아 보여 주기만 한다.

**전과 후**

| | F2 까지 | F3 부터 |
|---|---|---|
| 단계 순서를 누가 아나 | 브라우저(app.js 가 계산 → 한도 → 검증 → 주문지 → 메일을 차례로 호출) | 서버(`rebal/jobs/pipeline.py`) |
| 브라우저를 닫으면 | 중간에서 멈춤 | 끝까지 감 |
| 버튼을 두 번 누르면 | run 두 개 | `Idempotency-Key` 로 하나 |
| DART 가 잠깐 안 되면 | 오류로 끝 | 30초·60초 뒤 다시 시도 (총 3번) |
| 아침 브리핑 | macOS launchd 예시 | 워커 안의 예약 (평일 07:30, `scheduler` 계정) |
| 오류 응답 | 경로마다 제각각 `{detail}` | 하나의 형식 problem+json `{type, title, status, detail}` |

**요청 하나가 지나가는 길**
```
브라우저: POST /api/v1/runs {kind:"rebalancing", fund_id:"FUND-B"}  + Idempotency-Key
   │  (로그인·권한 검사는 F2 그대로: 작성자 이상, 예약 계정은 브리핑만)
   ▼
rebal/jobs/service.py  request_run
   ├─ runs 에 빈 run 을 미리 만들고 (status: queued)
   └─ jobs 에 할 일 한 줄 추가 (요청한 사람 ID 도 같이)     → 201 {run_id, job_id, events_url}
                                                              요청은 여기서 바로 끝난다
워커 (rebal/jobs/worker.py, 웹 서버 안의 스레드 또는 python -m rebal.jobs worker)
   ├─ claim: 차례가 된 job 하나를 "내 것"으로 표시 (queued → running)
   ├─ pipeline.execute: 요청한 사람으로 acting_as 해서 단계를 차례로
   │     computed → compliance → validation → order_sheet → email_draft
   │     - 한도·검증에 걸리면 refused 로 멈춤 (뒤 단계는 skipped). 다시 시도 안 함
   │     - DART·Claude 오류면 run_after 를 뒤로 미뤄 다시 대기열로 (최대 3번)
   └─ 끝나면 job: done, run: pending_review (결재 대기)
브라우저: GET /api/v1/runs/{id}/events  (SSE)
   ← event: step {step:"computed", status:"done", ...}
   ← event: run  {status:"running"} … event: done {status:"pending_review"}
```

**워커 둘이 같은 일을 집지 않게 하는 법** (`rebal/jobs/queue.py` 의 `claim`)
- PostgreSQL: `SELECT … FOR UPDATE SKIP LOCKED` — "이 줄을 잠그고 가져가되, 이미 남이 잠근 줄은 기다리지 말고 건너뛰어라." 워커 A 가 1번 job 을 잠그면 워커 B 는 1번을 건너뛰고 2번을 가져간다.
- SQLite(줄 잠금이 없음): `UPDATE jobs SET status='running' WHERE id=1 AND status='queued'` 를 실행하고 **바뀐 줄 수**를 본다. 1 이면 내가 가져간 것, 0 이면 그 사이 남이 가져간 것. F2 의 동시 결재 처리와 같은 생각이다.
- 워커가 일하다 죽으면? 15분 동안 살아 있다는 표시(heartbeat)가 없는 running job 을 다른 워커가 다시 queued 로 되살린다 (`reclaim_stale`).

**누구 이름으로 실행하나 (F2 와 이어지는 부분)**: 워커는 사람이 아니다. 워커가 자기 이름으로 단계를 실행하면 실행 기록에 "워커"만 남고, 4-eyes(작성·수정 참여자는 결재 불가)가 요청한 사람을 못 알아본다. 그래서 job 에 요청자를 적어 두고, 워커는 **그 사람으로** `acting_as` 해서 단계를 실행한다. 승인자 A 가 요청한 주문은 워커가 만들어도 A 는 결재할 수 없다 (테스트·시나리오로 확인).

**지도 (읽는 순서)**
1. `rebal/jobs/service.py` 의 `request_run` — 요청을 받아 run 과 job 을 만드는 곳. Idempotency-Key 처리도 여기.
2. `rebal/jobs/queue.py` — `claim`(위 설명), `finish`, `retry_later`·`backoff`(30·60·120초), `reclaim_stale`, 시계 `now()`.
3. `rebal/jobs/pipeline.py` — 단계 순서표와 `execute`. `principal_for`(누구로 실행하나), `is_retryable`(어떤 오류만 다시 시도하나).
4. `rebal/jobs/worker.py` — `run_once`(한 번 돌기), `serve`(계속 돌기), `start_thread`(웹 서버 안에서 돌기).
5. `rebal/jobs/schedule.py` — 아침 브리핑 예약 `tick`. 같은 날 두 번 안 만드는 방법(내부 키 `sys:morning-brief:<날짜>` — 사용자가 보내는 키와 겹칠 수 없게 `sys:` 를 붙인다. 경훈 리뷰에서 "사용자가 같은 키를 먼저 보내 아침 브리핑을 막는" 길이 발견되어 바꿈).
6. `rebal/api/routers/runs.py` — v1 실행·목록·상세·SSE. 라우터는 얇고 일은 서비스에 맡긴다는 계층 규칙을 보자.
7. `rebal/api/errors.py` — 업무 예외를 problem+json 으로 바꾸는 한 곳.
8. `rebal/web/static/app.js` — 버튼 → POST 한 번 → `EventSource` 로 진행 표시.
9. `tests/test_jobs.py`, `tests/test_api_v1.py`, 그리고 QA 원태의 `tests/scenarios/`·`docs/test_plan.md`.

**직접 해 보기**
```bash
uv run pytest -q tests/test_jobs.py tests/test_api_v1.py tests/scenarios   # 작업·API·사용자 흐름
uv run python -m rebal.web            # 웹 서버 + 워커 스레드 + 아침 예약 (--no-worker 로 워커 끔)

# 워커를 따로 띄워 보기 (F6 에서 컨테이너로 나뉠 모습)
uv run python -m rebal.web --no-worker      # 터미널 1: 화면·API 만
uv run python -m rebal.jobs worker          # 터미널 2: 워커만
#  → 화면에서 "주문 만들기"를 누르고 터미널 2 의 로그를 보자. 터미널 2 를 끄면 작업이 queued 로 멈춰 있다가, 다시 켜면 이어서 처리된다.

# API 문서 (FastAPI 가 자동으로 만든 OpenAPI)
open http://127.0.0.1:8765/api/v1/openapi.json
```

**망가뜨려 보기**
- `queue.py` 의 `claim` 에서 PostgreSQL 쪽 `skip_locked=True` 를 지우고 PostgreSQL 로 `tests/scenarios` 를 돌려 보기 → 동시 워커 시나리오(S20)가 느려지거나 실패한다. 잠금을 기다리느라 워커들이 줄을 서게 된다.
- `pipeline.py` 의 `principal_for` 가 요청자 대신 아무 서비스 계정이나 돌려주게 바꾸기 → "승인자 A 가 요청한 주문을 A 가 결재 → 409" 테스트가 실패한다. 워커가 누구 이름으로 일하는지가 결재 규칙과 이어져 있다는 증거.
- `MAX_ATTEMPTS` 를 1 로 → DART 한 번 실패 후 성공하는 시나리오(S23)가 실패한다.

**스스로 확인 질문**
- Q. 오래 걸리는 일을 요청 안에서 처리하면 무엇이 문제인가?
  A. 브라우저가 그동안 기다려야 하고, 창을 닫거나 연결이 끊기면 일이 중간에 멈춘다. 여러 사람이 동시에 누르면 서버가 붙잡혀 다른 요청도 느려진다. 그래서 요청은 "접수"만 하고 바로 끝내고, 실제 일은 워커가 한다.
- Q. 워커 두 개가 같은 일을 집지 않게 하는 방법은?
  A. 가져가는 순간을 원자적으로 만든다. PostgreSQL 은 `FOR UPDATE SKIP LOCKED` 로 잠긴 줄을 건너뛰고, SQLite 는 "아직 queued 일 때만 바꾸기" 후 바뀐 줄 수를 확인한다.
- Q. 모든 오류를 다시 시도하면 안 되나?
  A. 한도 위반처럼 **업무가 거절한 것**은 몇 번을 다시 해도 같은 결과이고, 다시 하면 오히려 기록만 어지러워진다. 네트워크·외부 서비스 오류처럼 **잠깐 일 수 있는 것**만 시간을 두고(지수 백오프) 다시 한다.
- Q. Idempotency-Key 는 왜 필요한가?
  A. 버튼 두 번 누름, 네트워크 재전송 때문에 같은 요청이 두 번 올 수 있다. 주문 초안이 두 개 생기면 사람이 헷갈린다. 화면이 버튼을 누를 때마다 새 키를 만들어 보내고, 서버는 "같은 사람·같은 키"면 처음 응답을 그대로 돌려준다.
- Q. SSE 와 WebSocket 의 차이, 왜 SSE 를 골랐나?
  A. SSE 는 서버 → 브라우저 한 방향 알림, WebSocket 은 양방향. 진행 상황 알림은 한 방향이면 충분하고, SSE 는 끊기면 브라우저가 알아서 다시 연결하며 일반 HTTP 라 설정이 단순하다.
- Q. problem+json 으로 오류 형식을 통일하면 무엇이 좋은가?
  A. 화면·에이전트·테스트가 오류를 한 가지 방법으로 읽는다(`detail` 을 보여 주고 `status` 로 분기). `type` 으로 "4-eyes 위반"과 "이미 결정됨"처럼 같은 409 안에서도 종류를 구분할 수 있다.

**이번 단계에서 하지 않은 것 (다음 단계로)**
- MCP·CLI 는 아직 작업 큐를 거치지 않고 단계를 직접 부른다 → F4 에서 MCP 가 이 API 를 부르는 클라이언트가 된다.
- 워커는 웹 서버 안의 스레드 하나 → F6 에서 별도 컨테이너. 공휴일 예약 제외, 결재 지문을 artifacts 표의 sha256 으로 통일하는 일은 후속.

### F4. MCP → API 클라이언트 — *완료 (DEVLOG 22단계, 브랜치 `f4-mcp-client`)*

**한 문장 요약**: Claude Code 가 쓰는 MCP 서버가 더 이상 업무 함수·DB 를 직접 부르지 않고, **사람이 쓰는 것과 같은 `/api/v1` 을 자기 토큰으로 부르는 손님**이 됐다. 그래서 에이전트가 할 수 있는 일은 서버의 권한표와 4-eyes 규칙이 정한다.

**전과 후**

| | F3 까지 | F4 부터 |
|---|---|---|
| MCP 가 일하는 방법 | 파이썬으로 업무 함수를 직접 호출 (같은 컴퓨터의 DB 를 바로 엶) | HTTP 로 웹 서버에 요청 (`rebal_mcp/client.py`, `rebal.*` 를 import 하지 않음) |
| 단계 순서 | MCP 도구를 부르는 순서대로 실행 (에이전트가 정함) | 서버가 정함. `compute_rebalance` 가 전체를 요청하고, 나머지 단계 도구는 결과를 읽기만 |
| 토큰이 없을 때 | 기본 "에이전트" 계정으로 실행 (누가 시켰는지 기록 없음) | 실행 안 됨 → "웹에서 토큰 발급" 안내 |
| 토큰 발급 | 명령줄 (사람·관리자) | 웹 화면 "내 에이전트 토큰" (작성자·승인자, 자기 이름으로) |
| 토큰을 폐기하면 | 이미 대기열에 들어간 일은 그대로 실행 | 워커가 단계마다 확인해서 거절 (`jobs.token_id`, 마이그레이션 0004) |
| 터미널(CLI) 실행 | 단계를 직접 호출 | 웹·에이전트와 같은 대기열·같은 pipeline (`rebal/jobs/inline.py`) |

**에이전트의 요청 하나가 지나가는 길**
```
Claude Code ──(MCP stdio)──▶ rebal_mcp (도구: compute_rebalance)
   │  .env 에서 REBAL_AGENT_TOKEN·REBAL_API_URL 두 값만 읽음 (다른 비밀은 안 읽음)
   ▼
POST http://127.0.0.1:8765/api/v1/runs   Authorization: Bearer rbl_…
   │  서버: 토큰 → 서비스 계정 agent + 책임자(토큰 발급한 사람) = Principal
   │  권한표: agent 는 run 가능, decide(결재) 불가
   ▼
작업 대기열 → 워커가 "agent, 책임자 A 를 대신해" 단계를 순서대로 실행
   │  (단계마다 토큰이 폐기됐는지 확인)
   ▼
rebal_mcp 가 끝날 때까지 기다렸다가 서버가 기록한 결과를 그대로 돌려줌 (숫자를 다시 계산하지 않음)
   ▼
결재는 사람이 웹 화면에서. A 는 "시킨 사람"이라 결재 불가 → 다른 승인자 B 가 결재
```

**에이전트의 승인을 어디서 막나 (F4 의 핵심 질문)**
- 예전(F0~F2): MCP 에 승인 도구를 안 만들고, `.claude/settings.json` 의 deny 와 hook 이 승인 명령 문자열을 막았다. 하지만 에이전트가 파이썬 스크립트를 새로 써서 함수를 직접 부르면 피할 수 있었다 (F2 학습 노트에서 한계로 적어 둠).
- 지금: 에이전트는 토큰으로만 서버에 들어오고, **서버가** "서비스 계정은 결재할 수 없다"로 거절(403)하고 그 시도를 기록에 남긴다. 화면·hook 은 보조 장치이고, 진짜 문은 서버다.
- 남은 한계: 같은 OS 사용자로 도는 에이전트는 여전히 DB 파일을 직접 열 수 있다 → F6 에서 서버와 DB 를 컨테이너로 떼어 놓으면 이 길도 닫힌다.

**지도 (읽는 순서)**
1. `rebal_mcp/client.py` — `ApiClient`: 모든 요청에 Bearer 토큰, 실패는 `ApiError(status, problem)`. 토큰이 비어 있으면 만들 때 바로 거절, `repr` 에 토큰이 안 보임.
2. `rebal_mcp/server.py` — 도구 12개. `_get_client`(설정 읽기·주소 검사), `_wait`(run 이 끝날 때까지 대기), 단계 도구가 저장된 결과를 펼쳐 주는 부분.
3. `rebal/auth/principal.py`·`accounts.py` — Principal 에 `token_id`, `token_revoked`.
4. `rebal/jobs/pipeline.py` — `principal_for` 와 단계마다의 폐기 확인.
5. `rebal/jobs/inline.py` — CLI 가 자기 job 하나만 `claim_job` 으로 가져가 처리.
6. `migrations/versions/0004_jobs_token_id.py` — 칸 하나와 외래 키.
7. `rebal/web/static/app.js` 의 `viewTokens` — 원문을 한 번만 보여 주고 지우는 화면.
8. `tests/test_mcp.py`, `tests/scenarios/test_scn_mcp.py`(S70~S79) — 에이전트 승인 시도 403 + 기록이 F4 의 완료 기준.

**직접 해 보기** (사람이 직접: 토큰 발급은 사람의 일)
```bash
uv run python -m rebal.web                       # 1) 웹 서버 켜기
#  2) 작성자(또는 승인자)로 로그인 → "내 에이전트 토큰" → 이름 적고 발급 → 복사
#  3) 저장소의 .env 에 한 줄:  REBAL_AGENT_TOKEN=<복사한 값>   → Claude Code 다시 열기
#  4) Claude Code 에서: "오늘 관심 종목 공시 브리핑 만들어줘"
#  5) 화면 결재함에 초안이 생긴다. 토큰을 발급한 본인은 결재 버튼 대신 이유가 보이고, 다른 승인자는 결재할 수 있다.
#  6) 화면에서 토큰을 폐기하고 다시 시켜 보기 → 401 오류를 에이전트가 보고한다.

uv run pytest -q tests/test_mcp.py tests/test_cli.py tests/scenarios/test_scn_mcp.py
```

**망가뜨려 보기**
- `rebal_mcp/server.py` 맨 위에 `from rebal.db import repo` 한 줄을 넣고 `tests/test_mcp.py` → "MCP 는 rebal 을 import 하지 않는다" 테스트가 실패한다. 이 경계가 깨지면 에이전트가 다시 서버를 우회할 수 있다는 뜻.
- `rebal/auth/policy.py` 의 권한표에서 agent 에 `decide` 를 넣어 보기 → S70 (에이전트 승인 시도 403) 이 실패한다. 화면도 MCP 도 그대로인데 서버 한 줄로 막고 풀린다는 것이 "진짜 문은 서버"라는 증거. (꼭 되돌리기)
- `pipeline.py` 의 토큰 폐기 확인을 주석 처리 → S78 (폐기한 토큰으로 넣은 job 은 refused) 이 실패한다.

**스스로 확인 질문**
- Q. 에이전트의 승인을 막는 가장 확실한 위치는 어디인가?
  A. 서버의 권한 검사. 도구를 안 만들거나 명령 문자열을 막는 것은 에이전트가 다른 길(스크립트)을 찾으면 피해 간다. 서버는 어느 길로 와도 지나야 하는 문이라, 거기서 "서비스 계정은 결재 불가"를 판단하고 시도를 기록한다.
- Q. 왜 에이전트에게 사람 계정을 빌려주지 않고 서비스 계정 + 토큰을 쓰나?
  A. 사람 계정이면 에이전트가 그 사람의 모든 권한(결재 포함)을 갖는다. 서비스 계정은 필요한 권한만 갖고(최소 권한), 토큰은 언제든 폐기할 수 있으며, 기록에 "에이전트가, 누구를 대신해"가 따로 남는다.
- Q. 토큰의 "책임자"는 왜 필요한가?
  A. 에이전트에게 일을 시킨 사람을 기록해야 4-eyes 가 작동한다. 승인자 A 가 에이전트에게 주문을 만들게 하고 A 가 결재하면, 사실상 자기가 만든 것을 자기가 승인하는 셈이다. 책임자가 있으면 서버가 A 를 참여자로 보고 막는다.
- Q. MCP 단계 도구들이 왜 "실행"하지 않고 결과만 읽게 바뀌었나?
  A. 순서는 서버(워커)가 정해야 에이전트가 한도 점검을 건너뛰거나 순서를 바꿀 수 없다. 도구 이름을 그대로 둔 것은 기존 스킬(절차서)과 보고 형식을 유지하기 위해서다.
- Q. 토큰을 아무 주소로나 보내면 안 되는 이유는?
  A. 토큰은 출입증이다. 설정(REBAL_API_URL)이 바뀌어 다른 서버로 요청이 가면 출입증을 남에게 건네는 셈이다. 그래서 기본은 이 컴퓨터 주소만 허용하고, 다른 주소는 https 와 명시적 허용이 있어야 한다.

**이번 단계에서 하지 않은 것 (다음 단계로)**
- 같은 OS 사용자로 도는 에이전트가 DB 파일을 직접 여는 길 → F6 (컨테이너 분리).
- 화면을 React 로 옮기고 OpenAPI 에서 TypeScript 타입 생성 → F5.

### F5. React 프론트 — *완료 (DEVLOG 23단계, 브랜치 `f5-react`)*

**한 문장 요약**: 자바스크립트 파일 하나(`app.js`, 1,272줄)에 손으로 HTML 을 붙이던 화면을 **React + TypeScript** 로 옮기고, **서버의 API 명세에서 타입을 자동으로 만들어** 서버와 화면이 어긋나면 검사 단계에서 바로 드러나게 했다.

**전과 후**

| | F4 까지 (`/`) | F5 (`/app/`) |
|---|---|---|
| 화면 코드 | `rebal/web/static/app.js` 한 파일, 문자열로 HTML 조립 + `esc()` | `frontend/src/` 의 컴포넌트·페이지 수십 개, React 가 글자를 자동으로 안전하게 넣음 |
| 서버 응답 모양 | 화면 코드가 "이 칸이 있겠지" 하고 읽음 | `openapi.json` → `schema.d.ts` 자동 생성. 칸 이름이 바뀌면 `typecheck` 실패 |
| 서버 데이터 | 화면마다 fetch 하고 직접 다시 그림 | TanStack Query 가 받아 두고(캐시), 로딩·오류 상태를 같은 방식으로 |
| 주소 | `#/runs/...` (해시) | `/app/runs/...` (React Router, 새로고침해도 같은 화면) |
| 보안 헤더 | 없음 | CSP(이 컴퓨터 밖 스크립트·글꼴·접속 금지), 프레임 금지 등 |
| 시험 | 서버 쪽만 | Vitest 55개 (역할별 버튼, 401·로그아웃, 진행 알림, XSS, 토큰 원문) |

**화면 하나가 뜨기까지**
```
브라우저 → GET /app/runs/20261209_FUND-B_01
   │  서버: frontend/dist 에 그런 파일이 없음 → index.html 을 준다 (SPA fallback)
   ▼
index.html → /app/assets/*.js (React 앱, gzip 으로 압축)
   │  React Router 가 주소를 보고 RunDetail 페이지를 고름
   ▼
TanStack Query: GET /api/v1/runs/{id}  (쿠키로 로그인 확인, 응답 타입은 schema.d.ts)
   │  만드는 중이면 EventSource 로 /events 를 열어 단계 진행을 받음 (화면을 떠나면 닫음)
   ▼
결재 버튼: 서버가 준 can_decide·사유로만 보임. 막는 건 여전히 서버.
```

**타입 자동 생성이 지키는 것**
```
서버 코드 (pydantic 응답 모델)
   │ scripts/export_openapi.py        ← CI: 커밋된 openapi.json 과 다르면 실패
   ▼
frontend/src/api/openapi.json
   │ npm run gen:api (openapi-typescript) ← CI: 다시 만든 schema.d.ts 가 다르면 실패
   ▼
frontend/src/api/schema.d.ts
   │ npm run typecheck                ← CI: 화면 코드가 없는 칸을 읽으면 실패
   ▼
화면 코드
```
원태가 직접 확인: `next_cursor` 를 `cursor_next` 로 바꾸자 `Inbox.tsx` 에서 typecheck 가 실패했다.

**지도 (읽는 순서)**
1. `frontend/src/main.tsx`·`App.tsx` — 시작점과 주소별 페이지.
2. `frontend/src/api/client.ts` — 모든 API 호출: CSRF 헤더, problem+json 오류, 401 이면 로그인으로.
3. `frontend/src/auth/AuthContext.tsx` — 로그인한 사람·권한(`/auth/me` 의 permissions), 로그아웃 때 캐시·알림 비우기.
4. `frontend/src/components/RunProgress.tsx` — SSE 진행 표시. 연결은 하나, 끝나거나 화면을 떠나면 닫음.
5. `frontend/src/components/ApprovalPanel.tsx` — 결재란. 버튼 대신 이유가 보이는 경우.
6. `frontend/src/lib/Briefing.tsx` — 브리핑 원문을 HTML 로 끼워 넣지 않고 정해진 형식만 요소로 바꿈 (XSS 방지).
7. `frontend/src/pages/Tokens.tsx` — 토큰 원문을 화면 상태에만 두고 지우는 법.
8. `rebal/web/app.py` 의 `/app` 부분 — 빌드 결과 서빙, 경로 보호, 보안 헤더, gzip.

**직접 해 보기**
```bash
cd frontend
npm ci                 # package-lock.json 그대로 설치 (처음 한 번)
npm test               # 화면 시험 (Vitest)
npm run typecheck      # 타입 검사
npm run build          # frontend/dist 생성
cd ..
uv run python -m rebal.web     # → http://127.0.0.1:8765/app/  (지금 화면 / 도 F8 까지 그대로)

# 서버 API 를 바꿨다면
uv run python scripts/export_openapi.py && (cd frontend && npm run gen:api)
```

**망가뜨려 보기**
- `frontend/src/api/openapi.json` 에서 `next_cursor` 한 곳을 다른 이름으로 바꾸고 `npm run gen:api && npm run typecheck` → `Inbox.tsx` 에서 실패. 되돌리기: `git checkout -- frontend/src/api`.
- `lib/Briefing.tsx` 대신 `<div dangerouslySetInnerHTML={{__html: text}} />` 로 그리게 바꾸고 `npm test` → XSS 시험(`qa-xss`, `Briefing.test`)이 실패한다. (꼭 되돌리기)
- `vite.config.ts` 의 `assetsInlineLimit: 0` 을 지우고 빌드해 `/app/` 을 열면 → 브라우저 콘솔에 CSP 위반(글꼴 `data:`)이 뜬다. 보안 헤더가 실제로 일하고 있다는 증거.

**스스로 확인 질문**
- Q. API 응답 모양이 바뀌면 프론트에서 어떻게 바로 알 수 있나?
  A. 서버 코드 → openapi.json → schema.d.ts 를 자동으로 만들고, 화면 코드는 그 타입으로만 응답을 읽는다. 칸 이름이 바뀌면 `typecheck` 가 실패하고, CI 는 각 단계의 생성 결과가 커밋된 것과 같은지도 검사한다.
- Q. React 를 쓰면 XSS 걱정이 없나?
  A. React 는 글자를 넣을 때 자동으로 안전하게 바꿔 주지만, `dangerouslySetInnerHTML` 이나 `href` 에 서버 값을 넣으면 그대로 뚫린다. 그래서 브리핑 원문은 직접 정한 형식만 요소로 바꾸고, 링크는 DART 주소만 허용했다.
- Q. 서버 데이터를 왜 TanStack Query 로 다루나?
  A. 받은 데이터를 기억해 두었다가(캐시) 같은 화면에 다시 오면 바로 보여 주고, 로딩·오류·다시 받기를 모든 화면에서 같은 방식으로 처리한다. 대신 로그아웃 때 캐시를 비워야 앞 사람의 데이터가 남지 않는다.
- Q. SPA fallback 은 무엇이고 왜 필요한가?
  A. React 앱은 index.html 하나에서 주소를 보고 화면을 고른다. `/app/runs/…` 를 새로고침하면 서버에는 그런 파일이 없으니 index.html 을 대신 준다. 단, `.js` 처럼 확장자가 있는데 없는 파일은 index 로 덮지 않고 404 — 그래야 잘못된 배포가 숨지 않는다.
- Q. CSP 는 무엇을 막나?
  A. 브라우저에게 "이 화면은 우리 서버의 스크립트·글꼴·접속만 쓴다"고 알려 주는 헤더. 누군가 스크립트를 끼워 넣어도 외부로 데이터를 보내거나 외부 스크립트를 불러오지 못한다. 그래서 글꼴도 Google 대신 프로젝트 안에 넣었다.
- Q. API 응답은 왜 gzip 으로 압축하지 않나?
  A. 비밀값(CSRF 토큰)과 사용자가 넣은 값이 한 응답에 섞이면, 압축된 크기 차이로 비밀을 한 글자씩 추측하는 공격(BREACH)이 가능하다. 그래서 압축은 화면 파일(`/app/`)에만 한다.

**이번 단계에서 하지 않은 것 (다음 단계로)**
- 지금 화면(`/`, `app.js`) 삭제 → F8. 그때까지 두 화면이 같은 API 를 쓴다.
- 실제 브라우저로 사람처럼 눌러 보는 E2E 시험(Playwright) → F7.
- 한 컨테이너에서 빌드·서빙 (`npm run build` 를 Docker 이미지 안에서) → F6.

### F6. Docker Compose — *완료 (DEVLOG 24단계, 브랜치 `f6-docker`)*

**한 문장 요약**: 서버·워커·DB·화면을 **컨테이너 4개**로 나눠 `docker compose up` 한 번에 띄우고, 지금 서버의 보안 규칙(주소 검사·보안 헤더·압축 범위)을 문지기(nginx) 뒤에서도 똑같이 지키게 했다. 자동 점검 50개가 그걸 확인한다.

**전과 후**

| | F5 까지 | F6 |
|---|---|---|
| 실행 | 파이썬·node 설치 → `npm run build` → `python -m rebal.web` | Docker 만 있으면 `docker compose up -d --build` |
| 프로세스 | 웹 서버 하나 안에 워커 스레드 | `api`·`worker` 가 다른 컨테이너 (같은 이미지, 다른 명령) |
| 화면 파일 | 파이썬 서버가 `/app/` 서빙 | nginx 가 서빙 (빌드도 이미지 안에서) |
| DB | 기본 SQLite 파일 | PostgreSQL (`rebal_demo`) |
| 데이터 폴더 | 저장소의 `state/`·`outputs/` | Docker 볼륨 `rebal_home` (`/data`) — 실제 폴더와 분리 |
| 비밀값 | `.env` 를 프로그램이 직접 읽음 | compose 가 `.env` 에서 필요한 4개만 골라 넘김 |
| 코드 버전 기록 | `.git` 에서 읽음 | 이미지엔 `.git` 이 없어 빌드 때 `REBAL_CODE_VERSION` 으로 넣음 |

**요청 하나가 지나가는 길**
```
브라우저 → http://127.0.0.1:8080/api/v1/runs   (호스트에 열린 문은 8080 하나)
   │
   ▼  web 컨테이너 (nginx, 비루트)
   │   Host 가 127.0.0.1/localhost 가 아니면 400 (1차)
   │   /app/  → 이미지 안의 빌드 파일 + 보안 헤더 + gzip
   │   /api/  → 압축 없이 api:8000 으로, Host 를 그대로 넘김
   │   /events → 버퍼링 끄고(SSE) 최대 660초 기다림
   ▼  compose 내부망 (밖에서는 안 보임)
api 컨테이너 (uvicorn 0.0.0.0:8000, 비루트 uid 10001)
   │   Host 검사(2차) · Origin 이 http://127.0.0.1:8080 인지 (REBAL_PUBLIC_ORIGINS) · 로그인
   │   작업은 jobs 표에 넣기만
   ▼
db 컨테이너 (PostgreSQL)  ◀── worker 컨테이너가 SKIP LOCKED 로 꺼내 실행
                                 산출 파일은 api 와 같은 볼륨 /data 에
```

**켜지는 순서**
```
db (pg_isready 로 healthy)
 └▶ api: ensure_database(rebal_demo 없으면 만듦) → alembic upgrade head → bootstrap-home(설정·가상 데이터, 계정 X) → 서버
       (healthy = 컨테이너 안에서 127.0.0.1:8000/healthz 가 200)
     ├▶ worker: python -m rebal.jobs worker   ("워커 시작: … 예약=켜짐" 로그)
     └▶ web: nginx
```
api 가 준비를 끝낸 뒤에 worker 를 띄우는 이유: 두 컨테이너가 동시에 데이터를 만들거나 DB 구조를 바꾸지 않게.

**지도 (읽는 순서)**
1. `docker-compose.yml` — 서비스 4개, 포트, 볼륨, 넘기는 환경 변수, 켜지는 순서(`depends_on` + healthcheck). 맨 위 경고 문구.
2. `docker/Dockerfile.api` — 두 단계 빌드: 설치 단계(uv)와 실행 단계(설치 결과·코드만, 비루트).
3. `docker/entrypoint.sh` — `api` / `worker` / 그 밖의 명령을 어떻게 시작하나.
4. `docker/Dockerfile.web` + `docker/nginx.conf` — node 로 빌드 → nginx. 헤더·gzip·SPA fallback·프록시.
5. `.dockerignore` — 이미지에 들어가면 안 되는 것(`.env`, `state/`, 산출물, `.git`, 개인 문서).
6. `rebal/core/bootstrap.py`, `rebal/web/app.py` 의 `/healthz`, `rebal/api/deps.py` 의 `allowed_origins()` — 앱이 컨테이너를 위해 바뀐 곳.
7. `scripts/compose_smoke.sh` — 띄운 뒤 무엇을 확인하나 (아래 "망가뜨려 보기"에 쓰기 좋음).

**직접 해 보기**
```bash
REBAL_CODE_VERSION=$(git rev-parse HEAD) docker compose up -d --build
docker compose ps                         # 4개 모두 running / healthy
docker compose logs worker | head         # "워커 시작: … 예약=켜짐 DB=postgresql 코드=…"
curl -sI http://127.0.0.1:8080/app/ | grep -i content-security   # 보안 헤더
curl -s -H 'Host: evil.example' -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/   # 400
docker compose exec api id                # uid=10001 (root 아님)
docker compose down                       # 멈춤 (데이터는 볼륨에 남음)

bash scripts/compose_smoke.sh --down      # 따로 떨어진 프로젝트로 50개 확인 후 정리
```
시연 계정은 사람이 직접 한 번: README 의 Docker 절 참고.

**망가뜨려 보기** (꼭 되돌리기, `git checkout -- <파일>`)
- `docker-compose.yml` 에서 api 의 `REBAL_PUBLIC_ORIGINS` 를 지우고 다시 up → 화면 로그인이 403. 서버는 "공개 주소가 어디인지" 모르면 쓰기 요청을 받지 않는다.
- `docker/nginx.conf` 에서 `proxy_set_header Host $host;` 를 `api:8000` 으로 바꾸기 → 모든 API 가 400 (api 의 Host 검사).
- `nginx.conf` 의 CSP 값을 한 글자 바꾸고 스모크 → 헤더 비교가 실패 (서버의 `APP_SECURITY_HEADERS` 와 정확히 같아야 함).
- `.dockerignore` 에서 `state/` 줄을 지우고 스모크 → "이미지 안에 state 없음" 확인이 실패.

**스스로 확인 질문**
- Q. "내 컴퓨터에선 되는데"를 Docker 가 어떻게 줄이나?
  A. 파이썬·node 버전, 설치된 패키지, 폴더 구조까지 이미지에 고정해 넣는다. 다른 컴퓨터도 같은 이미지를 실행하니 "설치가 달라서" 생기는 차이가 없어진다. CI 도 같은 이미지를 빌드해 같은 점검을 돌린다.
- Q. 이미지와 컨테이너는 무엇이 다른가?
  A. 이미지는 실행 준비가 끝난 "틀"(읽기 전용), 컨테이너는 그 틀로 띄운 실행 중인 하나. api 와 worker 는 같은 이미지로 명령만 다르게 띄운 두 컨테이너다.
- Q. 컨테이너를 지워도 데이터가 남는 이유는?
  A. 데이터는 컨테이너 안이 아니라 볼륨(`pgdata`, `rebal_home`)에 둔다. `down` 은 컨테이너만, `down -v` 는 볼륨까지 지운다 — 그래서 `-v` 는 개발 DB 까지 날린다는 경고를 붙였다.
- Q. 비밀값을 이미지에 넣으면 안 되는 이유와, 이번에 어떻게 막았나?
  A. 이미지는 복사·공유되고 층마다 파일이 남아 나중에 지워도 꺼낼 수 있다. `.dockerignore` 로 `.env` 를 빌드에서 빼고, 실행할 때 compose 가 `.env` 에서 필요한 4개만 환경 변수로 넘긴다 (`env_file` 로 전부 넘기지 않음 — 에이전트 토큰이 서버 컨테이너에 들어갈 이유가 없다). 스모크가 이미지 안에 `.env` 가 없는지 확인한다.
- Q. api 를 0.0.0.0 으로 열었는데 위험하지 않나?
  A. 0.0.0.0 은 "컨테이너의 모든 네트워크에서 받기". 호스트에는 api 포트를 열지 않았으니 닿는 건 compose 내부망(nginx 등)뿐이다. 그래도 Host·Origin 검사와 로그인은 그대로 하고, 밖으로 열린 문은 `127.0.0.1:8080` 하나다.
- Q. 프록시 뒤에서 Host·Origin 검사가 왜 어긋날 수 있나?
  A. 브라우저는 `127.0.0.1:8080` 을 보지만 api 는 `api:8000` 으로 요청을 받는다. nginx 가 브라우저의 Host 를 그대로 넘기고, api 는 "공개 주소는 8080" 이라는 설정(`REBAL_PUBLIC_ORIGINS`)으로 Origin 을 비교해야 맞는다.
- Q. 헬스 체크(`/healthz`)를 주소 검사의 예외로 두지 않은 이유는?
  A. 예외 하나가 DNS rebinding 방어의 구멍이 된다. 대신 컨테이너 **안에서** `127.0.0.1:8000` 으로 부르면 검사를 통과하니 예외가 필요 없다. 응답도 `{status, db}` 뿐이다.
- Q. 컨테이너를 root 로 돌리지 않는 이유는?
  A. 앱에 구멍이 생겨도 공격자가 컨테이너 안에서 할 수 있는 일이 줄어든다. api·worker 는 uid 10001, nginx 도 nginx 사용자로 돌고 스모크가 확인한다.
- Q. DB 가 늦게 뜨면 어떻게 되나?
  A. compose 가 db healthy 를 기다린 뒤 api 를 띄우고, 그래도 첫 연결이 실패하면 앱이 반쯤 만든 연결을 버리고 다음에 처음부터 다시 연결한다 (석윤이 이번에 고친 버그).
- Q. 자동 점검이 "통과"라고 해도 믿을 수 있나?
  A. 원태 검토에서 명령 자체가 실패하면 결과가 비어 "통과"로 나오는 확인들이 발견됐다. 그래서 "나쁜 것이 없다"가 아니라 "기대한 값이 정확히 나왔다"를 보도록 모두 고쳤다. 점검도 점검이 필요하다.

**이번 단계에서 하지 않은 것 (다음 단계로)**
- 로그인한 뒤의 흐름(실행 → 진행 표시 → 결재 → 내려받기)을 컨테이너에서 자동으로 확인 → F7 E2E (Playwright). 지금은 사람이 수동 확인 (`docs/test_plan.md` M50~M56).
- 지금 화면(`/`) 삭제와 외부 글꼴 정리 → F8.
- 이미지 digest 고정, CI 빌드 캐시 → 필요해지면.

### F7. CI + E2E — *완료 (DEVLOG 25단계, 브랜치 `f7-e2e`)*

**한 문장 요약**: 사람이 손으로 하던 "로그인 → 실행 → 진행 표시 → 결재 → 내려받기" 확인을 **실제 브라우저(Playwright)가 자동으로** 하게 만들고, PR 마다 CI 가 그걸 돌린다. 시험은 매번 새로 만든 임시 DB 와 가짜 계정으로만 한다.

**전과 후**

| | F6 까지 | F7 |
|---|---|---|
| 화면 흐름 확인 | 사람이 수동 (test_plan M50~M56) | E2E 10개 자동, 한 번에 약 33초 |
| 4-eyes·한도 차단이 **화면에서** 지켜지는지 | API 시험(pytest)으로만 | 브라우저로 눌러서 확인 |
| 진행 표시가 단계마다 바뀌는지 | 눈으로 | 시험 전용 단계 지연 + 중간 상태 개수 단언 |
| 접근성 | 확인 없음 | axe 로 화면 11가지 자동 점검 (serious·critical 0) |
| 화면 코드 규칙 | 타입 검사만 | ESLint (훅 규칙 포함) |
| CI job | backend·frontend·docker | + lint, + **e2e** (PR 마다) |

**E2E 한 번이 지나가는 길**
```
npm run e2e (frontend/)
 │ e2e/global-setup.ts: 8767 이 비었나 확인 → 예전 rebal-e2e-* 정리 → 새 빈 임시 폴더 (REBAL_HOME)
 ▼
scripts/e2e_seed.py  ── 안전장치: REBAL_E2E=1, 저장소 밖의 새 빈 폴더(링크 X), SQLite 는 그 폴더 안,
 │                       PG 는 이름이 rebal_…_e2e 인 DB 만(허용 목록), 비어 있는 DB 만
 │   가상 데이터 + 가짜 계정 5개(author/approver1/approver2/viewer/admin @e2e.test)
 │   무작위 비밀번호 → state/e2e_accounts.json (0600, 출력 없음)
 ▼
python -m rebal.web --port 8767   (가짜 DART · 단계마다 800ms 지연(CI 1000) — 조건이 다 있을 때만)
 │   서버 환경은 허용 목록만: 셸의 비밀값·DB 주소는 넘어가지 않음 (DB 는 E2E_DATABASE_URL 만)
 ▼
Chromium 이 시나리오 실행 (E01~E09 + A01), 시험마다 다른 펀드·기준일 → 서로 독립
 │   모든 시험에 자동 감시: CSP 위반·화면 오류가 하나라도 있으면 실패
 ▼
정리: 서버 종료 + 임시 폴더 삭제 (DB·비밀번호 파일 함께 사라짐). 시드·기동이 실패해도 같은 정리
```

**시험 전용 장치가 운영에서 켜지지 않게**
- 가짜 DART 와 단계 지연은 **조건이 모두** 있을 때만 켜진다: `REBAL_E2E=1`, REBAL_HOME 이 명시돼 있고 저장소 밖, 시드가 만든 표시 파일 `state/e2e_home`, 각 장치의 변수. 하나라도 빠지면 가짜 DART 는 실제 DART 로 넘어가지 않고 거절, 지연은 0.
- 시드는 비어 있지 않은 DB 를 거절한다 (마이그레이션 전에 읽기만 해서 확인). 실제 DB 를 잘못 가리켜도 아무것도 바뀌지 않는다.

**지도 (읽는 순서)**
1. `frontend/playwright.config.ts` + `e2e/global-setup.ts` — 임시 폴더·시드·서버·정리, 서버 환경 허용 목록, 재시도 0(흔들림을 숨기지 않음), trace 는 로컬 실패 시에만(CI 끔).
2. `frontend/e2e/support.ts` — 로그인·로그아웃 도우미, CSP·화면 오류 감시, `assertStepwise`(중간 상태 세기).
3. `frontend/e2e/rebalancing.spec.ts` — E01(한 바퀴)·E02(반려)·E03(한도 차단).
4. `frontend/e2e/access.spec.ts`, `tokens.spec.ts`, `disclosure.spec.ts`, `a11y.spec.ts`.
5. `scripts/e2e_seed.py`, `rebal/disclosure/e2e_fake.py`, `rebal/jobs/pipeline.py` 의 `e2e_step_delay()`.
6. `.github/workflows/ci.yml` 의 `e2e` job.

**직접 해 보기**
```bash
cd frontend
npm ci && npx playwright install chromium   # 처음 한 번
npm run build                               # 서버가 /app 에서 낼 화면
npm run e2e                                 # 10개, 약 33초
npx playwright show-report                  # 결과 보고서 (브라우저로 열림)
npx playwright test --headed e2e/rebalancing.spec.ts   # 브라우저가 실제로 움직이는 걸 보기
npm run lint                                # ESLint
```

**망가뜨려 보기** (꼭 되돌리기)
- `REBAL_E2E_STEP_DELAY_MS=0 npm run e2e` → E01·E06 이 "중간 상태가 4번 이상 보여야 함 (기록: 아직 → 전부 끝남)" 으로 실패. 단계가 한꺼번에 바뀌면 잡는다는 증거.
- `ApprovalPanel.tsx` 에서 작성자 본인에게도 승인 버튼이 보이게 바꾸고 `npm run build && npm run e2e` → E01 실패. (서버는 여전히 409 로 막지만, 화면이 잘못 안내하는 것도 버그다.)
- `vite.config.ts` 의 `assetsInlineLimit: 0` 을 지우고 빌드 → 모든 E2E 가 CSP 위반 감시에 걸려 실패.

**스스로 확인 질문**
- Q. 단위 테스트(pytest 500개, Vitest 56개)가 있는데 E2E 가 왜 또 필요한가?
  A. 단위 테스트는 부품을 따로 본다: API 는 가짜 화면 없이, 화면은 가짜 API 로. E2E 는 진짜 서버·진짜 DB·진짜 브라우저를 이어 붙여 사용자처럼 누른다. 부품이 각자 맞아도 연결(쿠키·CSRF·SSE·빌드된 파일·CSP)에서 깨지는 건 E2E 만 잡는다.
- Q. E2E 는 왜 적게 두나?
  A. 느리고(10개에 33초, pytest 500개는 80초), 실패 원인 찾기가 어렵고, 흔들리기 쉽다. 그래서 규칙의 세부는 pytest 가, "사람이 실제로 겪는 길"의 대표 경로만 E2E 가 맡는다 (테스트 피라미드).
- Q. 흔들리는(flaky) 시험을 어떻게 막았나?
  A. 고정 대기(`sleep`) 대신 "이 글자가 보일 때까지" 자동으로 기다리는 `expect`, 시험마다 다른 데이터, 한 번에 한 시험(workers 1), 재시도 0 — 재시도로 흔들림을 숨기지 않는다. 새 폴더로 3번 돌려 모두 같은 결과인지 확인했다.
- Q. 시험이 실제 데이터를 건드리지 않는다는 걸 어떻게 보장하나?
  A. 매번 새 임시 폴더·빈 DB, 시드의 거절 조건 — "이것만 막기"(거절 목록)가 아니라 "이것만 허용"(허용 목록: 새 빈 폴더, 그 안의 SQLite, 이름이 `rebal_…_e2e` 인 PG), 비어 있지 않은 DB 거절, 서버 포트 8767(실제 8765 아님), 시험 전용 장치의 세 조건. 각각 pytest 로 거절 경우를 시험했다.
- Q. 진행 표시는 가상 데이터라 너무 빨리 끝나는데, 어떻게 "단계마다 바뀐다"를 시험했나?
  A. 시험 때만 단계 사이에 800ms(CI 1000ms — 서버가 0.5초마다 상태를 읽으니 그 두 배 이상)를 기다리게 하고, 화면에서 본 서로 다른 중간 상태(한 단계만 "진행 중", 앞은 끝, 뒤는 아직)를 센다. 지연을 0 으로 하면 시험이 실패하는 것도 확인했다 — 시험이 정말로 그걸 보고 있다는 증거.
- Q. 실패한 시험의 기록(trace)에 비밀번호가 남으면?
  A. 로컬에서는 남을 수 있다(임시 DB 와 함께 사라지는 무작위 가짜 비밀번호, `test-results/` 는 git 제외). CI 는 trace 를 아예 끄고 실패할 때 스크린숏·보고서만 3일 보관한다.
- Q. 접근성 검사는 무엇을 보나?
  A. 화면 낭독기·키보드 사용자에게 필요한 것: 글자와 배경 대비, 입력 칸 이름표, 버튼 이름, 제목 순서 등 WCAG 2.1 A·AA 규칙. 처음엔 도장 글자가 대비 부족으로 걸렸는데, 도장 애니메이션 도중에 잰 탓이었다 — 끝난 뒤 재면 통과.

**이번 단계에서 하지 않은 것**
- Docker(nginx 8080) 를 거친 E2E, 다른 탭 로그아웃, Claude Code(MCP) 연결 → 아직 사람이 확인 (test_plan 12절).
- CI 의 pytest 시간 줄이기(시험용 비밀번호 해시를 가볍게) → 나중에.

### F8. 정리 — *완료 (DEVLOG 26단계, 브랜치 `f8-finish`)*

**한 문장 요약**: 처음 보는 사람이 **README 하나만 보고** 실행·시험·연결까지 할 수 있게 문서를 다시 쓰고, 화면을 React 하나로 정리하고(예전 화면 삭제), 구조도와 시연 GIF 로 "무엇을 만들었는지"를 한눈에 보이게 했다.

**전과 후**

| | F7 까지 | F8 |
|---|---|---|
| 화면 | 예전 화면(`/`) + React(`/app/`) 두 개 | React 하나. `/` 는 `/app/` 으로 보냄(307) |
| README | 단계마다 덧붙인 설명, 낡은 문장(예전 화면·터미널 승인) | 처음 보는 사람 순서: 무엇 → 구조도 → Docker/로컬 빠른 시작 → 시험 → MCP → 폴더 → 문서 → 보안 |
| 구조 설명 | 설계 문서 안의 글 | README 의 Mermaid 그림 2개 (구성도, 결재 흐름) |
| 시연 | 사람이 화면을 직접 보여 줌 | `docs/demo.gif` (28초, 4.2MB) — `npm run demo:record` 로 다시 만들 수 있음 |
| PG 시험 안내 | 개발 DB `rebal` 로 돌리라고 적혀 있었음 (시험이 DB 를 비움!) | 시험 전용 `rebal_test` |

**3분 설명 (구조도를 보며)**
1. 사람은 브라우저(React)로, 에이전트(Claude Code)는 MCP 서버를 거쳐 **같은 API v1** 을 부른다. 사람은 세션 쿠키 + CSRF 토큰, 에이전트는 토큰.
2. API 는 실행 요청을 바로 처리하지 않고 **PostgreSQL 작업 큐**에 넣는다. 워커가 꺼내 단계(계산 → 한도 → 검증 → 주문지 → 메일)를 돌리고, 화면은 SSE 로 단계가 바뀌는 걸 본다.
3. 숫자는 전부 코드가 만든다. 한도를 어기면 그 자리에서 멈춘다 — 에이전트도 우회할 수 없다.
4. 결과는 **초안**일 뿐이다. 사람만, 그것도 작성자가 아닌 다른 사람만 승인할 수 있다(4-eyes). 승인 순간의 파일 지문을 기록해, 그 뒤 파일이 바뀌면 내보내기를 거절한다.
5. 이 모든 것이 Docker Compose 4개 서비스(nginx·api·worker·db)로 한 번에 뜨고, CI 가 PR 마다 단위 시험·화면 시험·브라우저 E2E·컨테이너 점검을 돌린다.

**지도 (읽는 순서)**
1. `README.md` — 구조도 2개와 빠른 시작.
2. `rebal/web/app.py` — `/` → `/app/` 리다이렉트(왜 308 이 아니라 307 인지 주석), React 화면 제공과 보안 헤더.
3. `tests/test_frontend_serving.py` — 리다이렉트에도 보안 헤더가 붙는지, 예전 `/static/…` 이 404 인지.
4. `frontend/demo/record.ts`, `playwright.config.ts`, `to-gif.mjs` — 시연 녹화. E2E 의 임시 DB·가짜 계정 장치를 그대로 쓰고, 로그인은 API 로 해서 비밀번호 입력 장면이 녹화되지 않는다.

**직접 해 보기**
```bash
uv run python -m rebal.web --port 8766 --no-schedule   # (스크래치 REBAL_HOME 으로)
curl -sI http://127.0.0.1:8766/ | grep -i -E "^(HTTP|location)"   # 307, location: /app/
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8766/static/app.js   # 404
cd frontend && npm run build && npm run demo:record     # docs/demo.gif 다시 만들기 (1분 정도)
```

**망가뜨려 보기** (꼭 되돌리기)
- `app.py` 의 리다이렉트 응답에서 보안 헤더를 빼기 → `test_root_redirects_to_app_with_security_headers` 실패.
- `rebal/web/static/` 를 다시 만들어 파일 하나 넣기 → `test_legacy_static_files_are_gone` 실패 (지운 것이 다시 살아나지 않게).

**스스로 확인 질문**
- Q. 왜 예전 화면을 지금까지 남겨 두었다가 F8 에 지웠나?
  A. React 화면이 모든 기능을 대신하고 E2E 로 확인될 때까지는 되돌아갈 길이 필요했다. 두 화면을 계속 두면 보안 헤더·권한 표시를 두 곳에서 맞춰야 해서 실수할 곳이 늘어난다.
- Q. 307 과 308 의 차이는? 왜 307?
  A. 둘 다 "다른 주소로 가라"이고 요청 방식(GET/POST)을 유지한다. 308 은 "영구"라 브라우저가 기억해 다음부터 서버에 묻지 않는다. 나중에 `/` 를 다른 용도로 쓰면 이미 들른 브라우저는 바뀐 걸 모른다. 그래서 임시(307)로 했다.
- Q. README 의 "처음부터 실행 가능"을 어떻게 확인했나?
  A. 저장소를 빈 폴더에 새로 clone 해서 README 순서대로만 따라 했다(스크래치 REBAL_HOME, 다른 포트). 막힌 곳 — 브라우저 설치 줄, 빈 REBAL_HOME 은 `bootstrap-home` 필요 — 을 README 에 반영했다. 로그인이 필요한 부분(계정 만들기)은 사람이 하는 일이라 안내만 했다.
- Q. 시연 GIF 를 만들 때 비밀번호가 새지 않게 한 방법은?
  A. 매번 새 임시 DB 와 무작위 가짜 계정(E2E 와 같은 시드), 로그인은 화면에 타이핑하지 않고 같은 브라우저에서 로그인 API 를 불러 쿠키만 받음, 비밀번호는 임시 폴더의 파일에서만 읽고 출력하지 않음. 녹화가 끝나면 임시 폴더와 함께 사라진다.
- Q. 왜 GIF 를 CI 에서 만들지 않나?
  A. 결과가 매번 바뀌는 큰 바이너리 파일이라, 기능이 바뀌어 화면이 달라졌을 때만 사람이 다시 만들어 커밋하는 게 맞다. 녹화 스크립트는 타입 검사·lint 에는 포함돼 깨지지 않는지 확인된다.

**이번 단계에서 하지 않은 것**
- 클라우드 배포 (설계 14장: 로그인·비용·DART 키 관리 결정이 먼저).
- 사람이 확인할 것: Docker(8080)로 처음부터 띄워 시연 계정으로 로그인, MCP 토큰 연결, GitHub 에서 Mermaid 그림이 그려지는지.

---

## 7. 막혔을 때

| 증상 | 먼저 볼 것 |
|---|---|
| 테스트 실패 | 맨 아래 `FAILED ...` 줄의 파일·테스트 이름 → 그 테스트를 열어 무엇을 기대했는지 |
| `ModuleNotFoundError` | `uv sync` (파이썬) / `npm install` (프론트) |
| 포트가 이미 사용 중 | 이미 켜 둔 서버가 있는지. `lsof -i :8000` |
| DB 연결 실패 | `docker compose ps` 로 db 가 떠 있는지 |
| 컨테이너가 바로 꺼짐 | `docker compose logs api` |
| 이해가 안 되는 코드 | 그 파일을 만든 커밋의 DEVLOG 단계 → 이 문서 6장 해당 단계 → 그래도 모르면 질문 |

---

## 8. F8 이후 학습 노트

F1~F8 을 마친 뒤 기능을 더하거나 고치면서 배운 것을 날짜별로 남긴다. 각 노트는 왜 이렇게 했나 → 코드 읽기 순서 → 생각해 볼 질문 순서다. 작업 기록은 DEVLOG 의 같은 날짜 절에 있다.

### 2026-12-12: 공시 검토와 결재를 분리한 이유

같은 상태처럼 보여도 업무 의미가 다르면 따로 모델링한다. 공시의 `reviewed`는 담당자가 내용을 읽었다는 기록이고, 문서의 `approved`는 공식 배포를 허용한다는 결정이다. 전자를 후자로 자동 연결하면 불필요한 결재와 권한 혼동이 생긴다.

코드 읽기 순서: `pages/Disclosure.tsx`의 펀드 선택 → `jobs/service.py`의 보유 스냅숏 → `disclosure/service.py`의 수집 범위 → `disclosure/review.py`의 검토 기록 → `components/DisclosureReview.tsx`의 화면 갱신. 숫자는 서버에서 계산하고 화면은 결과를 표시한다. `tests/test_disclosure_review.py`에서는 같은 종목을 가진 두 펀드가 서로 공시를 누락시키지 않는지, 검토 기록이 승인 상태와 문서 내용을 바꾸지 않는지를 확인한다.

개선 시 생각할 질문: 새 실행에서도 이전 확인 상태를 유지할 것인가? 정정 공시가 오면 어느 검토를 다시 열 것인가? 현재는 실행마다 미확인으로 시작해 과거 판단을 무조건 재사용하지 않는다. 실행 간 통합을 추가하려면 펀드·접수번호·보유 기준일의 관계부터 정해야 한다.

### 2026-12-14: 실패 안내는 "판단하는 곳"을 하나로

"다시 시도할 오류인가"를 워커가 정하고, "화면에 뭐라고 안내할까"를 화면이 따로 정하면 언젠가 둘이 어긋난다(화면은 "자동으로 다시 합니다"라는데 워커는 포기). 그래서 `jobs/diagnosis.py` 의 `classify_error` 한 곳이 원인 종류를 정하고, 워커(`is_retryable`)와 안내(`diagnose`)가 같은 결과를 쓴다. 화면(`RecoveryNote.tsx`)은 서버가 준 문장을 보여 주기만 한다.

외부 오류의 원문은 그대로 저장하지 않는다. 라이브러리 오류 문장에는 요청 주소가 통째로 들어가기도 하고, DART 는 인증키를 주소에 붙인다. 원문은 개발자용 로그에(키를 가려서), 사용자에게는 분류된 문장만.

코드 읽기 순서: `jobs/pipeline.py` 의 `except Exception` → `jobs/diagnosis.py` → `api/views.py` 의 `run_detail` 끝부분 → `components/RecoveryNote.tsx`. 시험은 `tests/test_recovery.py` 가 원인 종류마다 하나씩 실제로 실패를 일으켜 본다.

개선 시 생각할 질문: 재실행 버튼을 붙이면 원 실행과 새 실행을 어떻게 잇나? 같은 버튼을 두 번 누르면? 공시는 "이미 본 공시" 기록 때문에 재실행 결과가 달라질 수 있는데 저장된 원본을 다시 쓸 것인가?

### 2026-12-14: "다시 실행"은 고치기가 아니라 새로 만들기

실패한 run 을 그 자리에서 다시 돌리면 "무엇이 언제 실패했고 누가 다시 했는지"가 지워진다. 그래서 원 run 은 그대로 두고 새 run 을 만들어 `rerun_of` 로 잇는다. 감사 기록·결재 기록이 바뀌지 않는다.

중복 방지는 화면(버튼을 잠깐 막기)만으로는 부족하다. 두 탭, 두 사람, 재전송이 있다. 그래서 세 겹: 화면은 같은 Idempotency-Key 를 쓰고, 서버는 같은 키면 처음 응답을 주고, 마지막으로 DB 유니크 제약(`rerun_of`)이 동시에 들어온 요청 중 하나만 받는다. `test_concurrent_reruns_make_only_one_new_run` 이 스레드 4개로 확인한다.

"같은 입력"은 생각보다 까다롭다. 처음 요청 때는 입력을 확인하면서 그 시점의 보유 스냅숏을 찍고 기준일을 정한다. 다시 실행 때 그 함수를 또 부르면 새 스냅숏·새 기준일이 되어 다른 문서가 된다(리뷰에서 실제로 잡힌 버그). 그래서 원 run 이 저장해 둔 입력을 그대로 쓴다(`jobs/service.py` 의 `_frozen_input`).

코드 읽기 순서: `components/RecoveryNote.tsx` 의 `Rerun` → `api/routers/runs.py` 의 `rerun` → `jobs/service.py` 의 `rerun_run`·`_frozen_input` → `jobs/diagnosis.py` 의 `rerun_check` → `migrations/versions/0005_runs_rerun_of.py`.

### 2026-12-14: 느린 시험은 "본문"보다 "준비"를 먼저 본다

`pytest --durations=0` 의 setup/call 을 나눠 더해 보면 어디가 느린지 바로 보인다. 이 프로젝트는 시험 본문보다 매번 하는 준비(새 DB·계정)가 더 오래 걸렸다. 그다음 `python -m cProfile -m pytest 파일` 로 준비 안에서 무엇이 무거운지 찾았다: 비밀번호 해시와 마이그레이션.

비밀번호 해시는 원래 느리라고 만든 것(무차별 대입 방어)이라 운영에서는 그대로 두고, 가짜 계정만 쓰는 시험에서만 가볍게 한다. 이때 "시험용 설정이 운영으로 새지 않았나"를 확인하는 시험을 같이 둔다.


그 시험이 `test_production_password_hasher_is_not_weakened` 다 (운영 해시 설정이 기본값·OWASP 하한 그대로인지). 마이그레이션도 같은 생각이다. 시험마다 처음부터 돌리지 않고 최신 구조의 빈 DB 를 한 번 만들어 복사해 쓰되, 마이그레이션 자체를 확인하는 시험은 따로 남겨 둔다.

### 2026-12-14: 모르는 것은 숫자로 만들지 않는다 (복구 지표)

설계의 완료 기준에 "초기 측정 없이 개선 수치를 주장하지 않는다"가 있었다. 그래서 새 기록을 더 쌓기 전에, **이미 있는 기록만으로 셀 수 있는 것**부터 센다 (`rebal/jobs/metrics.py`).

- 셀 수 있는 것: run 상태·단계·작업 기록으로 결과 종류(정상·참고·일부 대체·다시 시도 대기·진행 중·실패·멈춤), 원인별 건수, 자동 재시도 횟수. 다시 실행 사슬(`rerun_of`)로 복구 소요 시간.
- 복구 소요 시간의 정의를 먼저 글로 정했다: 원 run 이 실패로 끝난 시각 → 다시 실행 사슬에서 처음으로 문서가 만들어진 run 이 끝난 시각. 정의가 없으면 같은 숫자를 사람마다 다르게 읽는다.
- 셀 수 없는 것: **원인 확인 시간**. 사람이 안내 상자를 언제 읽었는지는 어디에도 기록되지 않는다. 0 이나 추정치를 넣지 않고 화면·API 에 "측정하지 않음"이라고 쓴다.
- 평균 대신 **중앙값과 최대**. 건수가 적을 때는 한 건이 평균을 크게 흔든다.

코드 읽기 순서: `jobs/metrics.py` 의 `recovery_stats` → `api/routers/misc.py` 의 recovery-stats → `components/RecoveryStats.tsx` → `jobs/__main__.py` 의 `stats`. 시험 `tests/test_recovery_stats.py` 는 정상·한도 위반·자동 재시도 후 성공·실패 후 다시 실행을 직접 만든 뒤 각 숫자를 확인한다.

생각해 볼 질문: 원인 확인 시간을 재려면 무엇을 기록해야 하나(예: 안내 상자를 처음 연 시각)? 그 기록이 감시처럼 느껴지지는 않을까? 기간 필터는 "run 을 만든 날" 기준인데, 30일 경계에 걸친 다시 실행은 어떻게 세야 할까?

### 2026-12-14: 실제 DB 를 새 구조로 올리기 (마이그레이션 따라 하기)

코드에 DB 변경(0004, 0005)이 생겨도 이미 쓰던 DB 는 저절로 바뀌지 않는다. 시험은 매번 새 DB 로 돌아서 통과하므로 "시험은 통과했는데 내 서버는 DB 오류"가 날 수 있다. 실제 `state/rebal.db` 를 0003 → 0005 로 올린 순서:

```bash
# 1) 서버가 꺼져 있는지, 파일을 연 프로그램이 없는지 (둘 다 아무것도 안 나와야 함)
lsof -i :8765
lsof state/rebal.db

# 2) 백업. sqlite3 의 .backup 은 DB 가 쓰이는 중이어도 한 시점의 온전한 사본을 만든다
mkdir -p state/backup
sqlite3 state/rebal.db ".backup state/backup/rebal-before-0005-<날짜시각>.db"

# 3) 지금 버전 확인 → 올리기 → 다시 확인
uv run alembic current
uv run alembic upgrade head
uv run alembic current     # 끝에 (head) 가 붙어야 함
uv run alembic check       # 코드의 모델과 DB 구조가 같은지

# 4) 데이터가 그대로인지: 무결성 검사, 표별 행 수를 백업과 비교
sqlite3 state/rebal.db "PRAGMA integrity_check;"
```

되돌리기: 서버를 끄고 백업 파일을 `state/rebal.db` 위에 복사한다. `alembic downgrade` 도 있지만 데이터가 든 DB 에서는 백업 복사가 더 확실하다. Docker 시연은 api 컨테이너가 시작할 때 `alembic upgrade head` 를 하므로, 새 마이그레이션 파일이 들어가게 다시 빌드하면 된다.

이 작업은 개발 규칙("실제 DB 를 쓰는 명령은 돌리지 않는다")의 예외라서 사용자가 직접 요청했을 때만 했다. 그래서 백업 → 변경 → 확인 순서를 지켰다.

생각해 볼 질문: 백업을 `cp` 가 아니라 `.backup` 으로 한 이유는? 마이그레이션 도중 실패하면 SQLite 와 PostgreSQL 은 각각 어떤 상태로 남을까?

### 2026-12-15: 그때그때 가져오기 vs 미리 쌓아 두기 (공시 저장 1단계)

예전 공시 화면은 "기준일·수집 범위"를 고르고 버튼을 누를 때마다 DART 에서 관심 종목 공시를 받아 브리핑을 만들었다. 사용자가 원한 것은 "종목을 누르면 그 종목 공시가 최신순으로" 보이는 것이었다. 이렇게 바꾸면 질문이 달라진다.

| | 그때그때 가져오기 | 미리 쌓아 두기 |
|---|---|---|
| 화면을 열 때 | 외부 API 를 부른다 (느림, 키·한도·장애의 영향을 바로 받음) | 내 DB 만 읽는다 (빠름, DART 가 잠깐 안 돼도 목록은 보임) |
| 범위 | 고른 종목·기간만 | 시장 전체를 받아 두고 화면에서 고른다 → 펀드 종목이 바뀌어도 다시 받지 않음 |
| 새로 생기는 일 | 없음 | "언제 받나(예약)", "두 번 받으면?", "실패하면?", "어디까지 받았나" 를 직접 관리 |

그래서 1단계 코드의 대부분은 화면이 아니라 이 새로 생긴 일이다.
- **같은 공시는 한 줄**: 접수번호를 기본키로 두고, 이미 있는 번호는 건너뛴다. 덕분에 예약이 매번 "최근 3일"을 겹쳐 받아도 되고, 겹쳐 받는 덕에 늦게 올라온 공시·주말을 놓치지 않는다. (멱등성 — 몇 번을 해도 결과가 같다)
- **한 번에 다 하지 않기**: 업종은 회사마다 한 번씩 물어야 해서 처음에는 1,600번이 넘는다 (일주일치 기준). DART 하루 한도를 한 번에 쓰지 않게 상한(2천 곳)을 두고, 상장사부터, 나머지는 다음 수집 때 이어서 한다. 한도 초과(020)·키 문제가 오면 더 부르지 않고 멈춘다.
- **어디까지 받았나를 기록**: 수집 한 번마다 `disclosure_ingests` 에 시작·끝·건수·오류를 남기고, 화면 맨 위에 "마지막 업데이트"와 실패 안내를 보여 준다. 사람이 "이 목록을 믿어도 되나"를 판단할 근거다.
- **예약은 차례(시각표)로**: 07:30·18:30 차례마다 한 번. 이미 한 차례인지는 메모리가 아니라 DB 기록으로도 확인해, 워커를 다시 켜거나 둘이 돌아도 같은 차례를 또 하지 않는다.

생각해 볼 질문: 시장 전체를 받는 대신 펀드 종목만 받았다면 어떤 것이 쉬워지고 어떤 것이 어려워질까? (펀드에 종목을 새로 넣었을 때 지난 공시는?)

### 2026-12-15: 원본과 해석을 나눠서 저장하기 (공시 저장 2단계)

공시 원문은 DART 가 준 zip 파일이고, 화면에 필요한 것은 제목·문단·표다. 둘 중 하나만 저장할 수도 있지만 둘 다 저장했다.

- **원본(raw)**: 받은 그대로. 바꾸지 않는다. 지문(sha256)을 함께 둬서 나중에 같은 파일인지 확인할 수 있다.
- **해석(blocks)**: 원본에서 코드가 만들어 낸 것. 틀리면 고쳐서 **다시 만들 수 있다**. 어떤 버전의 코드로 만들었는지(`parser_version`)를 적어 두면, 버전을 올렸을 때 옛 결과만 골라 다시 만든다.

해석만 저장했다면 버그를 고칠 때마다 DART 에서 전부 다시 받아야 한다. 원본만 저장했다면 화면을 열 때마다 5MB 를 다시 해석해야 한다.

**화면에 원문 HTML 을 그대로 넣지 않은 이유**: 밖에서 온 HTML 에는 스크립트가 들어 있을 수 있다 (XSS). 글자만 뽑아 두고 React 가 글자로 그리면 `<script>` 도 그냥 글자로 보인다.

**"잘 뽑혔나"를 확인한 방법**: 눈으로 몇 건 보는 대신, 원문에서 태그만 지운 글자와 해석 결과의 글자를 세어 비교했다. 실제 공시 47건에서 빠진 글자가 0이었다. 시험용 가짜 문서는 내가 아는 모양만 담지만, 실제 자료는 모르는 모양을 알려 준다.

생각해 볼 질문: 요약 문장의 근거를 "b12 조각"으로 저장했는데 해석 버전이 올라가 조각 번호가 바뀌면 어떻게 될까? (3단계에서 풀어야 할 문제)

### 2026-12-15: AI 의 답을 믿지 않고 확인할 수 있게 만들기 (공시 저장 3단계)

"요약해 줘"라고만 하면 그럴듯한 문장이 나오지만 맞는지 알 방법이 없다. 그래서 AI 에게 **문장과 함께 증거를 내게 하고, 증거는 코드가 확인**하게 했다.

1. 원문의 모든 글 조각과 표의 칸에 번호를 붙여서 준다 (`b5.r2.c1`).
2. AI 는 문장마다 "몇 번 자리의 이 구절"을 함께 낸다.
3. 코드가 그 자리를 열어 글자를 비교한다. 다르면 그 문장은 버린다.

AI 가 잘하는 일(읽고 줄이기)과 코드가 잘하는 일(글자 비교)을 나눈 것이다.

**검사를 만들 때 놓치기 쉬웠던 것**
- "1,019" 는 "31,019" 안에 글자로는 들어 있다. 숫자의 앞뒤가 이어지는지까지 봐야 한다.
- "500" 처럼 같은 값이 여러 칸에 있으면 어느 것인지 모른다. 추측해서 고르지 않고 버린다.
- "1. 처분예정주식"을 인용하면 숫자 1 이 허용돼 버린다. 항목 번호는 빼고 센다.

**검사가 통과해도 남는 것**: 구절이 진짜여도 해석은 틀릴 수 있다. 화면에 "코드가 확인한 것"과 "사람이 확인할 것"을 나눠 적은 이유다.

앞 노트의 질문(해석 버전이 올라가 조각 번호가 바뀌면?)의 답: 요약에 어떤 원문·어떤 버전으로 만들었는지 적어 두고, 다르면 보여 주지 않고 다시 만든다. 틀린 자리를 가리키는 근거는 없는 것보다 나쁘다.

생각해 볼 질문: 요약이 중요한 내용을 빠뜨린 것은 어떻게 알아낼 수 있을까?

### 2026-12-19: 실제로 돌려 보고 나서야 보이는 것 (요약 품질 점검)

시험은 모두 통과했지만, 실제 공시 10건을 요약해 원문과 한 줄씩 맞춰 보니 두 가지가 나왔다.

- **값 하나로 "변동 없음"**: 인용한 숫자는 진짜였다. 그런데 "변동이 없다"는 비교를 하려면 이전 값도 있어야 한다. 검사는 "숫자가 원문에 있나"만 봤으므로 통과했다. → 비교하는 말에는 두 값을 인용하라는 규칙을 더했다. 검사는 이렇게 실제 실패를 보고 하나씩 늘린다.
- **정정 전 공시**: 요약은 원문을 충실히 따랐지만, 그 원문 자체가 나중에 고쳐졌다. "원문에 충실"과 "지금 사실"은 다를 수 있다. → 정정 공시와 원래 공시를 잇되, 확실할 때(후보가 하나)만 잇는다.

비용도 실제로 재야 안다. 어림값은 건당 0.1달러였지만 실측은 0.035달러였다.

생각해 볼 질문: 정정 공시를 "후보가 하나일 때만" 잇는 대신 가장 최근 것을 고르면 무엇이 편해지고, 어떤 위험이 생길까?

### 2026-12-20: "읽기 전용"을 화면이 아니라 서버가 지키게 (공개 시연 모드)

인터넷에 올리면 누구나 들어온다. 버튼을 숨기는 것만으로는 부족하다. 개발자 도구나 `curl` 로 주소를 직접 부르면 되기 때문이다. 그래서 막는 곳을 셋으로 나눴다.

1. **들어오는 길을 하나로**: 비밀번호 로그인과 API 토큰을 끄고 "둘러보기"만 둔다. 둘러보기는 정해 둔 계정이 **열람자일 때만** 열린다. 설정 실수로 관리자 이메일을 적어도 들어가지 못한다.
2. **바꾸는 요청을 한 곳에서**: 이 앱의 쓰기 요청은 모두 `writer` 라는 같은 검사를 지난다. 그래서 거기 한 줄로 전부 막을 수 있다. 처음부터 "쓰기는 한 문을 지난다"로 만들어 둔 덕분이다.
3. **빠진 곳이 없는지 시험이 찾게**: 주소를 하나씩 적어 시험하면 새 주소를 만들 때 빠뜨린다. API 명세에서 쓰기 주소를 **전부 모아** 하나씩 불러 본다.

**잘못된 설정은 안전한 쪽으로**: 토큰 상한에 "십만"처럼 숫자가 아닌 값을 적으면, 처음 코드는 실수로 상한을 1로 읽어 요약이 한 건 나갔다. 시험이 이걸 잡았다. 비용·권한 설정을 읽지 못하면 "제한 없음"이 아니라 "멈춤"으로 처리해야 한다 (fail closed).

생각해 볼 질문: 공개 시연에서도 "주문 만들기"를 체험하게 하려면, 무엇을 더 막아야 할까? (힌트: 비용, 남이 만든 문서, 데이터 초기화)

### 2026-12-20: 에이전트 앞에 코드를 먼저 (에이전트 A 단계)

"이 공시가 예전 발표를 바꾼 건가, 갑자기 나온 건가"를 Claude 에게 바로 묻기 전에, 코드가 확실히 답할 수 있는 부분을 먼저 떼어 냈다. 정정 표에서 전후 값을 뽑고 변화율을 계산하는 일, 같은 회사의 앞선 공시를 찾는 일은 규칙으로 되고 틀리면 시험이 잡는다. 에이전트는 다음 단계에서 이 결과를 **도구로 읽고** 설명과 판단만 한다 — 숫자는 코드가 낸다는 프로젝트 원칙 그대로.

**모르는 것을 모른다고**: 공시를 저장한 지 2주밖에 안 됐는데 "앞선 공시 없음 → 새 사건"이라고 하면 거짓이 된다. 그래서 분류마다 **찾아본 범위**(이력 시작일·일수)를 같이 돌려주고, 범위가 짧으면 "판단 근거 부족"이라고 한다. 과거 1년 목록을 받아 두는 것도 이 때문이다.

**기준 날짜는 자료에서**: "최근 30일"을 오늘 날짜로 정하면 시험이 날짜가 지나면 깨진다. 저장된 가장 최근 접수일을 기준으로 해서 시험·재현이 시계에 묶이지 않는다.

**실데이터로 규칙을 검사**: 가짜 자료 시험이 다 통과해도 실제 공시에서 "조회공시요구"(거래소의 질문)를 후속으로 잘못 분류하는 것을 찾았다. 규칙을 만들면 실제 자료로 한 번 돌려 본다.

코드 읽기 순서: `disclosure/changes.py`(정정 표 → 전후 값 → 변화) → `disclosure/context.py`(분류 순서: 정정 → 발행조건 확정 → 후속 표 → 연속 보고 → 정기 → 같은 분류 → 새 사건/근거 부족) → `store.fill_history`·`recent_cutoff` → `store.document_page` 의 `context` → 화면 `ContextBox`.

생각해 볼 질문: 제목이 같은 "단일판매ㆍ공급계약체결" 두 건이 같은 계약의 후속인지 다른 계약인지 코드로 가릴 수 있을까? (힌트: 계약 상대방·금액 칸 — 여기서부터가 에이전트가 원문을 읽어야 하는 일)

### 2026-12-21: 화면 순서도 안전장치다 (주문 결재 화면)

결재 규칙은 서버가 지키지만, 승인자가 **무엇을 보고 누르는지**는 화면 순서가 정한다. 그래서 판단 근거(점검 결과, 비중 변화)를 위로, 보낼 메일 원문을 그 아래로 옮겼다.

**접어도 되는 것과 안 되는 것**: 통과한 검증은 접어도 되지만, 실패·경고·"아직 점검하지 않음"은 접힌 줄에서도 보여야 한다. 셋 중 하나라도 "통과"처럼 보이면 화면이 거짓말을 하게 된다. 접기는 HTML 의 `<details>` 를 써서 키보드와 화면 읽기 프로그램에서 그대로 동작한다.

**시험은 순서를 본다**: 글자가 있는지만 보면 순서가 되돌아가도 통과한다. `RunDetailOrder.test.tsx` 는 제목들의 위치를 비교한다.

생각해 볼 질문: 승인 버튼을 "원문을 끝까지 내려야" 누를 수 있게 하면 더 안전할까, 아니면 그냥 빨리 내리게 될까?

### 2026-12-21: 가로로 밀리는 표가 숨기는 것 (화면 폭 점검)

넓은 표를 `overflow-x: auto` 상자에 넣으면 화면은 안 밀리지만, **오른쪽 끝 칸이 조용히 사라진다**. 리밸런싱 표의 마지막 칸이 "주문 만들기" 버튼이라, 휴대폰에서는 주요 기능이 없는 화면처럼 보였다. "넘치지 않음"만 확인하던 시험은 모두 통과했다.

- **읽는 표와 누르는 표는 다르다**: 읽기만 하는 칸은 밀어서 봐도 되지만, 버튼은 처음부터 보여야 한다. 그래서 E13 은 버튼의 **위치**가 화면 안인지 잰다.
- **CSS 로 표를 쌓을 때**: `tr` 에 `display: grid` 를 주면 브라우저가 표로 읽어 주지 않을 수 있다. `role="row"`, `role="cell"` 을 직접 적어 화면 읽기 프로그램이 계속 표로 읽게 했다.
- **색의 뜻을 지키기**: 빨간 인주색은 "승인"인데 실행 기록의 "사람"에도 쓰고 있었다. 같은 색이 두 뜻이면 어느 쪽도 눈에 띄지 않는다.

생각해 볼 질문: 실행 기록 표도 휴대폰에서 줄을 쌓아야 할까, 아니면 덜 중요한 칸을 숨기는 편이 나을까?

### 2026-12-21: 색마다 뜻 하나 (색 구성)

색을 바꾸기 전에 "이 색은 무슨 뜻인가"를 적어 보니 빨간색이 승인·차단·사람 세 가지로 쓰이고 있었다. 지금은 이렇게 나눈다: 청록 = 누를 수 있는 것, 초록 = 통과·승인됨, 갈색 = 확인 필요, 어두운 빨강 = 막힘·실패, 인주색 = 결재 도장과 승인 버튼.

**변수 이름은 색이 아니라 쓰임으로**: `--navy` 라는 이름은 색을 청록으로 바꾸는 순간 거짓말이 된다. `--act`(누르는 것)로 바꾸면 다음에 색을 바꿔도 이름이 맞다.

**자동 점검이 못 보는 것**: 접근성 시험은 글자 대비를 재지만, 큰 크림색 덩어리 두 개가 붙어 보이는 것은 잡지 못했다. 브리핑 화면을 직접 띄워 보고서야 알았다. 색을 바꾸면 모든 화면 종류를 눈으로 한 번씩 본다.

생각해 볼 질문: 색을 구분하기 어려운 사람에게도 "승인"과 "차단"이 구분되려면 무엇이 함께 있어야 할까? (힌트: `StateTag`)
