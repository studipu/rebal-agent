"""사용자·토큰 관리 명령 (사람이 터미널에서. 에이전트는 hook 으로 막혀 있다).

    uv run python -m rebal.auth create-user --email a@b.c --name 이름 --role approver   (비밀번호를 물어봄)
    uv run python -m rebal.auth set-password --email a@b.c        (그 사람의 로그인 세션은 모두 끊긴다)
    uv run python -m rebal.auth deactivate-user --email a@b.c     계정 정지: 로그인·세션·그 사람이 책임자인 토큰이 멈춤
    uv run python -m rebal.auth users
    uv run python -m rebal.auth seed-demo          시연용 가상 계정 5개. 비밀번호는 state/demo_credentials.txt 에만
    uv run python -m rebal.auth create-token --service agent --owner a@b.c --name "Claude Code"
                                                   --owner(책임자) 는 필수. 그 사람은 이 토큰이 만든 초안을 결재할 수 없다
                                                   토큰 원문은 이때 한 번만 화면에 나온다 → .env 의 REBAL_AGENT_TOKEN 에
    uv run python -m rebal.auth tokens
    uv run python -m rebal.auth revoke-token <id>

역할: viewer(열람) / preparer(작성) / approver(승인) / admin(관리)
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sys

from ..core import paths
from ..db import repo
from . import accounts
from .policy import HUMAN_ROLES, ROLE_LABEL

# 시연용 가상 인물 (실제 사람 아님)
DEMO_USERS = [
    ("junbi@demo.local", "김준비", "preparer"),
    ("seungin@demo.local", "이승인", "approver"),
    ("geomto@demo.local", "박검토", "approver"),
    ("yeollam@demo.local", "최열람", "viewer"),
    ("admin@demo.local", "정관리", "admin"),
]


def _ask_password() -> str:
    pw = getpass.getpass("비밀번호 (10자 이상): ")
    if pw != getpass.getpass("한 번 더: "):
        raise accounts.AccountError("두 비밀번호가 다릅니다")
    return pw


def seed_demo() -> str:
    """가상 계정을 만들고 무작위 비밀번호를 state/demo_credentials.txt (이 컴퓨터에만, 권한 600) 에 적는다."""
    lines = ["# 시연용 가상 계정 (로컬 전용, git 에 올라가지 않음). 실제 사람이 아님.", ""]
    made = 0
    for email, name, role in DEMO_USERS:
        if repo.get_user_by_email(email):
            continue
        pw = secrets.token_urlsafe(12)
        accounts.create_user(email, name, role, pw)
        lines.append(f"{ROLE_LABEL[role]}\t{name}\t{email}\t{pw}")
        made += 1
    f = paths.root() / "state" / "demo_credentials.txt"
    if made:
        f.parent.mkdir(parents=True, exist_ok=True)
        old = f.read_text(encoding="utf-8").splitlines()[2:] if f.exists() else []
        f.write_text("\n".join(lines[:2] + old + lines[2:]) + "\n", encoding="utf-8")
        os.chmod(f, 0o600)
    return f"가상 계정 {made}개 생성. 비밀번호: {f}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.auth", description="사용자·토큰 관리 (사람 전용)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--role", required=True, choices=HUMAN_ROLES)
    sp = sub.add_parser("set-password")
    sp.add_argument("--email", required=True)
    du = sub.add_parser("deactivate-user")
    du.add_argument("--email", required=True)
    sub.add_parser("users")
    sub.add_parser("seed-demo")
    t = sub.add_parser("create-token")
    t.add_argument("--service", default="agent", choices=list(accounts.SYSTEM_ACCOUNTS))
    t.add_argument("--owner", required=True,
                   help="이 토큰으로 일을 시키는 책임자(사람) 이메일. 그 사람은 이 토큰이 만든 초안을 결재할 수 없다")
    t.add_argument("--name", required=True)
    sub.add_parser("tokens")
    r = sub.add_parser("revoke-token")
    r.add_argument("id", type=int)
    a = ap.parse_args(argv)

    try:
        if a.cmd == "create-user":
            u = accounts.create_user(a.email, a.name, a.role, _ask_password())
            print(f"생성: {u['name']} <{u['email']}> {ROLE_LABEL[u['role']]}")
        elif a.cmd == "set-password":
            accounts.set_password(a.email, _ask_password())
            print("비밀번호를 바꿨습니다. 이 계정의 로그인 세션은 모두 끊었습니다.")
        elif a.cmd == "deactivate-user":
            u = accounts.deactivate_user(a.email)
            print(f"정지: {u['name']} <{u['email']}>. 로그인 세션을 끊었고, 이 사람이 책임자인 토큰도 더는 쓸 수 없습니다.")
        elif a.cmd == "users":
            rows = [{k: u[k] for k in ("id", "email", "name", "role", "is_service", "active")} for u in repo.list_users()]
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        elif a.cmd == "seed-demo":
            print(seed_demo())
        elif a.cmd == "create-token":
            raw = accounts.issue_token(a.service, a.owner, a.name)
            print("토큰 (지금 한 번만 보입니다. .env 의 REBAL_AGENT_TOKEN 에 넣으세요):")
            print(raw)
        elif a.cmd == "tokens":
            print(json.dumps(repo.list_tokens(), ensure_ascii=False, indent=2))
        elif a.cmd == "revoke-token":
            print("폐기했습니다." if accounts.revoke_token(a.id) else "없는 토큰입니다.")
    except accounts.AccountError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
