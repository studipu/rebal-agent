"""공시 저장 1단계: 매일 시장 전체 공시를 받아 DB 에 쌓고, 종목별로 최신순 조회한다.

수집 (ingest)
1. DART 공시 목록(list.json)을 회사 지정 없이 기간으로 받는다 (모든 쪽). 회사 지정 없는 조회는 DART 가 3개월까지만 받는다.
2. 회사 표(companies)에 없는 회사를 넣고, 공시 표(disclosures)에 새 접수번호만 넣는다 → 몇 번을 돌려도 같은 공시는 한 줄.
3. 업종을 아직 모르는 회사는 회사 개황(company.json)으로 업종 코드를 채운다. 한 번에 sector_limit 곳까지,
   상장사부터. 나머지는 다음 수집 때 이어서 (DART 하루 호출 한도를 한 번에 다 쓰지 않게).
4. 분류는 config/disclosure_rules.yaml 규칙으로 코드가 정한다. 규칙에 안 걸리면 "기타"(unclassified). 분류에는 LLM 을 쓰지 않는다.
5. 펀드 보유 종목(config/disclosure_funds.yaml)의 공시는 원문(document.xml)도 받아 저장한다 (2단계, disclosure_documents).
6. 그 원문을 Claude 로 요약하고 문장마다 근거를 확인해 저장한다 (3단계, summary.py). 키가 없으면 건너뛴다.

수집 한 번마다 disclosure_ingests 에 기록(시작·끝·건수·오류)을 남긴다. 오류 글에서는 키를 가린다.
"""

from __future__ import annotations

import hashlib
import logging
import time as _time
from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy import and_, false, func, or_, select, true

from ..db.models import Company, Disclosure, DisclosureDocument, DisclosureIngest, DisclosureSummary
from ..db.session import session_scope
from . import changes, classify, context, corrections, dart, document, portfolios, sectors, summary

log = logging.getLogger("rebal.disclosure")

MAX_PAGES = 200  # 한 번에 최대 2만 건 (일주일이 약 4천 건)
SECTOR_LIMIT = 2000
DOCUMENT_LIMIT = 200  # 한 번에 받을 원문 수
RECENT_DAYS = 30  # 원문·요약은 저장된 가장 최근 접수일에서 이만큼 안의 공시만 (과거 1년 이력은 목록만)
HISTORY_DAYS = 365  # 펀드 보유 종목의 과거 공시 목록을 이만큼 받아 둔다 (변경·후속·새 사건 판단의 맥락)
UNAVAILABLE_RETRY_DAYS = 7  # 원문 파일이 늦게 올라올 수 있어, 접수 뒤 이만큼은 다시 물어본다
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


def fund_stock_codes() -> list[str]:
    return sorted({p["stock_code"] for f in portfolios.list_funds() for p in f["positions"]})


def recent_cutoff(s) -> date | None:
    """원문·요약을 만들 공시의 가장 이른 접수일. 벽시계가 아니라 저장된 자료 기준 (시험·재현이 날짜에 묶이지 않게)."""
    latest = s.scalar(select(func.max(Disclosure.rcept_dt)))
    return latest - timedelta(days=RECENT_DAYS) if latest else None


def _corp_code_map(client, codes: list[str]) -> dict[str, str]:
    """종목코드 → DART 고유번호. 저장된 회사 표에서 먼저 찾고, 없으면 DART 고유번호 파일(주 1회 갱신 캐시)."""
    with session_scope() as s:
        found = {c.stock_code: c.corp_code for c in s.scalars(select(Company).where(Company.stock_code.in_(codes)))}
    missing = [c for c in codes if c not in found]
    if missing:
        table = dart.corp_codes(client)
        found.update({r.stock_code: r.corp_code for r in table.itertuples() if r.stock_code in missing})
    return found


