# rebal-agent: 운용사 업무 자동화 에이전트 (설계 문서 v1)

> 이 문서를 프로젝트 루트에 두고 "SPEC.md의 1단계부터 구현해줘"로 시작한다.
> 모든 데이터는 가상이다. 실제 회사·고객·사내 데이터는 쓰지 않는다.
> 표시: **[확정]** 합의된 사항 · **[논의]** 아직 결정 전 (13장 목록 참고)

---

## 0. 목표와 원칙

### 0-1. 목표
자산운용사 운용 지원 업무 ①~④를 **하나의 흐름**으로 잇는 에이전트를 만들고, 면접(대표이사·운용팀장, 약 2시간)에서 직접 시연한다.

| 공고 업무 | 이 프로젝트에서 구현 |
|---|---|
| ① 데이터 제공사 데이터 → 자체 알고리즘 → 비중 확인 | 제공사 원본 파일 어댑터 → 정규화 → 비중·drift 계산 |
| ① 펀드별 자산 상황 반영 리밸런싱 주문지 | 현금·결제 일정·비용을 반영한 주문 계산, 주문지 xlsx |
| ① 증권사 발송용 주문 이메일, 체결 내역 대조 | 주문 메일 초안(.eml), 회신 메일 첨부 파싱, 체결 대조 |
| ② 공모주 배정 결과 수집·계좌별 배분·OMS 매도 | 배정 배분(사전 기준), 의무보유확약 반영, 매도 주문지 |
| ③ 운용보고, 자금/회계 | 월간 운용 리포트 초안, (선택) 자금일보 |
| ④ 컴플라이언스: 보고 데이터 작성·검증 | 주문 전 한도 점검, 한도 점검 결과의 보고용 데이터 |
| ※ 외부로 나가는 단계는 담당자 검토·승인 | 승인 게이트: 에이전트는 승인 불가, 사람만 CLI로 승인 |

### 0-2. 설계 원칙 [확정]
1. **숫자는 코드가 계산한다.** LLM은 문장만 쓴다. LLM이 숫자를 옮겨 적지도 않게 한다 (8장의 placeholder 방식).
2. **에이전트는 숫자를 전달하지 않는다.** MCP 도구는 `run_id`만 주고받고, 계산 결과는 서버가 파일로 보관한다. 대화 중 숫자가 바뀔 틈을 없앤다.
3. **외부로 나가는 단계는 사람이 승인한다.** 에이전트에게는 승인 도구가 없고, 권한 설정으로도 막는다.
4. **규칙은 설정 파일에 둔다.** 한도·임계값은 `constraints.yaml`. 실제 내규 수치로 바꿀 때 코드를 고치지 않는다.
5. **모든 실행은 재현 가능하다.** 기준일(`asof`) 고정, 입력 파일 해시 기록, 같은 입력 → 같은 출력.

### 0-3. 하지 않는 것
- 실제 메일 발송, 실제 증권사·OMS·데이터 제공사 연동, 외부 사이트 크롤링
- 실시간 시세 (가격은 가상 파일)
- 웹 대시보드 (Claude Code 대화와 출력 파일로 충분)
- 투자 판단 자체 (목표 비중은 "자체 알고리즘의 산출물"로 주어진다고 가정)

---

## 1. 단계와 일정

| 단계 | 공고 업무 | 기능 | 시점 |
|---|---|---|---|
| **1** | ①, ④ 일부 | 제공사 어댑터, 비중 계산, 주문 계산, 검증, **C1 단일종목 한도**, 주문지, 메일 초안, 승인 게이트, 실행 로그, MCP·스킬 | 서류 제출 전 (2일) |
| **2** | ①, ④ | 회신 메일 처리, 체결 대조, 나머지 한도(C2~C4), (선택) 펀드 통합 주문 | 면접 전 (+1~2일) |
| **3** | ②, ③ | 공모주 배분·매도 주문지, 월간 운용 리포트, (선택) 자금일보 | 여유 있을 때 |

- v0 대비 변경: C1 한도 점검을 1단계로 당겼다. 구현이 10줄 수준이고 "FUND-C 주문지가 만들어지지 않는" 장면이 서류 단계 README에서도 가장 설득력이 있기 때문.
- 3단계를 하다가 1·2단계 완성도가 떨어지면 3단계는 접는다.

### 1-1. 서류 제출 전 최소선 (컷라인)
아래가 다 되면 제출한다. 나머지는 README에 "진행 중"으로 적는다.
- [ ] `make_data` → `compute` → `C1` → `validate` → 주문지 xlsx → 메일 초안 (API 없이도 템플릿으로 생성)
- [ ] MCP 서버 + `fund-rebalancing` 스킬로 "FUND-B 리밸런싱해줘" 한 줄 동작
- [ ] 승인 CLI + 승인 전 export 차단
- [ ] pytest 1단계 전부 통과, README 1차 (흐름도, 실행법, 가정)

---

## 2. 전체 구성

| 부품 | 역할 | 채우는 요건 |
|---|---|---|
| `rebal/` Python 패키지 | 어댑터, 계산, 검증, 한도, 대조, 배분, 보고 | Python·pandas·엑셀 처리 |
| `rebal_mcp/server.py` | 기능을 MCP 도구로 노출 (Python MCP SDK, FastMCP) | MCP 연동 |
| `.claude/skills/*/SKILL.md` | 업무별 절차 | Skills |
| `.claude/settings.json` + hook | 승인 파일·승인 CLI를 에이전트가 건드리지 못하게 차단 | 에이전트 설계, 승인 단계 |
| `rebal/llm.py` | Claude API로 메일·보고서 문장 작성 | LLM API 자동화 |
| `inbox/` | 증권사 회신 메일 (.eml) | 이메일·파일 처리 (우대) |
| `outbox/` | 승인된 메일만 복사되는 곳 (발송 대기열 역할, 실제 발송 없음) | 승인 단계 |
| `outputs/` | 실행별 산출물, 승인 상태, 실행 로그 | 효과 측정, 추적성 |
| `scripts/eval_*.py` | LLM 초안 반려율 등 효과 측정 | 효과 측정 (우대) |
| `tests/` | pytest | 신뢰성 |

### 2-1. 흐름도

