"""공시 모니터링 업무 기능 (SPEC 23장). MCP 서버와 CLI가 이 함수들을 부른다.

fetch_disclosures → analyze_disclosures → draft_briefing. 함수 사이에는 run_id만 오간다.
DART 원본 응답은 run 폴더 raw/ 에 저장해 네트워크 없이 다시 분석할 수 있다.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..core import approval, paths, runs
from ..core.service_base import Refused, audited
from ..db import repo
from . import briefing, classify, dart, extract

KST = ZoneInfo("Asia/Seoul")


def today_kst() -> date:
    return datetime.now(KST).date()


def _seen_path():
    """예전 저장 위치 (F1 이전). 남아 있으면 처음 읽을 때 DB 로 옮긴다."""
    return paths.root() / "state" / "dart_seen.json"


def _import_legacy_seen() -> None:
    f = _seen_path()
    if not f.exists():
        return
    data = json.loads(f.read_text(encoding="utf-8"))
    items = {no: None for no in data} if isinstance(data, list) else data
    have = repo.seen_items()
    repo.mark_seen({no: rid for no, rid in items.items() if no not in have})
    f.rename(f.with_suffix(".json.imported"))


def _read_seen() -> dict[str, str | None]:
    """{접수번호: 브리핑 run_id} (DB disclosure_seen). run_id 가 없으면 run 없이 본 것."""
    _import_legacy_seen()
    return repo.seen_items()


def load_seen() -> set[str]:
    """이미 브리핑에 올린 접수번호. 단, 사람이 **반려한** 브리핑의 공시는 다음 수집에 다시 올린다.

    기록은 초안을 만들 때 하고(승인 대기 중인 공시가 다음 날 브리핑에 중복되지 않게),
    판정은 수집할 때 그 run의 현재 승인 상태로 한다. core 승인 모듈은 공시 기능을 몰라도 된다.
    """
    seen, status = set(), {}
    for no, run_id in _read_seen().items():
        if run_id:
            if run_id not in status:
                a = approval.read(run_id)
                status[run_id] = a["status"] if a else None
            if status[run_id] == "rejected":
                continue
        seen.add(no)
    return seen


def mark_seen(rcept_nos, run_id: str | None = None) -> None:
    _import_legacy_seen()
    repo.mark_seen({no: run_id for no in rcept_nos})


def live_client():
    from . import e2e_fake

    if e2e_fake.requested():  # E2E 시험 전용 가짜 DART (조건이 안 맞으면 실제 DART 로 넘어가지 않고 거절)
        if not e2e_fake.active():
            raise Refused(e2e_fake.not_active_reason())
        return e2e_fake.FakeDartClient()
    key = dart.api_key()
    if not key:
        raise Refused("DART_API_KEY 가 없음. https://opendart.fss.or.kr 에서 키를 받아 .env 에 DART_API_KEY= 로 넣을 것",
                      cause="external_auth")
    return dart.DartClient(key)


def _save_raw(run_id: str, endpoint: str, corp_code: str, response: dict, seq: int = 1) -> None:
    d = runs.run_dir(run_id) / "raw"
    d.mkdir(exist_ok=True)
    name = f"{endpoint.split('.')[0]}_{corp_code}_{seq:02d}.json"
    (d / name).write_text(json.dumps({"endpoint": endpoint, "corp_code": corp_code, "response": response},
                                     ensure_ascii=False, indent=1), encoding="utf-8")


@audited("fetch_disclosures", action="run:disclosure")
def fetch_disclosures(date: str | None = None, lookback_days: int = 1, client=None, run_id: str | None = None) -> dict:
    """run_id: 워커가 실행할 때 API 가 미리 만들어 둔 run (없으면 새로 만든다)."""
    asof = paths.parse_asof(date) if date else today_kst()
    client = client or live_client()
    fund = runs.read_meta(run_id).get("fund_snapshot") if run_id else None
    wl = ([{"stock_code": p["stock_code"], "name": p["name"]} for p in fund["positions"]]
          if fund else paths.load_yaml("watchlist.yaml")["companies"])
    codes = dart.corp_codes(client)
    by_stock = dict(zip(codes["stock_code"], codes["corp_code"]))
    bgn, end = asof - timedelta(days=lookback_days), asof

    run_id, d = runs.create(asof, "BRIEF", "disclosure", {
        "range": f"{bgn.isoformat()} ~ {end.isoformat()}",
        "watchlist": wl,
        "watchlist_sha256": None if fund else paths.sha256_file(paths.config_dir() / "watchlist.yaml"),
        "fund_snapshot": fund,
        "rules_sha256": paths.sha256_file(paths.config_dir() / "disclosure_rules.yaml"),
        "steps": {"fetched": True},
    }, run_id=run_id)
    seen = set() if fund else load_seen()
    all_items, missing, per_company = [], [], {}
    for c in wl:
        corp_code = by_stock.get(str(c["stock_code"]).zfill(6))
        if not corp_code:
            missing.append(c["name"])
            continue
        items, raws = dart.list_disclosures(client, corp_code, bgn, end)
        for i, r in enumerate(raws, start=1):
            _save_raw(run_id, "list.json", corp_code, r, i)
        per_company[c["name"]] = len(items)
        all_items.extend(items)

    # 같은 공시가 두 번 오면 하나로, 이미 브리핑에 올린 공시는 제외
    uniq = {it["rcept_no"]: it for it in all_items}
    new = [it for no, it in sorted(uniq.items(), key=lambda kv: (kv[1]["rcept_dt"], kv[0])) if no not in seen]
    runs.write_json(run_id, "disclosures.json", {"all": list(uniq.values()), "new": new})
    runs.update_step(run_id, "fetched", {"n_all": len(uniq), "n_new": len(new), "missing": missing})
    return {"run_id": run_id, "range": f"{bgn.isoformat()} ~ {end.isoformat()}", "n_companies": len(wl),
            "per_company": per_company, "missing_companies": missing, "n_disclosures": len(uniq),
            "n_new": len(new), "next": "analyze_disclosures(run_id)"}


def _extract_client(run_id: str, endpoint: str, corp_code: str, fallback):
    """raw/ 에 저장된 응답이 있으면 그것으로(재현), 없으면 실제 호출."""
    f = runs.run_dir(run_id) / "raw" / f"{endpoint.split('.')[0]}_{corp_code}_01.json"
    if f.exists():
        rec = json.loads(f.read_text(encoding="utf-8"))
        return dart.FixtureClient({(endpoint, corp_code): rec["response"]}), True
    return fallback, False


@audited("analyze_disclosures", action="run:disclosure")
def analyze_disclosures(run_id: str, client=None, label_fn=None) -> dict:
    meta = runs.read_meta(run_id)
    if meta.get("kind") != "disclosure":
        raise Refused(f"{run_id}는 공시 run 이 아님")
    data = runs.read_json(run_id, "disclosures.json")
    # 분석에 실제로 쓴 규칙을 남긴다. 수집 후 규칙을 고쳐 재분석해도 어떤 규칙으로 나온 결과인지 알 수 있게.
    rules_file = paths.config_dir() / "disclosure_rules.yaml"
    rules_used = {"rules_sha256": paths.sha256_file(rules_file),
                  "rules_changed_since_fetch": paths.sha256_file(rules_file) != meta.get("rules_sha256")}
    (runs.run_dir(run_id) / "rules_used.yaml").write_bytes(rules_file.read_bytes())
    items, cmeta = classify.classify(data["new"], label_fn)
    rules = classify.category_by_id(classify.load_rules())

    live = client
    for it in items:
        endpoint = rules[it["category"]].get("extract")
        if it["importance"] != "high" or not endpoint:
            continue
        ep = f"{endpoint}.json"
        c, replay = _extract_client(run_id, ep, it["corp_code"], live)
        if c is None:
            try:
                live = c = live_client()
            except Refused as e:
                it["extract_note"] = f"수치 조회 생략: {e}"
                continue
        rows, raw = dart.major_report(c, ep, it["corp_code"], datetime.strptime(it["rcept_dt"], "%Y%m%d").date())
        if not replay:
            _save_raw(run_id, ep, it["corp_code"], raw)
        ex = extract.EXTRACTORS[endpoint](rows, it["rcept_no"])
        if ex is None:
            it["extract_note"] = "구조화 데이터에서 같은 접수번호를 찾지 못함 (정정 공시일 수 있음, 원문 확인)"
        it["extracted"] = ex

    def _jsonable(ex):
        if not ex:
            return ex
        return {**ex, "figures": [(k, (str(v) if v is not None else None)) for k, v in ex["figures"]]}

    stored = [{**it, "extracted": _jsonable(it.get("extracted"))} for it in items]
    counts = {lvl: sum(1 for i in items if i["importance"] == lvl) for lvl in ("high", "medium", "low")}
    analysis = {"meta": {"n_companies": len(meta["watchlist"]), "range": meta["range"], "classify": cmeta,
                         "fund_snapshot": meta.get("fund_snapshot"), **rules_used},
                "counts": counts, "items": stored}
    runs.write_json(run_id, "analysis.json", analysis)
    runs.update_step(run_id, "analyzed", {"counts": counts, **cmeta, **rules_used})
    important = [{"corp_name": i["corp_name"], "title": i["title"], "category": i["category_name"],
                  "rcept_no": i["rcept_no"], "url": dart.viewer_url(i["rcept_no"]),
                  "figures": {k.strip(): extract.fmt(extract.to_number(v)) for k, v in
                              (i["extracted"] or {}).get("figures", [])},
                  "note": i.get("extract_note")}
                 for i in stored if i["importance"] == "high"]
    return {"run_id": run_id, "counts": counts, "n_important": counts["high"], "classify": cmeta,
            "important": important, "next": "draft_briefing(run_id)"}


@audited("draft_briefing", action="run:disclosure")
def draft_briefing(run_id: str, llm_fn=None, *, defer_review: bool = True) -> dict:
    meta = runs.read_meta(run_id)
    if "analyzed" not in meta.get("steps", {}):
        raise Refused("분석 결과가 없음. analyze_disclosures(run_id)가 먼저 성공해야 함")
    cur = approval.read(run_id)
    if cur and cur["status"] == "approved":
        raise Refused("이미 승인된 브리핑은 다시 만들 수 없음")
    analysis = runs.read_json(run_id, "analysis.json")
    # 저장된 수치 문자열을 다시 Decimal 로
    for it in analysis["items"]:
        ex = it.get("extracted")
        if ex:
            ex["figures"] = [(k, extract.to_number(v)) for k, v in ex["figures"]]
            ex["text"] = [tuple(t) for t in ex["text"]]

    whys, metas = {}, {}
    for it in analysis["items"]:
        if it["importance"] == "high":
            whys[it["rcept_no"]], metas[it["rcept_no"]] = briefing.why_sentence(it, llm_fn)
    title, body = briefing.compose(meta["asof"], analysis, whys, run_id)
    d = runs.run_dir(run_id)
    (d / "briefing.md").write_text(body, encoding="utf-8")
    runs.register_artifact(run_id, "briefing.md")
    sources = [m["source"] for m in metas.values()]
    dmeta = {"items": metas, "n_llm": sources.count("llm"), "n_template": sources.count("template_fallback"),
             "rejections": sum(m["rejections"] for m in metas.values())}
    runs.write_json(run_id, "draft_meta.json", dmeta)
    appr = approval.create_pending(run_id, {"briefing": "briefing.md"}, export_file="briefing.md",
                                   defer_review=defer_review)
    if not meta.get("fund_snapshot"):
        mark_seen((i["rcept_no"] for i in analysis["items"]), run_id)
    next_action = ("웹에서 공시별 확인 완료 또는 추가 검토 필요를 기록하세요. 공식 배포 시에만 결재를 요청하세요."
                   if defer_review else "승인자가 웹 화면에서 결재하세요.")
    source = "llm" if sources and all(s == "llm" for s in sources) else (
        "template_fallback" if sources and not any(s == "llm" for s in sources) else ("mixed" if sources else "none"))
    runs.update_step(run_id, "briefing_draft", {"source": source, "rejections": dmeta["rejections"]})
    return {"run_id": run_id, "path": str(d / "briefing.md"), "title": title, "source": source,
            "rejections": dmeta["rejections"], "status": appr["status"],
            "next": next_action}


@audited("submit_briefing", action="run:disclosure")
def submit_briefing(run_id: str) -> dict:
    """작성자가 확인한 웹 초안을 결재 대기로 올린다 (승인은 하지 않는다)."""
    from ..auth import policy, principal

    p = principal.current()
    data = approval.read(run_id)
    if not data or runs.read_meta(run_id).get("kind") != "disclosure":
        raise approval.ApprovalError("제출할 공시 브리핑 초안이 없습니다.")
    requester = repo.get_user(data.get("requested_by_id")) if data.get("requested_by_id") else None
    scheduled = requester and requester["role"] == "scheduler" and not data.get("on_behalf_of_id")
    if p.is_service or (not scheduled and p.user_id not in {data.get("requested_by_id"), data.get("on_behalf_of_id")}):
        raise policy.PermissionDenied("브리핑을 요청한 작성자만 결재 대기에 올릴 수 있습니다.")
    if data["status"] == "pending_review":
        return {"run_id": run_id, "status": "pending_review"}
    if data["status"] != "draft" or repo.run_status(run_id) != "draft":
        raise approval.ApprovalError("생성이 완료된 초안만 제출할 수 있습니다.")
    actual = {k: paths.sha256_file(runs.run_dir(run_id) / name)
              for k, name in data["file_names"].items() if (runs.run_dir(run_id) / name).exists()}
    if actual != data["files"] or len(actual) != len(data["file_names"]):
        raise approval.ApprovalError("초안 파일이 변경되거나 없습니다. 다시 생성해 확인하세요.")
    event = {"at": datetime.now().isoformat(timespec="seconds"), "event": "submitted",
             "by": p.name, "by_id": p.user_id, "channel": "web"}
    if not repo.submit_draft(run_id, data["files"], event):
        latest = approval.read(run_id)
        if not latest or latest["status"] != "pending_review":
            raise approval.ApprovalError("초안 상태가 바뀌었습니다. 새로 고쳐 확인하세요.")
    return {"run_id": run_id, "status": "pending_review"}
