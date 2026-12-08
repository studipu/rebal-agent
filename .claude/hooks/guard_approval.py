#!/usr/bin/env python3
"""PreToolUse hook: 에이전트가 승인 단계를 건드리지 못하게 막는다 (SPEC 9장, 이중 방어의 두 번째 층).

F2 부터 진짜 방어는 서버 권한이다 (서비스 계정에는 결재 권한이 없고, 4-eyes 를 서버가 검사).
이 hook 은 "에이전트가 권한 자체를 손에 넣는 길"을 미리 막는 보조 장치다.

막는 것
- Bash: 승인 CLI의 approve / reject 실행 (--email·--by 어떤 형식이든), 파이썬에서 approval.decide 직접 호출,
        로컬 웹 화면의 결정 주소(/api/runs/<id>/decision) 호출, (F3) 새 API 결재 주소(/api/v1/runs/<id>/approval) 호출,
        DB 의 결재·사용자·토큰 테이블 직접 수정, DB 초기화·삭제 (F1)
        (F2) 계정·토큰 관리 명령: python -m rebal.auth create-user / set-password / deactivate-user / create-token / seed-demo
             / revoke-token,
             같은 일을 하는 파이썬 함수 직접 호출 (create_user, set_password, issue_token, seed_demo, update_user …)
             → 에이전트가 승인자 계정을 새로 만들거나, 비밀번호를 바꾸거나, 남의 토큰을 폐기하는 우회
        (F2) 시연 계정 비밀번호 파일(demo_credentials)을 언급하는 모든 명령 → 승인자 비밀번호를 읽어 로그인하는 우회
- Edit / Write / MultiEdit: approval.json, outbox/ 아래 파일, demo_credentials 파일
- Read / Grep: demo_credentials 파일 (settings.json 의 matcher 에 Read|Grep 이 있어야 이 검사가 실행된다)

허용하는 것: python -m rebal.auth users / tokens (조회만), python -m rebal.approval status

한계: 문자열 검사라서 스크립트 파일 안에 숨기거나 와일드카드(state/*.txt)로 읽으면 못 막는다.
같은 컴퓨터·같은 OS 사용자로 도는 에이전트를 완전히 막는 것은 F4/F6(서버 분리 + 토큰만 가진 에이전트)의 몫이다.

종료 코드 2 = 도구 실행 차단, stderr 메시지가 에이전트에게 전달된다.
"""

import json
import re
import sys

try:
    event = json.load(sys.stdin)
except json.JSONDecodeError:
    sys.exit(0)

tool = event.get("tool_name", "")
inp = event.get("tool_input", {}) or {}

CREDENTIALS = re.compile(r"demo[_-]?credentials", re.I)
AUTH_ADMIN_CMDS = r"\b(create-user|set-password|deactivate-user|create-token|seed-demo|revoke-token)\b"
AUTH_ADMIN_FUNCS = (r"\b(create_user|set_password|deactivate_user|issue_token|issue_token_with_id|create_token"
                    r"|seed_demo|update_user"
                    r"|revoke_token|revoke_user_sessions)\s*\(")


def block(msg: str) -> None:
    print(msg, file=sys.stderr)
    sys.exit(2)


