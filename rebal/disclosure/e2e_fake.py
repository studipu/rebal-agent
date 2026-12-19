"""E2E 시험 전용: 네트워크 없이 고정된 가짜 DART 응답 (F7).

**실제 업무에서는 켜지지 않는다.** 아래 세 가지가 모두 있어야 켜진다.
- REBAL_E2E=1        (E2E 시험 실행)
- REBAL_DART_FAKE=1  (가짜 DART 를 쓰겠다)
- $REBAL_HOME/state/e2e_home 표시 파일 — scripts/e2e_seed.py 가 빈 임시 폴더를 준비할 때만 만든다
REBAL_DART_FAKE=1 인데 나머지가 없으면 실제 DART 로 넘어가지 않고 거절한다 (설정 실수가 조용히 지나가지 않게).

회사·공시·수치는 모두 가상이다 (실제 상장사 이름을 쓰지 않는다). 시드가 관심 종목(watchlist.yaml)도 이 가상 회사로 바꾼다.
접수번호는 조회 기간 끝 날짜(end_de)로 만들어, 기준일마다 "새 공시"가 나온다. 같은 기준일을 다시 돌리면 이미 본 공시라 0건.
"""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

from ..core import paths

MARKER = "e2e_home"  # state/ 아래 표시 파일 이름

# (corp_code, stock_code, 회사명) — 가상
COMPANIES = [
    ("99000001", "990010", "가상전자"),
    ("99000002", "990020", "가상바이오"),
]
WATCHLIST = {"companies": [{"stock_code": s, "name": n} for _, s, n in COMPANIES]}

# 회사별 업종 코드 (회사 개황 company.json) — 가상
INDUTY = {"99000001": "264", "99000002": "211"}

# 회사별 공시 (제목, 구조화 데이터 종류). 중요(high) 2건은 수치까지, 나머지는 분류만
DISCLOSURES = {
    "99000001": [("유상증자결정", "piicDecsn"), ("임원ㆍ주요주주특정증권등소유상황보고서", None)],
    "99000002": [("전환사채권발행결정", "cvbdIsDecsn"), ("단일판매ㆍ공급계약체결", None)],
}


def requested() -> bool:
    return os.environ.get("REBAL_DART_FAKE") == "1"


def marker_path():
    return paths.root() / "state" / MARKER


def e2e_home_ready() -> bool:
    """E2E 시험 폴더인가: REBAL_E2E=1, REBAL_HOME 이 명시돼 있고 저장소 밖, 시드가 만든 표시 파일이 있다.

    (.env 등에 REBAL_E2E 가 잘못 들어가도 저장소 폴더(실제 데이터)에서는 켜지지 않게. 단계 지연도 이 함수를 쓴다)
    """
    if os.environ.get("REBAL_E2E") != "1":
        return False
    raw = os.environ.get("REBAL_HOME", "").strip()
    if not raw:
        return False
    home, repo = Path(raw).resolve(), paths.PACKAGE_ROOT.resolve()
    if home == repo or home.is_relative_to(repo):
        return False
    return marker_path().is_file()


def active() -> bool:
    return requested() and e2e_home_ready()


def not_active_reason() -> str:
    return ("REBAL_DART_FAKE=1 은 E2E 시험 전용입니다: REBAL_E2E=1 과 scripts/e2e_seed.py 로 준비한 "
            "임시 REBAL_HOME 에서만 켜집니다")


def _rcept_no(end_de: str, corp_code: str, seq: int) -> str:
    return f"{end_de}8{corp_code[-1]}{seq:04d}"  # 14자리: 날짜 8 + 일련 6


def _corp_zip() -> bytes:
    rows = "".join(f"<list><corp_code>{c}</corp_code><corp_name>{n}</corp_name><corp_eng_name>E2E</corp_eng_name>"
                   f"<stock_code>{s}</stock_code><modify_date>20261201</modify_date></list>" for c, s, n in COMPANIES)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", f'<?xml version="1.0" encoding="UTF-8"?><result>{rows}</result>')
    return buf.getvalue()


