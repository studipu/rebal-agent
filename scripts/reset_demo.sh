#!/usr/bin/env bash
# 시연을 매번 같은 상태에서 시작한다: 산출물·outbox·state 비우고, DB 를 비우고, 가상 데이터 재생성.
# (사람만 실행한다. 에이전트는 hook 으로 막혀 있다.)
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf outputs/* outbox/* state/*
uv run python -m rebal.db reset --yes   # PostgreSQL 을 쓰는 경우 (SQLite 는 위에서 state/ 와 함께 지워짐)
uv run python scripts/make_data.py
# DB 를 비우면 로그인할 계정도 없어진다 → 시연용 가상 계정을 다시 만든다.
# 비밀번호는 화면에 나오지 않고 state/ 아래 파일(권한 600)에만 적힌다. 화면에는 그 파일 경로만 나온다.
uv run python -m rebal.auth seed-demo
echo "초기화 완료 (기준일 2026-12-10)"