def fill_history(client, days: int = HISTORY_DAYS, today: date | None = None) -> tuple[int, int, str | None]:
    """펀드 보유 종목마다 과거 days 일의 공시 목록을 한 번 받아 둔다 (목록만, 원문·요약은 하지 않음).
    이미 받은 종목은 건너뛴다. 반환: (받은 종목 수, 새로 저장한 공시 수, 멈춘 이유)."""
    today = today or _now().date()
    since = today - timedelta(days=days)
    codes = fund_stock_codes()
    with session_scope() as s:
        done = {c.stock_code for c in s.scalars(select(Company).where(
            Company.stock_code.in_(codes), Company.history_since.is_not(None), Company.history_since <= since))}
    todo = [c for c in codes if c not in done]
    if not todo:
        return 0, 0, None
    corp = _corp_code_map(client, todo)
    filled = new = 0
    for code in todo:
        if code not in corp:
            log.warning("과거 공시: 종목코드 %s 의 DART 고유번호를 찾지 못함", code)
            continue
        try:
            items, _ = dart.list_disclosures(client, corp[code], since, today, max_pages=100)
        except dart.DartError as e:
            return filled, new, f"과거 공시 목록 받기 중단: DART {e.status} ({dart.STATUS.get(e.status, '')})"
        new += save(items)
        with session_scope() as s:
            c = s.get(Company, corp[code])
            if c is not None:  # 1년 동안 공시가 한 건도 없으면 회사 행이 없다 → 다음에 다시
                c.history_since = since
        filled += 1
    return filled, new, None


def _document_todo(limit: int | None = None, ask_again: bool = True) -> list[tuple[str, bool]]:
    """원문이 필요한 펀드 종목 공시, 최근 것부터: [(접수번호, 보관한 원본으로 다시 해석만 하면 되나)].

    ask_again: "DART 에 원문 파일 없음"이었던 최근 공시도 다시 물어볼 대상으로 넣는다."""
    doc = DisclosureDocument
    again = _now().date() - timedelta(days=UNAVAILABLE_RETRY_DAYS)
    with session_scope() as s:
        cutoff = recent_cutoff(s)
        q = (select(Disclosure.rcept_no, and_(doc.raw_sha256.is_not(None)))
             .outerjoin(doc, doc.rcept_no == Disclosure.rcept_no)
             .where(Disclosure.stock_code.in_(fund_stock_codes()))
             .where(Disclosure.rcept_dt >= cutoff if cutoff else true())
             .where(or_(doc.rcept_no.is_(None),
                        and_(doc.status != "unavailable", doc.parser_version < document.PARSER_VERSION),
                        and_(true() if ask_again else false(), doc.status == "unavailable", Disclosure.rcept_dt >= again)))
             .order_by(Disclosure.rcept_dt.desc(), Disclosure.rcept_no.desc()))
        return [(no, bool(raw)) for no, raw in s.execute(q.limit(limit) if limit else q)]


def _save_document(no: str, raw: bytes | None) -> None:
    """원본을 해석해 저장한다. raw 가 None 이면 DART 에 원문 파일이 없는 공시."""
    f = {"status": "unavailable", "blocks": [], "n_blocks": 0, "n_chars": 0, "error": None, "raw_zip": raw,
         "raw_sha256": hashlib.sha256(raw).hexdigest() if raw else None,
         "parser_version": document.PARSER_VERSION, "fetched_at": _now()}
    if raw:
        try:
            blocks = document.parse_zip(raw, no)
            f.update(status="ok", blocks=blocks, n_blocks=len(blocks), n_chars=document.n_chars(blocks))
        except Exception as e:  # noqa: BLE001 — 원문 하나를 못 읽어도 나머지는 계속. 원본은 남겨 나중에 다시 해석
            f.update(status="failed", error=f"{type(e).__name__}: {e}"[:300])
            log.warning("공시 원문 해석 실패 %s: %s", no, f["error"])
    with session_scope() as s:
        s.merge(DisclosureDocument(rcept_no=no, **f))