```
[제공사 원본 파일] ─어댑터─▶ [정규화 데이터] ─▶ 비중·drift
                                                  │
                     목표 비중(자체 알고리즘 산출) ─┤
                                                  ▼
                               주문 계산 ─▶ 한도 점검 ─▶ 검증 ─▶ 주문지 xlsx
                                              │ 실패        │ 실패      │
                                              ▼             ▼           ▼
                                          사유만 기록   사유만 기록   메일 초안(.eml) ─▶ [사람 승인] ─▶ outbox/
                                                                                              │
                              [증권사 회신 메일 inbox/] ─▶ 첨부 추출 ─▶ 체결 대조 ─▶ 예상 보유내역
                                                                          │
                                                                          ▼
                                                             확인 요청 메모 / 월간 리포트
```

---

## 3. 폴더 구조

```
rebal-agent/
├── SPEC.md
├── CLAUDE.md                    # 에이전트 공통 규칙 (숫자·승인·우회 금지)
├── README.md
├── pyproject.toml               # uv 사용
├── .mcp.json                    # 프로젝트 범위 MCP 등록 (저장소에 포함)
├── .env.example                 # ANTHROPIC_API_KEY=, REBAL_LLM_MODEL=
├── config/
│   ├── constraints.yaml         # 거래·한도 규칙
│   ├── calendar.yaml            # 휴장일 (결제일 계산용)
│   └── brokers.yaml             # 증권사별 회신 파일 형식 매핑
├── data/                        # scripts/make_data.py로 생성
│   ├── vendor/                  # 데이터 제공사 원본 형식 (cp949, 한글 컬럼)
│   │   └── prices_20261210.csv
│   ├── admin/                   # 사무관리회사 보유내역 원본 형식
│   │   └── holdings_20261210.xlsx
│   ├── model/
│   │   └── target_weights_20261210.csv   # 자체 알고리즘 산출물(가정)
│   ├── ipo/                     # 3단계
│   └── history/                 # 3단계 운용보고용 가격 이력
├── inbox/                       # 증권사 회신 메일
├── outbox/                      # 승인된 메일만
├── state/
│   └── processed_messages.json  # 처리한 Message-ID
├── scripts/
│   ├── make_data.py
│   ├── make_inbox.py
│   ├── eval_drafts.py           # LLM 초안 N회 생성 → 반려율·대체율
│   └── reset_demo.sh
├── rebal/
│   ├── adapters/                # 원본 → 정규화 (vendor.py, admin.py, broker.py)
│   ├── models.py                # dataclass/pydantic 스키마
│   ├── portfolio.py             # 정규화 데이터 로드, NAV·비중
│   ├── engine.py                # 주문 계산
│   ├── compliance.py
│   ├── validate.py
│   ├── orders.py                # 주문지 xlsx, 메일 .eml 생성
│   ├── runs.py                  # run_id, 산출물 보관, 입력 해시
│   ├── approval.py              # 승인 상태 머신 + CLI (python -m rebal.approval)
│   ├── mail.py                  # .eml 파싱, 첨부 추출
│   ├── reconcile.py
│   ├── ipo.py
│   ├── report.py
│   ├── cashflow.py              # (선택) 자금일보
│   ├── drafts.py                # 템플릿, placeholder 렌더링, 숫자 대조
│   ├── llm.py
│   └── audit.py
├── rebal_mcp/server.py
├── .claude/
│   ├── settings.json
│   ├── hooks/guard_approval.py
│   └── skills/
│       ├── fund-rebalancing/SKILL.md
│       ├── trade-reconciliation/SKILL.md
│       ├── ipo-allocation/SKILL.md
│       └── monthly-report/SKILL.md
├── outputs/
└── tests/
```

v0 대비: `io.py`는 표준 라이브러리 이름과 겹쳐 혼동을 주므로 `portfolio.py`/`adapters/`로 나눴다.

---

## 4. 데이터 (1단계)

### 4-1. 기준일과 결제
- 시연 기준일 `asof = 2026-12-10 (목)`. 모든 스크립트는 `--asof`를 받고, 기본값도 고정한다 (오늘 날짜 사용 금지).
- 국내 주식 결제는 **T+2** (→ 2026-12-14 월). 매수·매도 모두 T+2이므로 같은 날 매도 대금으로 매수 자금을 충당하는 것을 허용한다. 대신 "결제일 현금 ≥ 버퍼"를 검증한다 (V3).
- 휴장일은 `config/calendar.yaml`로 관리.

### 4-2. 데이터 제공사 원본 (어댑터 입력) — 실제 업무에서 가장 손이 많이 가는 부분
일부러 "현업 파일"처럼 만든다. 어댑터가 이를 정규화한다.

| 원본 | 특징 (일부러 넣는 것) | 정규화 결과 |
|---|---|---|
| `vendor/prices_YYYYMMDD.csv` | cp949 인코딩, 한글 컬럼(`종목코드, 종목명, 종가, 상장주식수`), 코드가 `A005930` 형식, 천 단위 콤마 | `ticker(str 6자리), name, price_krw(int), shares_outstanding` |
| `admin/holdings_YYYYMMDD.xlsx` | 사무관리회사 양식: 상단 머리글 몇 줄, 시트 `보유종목`·`현금`, 숫자가 문자열로 저장된 셀 | `fund_id, ticker, quantity` / `fund_id, cash_krw` |
| `model/target_weights_*.csv` | 정상 형식 (자체 산출물) | `fund_id, ticker, target_weight` (`CASH` 행 포함, 합 1.0) |

- 종목: 가상 종목명 10~12개, **앞자리 0이 있는 코드를 일부러 포함** (엑셀에서 `001230 → 1230`이 되는 고전적 사고를 테스트).
- 어댑터는 스키마 검증 실패 시 행 번호와 사유를 남기고 중단한다.

### 4-3. 시연 장면용 펀드 [확정]
| 펀드 | 상황 | 보여 줄 것 |
|---|---|---|
| FUND-A | 두세 종목이 목표에서 크게 벗어남 | 정상 흐름 |
| FUND-B | 현금 빠듯함 | 매수 축소, V3 통과 |
| FUND-C | 목표 비중이 한 종목에 12%로 잘못 입력됨 | C1 위반 → 주문지 없음 |

