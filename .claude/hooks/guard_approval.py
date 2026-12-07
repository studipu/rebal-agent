#!/usr/bin/env python3
"""PreToolUse hook: 에이전트가 승인 단계를 건드리지 못하게 막는다 (SPEC 9장, 이중 방어의 두 번째 층).

막는 것
- Bash: 승인 CLI의 approve / reject 실행, 파이썬에서 approval.decide 직접 호출,
        로컬 웹 화면의 결정 주소(/api/runs/<id>/decision) 호출,
        DB 의 결재 테이블 직접 수정, DB 초기화·삭제 (F1)
- Edit / Write / MultiEdit: approval.json, outbox/ 아래 파일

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

if tool == "Bash":
    cmd = inp.get("command", "")
    # rebal.approval(진입점) 과 rebal.core.approval(구현) 둘 다 막는다
    if re.search(r"rebal[./](core[./])?approval", cmd) and re.search(r"\b(approve|reject)\b", cmd):
        print("차단: 승인/반려는 사람만 할 수 있습니다. 담당자에게 승인 명령을 안내하세요.", file=sys.stderr)
        sys.exit(2)
    # 파이썬 코드로 승인 함수를 직접 부르는 우회
    if re.search(r"\bdecide\s*\(", cmd) and "approval" in cmd:
        print("차단: 승인/반려 함수는 사람만 호출할 수 있습니다.", file=sys.stderr)
        sys.exit(2)
    # 로컬 웹 화면(사람용)의 결재 주소를 에이전트가 호출하는 우회
    if "/decision" in cmd and re.search(r"curl|wget|http[sx]?\b|requests|urllib|127\.0\.0\.1|localhost", cmd):
        print("차단: 웹 화면의 결재는 사람만 할 수 있습니다. 담당자에게 화면에서 결재하도록 안내하세요.", file=sys.stderr)
        sys.exit(2)
    # F1부터 결재 상태는 DB 에 있다: DB 클라이언트로 결재 테이블을 직접 고치는 우회, DB 전체 삭제
    if re.search(r"sqlite3|psql|rebal\.db|create_engine|session_scope", cmd) and \
            re.search(r"approval", cmd, re.I) and re.search(r"\b(update|insert|delete|drop|truncate|save_approval)\b", cmd, re.I):
        print("차단: 결재 기록(DB)은 에이전트가 수정할 수 없습니다.", file=sys.stderr)
        sys.exit(2)
    if re.search(r"rebal[./]db\s+reset", cmd) or re.search(r"\brm\b[^|;&]*rebal\.db", cmd):
        print("차단: DB 초기화·삭제는 사람만 할 수 있습니다.", file=sys.stderr)
        sys.exit(2)
    if re.search(r"approval\.json", cmd) and re.search(r"(>|\bsed\s+-i\b|\btee\b|\bmv\b|\bcp\b|\brm\b)", cmd):
        print("차단: approval.json 은 에이전트가 수정할 수 없습니다.", file=sys.stderr)
        sys.exit(2)

if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
    path = inp.get("file_path", "") or inp.get("notebook_path", "")
    if path.endswith("approval.json") or "/outbox/" in path:
        print("차단: 승인 상태 파일과 outbox 는 에이전트가 수정할 수 없습니다.", file=sys.stderr)
        sys.exit(2)

sys.exit(0)
