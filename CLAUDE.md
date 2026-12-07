# rebal-agent 작업 규칙

설계는 `SPEC.md`, 개발 과정 기록은 `docs/DEVLOG.md`에 있다. 기능은 두 개(리밸런싱 `rebal/rebalancing`, 공시 모니터링 `rebal/disclosure`)이고 공통 기반은 `rebal/core`.

## 운용 업무를 처리할 때 (MCP 도구 사용 시)
- 숫자는 코드가 계산한다. 도구 응답의 숫자만 인용하고, 직접 계산·반올림·합산하지 않는다.
- 도구 사이에는 run_id만 넘긴다. 주문 데이터를 대화로 옮겨 적지 않는다.
- 한도 위반·검증 실패는 우회하지 않는다 (데이터·설정 파일을 고쳐 다시 돌리는 것 포함). 사유를 보고한다.
- 승인·반려·발송·`approval.json`·`outbox/` 수정은 사람만 한다. 웹 화면(`rebal.web`)의 결재 주소도 에이전트가 호출하지 않는다.

## 개발할 때
- 패키지 관리는 uv. 테스트: `uv run pytest -q`
- 웹 화면: `uv run python -m rebal.web` (이 컴퓨터에서만, 포트 8765)
- 데이터 재생성: `uv run python scripts/make_data.py`, 시연 초기화: `bash scripts/reset_demo.sh`
- 모든 데이터는 가상이다. 실제 회사·고객 데이터를 넣지 않는다.
- 단계를 하나 마치면 `docs/DEVLOG.md`에 무엇을 왜 했는지, 확인 방법을 기록하고 커밋한다.