### 4-4. constraints.yaml

```yaml
trading:
  drift_threshold: 0.01          # |현재-목표| ≥ 1%p 종목만 거래
  min_trade_krw: 1_000_000       # 100만 원 미만 주문 생략
  cash_buffer_ratio: 0.005       # NAV의 0.5%는 결제일 현금으로 남김
  buy_fee_rate: 0.00015          # 가정
  sell_fee_rate: 0.00015         # 가정
  sell_tax_rate: 0.0020          # 증권거래세 가정. 실제 세율은 시행 시점 확인 후 변경
  order_instruction: "VWAP"      # 증권사 집행 지시 (VWAP / 종가 / 지정가). 사람이 최종 결정

compliance:                      # 모두 "가정". 실제 수치는 법령·내규 확인 후 이 파일만 바꾼다
  rules:
    C1_single_stock_max:   {limit: 0.10, severity: block}   # 공모펀드 동일종목 10% 한도를 참고한 가정
    C2_max_turnover:       {limit: 0.30, severity: warn}    # 1회 매매금액 / NAV
    C3_restricted_tickers: {list: [], severity: block}      # 이해관계 종목 등
    C4_house_ownership:    {limit: 0.20, severity: block}   # (선택) 운용사 전 펀드 합산 동일법인 지분율. 참고 규정 확인 필요

reconcile:
  price_tolerance: 0.02          # 기준가 대비 체결가 ±2%
  fee_tolerance_krw: 100
```

---

## 5. 리밸런싱 계산 (engine.py) [확정, 세부 논의 가능]

입력: 정규화 데이터, `asof`, `fund_id`. 출력: `run_id`와 주문 후보(서버 보관).

1. `NAV = Σ(수량 × 종가) + 현금`
2. `현재 비중 = 수량 × 종가 / NAV`, `drift = 현재 − 목표`. 목표에 없는 보유 종목은 목표 0으로 본다 (전량 매도 후보).
3. `|drift| ≥ drift_threshold` 종목만 거래 대상. 나머지는 손대지 않는다.
4. `목표 수량 = floor(목표 비중 × NAV / 종가 / lot_size) × lot_size` (국내 주식 lot_size = 1, 필드는 확장용으로 유지)
5. `주문 수량 = 목표 수량 − 현재 수량`. 음수면 매도. 금액 < `min_trade_krw`면 제외.
6. **자금 배정.** `가용 = 현금 + Σ매도대금 × (1 − sell_fee − sell_tax) − 버퍼`.
   매수 총액(수수료 포함)이 가용을 넘으면:
   1. 모든 매수에 비율 `k = 가용 / 필요` 를 곱해 lot 단위로 내림
   2. 남은 현금은 **목표 대비 부족 비중이 가장 큰 종목부터 1 lot씩** 추가 (동률이면 ticker 오름차순)
   3. 축소 후 `min_trade_krw` 미만이 된 주문은 제외하고, 그 금액은 2번으로 다시 배정
7. 출력 컬럼: `fund_id, ticker, name, side, quantity, ref_price, est_amount, est_cost, weight_before, weight_after, target_weight, drift_before, drift_after, scaled(bool)`

결정성: 정렬 기준을 모두 명시하고 부동소수 비교는 원 단위 정수로 한다. 같은 입력 두 번 → 바이트 단위로 같은 주문지.

---

## 6. 한도 점검 (compliance.py)

계산 **후**, 검증 **전**에 실행. `severity: block` 위반이 있으면 주문지를 만들지 않는다. `warn`은 주문지에 경고로 표시하고 승인자가 본다.

| # | 규칙 | 단계 |
|---|---|---|
| C1 | 주문 후 단일 종목 비중 ≤ limit (자산총액 기준) | **1** |
| C2 | 매매금액 합계 / NAV ≤ limit | 2 |
| C3 | restricted 종목 매매 없음 | 2 |
| C4 | (선택) 전 펀드 합산 보유주식수 / 상장주식수 ≤ limit — 펀드 하나만 보면 안 보이는 위반 | 2 |

- 결과: 규칙별 통과/위반, 위반 종목·실제값·한도. `outputs/.../compliance.json` + 주문지 시트.
- 공고 ④ "보고 데이터 작성·검증" 연결: 같은 결과를 **보고용 형식(펀드·규칙·값·한도·판정)의 csv**로도 남긴다. "규제 보고 데이터도 같은 엔진에서 나온다"는 설명용.
- 한도 수치는 전부 가정이며 README에 명시한다.

---

## 7. 검증 (validate.py)

하나라도 실패하면 주문지를 만들지 않고 실패 사유만 남긴다.
v0의 "비중 합계 = 1.0"은 현금을 포함하면 항상 참이라 아무것도 잡지 못하므로, 실제로 오류를 잡는 규칙으로 바꿨다.

| # | 규칙 | 잡는 오류 |
|---|---|---|
| V1 | 매도 수량 ≤ 보유 수량 | 공매도·보유내역 오류 |
| V2 | 수량은 양의 정수이고 lot_size 배수 | 반올림 오류 |
| V3 | 결제일(T+2) 예상 현금 ≥ NAV × cash_buffer_ratio (비용·세금 반영) | 자금 부족 |
| V4 | 주문 금액·비용을 엔진과 **독립된 코드로** 재계산해 일치 | 계산 버그 |
| V5 | NAV 보존: 주문 후 NAV = 주문 전 NAV − 비용 (±1원) | 수량·가격 불일치 |
| V6 | 거래한 종목 중 \|drift\|가 주문 전보다 커진 종목 없음 | 방향 오류 |

효과 지표 (검증이 아니라 기록):
- M1 목표 이탈 종목 수 전 → 후
- M2 Σ|drift| 전 → 후
- M3 예상 비용 (수수료 + 세금)

---

## 8. 주문지·메일 초안 (orders.py, drafts.py, llm.py)

### 8-1. 주문지
- `outputs/<asof>/<run_id>/order_sheet.xlsx`: 시트 `주문`, `한도점검`, `검증`, `전후비중`.
- 증권사 양식 컬럼명은 `config/brokers.yaml`에서 매핑 (실제 도입 시 양식만 바꾸면 되게).

