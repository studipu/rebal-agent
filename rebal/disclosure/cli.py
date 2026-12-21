"""공시 브리핑 CLI: 수집 → 분석 → 초안을 한 번에.

    uv run python -m rebal.cli brief                    # 오늘, 어제부터
    uv run python -m rebal.cli brief --date 2026-12-07 --lookback 3

F4: 웹·에이전트와 같은 길이다 — 실행을 요청하고 그 작업 하나를 같은 pipeline 으로 그 자리에서 처리한다
(rebal.jobs.inline). 평일 아침 예약 브리핑은 워커 안의 예약(rebal.jobs.schedule)이 만든다.
"""

from __future__ import annotations

import argparse

from ..auth import policy
from ..core import runs
from ..jobs import inline


def _result(r: dict, step: str) -> dict:
    s = r["steps"].get(step) or {}
    return s.get("result") if isinstance(s.get("result"), dict) else {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.cli brief")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (기본: 오늘, 한국 시간)")
    ap.add_argument("--lookback", type=int, default=1, help="며칠 전부터 수집할지 (기본 1)")
    a = ap.parse_args(argv)

    try:
        r = inline.run_and_wait("disclosure", {"asof": a.date, "lookback_days": a.lookback})
    except (policy.PermissionDenied, ValueError) as e:
        print(f"실행할 수 없음: {e}")
        return 1
    except inline.WaitTimeout as e:
        print(str(e))
        return 1
    f = _result(r, "fetched")
    reason = inline.stop_reason(r)
    if not f:
        print(f"중단: {reason}")
        return 1
    print(f"[공시 수집] run_id={r['run_id']}  범위 {f.get('range')}  전체 {f.get('n_disclosures')}건 / "
          f"새 공시 {f.get('n_new')}건")
    if f.get("missing_companies"):
        print(f"  고유번호를 찾지 못한 종목: {', '.join(f['missing_companies'])}")
    if reason:
        print(f"중단 ({r['status']}): {reason[:300]}")
        return 1
    if f.get("n_new") == 0:
        print("  새 공시 없음. 브리핑을 만들지 않음")
        return 0
    an = _result(r, "analyzed")
    cnt, cl = an.get("counts") or {}, an.get("classify") or {}
    print(f"  분류: 중요 {cnt.get('high')} · 참고 {cnt.get('medium')} · 그 외 {cnt.get('low')}  "
          f"(규칙 {cl.get('n_rule')} / LLM {cl.get('n_llm')} / 미분류 {cl.get('n_unclassified')})")
    for i in an.get("important") or []:
        print(f"  - {i['corp_name']} {i['title']}  {i['url']}")
    b = _result(r, "briefing_draft")
    print(f"  브리핑: {runs.run_dir(r['run_id']) / 'briefing.md'}  "
          f"(문장 출처: {b.get('source')}, 반려 {b.get('rejections')}회)")
    print(f"  상태: {r['status']} → 승인자가 웹 화면에서 결재하거나 터미널에서: "
          f"uv run python -m rebal.approval approve {r['run_id']} --email <승인자 이메일>")
    return 0
