#!/usr/bin/env bash
# 시연을 매번 같은 상태에서 시작한다: 산출물·outbox·state 비우고, DB 를 비우고, 가상 데이터 재생성.
# (사람만 실행한다. 에이전트는 hook 으로 막혀 있다.)
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf outputs/* outbox/* state/*
uv run python -m rebal.db reset --yes   # PostgreSQL 을 쓰는 경우 (SQLite 는 위에서 state/ 와 함께 지워짐)
uv run python scripts/make_data.py
echo "초기화 완료 (기준일 2026-12-10)"
