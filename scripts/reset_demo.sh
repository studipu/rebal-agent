#!/usr/bin/env bash
# 시연을 매번 같은 상태에서 시작한다: 산출물·outbox·state 비우고 가상 데이터 재생성.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf outputs/* outbox/* state/*
uv run python scripts/make_data.py
echo "초기화 완료 (기준일 2026-12-10)"
