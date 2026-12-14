"""작업 워커 실행: uv run python -m rebal.jobs worker [--once] [--poll 1.0] [--no-schedule]"""

from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.jobs", description="작업 큐 워커")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker", help="큐의 작업을 실행한다")
    w.add_argument("--once", action="store_true", help="작업 하나만 처리하고 끝낸다 (없으면 바로 끝)")
    w.add_argument("--poll", type=float, default=1.0, help="할 일이 없을 때 쉬는 초 (기본 1.0)")
    w.add_argument("--no-schedule", action="store_true", help="매일 07:30·18:30 공시 수집 예약을 끈다")
    st = sub.add_parser("stats", help="복구 지표를 출력한다 (조회만, DB 를 바꾸지 않음)")
    st.add_argument("--since", help="YYYY-MM-DD (기본: until 의 29일 전)")
    st.add_argument("--until", help="YYYY-MM-DD (기본: 오늘)")
    a = ap.parse_args(argv)
    if a.cmd == "stats":
        import json
        from datetime import date

        from .metrics import recovery_stats

        out = recovery_stats(date.fromisoformat(a.since) if a.since else None,
                             date.fromisoformat(a.until) if a.until else None)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    from ..jobs.diagnosis import setup_logging

    setup_logging()  # httpx 주소 기록 끄기·키 가리기 포함
    from .worker import serve

    try:
        n = serve(poll=a.poll, with_schedule=not a.no_schedule, once=a.once)
    except KeyboardInterrupt:
        print("워커를 멈췄습니다.")
        return 0
    if a.once:
        print(f"처리한 작업: {n}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