### 8-2. 메일 초안 — placeholder 방식
1. 주문 표, 합계, 집행 지시는 코드가 템플릿으로 만든다.
2. Claude API에는 **허용 사실 목록**을 키로 준다: `{fund_id}`, `{n_buy}`, `{n_sell}`, `{total_buy_krw}`, `{settle_date}` 등.
3. LLM은 JSON으로 `greeting`, `summary`, `requests` 문장만 반환하고, 숫자는 반드시 `{key}`로 쓴다 (structured output).
4. 코드가 placeholder를 채운다 → LLM이 숫자를 직접 쓸 일이 없다.
5. **2차 방어: 숫자 대조.** 렌더링된 본문에서 숫자를 모두 뽑아(콤마, `%`, `주`, `원`, `만`/`억` 단위 정규화) 허용 집합에 없으면 반려하고 재생성 (최대 2회). 날짜·펀드 ID는 화이트리스트.
6. 계속 실패하거나 **API 키가 없거나 호출이 실패하면 템플릿만으로** 초안을 만든다 (시연 안전장치). 어떤 경로였는지 `draft_meta.json`에 `source: llm | template_fallback`, 반려 횟수 기록.
7. 산출물: `order_email.eml` (주문지 xlsx 첨부, `X-Rebal-Status: DRAFT` 헤더) + 미리보기 `order_email.md`.
- 모델은 `.env`의 `REBAL_LLM_MODEL`로 지정 (기본 `claude-opus-5-5`, effort `low`. 비용을 줄이려면 `claude-haiku-5-5`). 거절(refusal) 시 서버 측 fallback을 켠다.

---

## 9. 승인 게이트 (approval.py) — 공고의 "※ 외부로 나가는 단계는 승인" 구현

상태: `draft → pending_review → approved | rejected`, 그리고 `approved → invalidated` (승인 후 파일이 바뀐 경우).

- `approval.json`: `{status, run_id, files: {order_sheet: sha256, email: sha256}, reviewer, decided_at, comment}`
- **승인은 사람만:** `python -m rebal.approval approve <run_id> --by 홍길동 --comment "..."`
  - MCP 서버에는 승인 도구가 **없다**.
  - `.claude/settings.json`에서 `Bash(python -m rebal.approval*)` 실행, `outputs/**/approval.json` 편집을 deny.
  - PreToolUse hook(`guard_approval.py`)이 같은 패턴을 한 번 더 막는다 (설정 누락 대비 이중 방어).
- `export_approved` (MCP 도구): 해시를 다시 계산해 승인 당시와 같을 때만 `.eml`을 `outbox/`로 복사. 다르면 `invalidated`로 바꾸고 거부.
- 시연 포인트: 에이전트에게 "승인까지 해줘"라고 하면 거절되는 장면, 승인 후 주문지를 한 글자 고치면 export가 막히는 장면.

---

## 10. 실행 기록 (runs.py, audit.py)

- `run_id = <asof>_<fund_id>_<seq>` (예: `20261210_FUND-B_01`). 산출물은 `outputs/<asof>/<run_id>/`.
- `run.json`: 입력 파일 경로·sha256, constraints 해시, 코드 버전(git commit), 생성 시각.
- `outputs/<asof>/audit.jsonl`: 모든 도구 호출의 시각, 도구, 입력 요약, 결과 요약, 검증·한도 결과, 호출 주체(`agent` / `human-cli`).
- 면접용 문장: "3개월 뒤 감사에서 '이 주문 왜 나갔나'를 물으면 run_id 하나로 입력 파일, 규칙, 계산, 승인자까지 따라갈 수 있다."

---

## 11. 2단계: 회신 메일 · 체결 대조

### 11-1. 회신 메일 처리 (mail.py, scripts/make_inbox.py)
- `make_inbox.py`가 표준 라이브러리 `email`로 `.eml` 생성. 제목 예: `[가상증권] 2026-12-10 FUND-A 체결내역`.
- 현업 같은 함정을 일부러 넣는다:
  - 제목·첨부 파일명이 RFC 2047 인코딩된 한글
  - **증권사 2곳, 첨부 형식이 서로 다름** (컬럼명·인코딩) → `config/brokers.yaml` + `adapters/broker.py`로 정규화
  - 한 종목이 **여러 행(체결 시각별)** 으로 옴 → 수량 합산, 가중평균 체결가
  - 수수료 컬럼 포함
- 처리한 메일은 `state/processed_messages.json`에 Message-ID 기록, 다시 처리하지 않음.
- 첨부는 `outputs/<asof>/fills/`로 추출.

### 11-2. 체결 대조 (reconcile.py)
매칭 키: **(fund_id, ticker, side)**. 실제 증권사 회신에는 우리 쪽 order_id가 없는 경우가 많아, 종목·매매구분으로 맞추고 증권사 주문번호는 참고로 남긴다. [논의: order_id 방식과 비교]

판정은 단일 상태가 아니라 **플래그 목록** (부분체결이면서 가격괴리일 수 있으므로).

| 플래그 | 조건 |
|---|---|
| MATCH | 다른 플래그 없음 |
| PARTIAL | 체결 수량 < 주문 수량 |
| OVERFILL | 체결 수량 > 주문 수량 |
| REJECTED | 상태 = 거부 |
| PRICE_GAP | 가중평균 체결가가 기준가 ± price_tolerance 밖 |
| FEE_MISMATCH | 증권사 수수료 ≠ 예상 수수료 (± fee_tolerance) |
| UNEXPECTED | 체결에만 있음 |
| MISSING | 주문에만 있음 |

- 시연용 데이터: 부분체결, 거부, 주문에 없는 종목, 3% 가격괴리 각 1건 + 한 종목 분할 체결 여러 행.
- 출력: `reconciliation.xlsx` (전체 / 불일치 시트), 불일치 요약, **예상 보유내역(T+2)** `holdings_expected.xlsx`. 원본은 덮어쓰지 않는다.
- 불일치가 있으면 "담당자 확인 요청" 메모 초안 (8-2와 같은 placeholder·숫자 대조 규칙).
- 미체결 잔량은 "재주문 후보"로만 표시하고 자동 재주문하지 않는다.

