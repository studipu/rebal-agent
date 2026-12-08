"""작업 워커 실행: uv run python -m rebal.jobs worker [--once] [--poll 1.0] [--no-schedule]"""

from __future__ import annotations

import argparse
import logging
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.jobs", description="작업 큐 워커")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker", help="큐의 작업을 실행한다")
    w.add_argument("--once", action="store_true", help="작업 하나만 처리하고 끝낸다 (없으면 바로 끝)")
    w.add_argument("--poll", type=float, default=1.0, help="할 일이 없을 때 쉬는 초 (기본 1.0)")
    w.add_argument("--no-schedule", action="store_true", help="평일 07:30 브리핑 예약을 끈다")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)  # DB 구조 확인 기록은 생략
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