def _document_zip(rcept_no: str) -> bytes:
    """가상 공시 원문. 회사별 첫 공시(수치가 있는 중요 공시)만 표가 있는 원문: 첫 회사는 HTML(거래소 공시 모양),
    둘째 회사는 DART XML 모양. 나머지 공시는 제목 한 줄짜리 원문 (공시마다 원문이 달라야 요약도 달라진다)."""
    corp = "9900000" + rcept_no[9]
    seq = int(rcept_no[-4:])
    html = rcept_no[9] == "1"
    if seq != 1:
        title = DISCLOSURES[corp][seq - 1][0]
        body = (f'<html><body><div class="xforms_title"><span>{title}</span></div>'
                "<p>가상 회사의 시험용 원문입니다.</p></body></html>")
    elif html:
        body = ('<html><head><title>x</title></head><body><div class="xforms_title"><span>유상증자 결정</span></div>'
                '<table><tr><td rowspan="2">1. 신주의 종류와 수</td><td>보통주식 (주)</td><td>1,000,000</td></tr>'
                '<tr><td>기타주식 (주)</td><td>-</td></tr></table>'
                '<p>가상 회사의 시험용 원문입니다.</p></body></html>')
    else:
        body = ('<?xml version="1.0" encoding="utf-8"?><DOCUMENT><BODY><SECTION-1><TITLE>전환사채권 발행결정</TITLE>'
                '<TABLE><TBODY><TR><TH>구분</TH><TH>내용</TH></TR><TR><TD>사채의 권면총액 (원)</TD><TE>8,000,000,000</TE></TR>'
                '</TBODY></TABLE><P>가상 회사의 시험용 원문입니다.</P></SECTION-1></BODY></DOCUMENT>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{rcept_no}.xml", body)
    return buf.getvalue()


def _name(corp_code: str) -> tuple[str, str]:
    for c, s, n in COMPANIES:
        if c == corp_code:
            return s, n
    raise KeyError(corp_code)


class FakeDartClient:
    """DartClient 와 같은 두 메서드(get_json, get_zip). 네트워크를 쓰지 않는다."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def get_zip(self, endpoint: str, params: dict) -> bytes:
        self.calls.append((endpoint, params))
        if endpoint == "document.xml":
            return _document_zip(params["rcept_no"])
        if endpoint != "corpCode.xml":
            raise ValueError(f"가짜 DART 에 없는 자료: {endpoint}")
        return _corp_zip()

    def get_json(self, endpoint: str, params: dict) -> dict:
        self.calls.append((endpoint, params))
        corp, end = params.get("corp_code", ""), params.get("end_de", "")
        if endpoint == "company.json":
            if corp not in INDUTY:
                return {"status": "013", "message": "조회된 데이타가 없습니다."}
            stock, name = _name(corp)
            return {"status": "000", "message": "정상", "corp_code": corp, "corp_name": name, "stock_code": stock,
                    "corp_cls": "Y", "induty_code": INDUTY[corp]}
        if endpoint == "list.json" and not corp:  # 회사 지정 없이: 시장 전체 (가상 회사 둘)
            rows = [r for c in DISCLOSURES for r in self.get_json("list.json", {**params, "corp_code": c})["list"]]
            return {"status": "000", "message": "정상", "page_no": 1, "page_count": 100,
                    "total_count": len(rows), "total_page": 1, "list": rows}
        items = DISCLOSURES.get(corp)
        if not items or not end:
            return {"status": "013", "message": "조회된 데이타가 없습니다."}
        stock, name = _name(corp)
        if endpoint == "list.json":
            rows = [{"corp_cls": "Y", "corp_name": name, "corp_code": corp, "stock_code": stock, "report_nm": title,
                     "rcept_no": _rcept_no(end, corp, i), "flr_nm": name, "rcept_dt": end, "rm": ""}
                    for i, (title, _) in enumerate(items, start=1)]
            return {"status": "000", "message": "정상", "page_no": 1, "page_count": 100,
                    "total_count": len(rows), "total_page": 1, "list": rows}
        kind = endpoint.split(".")[0]
        seq = next((i for i, (_, k) in enumerate(items, start=1) if k == kind), None)
        if seq is None:
            return {"status": "013", "message": "조회된 데이타가 없습니다."}
        base = {"rcept_no": _rcept_no(end, corp, seq), "corp_cls": "Y", "corp_code": corp, "corp_name": name}
        if kind == "piicDecsn":
            row = {**base, "nstk_ostk_cnt": "1,000,000", "nstk_estk_cnt": "-", "fv_ps": "500",
                   "bfic_tisstk_ostk": "10,000,000", "bfic_tisstk_estk": "-", "fdpp_fclt": "10,000,000,000",
                   "fdpp_bsninh": "-", "fdpp_op": "5,000,000,000", "fdpp_dtrp": "-", "fdpp_ocsa": "-",
                   "fdpp_etc": "-", "ic_mthn": "주주배정후 실권주 일반공모", "ssl_at": "미해당"}
        else:  # cvbdIsDecsn
            row = {**base, "bd_fta": "8,000,000,000", "cv_prc": "20,000", "cvisstk_cnt": "400,000",
                   "cvisstk_tisstk_vs": "3.90", "bd_intr_ex": "0.0", "bd_intr_sf": "1.5", "bd_mtd": "2029년 12월 10일"}
        return {"status": "000", "message": "정상", "list": [row]}


def summary_llm(system: str, user: str) -> tuple[dict, dict]:
    """가짜 요약 (Claude 를 부르지 않음). 첫 회사 공시에만 답이 맞고, 지어낸 숫자가 든 문장은 검사에서 빠져야 한다."""
    sentences = [
        {"text": "보통주식 1,000,000주를 새로 발행하기로 했습니다.", "evidence": [
            {"ref": "b1.r0.c0", "quote": "신주의 종류와 수"}, {"ref": "b1.r0.c2", "quote": "1,000,000"}]},
        {"text": "조달 금액은 9,999억원입니다.", "evidence": [{"ref": "b1.r0.c2", "quote": "1,000,000"}]},
    ] if "신주의 종류와 수" in user else []
    return {"sentences": sentences}, {"status": "ok", "model": "e2e-fake"}