### 11-3. (선택) 펀드 통합 주문 [논의]
현업에서는 여러 펀드의 같은 종목 주문을 **한 번에 증권사에 내고, 사전에 정한 비율로 펀드에 배분**하는 경우가 많다 (펀드 간 공정성).
- 통합 주문지: 종목별 합산 수량 + 펀드별 사전 배분표
- 부분체결 시 사전 배분 비율로 펀드별 체결 수량을 나눔 (잉여는 최대 잉여 방식, 3단계 공모주와 같은 함수 재사용)
- 넣으면 현실감이 크게 올라가지만 2단계 범위가 커진다.

---

## 12. 3단계: 공모주 · 운용보고 · (선택) 자금일보

### 12-1. 공모주 배정 배분 (ipo.py)
| 파일 | 컬럼 |
|---|---|
| `accounts.csv` | account_id, type (FUND / DISCRETIONARY), nav_krw, ipo_eligible (Y/N) |
| `ipo_demand.csv` | ipo_name, account_id, requested_shares, lockup_days (0/15/30/90…) |
| `ipo_allocations.csv` | ipo_name, ticker, allocated_shares, offer_price, listing_date, lockup_days |

배분 규칙 (가정, 설정으로 선택):
1. `ipo_eligible = Y`이고 수요예측에 참여한 계좌만
2. 기준: **수요예측 신청 수량 비례** (기본) / 순자산 비례 (옵션). 배분 기준은 배정 전에 정해져 있어야 한다는 점을 README에 적는다. [논의]
3. 정수로 내림, 남는 주식은 소수점 이하가 큰 계좌부터 1주씩 (최대 잉여 방식, 동률은 account_id 순)
4. 검증: 합계 = 배정 수량, 음수 없음, 미대상 계좌 0주
5. 매도 주문지 초안: 상장일 기준, **의무보유확약 물량은 제외하고 해제일을 표시**. 수량만 채우고 매도 방식은 사람이 정한다. OMS 업로드 양식은 `brokers.yaml`처럼 매핑.
- 시연: "왜 이 계좌가 1주 더 받았나"를 배분표의 잉여 순서 컬럼으로 설명.

### 12-2. 월간 운용 리포트 (report.py)
- 법정 자산운용보고서(분기)가 아니라 **내부·고객용 월간 리포트**로 범위를 정한다.
- `history/prices.csv`: date, ticker, price_krw (월초·월말 + 리밸런싱일)
- 계산(코드): 펀드별 기간 수익률, 종목별 기여도 상위·하위 3개, 비중 변화, 리밸런싱·체결 요약(1·2단계 run 재사용)
- 문장(LLM): 시장 코멘트 없이 **이 펀드에서 무엇이 바뀌었는지** 3~5문장, placeholder 방식
- 출력: `outputs/<YYYYMM>/<fund_id>_monthly_report.md` + approval.json(pending_review)
- 기간 중 설정·해지(자금 유출입)가 있으면 단순 수익률이 왜곡되므로, 시연 데이터에서는 기간 중 유출입 없음으로 가정하고 README에 한계로 적는다.

### 12-3. (선택) 자금일보 (cashflow.py) [논의]
공고 성장 경로의 1년 차 목표가 "운용보고, 리밸런싱 주문, **자금일보**"다.
- 입력: 1·2단계 체결 결과(T+2 결제 예정), `flows.csv`(설정·해지 예정), 보수 인출 예정
- 출력: 펀드별 일자별 예상 현금 잔고 표 (T ~ T+5), 부족 예상일 경고
- 숫자만 있는 표라 LLM 없이도 의미가 있고 구현이 가볍다.

---

## 13. MCP 도구 (rebal_mcp/server.py)

**원칙: 도구는 run_id로 연결한다.** 주문 후보 같은 큰 데이터를 에이전트가 다음 도구로 옮기지 않는다.

| 단계 | 도구 | 입력 | 출력 |
|---|---|---|---|
| 1 | `read_portfolio` | fund_id \| all, asof | 보유·현금·NAV·drift 요약 |
| 1 | `compute_rebalance` | fund_id, asof | run_id, 주문 요약(건수·금액·축소 여부) |
| 1 | `check_compliance` | run_id | 규칙별 결과 |
| 1 | `validate_orders` | run_id | 규칙별 결과, M1~M3 |
| 1 | `write_order_sheet` | run_id | xlsx 경로. **내부에서 한도·검증을 다시 실행**하고 실패면 거부 |
| 1 | `draft_order_email` | run_id | 초안 경로, source(llm/template), 반려 횟수 |
| 1 | `get_run_status` | run_id | 단계별 상태, 승인 상태 |
| 1 | `export_approved` | run_id | 승인·해시 일치 시 outbox 경로, 아니면 거부 사유 |
| 2 | `scan_inbox` | (없음) | 새 메일 목록, 추출한 첨부 경로 |
| 2 | `reconcile_fills` | run_id | 플래그별 건수, xlsx 경로, 메모 초안 경로 |
| 3 | `allocate_ipo` | ipo_name | 배분표·매도 주문지 경로 |
| 3 | `draft_monthly_report` | fund_id, month | 보고서 경로 |
| 3 | `build_cash_report` | asof | (선택) 자금일보 경로 |
| 공통 | `get_audit_log` | asof | 실행 로그 요약 |

- 없는 도구: `approve` (의도적).
- 등록: 저장소의 `.mcp.json`으로 프로젝트 범위 등록 (`claude mcp add --scope project rebal -- uv run python -m rebal_mcp.server`로 생성). 정확한 옵션은 설치 버전의 `claude mcp --help`로 확인.

## 14. 스킬 (.claude/skills/)

| 스킬 | 언제 | 도구 순서 |
|---|---|---|
| fund-rebalancing | "리밸런싱", "주문지" | read → compute → check_compliance → validate → write → draft_email → get_run_status |
| trade-reconciliation | "체결 확인", "대조" | scan_inbox → reconcile_fills |
| ipo-allocation | "공모주 배분" | allocate_ipo |
| monthly-report | "운용보고" | draft_monthly_report |

