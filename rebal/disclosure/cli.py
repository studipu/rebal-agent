"""공시 브리핑 CLI: 수집 → 분석 → 초안을 한 번에 (매일 아침 예약 실행용).

    uv run python -m rebal.cli brief                    # 오늘, 어제부터
    uv run python -m rebal.cli brief --date 2026-12-07 --lookback 3
"""

from __future__ import annotations

import argparse

from . import service


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.cli brief")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (기본: 오늘, 한국 시간)")
    ap.add_argument("--lookback", type=int, default=1, help="며칠 전부터 수집할지 (기본 1)")
    a = ap.parse_args(argv)

    f = service.fetch_disclosures(date=a.date, lookback_days=a.lookback, actor="script")
    if f.get("refused"):
        print(f"중단: {f['reason']}")
        return 1
    print(f"[공시 수집] run_id={f['run_id']}  범위 {f['range']}  전체 {f['n_disclosures']}건 / 새 공시 {f['n_new']}건")
    if f["missing_companies"]:
        print(f"  고유번호를 찾지 못한 종목: {f['missing_companies']}")
    if f["n_new"] == 0:
        print("  새 공시 없음. 브리핑을 만들지 않음")
        return 0
    an = service.analyze_disclosures(f["run_id"], actor="script")
    print(f"  분류: 중요 {an['counts']['high']} · 참고 {an['counts']['medium']} · 그 외 {an['counts']['low']}  "
          f"(규칙 {an['classify']['n_rule']} / LLM {an['classify']['n_llm']} / 미분류 {an['classify']['n_unclassified']})")
    for i in an["important"]:
        print(f"  - {i['corp_name']} {i['title']}  {i['url']}")
    b = service.draft_briefing(f["run_id"], actor="script")
    print(f"  브리핑: {b['path']}  (문장 출처: {b['source']}, 반려 {b['rejections']}회)")
    print(f"  상태: {b['status']} → {b['next']}")
    return 0
