"""승인 게이트 — 공통 (SPEC 9장). "외부로 나가는 단계는 담당자의 검토와 승인"을 코드로 보장한다.

상태: pending_review → approved | rejected,  approved → invalidated (승인 후 파일이 바뀐 경우)

- 승인/반려는 **로그인한 승인자**만 한다 (F2). 규칙은 auth.policy.decide_check 한곳에 있다:
  서비스 계정(에이전트·스크립트) 금지, 승인 권한(approver) 필요, 초안을 요청한 사람은 결재 불가(4-eyes).
  MCP 도구에는 승인 기능이 없고, hook 은 보조 방어로 남아 있다.
- 결재 상태는 DB(approvals, approval_events)에 저장한다. 예전에는 run 폴더의 approval.json.
- 초안을 만들 때 검토 대상 파일을 등록하고, 결정·내보내기 직전에 sha256 을 다시 계산해 다르면 거부한다.
- 어떤 기능의 초안이든(주문 메일, 공시 브리핑 …) 같은 게이트를 지난다.

사용법 (사람이 터미널에서):
    uv run python -m rebal.approval status  <run_id>
    uv run python -m rebal.approval approve <run_id> --email 승인자@회사 --comment "확인함"   (비밀번호를 물어봄)
    uv run python -m rebal.approval reject  <run_id> --email 승인자@회사 --comment "재확인"
"""

from __future__ import annotations

import argparse
import getpass
import json
import shutil
import sys
from datetime import datetime

from ..auth import policy, principal
from ..auth.principal import Principal
from ..db import repo
from . import audit, paths, runs


class ApprovalError(RuntimeError):
    pass


def _hashes(run_id: str, names: dict[str, str]) -> dict:
    d = runs.run_dir(run_id)
    return {k: paths.sha256_file(d / f) for k, f in names.items() if (d / f).exists()}


# 문서를 바꾸지 않는 도구: 이 도구만 부른 사람은 "작성·수정 참여자"로 세지 않는다.
# 여기에 없는 도구는 참여로 센다 (모르는 도구는 결재를 더 막는 쪽으로 — 안전한 방향).
# service_base.TOOL_ACTIONS 에서 run 이 아닌 도구와 같아야 한다 (테스트가 확인).
NOT_EDITING = {"review_disclosure", "read_portfolio", "get_run_status", "get_audit_log", "export_approved"}
# @audited 도구가 아닌 기록 중 문서를 바꾸지 않는 것. rerun_run: 원 run 은 그대로 두고 새 run 을 만든다 (기록만 원 run 에)
NOT_EDITING_RECORDS = {"rerun_run"}


def read(run_id: str) -> dict | None:
    """결재 상태 (DB approvals + approval_events). 예전 approval.json 과 같은 모양의 dict.

    participant_ids: 이 run 의 작성·수정에 참여한 사람들 (4-eyes 판단용, policy.decide_check 가 쓴다).
    unattributed_service: 책임자 없는 서비스 계정(토큰 없는 에이전트·스크립트)이 손댄 적이 있으면 True.
        그 일을 시킨 사람을 몰라 4-eyes 를 확인할 수 없다는 뜻 → 화면 경고용 (결재를 막지는 않음).
    """
    runs.run_dir(run_id)  # 형식 검사
    data = repo.get_approval(run_id)
    if data is not None:
        data["participant_ids"] = repo.run_participants(run_id, NOT_EDITING | NOT_EDITING_RECORDS)
        data["unattributed_service"] = repo.has_unattributed_service_call(run_id, NOT_EDITING | NOT_EDITING_RECORDS)
    return data


