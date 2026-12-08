"""Claude 없이 기능을 직접 돌려 보는 CLI.

기능 1 리밸런싱 (가상 데이터)
    uv run python -m rebal.cli run FUND-B          # 계산 → 한도 → 검증 → 주문지 → 메일 초안
    uv run python -m rebal.cli run all
    uv run python -m rebal.cli portfolio all

기능 2 공시 브리핑 (실제 DART, .env 에 DART_API_KEY 필요)
    uv run python -m rebal.cli brief [--date YYYY-MM-DD] [--lookback N]

실행 주체
- `--email <내 이메일>` 을 앞에 붙이면 (비밀번호는 실행 중에 물어봄) 그 사람으로 실행한다.
  실행 기록에 human-cli 로 남고, 4-eyes 상 그 사람은 이 초안을 결재할 수 없다.
      uv run python -m rebal.cli --email prep@example.com run FUND-B
- 없으면 "스크립트" 서비스 계정 (초안까지만, 결재 불가). 누가 시켰는지 기록이 없어 결재 화면에 경고가 뜬다.

F4: 실행 명령은 웹·에이전트와 같은 길이다 — 실행 요청(작업 큐) → 그 작업 하나를 같은 pipeline 으로
그 자리에서 처리 (rebal.jobs.inline). 웹 서버가 꺼져 있어도 끝난다.
"""

from __future__ import annotations

import getpass
import sys


def _take_email(argv: list[str]) -> str | None:
    if "--email" not in argv:
        return None
    i = argv.index("--email")
    if i + 1 >= len(argv):
        raise SystemExit("--email 뒤에 이메일을 적으세요")
    email = argv[i + 1]
    del argv[i:i + 2]
    return email


def main(argv=None) -> int:
    from rebal.auth import accounts
    from rebal.auth.principal import set_process_principal

    argv = list(sys.argv[1:] if argv is None else argv)
    email = _take_email(argv)
    if email:
        who = accounts.authenticate(email, getpass.getpass("비밀번호: "))
        if who is None:
            print("오류: 이메일 또는 비밀번호가 맞지 않습니다.", file=sys.stderr)
            return 1
        set_process_principal(who)
    else:
        # 계정 없이: "스크립트" 서비스 계정으로 일한다 (초안까지, 결재 불가)
        accounts.use_process_account("script")
    if argv and argv[0] == "brief":
        from rebal.disclosure.cli import main as brief_main

        return brief_main(argv[1:])
    from rebal.rebalancing.cli import main as rebalancing_main

    return rebalancing_main(argv)


if __name__ == "__main__":
    sys.exit(main())