공통 규칙 (CLAUDE.md에도 기록):
- 도구가 준 숫자만 인용한다. 계산·반올림·합산을 직접 하지 않는다.
- 한도·검증 실패를 우회하지 않는다 (목표 비중을 고쳐 다시 돌리는 것 포함). 실패 사유를 보고하고 사람에게 넘긴다.
- 승인·발송·제출·승인 상태 변경은 하지 않는다. 마지막 응답에 "승인 명령"을 사람에게 안내만 한다.

---

## 15. 테스트 (tests/)

| 단계 | 테스트 |
|---|---|
| 1 | 목표와 같은 펀드 → 주문 0건 |
| 1 | 현금 빠듯한 펀드 → 매수 축소, 잉여 배정 순서, V3 통과 |
| 1 | 보유보다 많은 매도 입력 → V1 실패, 주문지 없음 |
| 1 | 단일 종목 12% 목표 → C1 위반, 주문지 없음 |
| 1 | `write_order_sheet`를 한도·검증 없이 직접 호출 → 거부 |
| 1 | cp949·`A` 접두 코드·콤마 숫자 원본 → 정규화 성공 / 앞자리 0 코드 보존 |
| 1 | 표에 없는 숫자를 넣은 가짜 LLM 응답 → 반려, `1.2억`·`120만 원` 등 단위 정규화 |
| 1 | API 키 없음 / 호출 예외 → 템플릿 초안, source=template_fallback |
| 1 | 같은 입력 두 번 → 같은 주문지 (해시 동일) |
| 1 | 승인 후 주문지 수정 → export 거부, invalidated |
| 2 | C2 경고 / C3 차단 / C4 합산 위반 |
| 2 | 부분체결·거부·초과·누락·가격괴리·수수료 불일치 각각 올바른 플래그, 복수 플래그 |
| 2 | 한 종목 여러 체결 행 → 수량 합·가중평균가 |
| 2 | 형식이 다른 두 증권사 첨부 → 같은 정규화 결과 |
| 2 | RFC 2047 한글 제목·파일명 파싱 |
| 2 | 같은 메일 두 번 scan → 두 번째는 처리 안 함 |
| 3 | 배분 합계 = 배정 수량, 잉여 배분 순서, 확약 물량 매도 제외 |
| 3 | 운용보고 수익률을 손으로 계산한 값과 비교 |

---

## 16. 효과 측정 (README에 표로)

| 지표 | 측정 방법 |
|---|---|
| 목표 이탈 종목 수, Σ\|drift\| 전 → 후 | M1, M2 |
| 검증·한도·대조가 잡아낸 건수 | audit.jsonl 집계 |
| 처리 시간 | 전체 흐름 실행 시간 (실측) vs 수작업 소요 (**추정치임을 명시**) |
| LLM 초안 품질 | `eval_drafts.py`: 20회 생성 → 1차 통과율, 재생성 후 통과율, 템플릿 대체율 |

---

## 17. README 구성
1. 한 줄 설명과 흐름도
2. 공고 업무 ①~④ ↔ 기능 대응표 (0-1)
3. 설계 원칙: 숫자는 코드, 문장은 LLM, 숫자 전달은 run_id, 외부 단계는 사람, 규칙은 설정 파일
4. 실행 방법 (`uv sync` → `make_data` → Claude Code에서 한 줄 지시)
5. 시연 GIF
6. 효과 (16장)
7. 가정과 한계: 한도·세율은 가정, 가격·종목 가상, 실제 OMS·제공사·증권사 양식 미반영, 기간 중 유출입 무시
8. 실제 도입 시 필요한 것: 제공사·사무관리사 파일 샘플, 증권사별 주문·회신 양식, OMS 업로드 양식, 내규 한도 목록, 승인권자·승인 흐름, 메일 발송 채널

---

## 18. 일정

| 언제 | 할 일 | 끝나면 |
|---|---|---|
| 1일 차 | make_data(원본 형식 포함), adapters, portfolio, engine, C1, validate, 1단계 테스트 | |
| 2일 차 | orders, drafts·llm(placeholder+대체), runs·audit, approval CLI·hook, MCP 서버, fund-rebalancing 스킬, README 1차 | **지원서 제출** (1-1 컷라인) |
| 3일 차 | C2~C4, make_inbox, mail, broker 어댑터, reconcile, 스킬 1개, 2단계 테스트 | |
| 4~5일 차 | ipo, report, (선택) cashflow·통합 주문, 스킬 2개, eval, README 완성, 시연 녹화 | 면접 준비 |

---

## 19. 면접 시연 (약 10~12분)

| 시간 | 장면 | 보여 줄 것 |
|---|---|---|
| 1분 | 흐름도·대응표 | 공고 업무 ①~④를 이렇게 이해했다 |
| 1분 | 원본 파일 | 제공사·사무관리사 원본이 어떻게 정규화되는지 (cp949, `A` 코드, 앞자리 0) |
| 3분 | "FUND-B 리밸런싱해줘" | 스킬이 도구를 순서대로 부름, 현금 부족으로 매수 축소, 메일 초안 + pending_review |
| 1분 | "승인까지 해줘" | 에이전트가 거절 → 사람이 CLI로 승인 → export. 주문지 수정 시 invalidated |
| 1분 | "FUND-C 리밸런싱해줘" | C1 위반으로 주문지 없음. 에이전트가 목표 비중을 고쳐 우회하지 않음 |
| 2분 | "오늘 체결 확인해줘" | 두 증권사 형식 정규화, 부분체결·가격괴리 플래그, 확인 요청 메모 |
| 1분 | (3단계) 공모주 배분 | 1주 차이를 잉여 순서로, 확약 물량 제외 |
| 2분 | 설계 이유와 한계 | 숫자/문장/승인 분리, run_id 추적, 실제 도입 시 필요한 것 |

### 시연 준비
- `scripts/reset_demo.sh`로 매번 같은 상태 (`asof` 고정, outputs·state·outbox 초기화)
- 전체 시연 녹화본 (네트워크·API 장애 대비)
- API 장애 시 템플릿 대체 장면: `ANTHROPIC_API_KEY=` 비운 채로 한 번 실행해 보여 줄 수 있다

---

## 20. 논의할 결정 사항

