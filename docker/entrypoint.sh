#!/bin/sh
# api·worker 컨테이너 시작 스크립트 (F6).
#   api     : 시연 DB 확인 → DB 구조를 최신으로(alembic upgrade head) → 데이터 폴더 준비(bootstrap-home)
#             → 웹 서버 (워커·예약 없이)
#   worker  : 작업 워커 (매일 07:30·18:30 공시 수집 예약은 여기서만). compose 가 api healthy 뒤에 시작시킨다
#   그 밖   : 시연 DB 확인 후 받은 명령 그대로 실행
#             (시연 계정 만들기처럼 사람이 직접 하는 명령도 이 경로로 돈다 — README Docker 절)
set -eu
cd /app

python /app/docker/ensure_database.py

case "${1:-api}" in
  api)
    alembic upgrade head
    # config/*.yaml 은 없는 것만 복사, 가상 데이터는 없을 때만 만든다. 계정은 만들지 않는다.
    # api 에서만 부른다 (worker 와 동시에 부르면 경쟁이 생길 수 있음)
    python -m rebal.db bootstrap-home
    # 컨테이너 안에서는 0.0.0.0:8000 으로 연다. 호스트에는 열지 않고 nginx(web)만 이 주소로 넘긴다.
    # 브라우저가 보는 공개 주소(Origin 허용 목록)는 REBAL_PUBLIC_ORIGINS (docker-compose.yml).
    exec python -m rebal.web --host 0.0.0.0 --port 8000 --no-worker --no-schedule
    ;;
  worker)
    exec python -m rebal.jobs worker
    ;;
  *)
    exec "$@"
    ;;
esac
