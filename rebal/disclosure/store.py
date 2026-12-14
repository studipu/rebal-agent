"""공시 저장 1단계: 매일 시장 전체 공시를 받아 DB 에 쌓고, 종목별로 최신순 조회한다.

수집 (ingest)
1. DART 공시 목록(list.json)을 회사 지정 없이 기간으로 받는다 (모든 쪽). 회사 지정 없는 조회는 DART 가 3개월까지만 받는다.
2. 회사 표(companies)에 없는 회사를 넣고, 공시 표(disclosures)에 새 접수번호만 넣는다 → 몇 번을 돌려도 같은 공시는 한 줄.
3. 업종을 아직 모르는 회사는 회사 개황(company.json)으로 업종 코드를 채운다. 한 번에 sector_limit 곳까지,
   상장사부터. 나머지는 다음 수집 때 이어서 (DART 하루 호출 한도를 한 번에 다 쓰지 않게).
4. 분류는 config/disclosure_rules.yaml 규칙으로 코드가 정한다. 규칙에 안 걸리면 "기타"(unclassified). LLM 은 쓰지 않는다.

수집 한 번마다 disclosure_ingests 에 기록(시작·끝·건수·오류)을 남긴다. 오류 글에서는 키를 가린다.
"""

from __future__ import annotations

import logging
import time as _time
from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy import and_, func, or_, select

from ..db.models import Company, Disclosure, DisclosureIngest
from ..db.session import session_scope
from . import classify, dart, sectors

log = logging.getLogger("rebal.disclosure")

MAX_PAGES = 200  # 한 번에 최대 2만 건 (일주일이 약 4천 건)
SECTOR_LIMIT = 2000
THROTTLE = 0.1  # 회사 개황 호출 사이 쉬는 시간(초). 짧은 시간에 너무 많이 부르면 DART 가 막을 수 있다
STOP_STATUSES = {"010", "011", "012", "020", "901"}  # 키·IP·하루 한도 문제: 더 불러도 같은 결과라 멈춘다


def _now() -> datetime:
    from ..jobs import queue

    return queue.to_db()  # 한국 시각 (컨테이너 시간대와 관계없이)


def _ymd(s: str) -> date:
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def list_all(client, bgn: date, end: date, max_pages: int | None = None) -> tuple[list[dict], bool]:
    """기간 안 시장 전체 공시 목록. 반환: (목록, 모든 쪽을 다 받았나)."""
    max_pages = max_pages or MAX_PAGES
    items: list[dict] = []
    page = 1
    while True:
        resp = client.get_json("list.json", {"bgn_de": bgn.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
                                             "page_no": page, "page_count": 100})
        items.extend(dart.check(resp, "list.json"))
        total = int(resp.get("total_page", 1) or 1)
        if page >= total:
            return items, True
        if page >= max_pages:
            return items, False
        page += 1


def _classified(it: dict, rules: dict, cats: dict) -> dict:
    title, corrected = classify.strip_title(it["report_nm"], rules)
    cat = classify.match_rule(title, rules)
    by = "rule" if cat else "unclassified"
    cat = cat or cats["other"]
    return {"title": title, "corrected": corrected, "category": cat["id"], "importance": cat["importance"],
            "classified_by": by}


def save(items: list[dict], now: datetime | None = None) -> int:
    """공시 목록을 저장한다. 새로 넣은 공시 수를 돌려준다 (이미 있는 접수번호는 건너뜀)."""
    if not items:
        return 0
    now = now or _now()
    rules = classify.load_rules()
    cats = classify.category_by_id(rules)
    uniq = {it["rcept_no"]: it for it in items}  # 수집 중 쪽이 밀려 같은 공시가 두 번 올 수 있다
    with session_scope() as s:
        have = set()
        keys = list(uniq)
        for i in range(0, len(keys), 500):
            have |= set(s.scalars(select(Disclosure.rcept_no).where(Disclosure.rcept_no.in_(keys[i:i + 500]))))
        corps = {it["corp_code"]: it for it in uniq.values()}
        known = {c.corp_code: c for c in s.scalars(select(Company).where(Company.corp_code.in_(list(corps))))}
        for code, it in corps.items():
            c = known.get(code)
            stock = (it.get("stock_code") or "").strip() or None
            if c is None:
                s.add(Company(corp_code=code, corp_name=it["corp_name"], stock_code=stock,
                              corp_cls=it.get("corp_cls") or None, updated_at=now))
            elif (c.corp_name, c.stock_code) != (it["corp_name"], stock):
                c.corp_name, c.stock_code, c.updated_at = it["corp_name"], stock, now
        s.flush()
        n = 0
        for no, it in uniq.items():
            if no in have:
                continue
            s.add(Disclosure(rcept_no=no, corp_code=it["corp_code"], corp_name=it["corp_name"],
                             stock_code=(it.get("stock_code") or "").strip() or None,
                             corp_cls=it.get("corp_cls") or None, report_nm=it["report_nm"],
                             rcept_dt=_ymd(it["rcept_dt"]), flr_nm=it.get("flr_nm") or None,
                             rm=(it.get("rm") or "").strip() or None, created_at=now,
                             **_classified(it, rules, cats)))
            n += 1
    return n


