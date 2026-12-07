#!/usr/bin/env python3
"""PreToolUse hook: 에이전트가 승인 단계를 건드리지 못하게 막는다 (SPEC 9장, 이중 방어의 두 번째 층).

막는 것
- Bash: 승인 CLI의 approve / reject 실행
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
    if re.search(r"approval\.json", cmd) and re.search(r"(>|\bsed\s+-i\b|\btee\b|\bmv\b|\bcp\b|\brm\b)", cmd):
        print("차단: approval.json 은 에이전트가 수정할 수 없습니다.", file=sys.stderr)
        sys.exit(2)

if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
    path = inp.get("file_path", "") or inp.get("notebook_path", "")
    if path.endswith("approval.json") or "/outbox/" in path:
        print("차단: 승인 상태 파일과 outbox 는 에이전트가 수정할 수 없습니다.", file=sys.stderr)
        sys.exit(2)

sys.exit(0)
