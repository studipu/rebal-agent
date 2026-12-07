"""승인 게이트 (SPEC 9장). 공고의 "※ 외부로 나가는 단계는 담당자의 검토와 승인" 을 코드로 보장한다.

상태: pending_review → approved | rejected,  approved → invalidated (승인 후 파일이 바뀐 경우)

- 승인/반려는 사람만 한다: 이 모듈의 CLI로만 가능하고 MCP 도구에는 승인 기능이 없다.
  .claude/settings.json 과 PreToolUse hook 이 에이전트의 CLI 실행·approval.json 수정을 막는다.
- 승인 시점의 주문지·메일 파일 sha256 을 기록한다. 내보내기(export) 직전에 다시 계산해 다르면 거부한다.

사용법 (사람이 터미널에서):
    uv run python -m rebal.approval status  20261210_FUND-B_01
    uv run python -m rebal.approval approve 20261210_FUND-B_01 --by 홍길동 --comment "확인함"
    uv run python -m rebal.approval reject  20261210_FUND-B_01 --by 홍길동 --comment "수량 재확인"
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import audit, paths, runs

APPROVAL_FILE = "approval.json"
TRACKED = {"order_sheet": "order_sheet.xlsx", "email": "order_email.eml"}


class ApprovalError(RuntimeError):
    pass


def _path(run_id: str) -> Path:
    return runs.run_dir(run_id) / APPROVAL_FILE


def _hashes(run_id: str) -> dict:
    d = runs.run_dir(run_id)
    return {k: paths.sha256_file(d / f) for k, f in TRACKED.items() if (d / f).exists()}


def read(run_id: str) -> dict | None:
    p = _path(run_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _write(run_id: str, data: dict) -> None:
    _path(run_id).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_pending(run_id: str) -> dict:
    """초안이 만들어지면 검토 대기 상태로 둔다. 이미 승인된 run은 다시 초안을 만들 수 없다."""
    cur = read(run_id)
    if cur and cur["status"] == "approved":
        raise ApprovalError(f"{run_id}는 이미 승인됨. 수정하려면 새로 계산(compute_rebalance)할 것")
    data = {
        "run_id": run_id,
        "status": "pending_review",
        "files": _hashes(run_id),
        "reviewer": None,
        "decided_at": None,
        "comment": None,
        "history": (cur or {}).get("history", []) + [{"at": _now(), "event": "draft_created"}],
    }
    _write(run_id, data)
    return data


def decide(run_id: str, decision: str, by: str, comment: str = "") -> dict:
    if decision not in ("approve", "reject"):
        raise ApprovalError("decision은 approve 또는 reject")
    if not by.strip():
        raise ApprovalError("--by(승인자 이름)는 필수")
    data = read(run_id)
    if not data:
        raise ApprovalError(f"{run_id}: 승인 대상 초안이 없음")
    if data["status"] != "pending_review":
        raise ApprovalError(f"{run_id}: 현재 상태 {data['status']} 에서는 결정할 수 없음")
    current = _hashes(run_id)
    if current != data["files"]:
        data["status"] = "invalidated"
        data["history"].append({"at": _now(), "event": "invalidated", "reason": "검토 대기 중 파일 변경"})
        _write(run_id, data)
        raise ApprovalError(f"{run_id}: 초안 생성 후 파일이 바뀜. 다시 생성할 것")
    data.update(status="approved" if decision == "approve" else "rejected", reviewer=by,
                decided_at=_now(), comment=comment)
    data["history"].append({"at": data["decided_at"], "event": data["status"], "by": by, "comment": comment})
    _write(run_id, data)
    audit.log(runs.read_meta(run_id)["asof"], f"approval.{decision}", "human-cli",
              {"run_id": run_id, "by": by}, {"status": data["status"]})
    return data


def verify(run_id: str) -> dict:
    """승인 상태와 파일 해시 확인. 승인 후 파일이 바뀌었으면 invalidated로 바꾼다."""
    data = read(run_id)
    if not data:
        return {"ok": False, "status": "none", "reason": "초안 없음"}
    if data["status"] != "approved":
        return {"ok": False, "status": data["status"], "reason": f"승인되지 않음 (상태: {data['status']})"}
    if _hashes(run_id) != data["files"]:
        data["status"] = "invalidated"
        data["history"].append({"at": _now(), "event": "invalidated", "reason": "승인 후 파일 변경"})
        _write(run_id, data)
        return {"ok": False, "status": "invalidated", "reason": "승인 후 주문지 또는 메일이 바뀜"}
    return {"ok": True, "status": "approved", "reviewer": data["reviewer"], "decided_at": data["decided_at"]}


def export_approved(run_id: str) -> dict:
    """승인·해시 일치 시에만 메일을 outbox/ 로 복사한다 (실제 발송은 하지 않음)."""
    v = verify(run_id)
    if not v["ok"]:
        return {"exported": False, "refused": True, **v}
    src = runs.run_dir(run_id) / TRACKED["email"]
    dst_dir = paths.outbox_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{run_id}.eml"
    shutil.copyfile(src, dst)
    data = read(run_id)
    data["history"].append({"at": _now(), "event": "exported", "to": str(dst.relative_to(paths.root()))})
    _write(run_id, data)
    return {"exported": True, "path": str(dst), "reviewer": v["reviewer"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.approval", description="주문 초안 승인 (사람 전용)")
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
