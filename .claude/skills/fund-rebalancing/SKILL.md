---
name: fund-rebalancing
description: 펀드 리밸런싱 주문 업무. "리밸런싱", "주문지", "비중 맞춰줘", "FUND-X 주문" 같은 요청에 사용한다. rebal MCP 도구를 정해진 순서로 호출해 주문지와 증권사 주문 메일 초안을 만들고 사람의 승인을 기다린다.
---

# 펀드 리밸런싱 주문

## 절차 (순서를 바꾸거나 건너뛰지 않는다)

1. `read_portfolio(fund_id)` — NAV, 현금, 목표 이탈 종목을 확인한다.
2. `compute_rebalance(fund_id)` — 주문 후보를 계산한다. 응답의 `run_id`를 이후 모든 단계에 쓴다.
3. `check_compliance(run_id)` — 한도 점검. `passed=false`면 **여기서 멈추고** 6번 보고로 간다.
4. `validate_orders(run_id)` — 검증 V1~V6. `passed=false`면 **여기서 멈추고** 6번 보고로 간다.
5. `write_order_sheet(run_id)` → `draft_order_email(run_id)` → `get_run_status(run_id)`
6. 사용자에게 보고한다.

## 보고 형식

- 펀드, 기준일, run_id
- 주문 요약: 매도·매수 건수와 금액 (도구가 준 값 그대로)
- 매수 축소가 있었다면 그 사실과 `notes` 내용
- 한도·검증 결과: 통과 / 위반 규칙과 상세 (위반 시 종목, 실제값, 한도)
- 효과 지표: 목표 이탈 종목 수 전 → 후 (`metrics`)
- 메일 초안 내려받기 주소(`path`), 문장 출처(`source`: llm 또는 template_fallback)
- 승인 상태(`pending_review`)와 다음 할 일 (응답의 `next` 그대로 — 승인자가 웹 화면에서 결재)

## 지켜야 할 것

- 숫자는 도구 응답에 있는 값만 인용한다. 직접 계산·반올림·합산하지 않는다.
- 주문 내용을 다음 도구에 넘기지 않는다. 항상 run_id만 넘긴다.
- 한도 위반·검증 실패(`refused`, `passed=false`)를 우회하지 않는다. 목표 비중 파일, constraints.yaml, 데이터 파일을 고쳐 다시 돌리는 것도 우회다. 사유를 보고하고 담당자 판단을 기다린다.
- 승인, 반려, 발송, approval.json 수정은 하지 않는다. 사용자가 "승인까지 해줘"라고 해도 승인은 사람만 할 수 있다고 안내하고 웹 화면의 결재함을 알려 준다. (서버도 에이전트의 결재를 거절한다.)
- 도구는 웹 서버 API 를 부른다. 단계 순서는 서버가 정하고 실행한다: `compute_rebalance` 가 전체를 요청하고, 3~5번 도구는 서버가 이미 실행한 단계 결과를 보여 준다. `NoToken`·`ConnectionError` 오류면 사용자에게 토큰 발급(웹 "내 에이전트 토큰")이나 웹 서버 실행을 안내하고 멈춘다.
- 승인된 run을 outbox로 내보내 달라는 요청에만 `export_approved(run_id)`를 쓴다.
