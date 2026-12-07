"""Claude 없이 전체 흐름을 한 번에 돌려 보는 CLI (개발·확인용).

    uv run python -m rebal.cli run FUND-B
    uv run python -m rebal.cli run all
    uv run python -m rebal.cli portfolio all

에이전트 시연에서는 MCP 도구를 하나씩 부르지만, 같은 service 함수를 쓰므로 결과는 같다.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import service


def run(fund_id: str) -> int:
    r = service.compute_rebalance(fund_id, actor="script")
    run_id = r["run_id"]
    print(f"\n[{fund_id}] run_id={run_id}  주문 {r['n_orders']}건 "
          f"(매도 {r['total_sell_krw']:,}원 / 매수 {r['total_buy_krw']:,}원)  축소={r['scaled']}")
    for n in r["notes"]:
        print(f"  메모: {n}")
    c = service.check_compliance(run_id, actor="script")
    print(f"  한도 점검: {'통과' if c['passed'] else '위반 ' + str(c['blocked_by'])}"
          + (f"  경고 {c['warnings']}" if c["warnings"] else ""))
    v = service.validate_orders(run_id, actor="script")
    print(f"  검증: {'통과' if v['passed'] else '실패 ' + str(v['failed'])}  "
          f"이탈 종목 {v['metrics']['M1_off_target_before']} → {v['metrics']['M1_off_target_after']}")
    s = service.write_order_sheet(run_id, actor="script")
    if s.get("refused"):
        print(f"  주문지: 만들지 않음 — {s['reason'][:200]}")
        return 1
    print(f"  주문지: {s['path']}")
    e = service.draft_order_email(run_id, actor="script")
    print(f"  메일 초안: {e['preview']}  (문장 출처: {e['source']}, 반려 {e['rejections']}회)")
    print(f"  상태: {e['status']} → {e['next']}")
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
        print(json.dumps(service.read_portfolio(a.fund_id, actor="script"), ensure_ascii=False, indent=2))
        return 0
    funds = ["FUND-A", "FUND-B", "FUND-C"] if a.fund_id == "all" else [a.fund_id]
    rc = 0
    for f in funds:
        rc |= run(f)
    return rc


if __name__ == "__main__":
    sys.exit(main())