def _write(run_id: str, data: dict) -> None:
    repo.save_approval({**data, "run_id": run_id})


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_pending(run_id: str, files: dict[str, str], export_file: str, *, defer_review: bool = False) -> dict:
    """초안이 만들어지면 검토 대기로 둔다.

    files: 검토 대상 {이름: run 폴더 안 파일명}. 이 파일들의 해시를 고정한다.
    export_file: 승인 후 outbox/ 로 내보낼 파일명 (files 안에 있어야 함).
    """
    if export_file not in files.values():
        raise ApprovalError("export_file 은 검토 대상 파일 중 하나여야 함")
    cur = read(run_id)
    if cur and cur["status"] == "approved":
        raise ApprovalError(f"{run_id}는 이미 승인됨. 수정하려면 새 run 을 만들 것")
    p = principal.current()
    # 처음 결재를 요청한 주체를 지우지 않는다. 다시 만들어도(반려 후 재작성 등) 첫 요청자는 그대로 두고,
    # 그 사이에 손댄 모든 사람은 실행 기록에서 따로 모은다 (read 의 participant_ids).
    if cur and (cur.get("requested_by_id") or cur.get("on_behalf_of_id")):
        requested_by_id, on_behalf_of_id = cur.get("requested_by_id"), cur.get("on_behalf_of_id")
    else:
        requested_by_id, on_behalf_of_id = (p.user_id, p.on_behalf_of_id) if p else (None, None)
    data = {
        "requested_by_id": requested_by_id,
        "on_behalf_of_id": on_behalf_of_id,
        "decided_by_id": None,
        "run_id": run_id,
        "status": "draft" if defer_review else "pending_review",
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


def decide(run_id: str, decision: str, by: Principal, comment: str = "", channel: str = "cli") -> dict:
    """로그인한 사람의 결정. channel: cli(터미널) / web(웹 화면). 로그 actor 가 human-<channel> 로 남는다.

    누가 결정할 수 있는지는 policy.decide_check 가 정한다: 서비스 계정 금지, 승인 권한, 4-eyes.
    거절도 실행 기록에 남긴다 (누가 무엇을 시도했는지가 감사 대상이라서).
    """
    if decision not in ("approve", "reject"):
        raise ApprovalError("decision은 approve 또는 reject")
    data = read(run_id)
    if not data:
        raise ApprovalError(f"{run_id}: 승인 대상 초안이 없음")
    denied = policy.decide_check(by, data)
    if denied:
        kind, reason = denied
        with principal.acting_as(by):
            audit.log(runs.asof_of(run_id), f"approval.{decision}", _actor(by, channel),
                      {"run_id": run_id}, {"refused": True, "reason": reason})
        raise (policy.FourEyesViolation if kind == "four_eyes" else policy.PermissionDenied)(reason)
    if data["status"] != "pending_review":
        raise ApprovalError(f"{run_id}: 현재 상태 {data['status']} 에서는 결정할 수 없음")
    if _hashes(run_id, data["file_names"]) != data["files"]:
        data["status"] = "invalidated"
        data["history"].append({"at": _now(), "event": "invalidated", "reason": "검토 대기 중 파일 변경"})
        _write(run_id, data)
        raise ApprovalError(f"{run_id}: 초안 생성 후 파일이 바뀜. 다시 생성할 것")
    fields = {"status": "approved" if decision == "approve" else "rejected", "reviewer": by.name,
              "decided_by_id": by.user_id, "decided_at": _now(), "comment": comment}
    event = {"at": fields["decided_at"], "event": fields["status"], "by": by.name, "by_id": by.user_id,
             "comment": comment, "channel": channel}
    # 위에서 읽은 뒤 그 사이에 다른 승인자가 먼저 결정했을 수 있다 → "아직 대기 중일 때만" 저장 (repo.decide_approval)
    if not repo.decide_approval(run_id, fields, event):
        raise ApprovalError(f"{run_id}: 그 사이 다른 사람이 먼저 결정했습니다. 새로 고쳐 확인하세요")
    data.update(fields)
    data["history"].append(event)
    with principal.acting_as(by):
        audit.log(runs.asof_of(run_id), f"approval.{decision}", _actor(by, channel),
                  {"run_id": run_id, "by": by.name}, {"status": data["status"]})
    return data


def _actor(p: Principal, channel: str) -> str:
    return f"human-{channel}" if not p.is_service else p.actor_kind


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
        c.add_argument("--email", required=True, help="승인자 계정 이메일 (비밀번호는 실행 중에 물어봄)")
        c.add_argument("--comment", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            data = read(a.run_id)
            print(json.dumps({"approval": data, "verify": verify(a.run_id) if data else None},
                             ensure_ascii=False, indent=2))
        else:
            from ..auth import accounts

            who = accounts.authenticate(a.email, getpass.getpass("비밀번호: "))
            if who is None:
                print("오류: 이메일 또는 비밀번호가 맞지 않습니다.", file=sys.stderr)
                return 1
            data = decide(a.run_id, a.cmd, who, a.comment)
            print(f"{a.run_id}: {data['status']} (by {data['reviewer']})")
    except (ApprovalError, policy.PermissionDenied, policy.FourEyesViolation, FileNotFoundError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