def fill_sectors(client, limit: int = SECTOR_LIMIT, throttle: float = THROTTLE,
                 sleep: Callable[[float], None] = _time.sleep) -> tuple[int, int, str | None]:
    """업종을 모르는 회사의 업종을 채운다. 반환: (채운 수, 아직 남은 수, 멈춘 이유)."""
    with session_scope() as s:
        todo = list(s.scalars(select(Company.corp_code).where(Company.info_fetched_at.is_(None))
                              .order_by(Company.stock_code.is_(None), Company.corp_code).limit(limit)))
    filled, stop, errors = 0, None, 0
    for i, code in enumerate(todo):
        if i and throttle:
            sleep(throttle)
        try:
            resp = client.get_json("company.json", {"corp_code": code})
        except Exception as e:  # noqa: BLE001 — 네트워크 오류 한 건으로 전체 수집을 버리지 않는다
            errors += 1
            if errors >= 5:
                stop = f"회사 개황 조회 오류가 이어져 멈춤: {type(e).__name__}"
                break
            continue
        status = str(resp.get("status", "900"))
        if status in STOP_STATUSES:
            stop = f"회사 개황 조회 중단: DART {status} ({dart.STATUS.get(status, '')})"
            break
        if status not in ("000", "013"):  # 점검 중(800) 등: 받은 것으로 표시하지 않고 다음 수집 때 다시 묻는다
            errors += 1
            if errors >= 5:
                stop = f"회사 개황 조회 오류가 이어져 멈춤: DART {status} ({dart.STATUS.get(status, '')})"
                break
            continue
        with session_scope() as s:
            c = s.get(Company, code)
            if status == "000":
                c.induty_code = (resp.get("induty_code") or "").strip() or None
                c.sector_code = sectors.sector_code(c.induty_code)
                c.corp_cls = resp.get("corp_cls") or c.corp_cls
            c.info_fetched_at = _now()  # 013(자료 없음)도 받은 것으로 표시 (매번 다시 부르지 않게)
        filled += 1
    with session_scope() as s:
        pending = s.scalar(select(func.count()).select_from(Company).where(Company.info_fetched_at.is_(None))) or 0
    return filled, pending, stop


def _start(actor: str, bgn: date, end: date) -> int:
    with session_scope() as s:
        rec = DisclosureIngest(actor=actor, bgn_de=bgn, end_de=end, status="running", started_at=_now())
        s.add(rec)
        s.flush()
        return rec.id


def _finish(ingest_id: int, **fields) -> None:
    with session_scope() as s:
        rec = s.get(DisclosureIngest, ingest_id)
        for k, v in fields.items():
            setattr(rec, k, v)
        rec.finished_at = _now()


def ingest(bgn: date, end: date, *, client=None, actor: str = "script", sector_limit: int = SECTOR_LIMIT,
           throttle: float = THROTTLE, sleep: Callable[[float], None] = _time.sleep) -> dict:
    """기간(bgn~end) 시장 전체 공시를 받아 저장한다. 실패해도 기록을 남기고 결과 dict 를 돌려준다."""
    from ..jobs.diagnosis import redact
    from .service import live_client

    if bgn > end:
        raise ValueError("시작일이 끝일보다 늦습니다")
    if (end - bgn).days > 89:
        raise ValueError("회사를 지정하지 않은 공시 조회는 3개월 이내만 됩니다")
    ingest_id = _start(actor, bgn, end)
    out = {"id": ingest_id, "bgn": bgn.isoformat(), "end": end.isoformat(), "status": "failed", "n_listed": 0,
           "n_new": 0, "n_sector_filled": 0, "n_sector_pending": 0, "error": None}
    try:
        client = client or live_client()
        items, complete = list_all(client, bgn, end)
        out["n_listed"], out["n_new"] = len(items), save(items)
        filled, pending, stop = fill_sectors(client, sector_limit, throttle, sleep)
        out.update(n_sector_filled=filled, n_sector_pending=pending)
        notes = []
        if not complete:
            notes.append(f"공시 목록이 {MAX_PAGES}쪽을 넘어 일부만 받음 — 기간을 나눠 다시 수집하세요")
        if stop:
            notes.append(stop)
        out["status"] = "partial" if notes else "ok"
        out["error"] = redact(" / ".join(notes)) if notes else None
    except Exception as e:  # noqa: BLE001 — 실패도 기록으로 남기고 호출한 쪽(예약·CLI)이 판단한다
        out["error"] = redact(f"{type(e).__name__}: {e}")[:1000]
        log.warning("공시 수집 실패 (%s~%s): %s", bgn, end, out["error"])
    _finish(ingest_id, status=out["status"], n_listed=out["n_listed"], n_new=out["n_new"],
            n_sector_filled=out["n_sector_filled"], n_sector_pending=out["n_sector_pending"], error=out["error"])
    from ..core import audit

    audit.log(end, "ingest_disclosures", actor, {"bgn": out["bgn"], "end": out["end"]},
              {k: out[k] for k in ("status", "n_listed", "n_new", "n_sector_filled", "n_sector_pending", "error")})
    return out


