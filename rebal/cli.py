"""Claude 없이 기능을 직접 돌려 보는 CLI.

기능 1 리밸런싱 (가상 데이터)
    uv run python -m rebal.cli run FUND-B          # 계산 → 한도 → 검증 → 주문지 → 메일 초안
    uv run python -m rebal.cli run all
    uv run python -m rebal.cli portfolio all

기능 2 공시 브리핑 (실제 DART, .env 에 DART_API_KEY 필요)
    uv run python -m rebal.cli brief [--date YYYY-MM-DD] [--lookback N]

실행 주체: "스크립트" 서비스 계정 (초안까지만, 결재 불가). 실행 기록에 script 로 남는다.
"""

from __future__ import annotations

import sys


def main(argv=None) -> int:
    from rebal.auth import accounts

    # 터미널 CLI 는 "스크립트" 서비스 계정으로 일한다: 초안까지 만들 수 있고 결재는 못 한다
    accounts.use_process_account("script")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "brief":
        from rebal.disclosure.cli import main as brief_main

        return brief_main(argv[1:])
    from rebal.rebalancing.cli import main as rebalancing_main

    return rebalancing_main(argv)


if __name__ == "__main__":
    sys.exit(main())