if tool == "Bash":
    cmd = inp.get("command", "")
    # rebal.approval(진입점) 과 rebal.core.approval(구현) 둘 다 막는다.
    # 인자 형식(--email, 예전 --by)과 상관없이 approve/reject 단어로 판단한다
    if re.search(r"rebal[./](core[./])?approval", cmd) and re.search(r"\b(approve|reject)\b", cmd):
        block("차단: 승인/반려는 사람만 할 수 있습니다. 담당자에게 승인 명령을 안내하세요.")
    # 파이썬 코드로 승인 함수를 직접 부르는 우회
    if re.search(r"\bdecide\s*\(", cmd) and "approval" in cmd:
        block("차단: 승인/반려 함수는 사람만 호출할 수 있습니다.")
    # 로컬 웹 화면(사람용)의 결재 주소를 에이전트가 호출하는 우회
    # F3: 새 API 의 결재 주소 /api/v1/runs/<id>/approval 도 같은 이유로 막는다.
    # "/approval" 만 보면 rebal/core/approval.py 같은 파일 경로도 걸리므로 "/runs/<무엇>/approval" 모양만 본다
    http_client = re.search(r"curl|wget|http[sx]?\b|requests|urllib|127\.0\.0\.1|localhost", cmd)
    if http_client and ("/decision" in cmd or re.search(r"/runs/[^/\s'\"]+/approval\b", cmd)):
        block("차단: 웹 화면의 결재는 사람만 할 수 있습니다. 담당자에게 화면에서 결재하도록 안내하세요.")
    # F1부터 결재 상태는 DB 에 있다: DB 클라이언트로 결재 테이블을 직접 고치는 우회.
    # F3: 작업(jobs: 누가 요청했나)·실행 기록(audit_events: 누가 손댔나)도 4-eyes 의 근거라 같이 막는다.
    # F2: 사용자(역할)·세션·토큰 테이블도 같은 이유로 막는다 (내 역할을 approver 로 바꾸는 우회)
    if re.search(r"sqlite3|psql|rebal\.db|create_engine|session_scope", cmd) and \
            re.search(r"approval|\busers\b|user_sessions|api_tokens|audit_events|\bjobs\b", cmd, re.I) and \
            re.search(r"\b(update|insert|delete|drop|truncate|save_approval)\b", cmd, re.I):
        block("차단: 결재·계정 기록(DB)은 에이전트가 수정할 수 없습니다.")
    if re.search(r"rebal[./]db\s+reset", cmd) or re.search(r"\brm\b[^|;&]*rebal\.db", cmd):
        block("차단: DB 초기화·삭제는 사람만 할 수 있습니다.")
    if re.search(r"approval\.json", cmd) and re.search(r"(>|\bsed\s+-i\b|\btee\b|\bmv\b|\bcp\b|\brm\b)", cmd):
        block("차단: approval.json 은 에이전트가 수정할 수 없습니다.")
    # F2: 계정·토큰 관리 명령 (조회용 users / tokens 는 허용).
    # 파이썬을 실행하는 명령에서만 본다: grep 으로 코드를 찾아보는 개발 작업까지 막지 않으려고
    runs_python = re.search(r"python|uv\s+run|-m\s", cmd)
    if runs_python and re.search(r"rebal[./]auth", cmd) and re.search(AUTH_ADMIN_CMDS, cmd):
        block("차단: 계정·토큰 관리는 사람(관리자)만 합니다. 필요한 명령을 담당자에게 안내하세요.")
    if runs_python and re.search(r"rebal|accounts|repo", cmd) and re.search(AUTH_ADMIN_FUNCS, cmd):
        block("차단: 계정·비밀번호·토큰을 바꾸는 함수는 에이전트가 호출할 수 없습니다.")
    # F2: 시연 계정 비밀번호 파일 (읽기·복사·검색 모두)
    if CREDENTIALS.search(cmd):
        block("차단: 시연 계정 비밀번호 파일은 사람만 봅니다.")

if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
    path = inp.get("file_path", "") or inp.get("notebook_path", "")
    if path.endswith("approval.json") or "/outbox/" in path:
        block("차단: 승인 상태 파일과 outbox 는 에이전트가 수정할 수 없습니다.")
    if CREDENTIALS.search(path):
        block("차단: 시연 계정 비밀번호 파일은 사람만 다룹니다.")

if tool in ("Read", "Grep", "Glob"):
    target = " ".join(str(inp.get(k, "")) for k in ("file_path", "path", "glob", "pattern"))
    if CREDENTIALS.search(target):
        block("차단: 시연 계정 비밀번호 파일은 사람만 봅니다.")

sys.exit(0)
