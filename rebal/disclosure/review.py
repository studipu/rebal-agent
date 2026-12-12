"""내부 검토는 공시별 기록이며, 문서 수정이나 매매·배포 승인이 아니다."""
from ..auth import policy, principal
from ..core import approval, runs
from ..core.service_base import audited
from ..db import repo
from . import dart


def items(run_id: str) -> list[dict]:
    meta = runs.read_meta(run_id)
    if meta.get("kind") != "disclosure":
        return []
    path = runs.run_dir(run_id) / "analysis.json"
    if not path.exists():
        return []
    analysis = runs.read_json(run_id, "analysis.json")
    fund = meta.get("fund_snapshot")
    holdings = {p["stock_code"]: p for p in fund["positions"]} if fund else {}
    # 기존 append-only 감사 기록을 검토 이력의 원본으로 사용한다. 과거 기록은 덮어쓰지 않는다.
    history = {}
    for event in repo.review_events(run_id):
        data = event["inputs"]
        history.setdefault(data["rcept_no"], []).append({"status": data["status"], "comment": data["comment"],
                                                       "by": event["user"], "at": event["ts"]})
    out = []
    for item in analysis.get("items", []):
        h = history.get(item["rcept_no"], [])
        out.append({"rcept_no": item["rcept_no"], "corp_name": item["corp_name"], "title": item["title"],
                    "rcept_dt": item["rcept_dt"], "url": dart.viewer_url(item["rcept_no"]),
                    "importance": item["importance"], "category_name": item["category_name"],
                    "classified_by": item["classified_by"], "corrected": bool(item.get("corrected")),
                    "holding": holdings.get(item.get("stock_code")),
                    "review": h[-1] if h else {"status": "unreviewed", "comment": "", "by": None, "at": None},
                    "history": h})
    return sorted(out, key=lambda x: ({"high": 0, "medium": 1, "low": 2}[x["importance"]],
                                      -(x["holding"] or {}).get("weight", 0), x["rcept_no"]))


@audited("review_disclosure", action="review:disclosure")
def record(run_id: str, *, rcept_no: str, status: str, comment: str) -> dict:
    p = principal.current()
    if p.is_service:
        raise policy.PermissionDenied("내부 검토는 사람이 기록해야 합니다.")
    if repo.run_status(run_id) in repo.ACTIVE_STATUSES:
        raise approval.ApprovalError("공시 수집과 분석이 끝난 뒤 검토해 주세요.")
    if status not in {"unreviewed", "reviewed", "follow_up"}:
        raise ValueError("알 수 없는 검토 상태입니다")
    if status == "follow_up" and not comment.strip():
        raise ValueError("추가 검토가 필요한 이유를 입력해 주세요")
    if not any(i["rcept_no"] == rcept_no for i in items(run_id)):
        raise ValueError("이 문서에 없는 공시입니다")
    return {"run_id": run_id, "status": status}
