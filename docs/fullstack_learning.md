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
4. 단계가 끝날 때마다 **6장 해당 단계**를 읽고 "직접 해 보기"를 따라 합니다. 실제로 명령을 쳐 보고 결과를 눈으로 확인하는 것이 핵심입니다.
5. 코드가 낯설면 **5장 코드 읽는 법**을 옆에 펴 둡니다.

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
| **E2E 테스트** | 실제 브라우저로 사용자처럼 처음부터 끝까지 눌러 보는 테스트 | 모의 고객 | Playwright |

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
REBAL_DATABASE_URL=postgresql+psycopg://rebal:rebal@localhost:5432/rebal uv run pytest -q   # 111 passed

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

### F2. 인증·권한 — *예정*
- 배우는 것: 비밀번호 해시, 세션 쿠키, API 토큰, 역할 기반 권한(RBAC), 4-eyes 규칙을 서버에서 강제하는 법.
- 확인 질문 예: 인증과 권한의 차이는? 화면에서 버튼을 숨기는 것만으로 부족한 이유는?

### F3. API + 작업 워커 — *예정*
- 배우는 것: REST 설계, 상태 코드, 오류 형식 통일, 작업 큐(`SKIP LOCKED`), 비동기 처리, SSE.
- 확인 질문 예: 오래 걸리는 일을 요청 안에서 처리하면 무엇이 문제인가? 워커 두 개가 같은 일을 집지 않게 하는 방법은?

### F4. MCP → API 클라이언트 — *예정*
- 배우는 것: 서비스 계정, 에이전트를 "사람과 같은 문으로, 더 적은 권한으로" 들이는 설계.
- 확인 질문 예: 에이전트의 승인을 막는 가장 확실한 위치는 어디인가?

### F5. React 프론트 — *예정*
- 배우는 것: 컴포넌트, 라우팅, 서버 상태 관리(TanStack Query), 타입 자동 생성(OpenAPI → TS), SSE 연결.
- 확인 질문 예: API 응답 모양이 바뀌면 프론트에서 어떻게 바로 알 수 있나?

### F6. Docker Compose — *예정*
- 배우는 것: 이미지·컨테이너, 서비스 간 네트워크, 볼륨, 환경 변수로 비밀값 주입.
- 확인 질문 예: "내 컴퓨터에선 되는데"를 Docker 가 어떻게 줄이나?

### F7. CI + E2E — *예정*
- 배우는 것: GitHub Actions, 테스트용 DB 컨테이너, Playwright 로 사용자 시나리오 자동화.
- 확인 질문 예: 단위 테스트가 있는데 E2E 가 왜 또 필요한가?

### F8. 정리 — *예정*
- 배우는 것: 아키텍처를 그림 한 장과 3분 설명으로 정리하는 법.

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