def window(today: date, days: int) -> tuple[date, date]:
    """오늘 포함 days 일 (예: days=3 → 그제~오늘)."""
    return today - timedelta(days=days - 1), today


def succeeded_since(start: datetime) -> bool:
    """start(한국 시각) 이후 시작해 성공(ok·partial)한 수집이 있나 (예약의 하루 두 번 확인용)."""
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(DisclosureIngest).where(
            DisclosureIngest.started_at >= start, DisclosureIngest.status.in_(("ok", "partial")))) > 0


# ---------------- 조회 ----------------

def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def last_ingest() -> dict | None:
    """가장 최근 수집 기록과 가장 최근에 성공(ok·partial)한 수집 기록."""
    with session_scope() as s:
        last = s.scalars(select(DisclosureIngest).order_by(DisclosureIngest.started_at.desc(),
                                                           DisclosureIngest.id.desc()).limit(1)).first()
        good = s.scalars(select(DisclosureIngest).where(DisclosureIngest.status.in_(("ok", "partial")))
                         .order_by(DisclosureIngest.finished_at.desc(), DisclosureIngest.id.desc()).limit(1)).first()
        total = s.scalar(select(func.count()).select_from(Disclosure)) or 0
        rng = s.execute(select(func.min(Disclosure.rcept_dt), func.max(Disclosure.rcept_dt))).one()

        def d(r: DisclosureIngest | None) -> dict | None:
            if r is None:
                return None
            return {"status": r.status, "actor": r.actor, "bgn": r.bgn_de.isoformat(), "end": r.end_de.isoformat(),
                    "n_listed": r.n_listed, "n_new": r.n_new, "n_sector_pending": r.n_sector_pending,
                    "error": r.error, "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at)}

        return {"last": d(last), "last_success": d(good), "n_stored": total,
                "stored_from": rng[0].isoformat() if rng[0] else None,
                "stored_to": rng[1].isoformat() if rng[1] else None}


def company_info(stock_codes: list[str]) -> dict[str, dict]:
    """종목코드별 회사·시장·업종 (저장된 공시에 나온 회사만)."""
    if not stock_codes:
        return {}
    with session_scope() as s:
        rows = s.scalars(select(Company).where(Company.stock_code.in_(stock_codes))).all()
        return {c.stock_code: {"corp_code": c.corp_code, "corp_name": c.corp_name, "market": sectors.market_name(c.corp_cls),
                               "sector_code": c.sector_code, "sector_name": sectors.sector_name(c.sector_code),
                               "induty_code": c.induty_code} for c in rows}


def for_stock(stock_code: str, limit: int = 50, before: str | None = None) -> dict:
    """한 종목의 공시, 최신순 (접수일 → 접수번호 내림차순). before: 앞 쪽의 마지막 접수번호 (다음 쪽)."""
    rules = classify.load_rules()
    names = {c["id"]: c["name"] for c in rules["categories"]}
    with session_scope() as s:
        q = select(Disclosure).where(Disclosure.stock_code == stock_code)
        if before:
            # 접수번호의 날짜와 접수일이 다른 공시가 있다 (실데이터 약 5%) → 정렬과 같은 (접수일, 접수번호)로 이어 받는다
            cur = s.get(Disclosure, before)
            if cur is None or cur.stock_code != stock_code:
                raise ValueError("before 는 이 종목의 저장된 접수번호여야 합니다")
            q = q.where(or_(Disclosure.rcept_dt < cur.rcept_dt,
                            and_(Disclosure.rcept_dt == cur.rcept_dt, Disclosure.rcept_no < before)))
        rows = s.scalars(q.order_by(Disclosure.rcept_dt.desc(), Disclosure.rcept_no.desc()).limit(limit + 1)).all()
        items = [{"rcept_no": r.rcept_no, "rcept_dt": r.rcept_dt.isoformat(), "corp_name": r.corp_name,
                  "title": r.title, "report_nm": r.report_nm, "corrected": r.corrected, "flr_nm": r.flr_nm,
                  "rm": r.rm, "category": r.category, "category_name": names.get(r.category, r.category),
                  "importance": r.importance, "classified_by": r.classified_by,
                  "url": dart.viewer_url(r.rcept_no)} for r in rows[:limit]]
    return {"stock_code": stock_code, "items": items,
            "next_before": items[-1]["rcept_no"] if len(rows) > limit else None}