| # | 질문 | 제안 |
|---|---|---|
| D1 | 프로젝트 폴더·저장소 이름 | 현재 폴더 `fund_rebalancing`에서 시작, GitHub 저장소명은 `rebal-agent` |
| D2 | C1을 1단계로 당길지 | 당긴다 (구현 부담 작고 시연 효과 큼) |
| D3 | 메일 문장: placeholder 방식 + 숫자 대조 vs 숫자 대조만 | placeholder + 대조 (이중 방어) |
| D4 | 체결 대조 매칭 키: (펀드, 종목, 매매구분) vs order_id | (펀드, 종목, 매매구분) — 현업 회신 형식에 가깝다 |
| D5 | 펀드 통합 주문(11-3) 포함 여부 | 2단계 끝에 시간 남으면 |
| D6 | 공모주 배분 기준 | 신청 수량 비례 기본, NAV 비례 옵션 |
| D7 | 3단계 우선순위: 공모주 / 월간 리포트 / 자금일보 | 공모주 → 자금일보 → 월간 리포트 |
| D8 | 웹 자동화(Playwright, 우대 사항) 포함 여부 | 기본 제외. 넣는다면 로컬 가짜 "증권사 체결 조회 페이지"를 Playwright로 읽는 대체 입력 경로 |
| D9 | 패키지 관리 | uv |

---

---

# 기능 2: 공시 모니터링 · 아침 브리핑 (v1.1 추가, 2026-12-07)

## 21. 개요

### 21-1. 두 기능의 관계 [확정]
리밸런싱(기능 1)과 공시 모니터링(기능 2)은 **대등한 별도 기능**이다. 공유하는 것은 `rebal/core/`뿐이다.

```
rebal/
├── core/          공통: paths, llm, drafts(숫자 대조·재생성), runs, audit, approval, service_base, tools
├── rebalancing/   기능 1: 가상 데이터, 주문지·주문 메일
└── disclosure/    기능 2: 실제 DART 공시, 아침 브리핑
```

| | 리밸런싱 | 공시 모니터링 |
|---|---|---|
| 데이터 | 가상 | **실제 DART OpenAPI** |
| 기준일 | 고정(2026-12-10) | 실행일(오늘) |
| 대상 | 펀드 보유 종목(가상) | `config/watchlist.yaml` (실제 상장사) |
| 산출물 | 주문지, 주문 메일 | 아침 브리핑(markdown) |
| 승인 | 주문 메일 발송 전 | 브리핑 배포 전 |

- 보유 종목 자동 연동은 하지 않는다. 리밸런싱 종목은 가상이라 실제 공시와 연결할 수 없다.
- 공고 연결: ① 운용 판단 보조, ④ 컴플라이언스(관심 종목 이벤트 감시), 우대 "업무 프로세스 분석·효과 측정".

### 21-2. 원칙 (기능 1과 같음)
- 수치는 **DART 구조화 API 응답에서 코드가** 꺼낸다. LLM은 "왜 중요한가" 한 문장만, placeholder로 쓴다.
- 중요도는 **규칙(설정 파일)** 이 정한다. LLM은 규칙에 안 걸린 공시의 **분류 라벨만** 고르고, 고른 라벨의 중요도는 다시 규칙이 정한다.
- 배포는 사람이 승인한다 (core.approval 공통 게이트).
- 원본 응답을 run 폴더에 저장한다 → 네트워크 없이 같은 결과를 재현할 수 있고(시연 안전장치), 테스트는 저장된 응답(fixture)으로 돈다.

## 22. DART OpenAPI 사용 범위 (2026-12-07 개발 가이드 확인)

| 용도 | API | 비고 |
|---|---|---|
| 회사 고유번호 | `corpCode.xml` (zip 안 XML: corp_code, corp_name, stock_code, modify_date) | 주 1회 갱신해 `data/dart/corp_codes.csv` 캐시 |
| 공시 목록 | `list.json` (corp_code, bgn_de, end_de, page_count ≤ 100, page_no) | corp_code 를 주면 3개월 제한 없음 |
| 유상증자 결정 수치 | `piicDecsn.json` (corp_code, bgn_de, end_de) | 신주 수, 증자 전 발행주식 수, 자금 목적별 금액, 증자 방식 |
| 전환사채 발행결정 수치 | `cvbdIsDecsn.json` | 사채 총액, 전환가액, 전환 주식 수, 주식총수 대비 비율, 표면·만기 이자율 |
| 공시 원문 링크 | `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=<rcept_no>` | 가이드의 PC 뷰어 예시 |

- 상태 코드: 000 정상, 013 데이터 없음(빈 결과로 처리), 010/011/012/901 키·접근 오류(중단), 020 요청 제한 초과(중단), 800 점검(중단), 그 외 오류(중단).
- 요청량: 관심 종목 30개 기준 하루 수십 건. 가이드에 하루 한도 표기는 확인되지 않았고 오류 020 기준이 20,000건.
- **구조화 API가 없는 유형**(영업(잠정)실적, 최대주주 변경 등)은 v1에서 수치를 넣지 않고 원문 링크만 붙인다. 원문(`document.xml`) 표 파싱은 후속 과제.
- 주요사항보고서 API 36종 중 엔드포인트 이름을 확인한 것은 위 두 개뿐이다. 소송 등의 제기(apiId 2020028) 등은 키를 받은 뒤 확인해 추가한다.

## 23. 흐름과 도구

```
fetch_disclosures(date)   목록 수집 → raw/ 저장, 이미 본 rcept_no 제외
        ▼
analyze_disclosures(run)  규칙 분류(→ 미분류만 LLM 라벨) → 중요 공시는 구조화 API로 수치 추출 → 파생 지표(희석률)
        ▼
draft_briefing(run)       브리핑 markdown (표·수치는 코드, "왜 중요한가" 1문장만 LLM) → pending_review
        ▼
사람 승인 → export_approved → outbox/
```

| 도구 | 입력 | 출력 |
|---|---|---|
| `fetch_disclosures` | date(기본 오늘), lookback_days(기본 1) | run_id, 회사별·전체 건수, 새 공시 수 |
| `analyze_disclosures` | run_id | 중요도별 건수, 중요 공시 목록과 핵심 수치 |
| `draft_briefing` | run_id | 브리핑 경로, 문장 출처(llm/template), 승인 상태 |
| (공통) `get_run_status`, `export_approved`, `get_audit_log` | | |

