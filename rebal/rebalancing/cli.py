"""Claude 없이 전체 흐름을 한 번에 돌려 보는 CLI (개발·확인용).

    uv run python -m rebal.cli run FUND-B
    uv run python -m rebal.cli run all
    uv run python -m rebal.cli portfolio all

F4: 실행은 웹·에이전트와 같은 길이다 — 실행을 요청(jobs.service.request_run)하고, 그 작업 하나를
같은 pipeline 으로 그 자리에서 처리한다 (rebal.jobs.inline). 단계를 이 파일에서 직접 부르지 않는다.
"""

from __future__ import annotations

import argparse
import json
import sys

from ..auth import policy
from ..core import runs
from ..jobs import inline
from . import service


def _result(r: dict, step: str) -> dict:
    s = r["steps"].get(step) or {}
    return s.get("result") if isinstance(s.get("result"), dict) else {}


def run(fund_id: str) -> int:
    try:
        r = inline.run_and_wait("rebalancing", {"fund_id": fund_id})
    except (policy.PermissionDenied, ValueError) as e:
        print(f"\n[{fund_id}] 실행할 수 없음: {e}")
        return 1
    except inline.WaitTimeout as e:
        print(f"\n[{fund_id}] {e}")
        return 1
    run_id = r["run_id"]
    c = _result(r, "computed")
    if c:
        print(f"\n[{fund_id}] run_id={run_id}  주문 {c['n_orders']}건 "
              f"(매도 {c['total_sell_krw']:,}원 / 매수 {c['total_buy_krw']:,}원)  축소={c['scaled']}")
        for n in c.get("notes") or []:
            print(f"  메모: {n}")
    else:
        print(f"\n[{fund_id}] run_id={run_id}")
    comp = _result(r, "compliance")
    if comp:
        print(f"  한도 점검: {'통과' if comp.get('passed') else '위반 ' + ', '.join(comp.get('blocked_by') or [])}"
              + (f"  경고 {', '.join(comp['warnings'])}" if comp.get("warnings") else ""))
    v = _result(r, "validation")
    if v:
        m = v.get("metrics") or {}
        print(f"  검증: {'통과' if v.get('passed') else '실패 ' + ', '.join(v.get('failed') or [])}  "
              f"이탈 종목 {m.get('M1_off_target_before')} → {m.get('M1_off_target_after')}")
    reason = inline.stop_reason(r)
    if reason:
        print(f"  중단 ({r['status']}): {reason[:300]}")
        return 1
    d = runs.run_dir(run_id)
    print(f"  주문지: {d / 'order_sheet.xlsx'}")
    e = _result(r, "email_draft")
    print(f"  메일 초안: {d / 'order_email.md'}  (문장 출처: {e.get('source')}, 반려 {e.get('rejections')}회)")
    print(f"  상태: {r['status']} → 승인자가 웹 화면에서 결재하거나 터미널에서: "
          f"uv run python -m rebal.approval approve {run_id} --email <승인자 이메일>")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="계산 → 한도 → 검증 → 주문지 → 메일 초안")
    r.add_argument("fund_id", help="FUND-A / FUND-B / FUND-C / all")
    pf = sub.add_parser("portfolio", help="포트폴리오 요약")
    pf.add_argument("fund_id", nargs="?", default="all")
    a = ap.parse_args(argv)
    if a.cmd == "portfolio":
        print(json.dumps(service.read_portfolio(a.fund_id), ensure_ascii=False, indent=2))
        return 0
    funds = ["FUND-A", "FUND-B", "FUND-C"] if a.fund_id == "all" else [a.fund_id]
    rc = 0
    for f in funds:
        rc |= run(f)
    return rc


if __name__ == "__main__":
    sys.exit(main())
