#!/usr/bin/env bash
# 공개 시연 서버의 시연 데이터 준비 (사람이 서버에서 한 번 실행). 순서와 앞뒤 단계는 docs/deploy.md 6장.
#
# 하는 일
#   1. 시연 계정이 준비됐는지 확인 (목록만 본다. 계정은 만들지 않는다 — 계정 관리는 사람이 따로)
#   2. 최근 7일 시장 전체 공시 + 펀드 종목 원문·요약 저장 (Claude 요약 비용이 든다: 펀드 종목 공시 수십 건, 1달러 안팎)
#   3. 리밸런싱 초안 FUND-A·B·C 를 작성자(김준비)로 만든다 (비밀번호를 물음). FUND-C 는 한도 위반으로 막히는 사례
# 결재(승인·반려)는 이 스크립트가 하지 않는다. 끝에 사람이 칠 명령을 안내한다.
set -euo pipefail
cd "$(dirname "$0")/.."

dc() { docker compose -f docker-compose.yml -f docker-compose.prod.yml "$@"; }

echo "== 1. 시연 계정 확인 (목록)"
dc exec -T api python -m rebal.auth users
echo "   열람자 yeollam@demo.local(둘러보기)과 작성자·승인자가 보여야 합니다. 없으면 docs/deploy.md 6-1 을 먼저 하세요."
read -r -p "   계속할까요? [y/N] " ok
[[ "$ok" == "y" ]] || exit 1

echo "== 2. 공시 일주일치 저장 (시장 전체 + 펀드 종목 원문·요약, 몇 분 걸림)"
dc exec -T api python -m rebal.cli ingest --days 7

echo "== 3. 리밸런싱 초안 (작성자 junbi@demo.local 의 비밀번호를 입력)"
dc exec api python -m rebal.cli --email junbi@demo.local run all || true   # FUND-C 는 한도 위반으로 멈춘다 (정상)

cat <<'EOF'

== 남은 일 (사람이 직접)
위 출력의 run_id 로 승인자가 결재합니다. 작성자(김준비)와 다른 사람이어야 합니다 (4-eyes).
  승인 예:  docker compose -f docker-compose.yml -f docker-compose.prod.yml exec api \
              python -m rebal.approval approve <FUND-A run_id> --email seungin@demo.local --comment "시연: 승인"
  반려 예:  docker compose -f docker-compose.yml -f docker-compose.prod.yml exec api \
              python -m rebal.approval reject <FUND-B run_id> --email geomto@demo.local --comment "시연: 현금 비중 재확인"
그다음 https://<도메인>/app/ 에서 둘러보기로 결재함·문서를 확인하세요.
EOF