def fill_documents(client, limit: int = DOCUMENT_LIMIT, throttle: float = THROTTLE,
                   sleep: Callable[[float], None] = _time.sleep) -> tuple[int, int, str | None]:
    """펀드 종목 공시의 원문을 받아 저장한다. 반환: (저장한 수, 아직 남은 수, 멈춘 이유)."""
    saved, stop, errors, called = 0, None, 0, False
    for no, has_raw in _document_todo(limit):
        if has_raw:  # 해석 방법만 바뀜: DART 를 다시 부르지 않는다
            with session_scope() as s:
                raw = s.get(DisclosureDocument, no).raw_zip
        else:
            if called and throttle:
                sleep(throttle)
            called = True
            try:
                raw = client.get_zip("document.xml", {"rcept_no": no})
            except Exception as e:  # noqa: BLE001 — 한 건의 오류로 나머지를 버리지 않는다
                status = e.status if isinstance(e, dart.DartError) else None
                if status in STOP_STATUSES:
                    stop = f"공시 원문 받기 중단: DART {status} ({dart.STATUS.get(status, '')})"
                    break
                if status not in ("013", "014"):  # 일시 오류: 기록하지 않고 다음 수집 때 다시
                    errors += 1
                    if errors >= 5:
                        stop = f"공시 원문 받기 오류가 이어져 멈춤: {status or type(e).__name__}"
                        break
                    continue
                raw = None
        _save_document(no, raw)
        saved += raw is not None
    return saved, len(_document_todo(ask_again=False)), stop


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
           throttle: float = THROTTLE, sleep: Callable[[float], None] = _time.sleep, llm_fn=None,
           history: bool = False) -> dict:
    """기간(bgn~end) 시장 전체 공시를 받아 저장한다. 실패해도 기록을 남기고 결과 dict 를 돌려준다.
    llm_fn: 요약에 쓸 함수 (기본 Claude API. 시험은 가짜를 넣는다).
    history: 펀드 보유 종목 중 과거 1년 목록이 없는 종목은 받아 둔다 (예약·터미널 수집은 켬)."""
    from ..jobs.diagnosis import redact
    from .service import live_client

    if bgn > end:
        raise ValueError("시작일이 끝일보다 늦습니다")
    if (end - bgn).days > 89:
        raise ValueError("회사를 지정하지 않은 공시 조회는 3개월 이내만 됩니다")
    ingest_id = _start(actor, bgn, end)
    out = {"id": ingest_id, "bgn": bgn.isoformat(), "end": end.isoformat(), "status": "failed", "n_listed": 0,
           "n_new": 0, "n_sector_filled": 0, "n_sector_pending": 0, "n_docs_saved": 0, "n_docs_pending": 0,
           "n_summaries_made": 0, "n_summaries_pending": 0, "n_history_companies": 0, "n_history_new": 0, "error": None}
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
        if history:
            try:
                out["n_history_companies"], out["n_history_new"], hist_stop = fill_history(client)
            except Exception as e:  # noqa: BLE001 — 과거 이력은 맥락용이라 실패해도 오늘 수집은 살린다
                hist_stop = f"과거 공시 목록 실패: {type(e).__name__}"
            if hist_stop:
                notes.append(hist_stop)
        out["n_docs_saved"], out["n_docs_pending"], doc_stop = fill_documents(client, throttle=throttle, sleep=sleep)
        if doc_stop:
            notes.append(doc_stop)
        out["n_summaries_made"], out["n_summaries_pending"], sum_stop = summary.fill_summaries(llm_fn)
        if sum_stop:
            notes.append(sum_stop)
        out["status"] = "partial" if notes else "ok"
        out["error"] = redact(" / ".join(notes)) if notes else None
    except Exception as e:  # noqa: BLE001 — 실패도 기록으로 남기고 호출한 쪽(예약·CLI)이 판단한다
        out["error"] = redact(f"{type(e).__name__}: {e}")[:1000]
        log.warning("공시 수집 실패 (%s~%s): %s", bgn, end, out["error"])
    _finish(ingest_id, status=out["status"], n_listed=out["n_listed"], n_new=out["n_new"],
            n_sector_filled=out["n_sector_filled"], n_sector_pending=out["n_sector_pending"],
            n_docs_saved=out["n_docs_saved"], n_docs_pending=out["n_docs_pending"],
            n_summaries_made=out["n_summaries_made"], n_summaries_pending=out["n_summaries_pending"], error=out["error"])
    from ..core import audit

    audit.log(end, "ingest_disclosures", actor, {"bgn": out["bgn"], "end": out["end"]},
              {k: out[k] for k in ("status", "n_listed", "n_new", "n_sector_filled", "n_sector_pending", "n_docs_saved",
                                   "n_docs_pending", "n_summaries_made", "n_summaries_pending", "n_history_companies",
                                   "n_history_new", "error")})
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
                    "n_docs_saved": r.n_docs_saved, "n_docs_pending": r.n_docs_pending,
                    "n_summaries_made": r.n_summaries_made, "n_summaries_pending": r.n_summaries_pending,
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


