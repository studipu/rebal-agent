"""Claude 없이 기능을 직접 돌려 보는 CLI.

기능 1 리밸런싱 (가상 데이터)
    uv run python -m rebal.cli run FUND-B          # 계산 → 한도 → 검증 → 주문지 → 메일 초안
    uv run python -m rebal.cli run all
    uv run python -m rebal.cli portfolio all

기능 2 공시 브리핑 (실제 DART, .env 에 DART_API_KEY 필요)
    uv run python -m rebal.cli brief [--date YYYY-MM-DD] [--lookback N]
    uv run python -m rebal.cli ingest [--days 7] [--end YYYY-MM-DD]   # 시장 전체 공시를 DB 에 저장
    uv run python -m rebal.cli documents                              # 펀드 종목 공시의 빠진 원문만 채우기
    uv run python -m rebal.cli summaries [--limit 50]                 # 빠진 요약만 만들기 (Claude API 비용이 듦)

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


def _ingest(argv: list[str], actor: str) -> int:
    import argparse
    from datetime import date

    from rebal.disclosure import service, store

    ap = argparse.ArgumentParser(prog="python -m rebal.cli ingest")
    ap.add_argument("--days", type=int, default=7, help="끝일 포함 며칠 (기본 7, 최대 90)")
    ap.add_argument("--end", default=None, help="끝일 YYYY-MM-DD (기본: 오늘, 한국 시간)")
    ap.add_argument("--sector-limit", type=int, default=store.SECTOR_LIMIT, help="이번에 업종을 채울 회사 수 상한")
    ap.add_argument("--no-history", action="store_true", help="펀드 보유 종목의 과거 1년 공시 목록을 받지 않는다")
    a = ap.parse_args(argv)
    if not 1 <= a.days <= 90:
        print("오류: --days 는 1~90")
        return 1
    end = date.fromisoformat(a.end) if a.end else service.today_kst()
    bgn, end = store.window(end, a.days)
    print(f"[공시 수집] {bgn} ~ {end} 시장 전체 (업종 조회는 최대 {a.sector_limit}곳) ...", flush=True)
    r = store.ingest(bgn, end, actor=actor, sector_limit=a.sector_limit, history=not a.no_history)
    print(f"  상태 {r['status']} · 받은 공시 {r['n_listed']}건 · 새로 저장 {r['n_new']}건 · "
          f"업종 채움 {r['n_sector_filled']}곳 (남은 회사 {r['n_sector_pending']}곳)")
    if r["n_history_companies"]:
        print(f"  펀드 종목 과거 1년 목록: {r['n_history_companies']}종목, 새로 저장 {r['n_history_new']}건")
    print(f"  펀드 종목 원문: 저장 {r['n_docs_saved']}건 (남은 공시 {r['n_docs_pending']}건)")
    print(f"  펀드 종목 요약: 만듦 {r['n_summaries_made']}건 (남은 공시 {r['n_summaries_pending']}건)")
    if r["error"]:
        print(f"  참고: {r['error']}")
    return 0 if r["status"] in ("ok", "partial") else 1


def _documents() -> int:
    from rebal.core.service_base import Refused
    from rebal.disclosure import service, store

    try:
        saved, pending, stop = store.fill_documents(service.live_client())
    except Refused as e:
        print(f"오류: {e}")
        return 1
    print(f"[공시 원문] 저장 {saved}건 · 남은 공시 {pending}건")
    if stop:
        print(f"  참고: {stop}")
    return 1 if stop else 0


def _summaries(argv: list[str]) -> int:
    import argparse

    from rebal.core import llm
    from rebal.disclosure import summary

    ap = argparse.ArgumentParser(prog="python -m rebal.cli summaries")
    ap.add_argument("--limit", type=int, default=summary.LIMIT, help="이번에 만들 요약 수 상한")
    a = ap.parse_args(argv)
    if a.limit < 1:
        print("오류: --limit 은 1 이상")
        return 1
    if not llm._has_credentials():
        print(f"오류: Claude 를 쓸 수 없음 ({llm.NOT_CONFIGURED})")
        return 1
    made, pending, stop = summary.fill_summaries(limit=a.limit)
    print(f"[공시 요약] 만듦 {made}건 · 남은 공시 {pending}건")
    if stop:
        print(f"  참고: {stop}")
    return 1 if stop else 0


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
    if argv and argv[0] == "ingest":
        return _ingest(argv[1:], "human-cli" if email else "script")
    if argv and argv[0] == "documents":
        return _documents()
    if argv and argv[0] == "summaries":
        return _summaries(argv[1:])
    if argv and argv[0] == "brief":
        from rebal.disclosure.cli import main as brief_main

        return brief_main(argv[1:])
    from rebal.rebalancing.cli import main as rebalancing_main

    return rebalancing_main(argv)


if __name__ == "__main__":
    sys.exit(main())
