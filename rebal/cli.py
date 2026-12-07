"""Claude 없이 기능을 직접 돌려 보는 CLI (개발·확인용).

    uv run python -m rebal.cli run FUND-B          # 리밸런싱: 계산 → 한도 → 검증 → 주문지 → 메일 초안
    uv run python -m rebal.cli run all
    uv run python -m rebal.cli portfolio all
"""

from __future__ import annotations

import sys

from rebal.rebalancing.cli import main as rebalancing_main


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    return rebalancing_main(argv)


if __name__ == "__main__":
    sys.exit(main())
