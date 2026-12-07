"""승인 게이트 — 공통 (SPEC 9장). "외부로 나가는 단계는 담당자의 검토와 승인"을 코드로 보장한다.

상태: pending_review → approved | rejected,  approved → invalidated (승인 후 파일이 바뀐 경우)

- 승인/반려는 사람만 한다: CLI로만 가능하고 MCP 도구에는 승인 기능이 없다.
  .claude/settings.json 과 PreToolUse hook 이 에이전트의 CLI 실행·DB 직접 수정을 막는다.
  (F2 에서 서버의 역할 권한으로 바뀐다: docs/fullstack_design.md 4장)
- 결재 상태는 DB(approvals, approval_events)에 저장한다. 예전에는 run 폴더의 approval.json.
- 초안을 만들 때 검토 대상 파일을 등록하고, 결정·내보내기 직전에 sha256 을 다시 계산해 다르면 거부한다.
- 어떤 기능의 초안이든(주문 메일, 공시 브리핑 …) 같은 게이트를 지난다.

사용법 (사람이 터미널에서):
    uv run python -m rebal.approval status  <run_id>
    uv run python -m rebal.approval approve <run_id> --by 홍길동 --comment "확인함"
    uv run python -m rebal.approval reject  <run_id> --by 홍길동 --comment "재확인"
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime

from ..db import repo
from . import audit, paths, runs


class ApprovalError(RuntimeError):
    pass


def _hashes(run_id: str, names: dict[str, str]) -> dict:
    d = runs.run_dir(run_id)
    return {k: paths.sha256_file(d / f) for k, f in names.items() if (d / f).exists()}


def read(run_id: str) -> dict | None:
    """결재 상태 (DB approvals + approval_events). 예전 approval.json 과 같은 모양의 dict."""
    runs.run_dir(run_id)  # 형식 검사
    return repo.get_approval(run_id)


def _write(run_id: str, data: dict) -> None:
    repo.save_approval({**data, "run_id": run_id})


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_pending(run_id: str, files: dict[str, str], export_file: str) -> dict:
    """초안이 만들어지면 검토 대기로 둔다.

    files: 검토 대상 {이름: run 폴더 안 파일명}. 이 파일들의 해시를 고정한다.
    export_file: 승인 후 outbox/ 로 내보낼 파일명 (files 안에 있어야 함).
    """
    if export_file not in files.values():
        raise ApprovalError("export_file 은 검토 대상 파일 중 하나여야 함")
    cur = read(run_id)
    if cur and cur["status"] == "approved":
        raise ApprovalError(f"{run_id}는 이미 승인됨. 수정하려면 새 run 을 만들 것")
    data = {
        "run_id": run_id,
        "status": "pending_review",
        "file_names": files,
        "export_file": export_file,
        "files": _hashes(run_id, files),
        "reviewer": None,
        "decided_at": None,
        "comment": None,
        "history": (cur or {}).get("history", []) + [{"at": _now(), "event": "draft_created"}],
    }
    _write(run_id, data)
    return data


def decide(run_id: str, decision: str, by: str, comment: str = "", channel: str = "cli") -> dict:
    """사람의 결정. channel: cli(터미널) / web(로컬 웹 화면). 로그 actor 가 human-<channel> 로 남는다."""
    if decision not in ("approve", "reject"):
        raise ApprovalError("decision은 approve 또는 reject")
    if not by.strip():
        raise ApprovalError("--by(승인자 이름)는 필수")
    data = read(run_id)
    if not data:
        raise ApprovalError(f"{run_id}: 승인 대상 초안이 없음")
    if data["status"] != "pending_review":
        raise ApprovalError(f"{run_id}: 현재 상태 {data['status']} 에서는 결정할 수 없음")
    if _hashes(run_id, data["file_names"]) != data["files"]:
        data["status"] = "invalidated"
        data["history"].append({"at": _now(), "event": "invalidated", "reason": "검토 대기 중 파일 변경"})
        _write(run_id, data)
        raise ApprovalError(f"{run_id}: 초안 생성 후 파일이 바뀜. 다시 생성할 것")
    data.update(status="approved" if decision == "approve" else "rejected", reviewer=by,
                decided_at=_now(), comment=comment)
    data["history"].append({"at": data["decided_at"], "event": data["status"], "by": by, "comment": comment,
                            "channel": channel})
    _write(run_id, data)
    audit.log(runs.asof_of(run_id), f"approval.{decision}", f"human-{channel}",
              {"run_id": run_id, "by": by}, {"status": data["status"]})
    return data


def verify(run_id: str) -> dict:
    """승인 상태와 파일 해시 확인. 승인 후 파일이 바뀌었으면 invalidated로 바꾼다."""
    data = read(run_id)
    if not data:
        return {"ok": False, "status": "none", "reason": "초안 없음"}
    if data["status"] != "approved":
        return {"ok": False, "status": data["status"], "reason": f"승인되지 않음 (상태: {data['status']})"}
    if _hashes(run_id, data["file_names"]) != data["files"]:
        data["status"] = "invalidated"
        data["history"].append({"at": _now(), "event": "invalidated", "reason": "승인 후 파일 변경"})
        _write(run_id, data)
        return {"ok": False, "status": "invalidated", "reason": "승인 후 검토 대상 파일이 바뀜"}
    return {"ok": True, "status": "approved", "reviewer": data["reviewer"], "decided_at": data["decided_at"]}


def export_approved(run_id: str) -> dict:
    """승인·해시 일치 시에만 내보낼 파일을 outbox/ 로 복사한다 (실제 발송은 하지 않음)."""
    v = verify(run_id)
    if not v["ok"]:
        return {"exported": False, "refused": True, **v}
    data = read(run_id)
    src = runs.run_dir(run_id) / data["export_file"]
    dst_dir = paths.outbox_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{run_id}{src.suffix}"
    shutil.copyfile(src, dst)
    data["history"].append({"at": _now(), "event": "exported", "to": dst.name})
    _write(run_id, data)
    return {"exported": True, "path": str(dst), "reviewer": v["reviewer"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.approval", description="초안 승인 (사람 전용)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    s.add_argument("run_id")
    for name in ("approve", "reject"):
        c = sub.add_parser(name)
        c.add_argument("run_id")
        c.add_argument("--by", required=True, help="승인자 이름")
        c.add_argument("--comment", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            data = read(a.run_id)
            print(json.dumps({"approval": data, "verify": verify(a.run_id) if data else None},
                             ensure_ascii=False, indent=2))
        else:
            data = decide(a.run_id, a.cmd, a.by, a.comment)
            print(f"{a.run_id}: {data['status']} (by {data['reviewer']})")
    except (ApprovalError, FileNotFoundError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