def _category_names() -> dict[str, str]:
    return {c["id"]: c["name"] for c in classify.load_rules()["categories"]}


def _item(r: Disclosure, names: dict[str, str], document_status: str | None, n_chars: int | None,
          sm: DisclosureSummary | None, links: tuple[dict, dict] = ({}, {})) -> dict:
    return {"rcept_no": r.rcept_no, "rcept_dt": r.rcept_dt.isoformat(), "corp_name": r.corp_name,
            "title": r.title, "report_nm": r.report_nm, "corrected": r.corrected, "flr_nm": r.flr_nm,
            "rm": r.rm, "category": r.category, "category_name": names.get(r.category, r.category),
            "importance": r.importance, "classified_by": r.classified_by,
            "url": dart.viewer_url(r.rcept_no), "document_status": document_status,
            "summary_status": summary.status_of(r.category, document_status, n_chars, sm),
            "summary_head": sm.sentences[0]["text"] if sm and sm.sentences else None,
            "correction_of": links[0].get(r.rcept_no), "corrected_by": links[1].get(r.rcept_no, [])}


def for_stock(stock_code: str, limit: int = 50, before: str | None = None) -> dict:
    """한 종목의 공시, 최신순 (접수일 → 접수번호 내림차순). before: 앞 쪽의 마지막 접수번호 (다음 쪽)."""
    names = _category_names()
    doc = DisclosureDocument
    with session_scope() as s:
        q = (select(Disclosure, doc.status, doc.n_chars, doc.raw_sha256, doc.parser_version, DisclosureSummary)
             .outerjoin(doc, doc.rcept_no == Disclosure.rcept_no)
             .outerjoin(DisclosureSummary, DisclosureSummary.rcept_no == Disclosure.rcept_no)
             .where(Disclosure.stock_code == stock_code))
        if before:
            # 접수번호의 날짜와 접수일이 다른 공시가 있다 (실데이터 약 5%) → 정렬과 같은 (접수일, 접수번호)로 이어 받는다
            cur = s.get(Disclosure, before)
            if cur is None or cur.stock_code != stock_code:
                raise ValueError("before 는 이 종목의 저장된 접수번호여야 합니다")
            q = q.where(or_(Disclosure.rcept_dt < cur.rcept_dt,
                            and_(Disclosure.rcept_dt == cur.rcept_dt, Disclosure.rcept_no < before)))
        rows = s.execute(q.order_by(Disclosure.rcept_dt.desc(), Disclosure.rcept_no.desc()).limit(limit + 1)).all()
        links = corrections.links(s, stock_code)
        items = [_item(r, names, st, n, summary.valid(sm, sha, pv), links) for r, st, n, sha, pv, sm in rows[:limit]]
    return {"stock_code": stock_code, "items": items,
            "next_before": items[-1]["rcept_no"] if len(rows) > limit else None}


def document_page(rcept_no: str, offset: int = 0, limit: int = 200) -> dict:
    """공시 하나와 원문 조각 일부 (긴 정기보고서는 조각이 수천 개라 나눠 준다). 없는 공시면 FileNotFoundError."""
    with session_scope() as s:
        r = s.get(Disclosure, rcept_no)
        if r is None:
            raise FileNotFoundError(f"저장된 공시가 없습니다: {rcept_no}")
        d = s.get(DisclosureDocument, rcept_no)
        ok = d is not None and d.status == "ok"
        sm = summary.valid(s.get(DisclosureSummary, rcept_no), d.raw_sha256, d.parser_version) if ok else None
        links = corrections.links(s, r.stock_code)
        item = _item(r, _category_names(), d.status if d else None, d.n_chars if d else None, sm, links)
        ctx = context.context(s, r, item["correction_of"])
        ctx["correction_diff"] = changes.correction_diff(d.blocks) if ok and r.corrected and offset == 0 else None
        return {"disclosure": item, "context": ctx,
                "stock_code": r.stock_code,
                "summary": summary.view(sm, d.blocks) if sm and sm.status == "ok" else None,
                "document": {"n_blocks": d.n_blocks, "n_chars": d.n_chars, "sha256": d.raw_sha256,
                             "fetched_at": _iso(d.fetched_at)} if ok else None,
                "blocks": d.blocks[offset:offset + limit] if ok else [],
                "next_offset": offset + limit if ok and offset + limit < d.n_blocks else None}