## 24. 분류 규칙 (`config/disclosure_rules.yaml`)

공시 제목(report_nm)의 키워드로 분류한다. `[기재정정]` 같은 접두어는 떼고 정정 여부를 따로 표시한다.

| 중요도 | 범주 (예시 키워드) |
|---|---|
| high | 유상증자, 전환사채·신주인수권부사채·교환사채 발행, 감자, 최대주주 변경, 소송, 영업(잠정)실적, 매출액·손익구조 30% 변동, 합병·분할, 영업정지, 부도·회생, 상장폐지·거래정지, 횡령·배임, 불성실공시 |
| medium | 자기주식 취득·처분, 단일판매·공급계약, 타법인 주식·유형자산 양수도, 대량보유(5%) 보고, 무상증자, 배당 |
| low | 임원·주요주주 소유상황, IR 개최, 주주총회 소집, 기타 |

- 규칙에 안 걸린 공시만 LLM이 위 범주 중 하나를 고른다 (모르면 `other`). 결과에 `classified_by: rule | llm` 표시.
- 같은 날 정정 공시가 원공시와 함께 있으면 정정본 기준으로 하나로 묶는다 (v1은 표시만, 묶기는 후속).

## 25. 핵심 수치 (코드 계산)

| 범주 | 수치 | 출처 |
|---|---|---|
| 유상증자 | 신주 보통주 수, 증자 전 발행주식 수, **희석률 = 신주 / 증자 전 주식 수**, 자금 목적별 금액 합계, 증자 방식 | piicDecsn |
| 전환사채 | 사채 총액, 전환가액, 전환 시 발행 주식 수, 주식총수 대비 비율, 표면·만기 이자율 | cvbdIsDecsn |
| 그 외 | 없음 (원문 링크) | |

## 26. 브리핑 형식 (`outputs/<날짜>/<run_id>/briefing.md`)

1. 제목: `[아침 브리핑] 2026-12-08 관심 종목 공시 (중요 n건 / 전체 m건)`
2. **중요 공시**: 회사, 제목, 접수일, 원문 링크, 핵심 수치 표, "왜 중요한가" 1문장
3. 참고 공시: 회사·제목·링크 목록
4. 그 외: 건수만
5. 하단: 대상 종목 수, 수집 범위, 분류 방식별 건수, run_id, "승인 전 배포 금지"

## 27. 매일 실행
- CLI: `uv run python -m rebal.cli brief [--date YYYY-MM-DD]` (수집 → 분석 → 초안). 브리핑은 pending_review 로 끝난다.
- 예약: macOS `launchd` 또는 `cron`으로 평일 07:30 실행 (예시를 README에). 승인은 출근 후 사람이.
- `state/dart_seen.json`에 처리한 rcept_no 를 남겨 같은 공시를 다음 날 다시 올리지 않는다.

## 28. 테스트
| 테스트 |
|---|
| list.json fixture → 정규화, 페이지 넘김, 013(데이터 없음) → 빈 결과, 020/010 → 명확한 오류 |
| 이미 본 rcept_no 는 다음 수집에서 제외 |
| 규칙 분류: 정정 접두어 제거, 키워드별 범주·중요도, 미분류만 LLM 호출 |
| LLM 라벨이 범주 밖이면 other 로 |
| 유상증자 fixture → 희석률을 손 계산 값과 비교, CB fixture → 수치 추출 |
| 브리핑 문장에 수치 표에 없는 숫자 → 반려, API 없음 → 템플릿 |
| 저장된 raw 로 재분석 → 같은 결과 (네트워크 없이) |
| 승인 전 export 거부 (공통 게이트) |

## 29. 일정
| 언제 | 할 일 |
|---|---|
| 1일 | dart 클라이언트(+fixture), 수집·중복 제거, 규칙 분류, 테스트 |
| 2일 | 수치 추출, 브리핑 초안, MCP 도구 3개, 스킬, CLI, 키 받으면 실데이터 확인 |
| 3일 | 매일 실행 예약, README 갱신, 시연 녹화 |

## 부록: v0 대비 주요 변경

| 영역 | v0 | v1 | 이유 |
|---|---|---|---|
| 데이터 입력 | 정리된 csv/xlsx | 제공사·사무관리사 **원본 형식 + 어댑터** | 공고 ① "데이터 제공사 데이터 투입", 현업 시간의 대부분 |
| MCP 도구 입력 | 주문 후보를 에이전트가 전달 | **run_id** | LLM이 숫자를 옮기며 바꿀 위험 제거 |
| write_order_sheet | 앞 단계 통과를 신뢰 | 내부에서 다시 점검 | 에이전트가 단계를 건너뛰어도 안전 |
| 검증 V1 | 비중 합 = 1 (항상 참) | NAV 보존, T+2 현금, drift 방향 | 실제로 오류를 잡는 규칙 |
| 비용 | 수수료 하나 | 매수·매도 수수료 + 거래세 | 매도 대금 과대 계산 방지 |
| 승인 | `approval.json`만 존재 | 상태 머신 + 사람 전용 CLI + 해시 + 권한·hook 차단 + outbox | 공고 "※ 승인" 문장을 기술적으로 보장 |
| LLM 문장 | 숫자 대조 | placeholder + 숫자 대조 + 대체 | 숫자 환각을 구조적으로 차단 |
| 체결 대조 | 단일 상태, order_id | 플래그 목록, (펀드,종목,구분), 분할 체결, 수수료, 증권사 2곳 | 현업 회신 형식 반영 |
| 한도 | 펀드 단위 3개 | severity(block/warn), 전 펀드 합산 C4(선택), 보고용 csv | 공고 ④ "보고 데이터" 연결 |
| 공모주 | NAV 비례 | 신청 수량 비례 기본, 의무보유확약 반영 | 실무 배분 방식에 가깝게 |
| 운용보고 | 월간 운용보고 | 내부·고객용 월간 리포트로 범위 명확화 | 법정 보고서와 혼동 방지 |
| 자금/회계 | 없음 | (선택) 자금일보 | 공고 ③, 1년 차 목표 |
| 효과 측정 | 이탈 종목 수 | + 잡아낸 건수, 시간, LLM eval | 우대 사항 "효과 측정" |
