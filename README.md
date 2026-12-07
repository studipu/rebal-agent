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
| 외부로 나가는 단계는 사람이 승인 | MCP에 승인 도구 없음 + `.claude/settings.json` deny + PreToolUse hook. 승인 시 파일 해시 기록, 이후 변경되면 내보내기 거부 |
| 추적·재현 가능 | `run.json`에 입력 해시·설정 스냅숏·코드 버전, 모든 도구 호출은 `audit.jsonl`, DART 원본 응답은 `raw/`에 저장해 네트워크 없이 재분석 |

## 실행

```bash
uv sync
cp .env.example .env        # ANTHROPIC_API_KEY(선택), DART_API_KEY(기능 2) 입력
uv run pytest -q            # 테스트 (네트워크·API 키 없이 동작)
```

### 기능 1: 리밸런싱

```bash
bash scripts/reset_demo.sh               # 가상 데이터 생성 (기준일 2026-12-10 고정)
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
- 매일 아침 실행 예시: `scripts/schedule/com.rebal.brief.plist.example` (macOS launchd, 평일 07:30)

### Claude Code에서

프로젝트 루트에서 Claude Code를 열면 `.mcp.json`으로 `rebal` MCP 서버(도구 12개)가 등록됩니다.

```
> FUND-B 리밸런싱해줘
> 오늘 관심 종목 공시 브리핑 만들어줘
```

### 승인 (사람만, 터미널에서)

```bash
uv run python -m rebal.approval status  <run_id>
uv run python -m rebal.approval approve <run_id> --by 홍길동 --comment "확인"
```

## 테스트가 확인하는 것 (`tests/`, 81개)

- 리밸런싱: 원본 파일 함정(cp949, `A001230`, 앞자리 0), 현금 부족 시 축소·잉여 배정 순서, 한도·검증 실패 시 주문지 없음, 에이전트가 점검을 건너뛰어도 차단
- 공시: DART 상태 코드(013 빈 결과, 020·010 오류), 페이지 넘김, 이미 본 공시 제외, 규칙 분류·정정 접두어, 미분류만 LLM·범주 밖 답은 other, 희석률 손 계산 비교, 저장된 원본으로 네트워크 없이 재분석
- 문장: 표에 없는 숫자(`약 2.4억`, `30% 하락`) 반려 → 재생성 → 템플릿, 없는 placeholder 반려, API 키 없을 때 템플릿
- 승인: 승인 전 내보내기 거부, 승인 후 파일 변조 시 invalidated, hook이 승인 CLI·approval.json 수정 차단

## 가정과 한계

- 리밸런싱의 한도(단일종목 10%, 회전율 30%)와 거래세율은 가정입니다. 가격·종목·펀드는 가상이고 실제 OMS·증권사 양식은 반영하지 않았습니다.
- 공시 분류 키워드는 직접 정한 규칙이고, 실제 DART 응답을 보고 보정했습니다 (`docs/DEVLOG.md` 14단계). 규칙에 없는 공시는 브리핑의 '미분류' 절에 제목이 그대로 나옵니다. 주요사항보고서 구조화 API는 유상증자·전환사채 두 개만 연결했습니다.
- 메일·브리핑은 발송·배포하지 않습니다. `outbox/`는 승인된 파일의 보관 위치일 뿐입니다.

## 문서

- `SPEC.md` — 설계 문서 (기능 1: 1~20장, 기능 2: 21~29장)
- `docs/DEVLOG.md` — 개발 과정 기록 (무엇을 왜, 어떻게 확인했는지)
- `docs/disclosure_design.md` — 공시 모니터링 기능 설계 (구현 기준, 한계 포함)
