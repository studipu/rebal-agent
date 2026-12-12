"""기능 2: 공시 모니터링 (SPEC 28장).

DART 응답은 개발 가이드의 필드 표대로 만든 가짜 응답(fixture)이다. 회사·수치는 모두 가상이다.
"""

import io
import json
import zipfile
from decimal import Decimal

import pytest
import yaml

from rebal.core import approval, paths, runs, tools
from rebal.disclosure import classify, dart, extract, service

D = "20261207"
E1, E2, E3, E4, E5 = (f"{D}0001{i:02d}" for i in range(1, 6))
OLD = "20261204000999"


def corp_zip() -> bytes:
    xml = """<?xml version="1.0" encoding="UTF-8"?><result>
    <list><corp_code>00100001</corp_code><corp_name>테스트전자</corp_name><corp_eng_name>T</corp_eng_name><stock_code>111110</stock_code><modify_date>20261201</modify_date></list>
    <list><corp_code>00200002</corp_code><corp_name>테스트바이오</corp_name><corp_eng_name>B</corp_eng_name><stock_code>222220</stock_code><modify_date>20261201</modify_date></list>
    <list><corp_code>00300003</corp_code><corp_name>비상장회사</corp_name><corp_eng_name>N</corp_eng_name><stock_code> </stock_code><modify_date>20261201</modify_date></list>
    </result>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", xml)
    return buf.getvalue()


def disc(corp_code, corp_name, stock, rcept_no, title):
    return {"corp_cls": "Y", "corp_name": corp_name, "corp_code": corp_code, "stock_code": stock,
            "report_nm": title, "rcept_no": rcept_no, "flr_nm": corp_name, "rcept_dt": rcept_no[:8], "rm": "유"}


def list_resp(items, page=1, total_page=1):
    return {"status": "000", "message": "정상", "page_no": page, "page_count": 100,
            "total_count": len(items), "total_page": total_page, "list": items}


PIIC = {"status": "000", "message": "정상", "list": [{
    "rcept_no": E1, "corp_cls": "Y", "corp_code": "00100001", "corp_name": "테스트전자",
    "nstk_ostk_cnt": "2,000,000", "nstk_estk_cnt": "-", "fv_ps": "500",
    "bfic_tisstk_ostk": "10,000,000", "bfic_tisstk_estk": "-",
    "fdpp_fclt": "20,000,000,000", "fdpp_bsninh": "-", "fdpp_op": "30,000,000,000", "fdpp_dtrp": "-",
    "fdpp_ocsa": "-", "fdpp_etc": "-", "ic_mthn": "주주배정후 실권주 일반공모", "ssl_at": "미해당"}]}

CVBD = {"status": "000", "message": "정상", "list": [{
    "rcept_no": E4, "corp_cls": "K", "corp_code": "00200002", "corp_name": "테스트바이오",
    "bd_fta": "15,000,000,000", "cv_prc": "25,000", "cvisstk_cnt": "600,000", "cvisstk_tisstk_vs": "4.80",
    "bd_intr_ex": "0.0", "bd_intr_sf": "2.0", "bd_mtd": "2029년 12월 10일"}]}


def fixture_client():
    return dart.FixtureClient(
        responses={
            ("list.json", "00100001"): list_resp([
                disc("00100001", "테스트전자", "111110", E1, "유상증자결정"),
                disc("00100001", "테스트전자", "111110", E2, "임원ㆍ주요주주특정증권등소유상황보고서"),
                disc("00100001", "테스트전자", "111110", E3, "[기재정정]단일판매ㆍ공급계약체결"),
                disc("00100001", "테스트전자", "111110", OLD, "유상증자결정"),  # 이미 본 공시
            ]),
            ("list.json", "00200002"): [  # 두 페이지
                list_resp([disc("00200002", "테스트바이오", "222220", E4, "전환사채권발행결정")], 1, 2),
                list_resp([disc("00200002", "테스트바이오", "222220", E5, "임상시험계획승인신청")], 2, 2),
            ],
            ("piicDecsn.json", "00100001"): PIIC,
            ("cvbdIsDecsn.json", "00200002"): CVBD,
        },
        zips={"corpCode.xml": corp_zip()},
    )


def fake_label(category):
    def fn(system, user):
        titles = json.loads(user.split("공시 제목:\n", 1)[1])
        return {"labels": [{"rcept_no": t["rcept_no"], "category": category} for t in titles]}, {"status": "ok"}
    return fn


@pytest.fixture
def dhome(home):
    (paths.config_dir() / "watchlist.yaml").write_text(yaml.safe_dump({"companies": [
        {"stock_code": "111110", "name": "테스트전자"}, {"stock_code": "222220", "name": "테스트바이오"},
        {"stock_code": "999990", "name": "없는회사"}]}, allow_unicode=True), encoding="utf-8")
    service.mark_seen([OLD])
    return home


def run_all(label=fake_label("other"), llm_fn=None):
    c = fixture_client()
    f = service.fetch_disclosures(date="2026-12-07", client=c)
    a = service.analyze_disclosures(f["run_id"], client=c, label_fn=label)
    b = service.draft_briefing(f["run_id"], llm_fn=llm_fn)
    return f, a, b, c


# ---------- DART 클라이언트 ----------

def test_status_codes():
    assert dart.check({"status": "013", "message": "없음"}, "list.json") == []
    with pytest.raises(dart.DartError, match="020"):
        dart.check({"status": "020", "message": "요청 제한"}, "list.json")
    with pytest.raises(dart.DartError, match="010"):
        dart.check({"status": "010", "message": "키"}, "list.json")


def test_corp_codes_listed_only():
    df = dart.parse_corp_codes(corp_zip())
    assert list(df["corp_name"]) == ["테스트전자", "테스트바이오"]


def test_missing_key_is_refused(dhome, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    r = service.fetch_disclosures(date="2026-12-07")
    assert r["refused"] and "DART_API_KEY" in r["reason"]


# ---------- 수집 ----------

def test_fetch_pages_dedup_and_missing(dhome):
    f = service.fetch_disclosures(date="2026-12-07", client=fixture_client())
    assert f["per_company"] == {"테스트전자": 4, "테스트바이오": 2}  # 두 번째 페이지까지 읽음
    assert f["missing_companies"] == ["없는회사"]
    assert f["n_disclosures"] == 6 and f["n_new"] == 5  # OLD 는 이미 본 공시라 제외
    raw = sorted(p.name for p in (runs.run_dir(f["run_id"]) / "raw").iterdir())
    assert raw == ["list_00100001_01.json", "list_00200002_01.json", "list_00200002_02.json"]


# ---------- 분류 ----------

def test_classification(dhome):
    items = [disc("1", "A", "1", E1, "유상증자결정"), disc("1", "A", "1", E3, "[기재정정]단일판매ㆍ공급계약체결"),
             disc("1", "A", "1", E2, "임원ㆍ주요주주특정증권등소유상황보고서"),
             disc("1", "A", "1", E5, "임상시험계획승인신청")]
    out, meta = classify.classify(items, fake_label("supply_contract"))
    by = {o["rcept_no"]: o for o in out}
    assert (by[E1]["category"], by[E1]["importance"], by[E1]["classified_by"]) == ("rights_offering", "high", "rule")
    assert by[E3]["corrected"] and by[E3]["title"] == "단일판매ㆍ공급계약체결" and by[E3]["importance"] == "medium"
    assert by[E2]["importance"] == "low"
    assert (by[E5]["category"], by[E5]["classified_by"]) == ("supply_contract", "llm")  # 미분류만 LLM
    assert meta == {"n_rule": 3, "n_llm": 1, "n_unclassified": 0, "llm_status": "ok"}


def test_llm_label_outside_categories_becomes_other(dhome):
    out, _ = classify.classify([disc("1", "A", "1", E5, "임상시험계획승인신청")], fake_label("buy_now"))
    assert out[0]["category"] == "other" and out[0]["importance"] == "low"


def test_llm_cannot_raise_importance(dhome):
    """LLM이 고른 범주의 중요도는 규칙 파일이 정한다."""
    out, _ = classify.classify([disc("1", "A", "1", E5, "임상시험계획승인신청")], fake_label("litigation"))
    assert out[0]["importance"] == "high" and out[0]["classified_by"] == "llm"


def test_llm_unavailable_marks_unclassified(dhome):
    out, meta = classify.classify([disc("1", "A", "1", E5, "제목")], lambda s, u: (None, {"status": "no_credentials"}))
    assert out[0]["classified_by"] == "unclassified" and meta["n_unclassified"] == 1


@pytest.mark.parametrize("title, cat, imp", [
    # 2026-12-07 실제 DART 첫 실행에서 나온 제목 형식 (회사명 없이 양식명만)
    ("[기재정정]유상증자결정(종속회사의주요경영사항)              ", "subsidiary_event", "medium"),  # 모회사 희석 아님
    ("생산중단", "production_halt", "high"),
    ("조회공시요구(풍문또는보도)", "inquiry", "high"),
    ("조회공시요구(풍문또는보도)에대한답변(부인)", "inquiry", "high"),
    ("[기재정정]증권신고서(합병)", "merger_split", "high"),
    ("최대주주등소유주식변동신고서", "holder_change", "medium"),  # '최대주주변경'과 다름
    ("신규시설투자등(자율공시)", "facility_investment", "medium"),
    ("대표이사(대표집행임원)변경(안내공시)", "ceo_change", "medium"),
    ("대규모기업집단현황공시[분기별공시(대표회사용)]", "group_disclosure", "low"),
    ("영업(잠정)실적(공정공시)              ", "earnings", "high"),
])
def test_real_title_formats(dhome, title, cat, imp):
    out, meta = classify.classify([disc("1", "A", "1", E1, title)], fake_label("other"))
    assert (out[0]["category"], out[0]["importance"], out[0]["classified_by"]) == (cat, imp, "rule")


def test_unclassified_listed_not_buried(dhome):
    """규칙·LLM 모두 실패한 공시는 '그 외' 건수에 묻히지 않고 제목이 보인다."""
    from rebal.disclosure import briefing
    items, _ = classify.classify([disc("1", "테스트전자", "1", E1, "처음보는양식"),
                                  disc("1", "테스트전자", "1", E2, "임원ㆍ주요주주특정증권등소유상황보고서")],
                                 lambda s, u: (None, {"status": "api_error"}))
    analysis = {"items": items, "meta": {"n_companies": 1, "range": "x",
                                         "classify": {"n_rule": 1, "n_llm": 0, "n_unclassified": 1}}}
    _, body = briefing.compose("2026-12-07", analysis, {}, "R")
    assert "## 미분류" in body and "처음보는양식" in body and "- 1건 (임원" in body


# ---------- 수치 ----------

def test_rights_offering_dilution_by_hand():
    ex = extract.rights_offering(PIIC["list"], E1)
    f = dict(ex["figures"])
    assert f["희석률(%)"] == Decimal("20.00")  # 2,000,000 / 10,000,000
    assert f["조달 자금 합계(원)"] == Decimal(50_000_000_000)
    assert extract.rights_offering(PIIC["list"], "다른번호") is None  # 추측하지 않음


def test_convertible_bond_figures():
    f = dict(extract.convertible_bond(CVBD["list"], E4)["figures"])
    assert f["전환가액(원)"] == Decimal(25000) and f["주식총수 대비 비율(%)"] == Decimal("4.80")


def test_to_number_handles_dash():
    assert extract.to_number("-") is None and extract.to_number("1,234") == Decimal(1234)


# ---------- 전체 흐름 ----------

def test_full_flow_template(dhome):
    f, a, b, _ = run_all()
    assert a["counts"] == {"high": 2, "medium": 1, "low": 2}
    assert b["source"] == "template_fallback" and b["status"] == "draft"
    body = (runs.run_dir(f["run_id"]) / "briefing.md").read_text(encoding="utf-8")
    assert "중요 2건 / 전체 5건" in body
    assert "| 희석률(%) | 20.00 |" in body
    assert f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={E1}" in body
    assert "(정정)" not in body.split("## 참고 공시")[0]  # 정정 공시는 참고(medium) 쪽


GOOD_WHY = {"why": "{corp_name}가 신주 {fig_1}주를 발행해 희석률 {fig_3}%가 예상되는 공시입니다."}
BAD_WHY = {"why": "{corp_name} 주가가 30% 하락할 수 있습니다."}


def test_why_sentence_uses_placeholders(dhome):
    calls = []

    def llm(system, user):
        calls.append(user)
        return (GOOD_WHY if "fig_3" in user and "희석률" in user else {"why": "{corp_name}의 {category_name} 공시입니다."}), {"status": "ok"}

    f, a, b, _ = run_all(llm_fn=llm)
    body = (runs.run_dir(f["run_id"]) / "briefing.md").read_text(encoding="utf-8")
    assert "신주 2,000,000주를 발행해 희석률 20.00%" in body
    assert b["source"] == "llm"


def test_why_sentence_with_invented_number_is_rejected(dhome):
    f, a, b, _ = run_all(llm_fn=lambda s, u: (BAD_WHY, {"status": "ok"}))
    assert b["source"] == "template_fallback" and b["rejections"] == 6  # 중요 2건 × 3회
    assert "30%" not in (runs.run_dir(f["run_id"]) / "briefing.md").read_text(encoding="utf-8")


def test_reanalyze_from_raw_without_network(dhome):
    """저장된 raw 응답으로 재분석하면 같은 결과 (수치 API를 다시 부르지 않음)."""
    f, a, b, c = run_all()
    n_calls = len(c.calls)

    class NoNetwork:
        def get_json(self, *a, **k):
            raise AssertionError("네트워크 호출 금지")

    a2 = service.analyze_disclosures(f["run_id"], client=NoNetwork(), label_fn=fake_label("other"))
    assert a2["counts"] == a["counts"] and a2["important"] == a["important"]
    assert len(c.calls) == n_calls


def test_seen_after_briefing(dhome):
    run_all()
    f2 = service.fetch_disclosures(date="2026-12-07", client=fixture_client())
    assert f2["n_new"] == 0  # 어제 브리핑에 올린 공시는 다시 올리지 않음


def test_rejected_briefing_disclosures_come_back(dhome, users):
    """반려된 브리핑의 공시는 다음 수집에 다시 올라온다. 승인 대기 중이면 올라오지 않는다."""
    f = run_all()[0]
    assert service.fetch_disclosures(date="2026-12-07", client=fixture_client())["n_new"] == 0  # pending
    service.submit_briefing(f["run_id"])
    approval.decide(f["run_id"], "reject", by=users["approver"], comment="다시")
    again = service.fetch_disclosures(date="2026-12-07", client=fixture_client())
    assert again["n_new"] == f["n_new"]
    assert OLD not in {i["rcept_no"] for i in runs.read_json(again["run_id"], "disclosures.json")["new"]}


def test_old_seen_format_still_read(dhome):
    """F1 이전 파일(예전 형식: 접수번호 목록)이 남아 있으면 처음 읽을 때 DB 로 옮기고 파일 이름을 바꾼다."""
    f = service._seen_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps([OLD]), encoding="utf-8")
    assert service.load_seen() == {OLD}
    assert not f.exists() and f.with_suffix(".json.imported").exists()
    assert service.load_seen() == {OLD}  # 두 번째부터는 DB 에서


def test_reanalysis_records_rules_actually_used(dhome):
    f = service.fetch_disclosures(date="2026-12-07", client=fixture_client())
    a1 = service.analyze_disclosures(f["run_id"], client=fixture_client(), label_fn=fake_label("other"))
    meta = runs.read_meta(f["run_id"])["steps"]["analyzed"]
    assert meta["rules_changed_since_fetch"] is False
    rules_file = paths.config_dir() / "disclosure_rules.yaml"
    rules_file.write_text(rules_file.read_text(encoding="utf-8") + "\n# 수정\n", encoding="utf-8")
    service.analyze_disclosures(f["run_id"], client=fixture_client(), label_fn=fake_label("other"))
    meta = runs.read_meta(f["run_id"])["steps"]["analyzed"]
    assert meta["rules_changed_since_fetch"] is True
    assert meta["rules_sha256"] == paths.sha256_file(rules_file)
    assert (runs.run_dir(f["run_id"]) / "rules_used.yaml").read_text(encoding="utf-8").endswith("# 수정\n")
    assert runs.read_json(f["run_id"], "analysis.json")["meta"]["rules_changed_since_fetch"] is True
    assert a1["run_id"] == f["run_id"]


def test_briefing_needs_approval(dhome, users):
    f, _, _, _ = run_all()
    assert tools.export_approved(f["run_id"])["refused"]
    service.submit_briefing(f["run_id"])
    approval.decide(f["run_id"], "approve", users["approver"])  # 초안은 작성자가 만들었으니 승인자는 결재 가능
    r = tools.export_approved(f["run_id"])
    assert r["exported"] and r["path"].endswith(".md")


def test_briefing_before_analysis_refused(dhome):
    f = service.fetch_disclosures(date="2026-12-07", client=fixture_client())
    assert service.draft_briefing(f["run_id"])["refused"]
