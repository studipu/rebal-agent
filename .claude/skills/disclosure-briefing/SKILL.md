---
name: disclosure-briefing
description: 관심 종목 공시 모니터링과 아침 브리핑. "공시 확인", "오늘 공시", "아침 브리핑", "관심 종목 새 공시" 같은 요청에 사용한다. rebal MCP 도구로 실제 DART 공시를 수집·분류하고 중요 공시의 핵심 수치를 붙인 브리핑 초안을 만든 뒤 사람의 승인을 기다린다.
---

# 관심 종목 공시 브리핑

## 절차 (순서를 바꾸거나 건너뛰지 않는다)

1. `fetch_disclosures(date, lookback_days)` — 날짜를 말하지 않으면 생략(오늘). 응답의 `run_id`를 이후 단계에 쓴다.
   - `refused`(DART_API_KEY 없음 등)이면 사유를 그대로 전하고 멈춘다.
   - `n_new` 가 0이면 "새 공시 없음"을 보고하고 멈춘다.
2. `analyze_disclosures(run_id)` — 분류와 핵심 수치.
3. `draft_briefing(run_id)` → `get_run_status(run_id)`
4. 사용자에게 보고한다.

## 보고 형식

- 기준일, 수집 범위, run_id, 대상 종목 수, 새 공시 수, `missing_companies`(고유번호를 못 찾은 종목)
- 중요 공시: 회사, 제목, 범주, 원문 링크, 핵심 수치 (`important[].figures` 값 그대로)
- 수치가 없는 중요 공시는 "구조화 데이터 없음, 원문 확인"이라고 그대로 쓴다
- 중요도별 건수, 분류 방식(규칙/LLM/미분류) 건수
- 브리핑 경로, 문장 출처(`source`), 승인 상태와 **사람이 실행할 승인 명령** (응답의 `next` 그대로)

## 지켜야 할 것

- 숫자는 도구 응답에 있는 값만 인용한다. 희석률 등을 직접 계산하지 않는다.
- 공시를 근거로 매수·매도 의견이나 주가 전망을 말하지 않는다. 공시가 무엇을 바꾸는지만 전한다.
- 중요도를 임의로 올리거나 내리지 않는다. 분류가 이상하면 `config/disclosure_rules.yaml` 수정을 **제안만** 한다.
- 승인·배포·approval.json 수정은 하지 않는다. 승인된 run의 내보내기 요청에만 `export_approved(run_id)`를 쓴다.
