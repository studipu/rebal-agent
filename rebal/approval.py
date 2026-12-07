"""승인 CLI 진입점: `uv run python -m rebal.approval ...` (구현은 rebal.core.approval)."""

import sys

from rebal.core.approval import main

if __name__ == "__main__":
    sys.exit(main())
