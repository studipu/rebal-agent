"""DART OpenAPI 클라이언트 (SPEC 22장).

- 응답 상태 코드를 해석해 정상(000)·데이터 없음(013)은 결과로, 나머지는 DartError 로 올린다.
- HTTP 호출부(`fetch`)를 주입할 수 있다. 테스트는 저장된 응답(fixture)을 돌려주는 가짜 클라이언트를 쓴다.
- API 키는 .env 의 DART_API_KEY. 키는 로그·run 폴더 어디에도 남기지 않는다.
"""

from __future__ import annotations

import io
import os
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from ..core import paths

BASE = "https://opendart.fss.or.kr/api/"
VIEWER = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"

STATUS = {
    "000": "정상", "010": "등록되지 않은 키", "011": "사용할 수 없는 키", "012": "접근할 수 없는 IP",
    "013": "조회된 데이터 없음", "014": "파일이 존재하지 않음", "020": "요청 제한 초과",
    "021": "조회 가능한 회사 개수 초과(최대 100건)", "100": "필드의 부적절한 값", "101": "부적절한 접근",
    "800": "시스템 점검 중", "900": "정의되지 않은 오류", "901": "개인정보 보유기간 만료 키",
}


class DartError(RuntimeError):
    def __init__(self, status: str, message: str, endpoint: str = ""):
        self.status = status
        super().__init__(f"DART {endpoint} 오류 {status} ({STATUS.get(status, '알 수 없음')}): {message}")


def viewer_url(rcept_no: str) -> str:
    return VIEWER.format(rcept_no=rcept_no)


def api_key() -> str | None:
    load_dotenv(paths.root() / ".env", override=False)
    return os.environ.get("DART_API_KEY") or None


class DartClient:
    """실제 DART 호출. get_json / get_zip 두 가지만 노출한다."""

    def __init__(self, key: str, timeout: float = 20.0):
        import httpx

        self._key = key
        self._http = httpx.Client(timeout=timeout)

    def get_json(self, endpoint: str, params: dict) -> dict:
        r = self._http.get(BASE + endpoint, params={"crtfc_key": self._key, **params})
        r.raise_for_status()
        return r.json()

    def get_zip(self, endpoint: str, params: dict) -> bytes:
        r = self._http.get(BASE + endpoint, params={"crtfc_key": self._key, **params})
        r.raise_for_status()
        if not r.content.startswith(b"PK"):  # 오류면 zip 대신 XML/JSON 상태 메시지가 온다
            raise DartError(_status_from_text(r.text), r.text[:200], endpoint)
        return r.content


def _status_from_text(text: str) -> str:
    import re

    m = re.search(r"<status>(\d{3})</status>|\"status\"\s*:\s*\"(\d{3})\"", text)
    return (m.group(1) or m.group(2)) if m else "900"


def check(resp: dict, endpoint: str) -> list[dict]:
    """상태 코드 해석. 000 → list, 013 → [], 나머지 → DartError."""
    status = str(resp.get("status", "900"))
    if status == "000":
        return resp.get("list", []) or []
    if status == "013":
        return []
    raise DartError(status, resp.get("message", ""), endpoint)


# ---------------- 고유번호 ----------------

def parse_corp_codes(zip_bytes: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".xml"))
        root = ET.fromstring(z.read(name))
    rows = []
    for el in root.iter("list"):
        rows.append({k: (el.findtext(k) or "").strip()
                     for k in ("corp_code", "corp_name", "stock_code", "modify_date")})
    df = pd.DataFrame(rows)
    return df[df["stock_code"] != ""].reset_index(drop=True)  # 상장사만


def corp_codes(client, max_age_days: int = 7) -> pd.DataFrame:
    """고유번호 표. data/dart/corp_codes.csv 캐시가 오래됐으면 다시 받는다."""
    f = paths.data_dir() / "dart" / "corp_codes.csv"
    if f.exists() and datetime.fromtimestamp(f.stat().st_mtime) > datetime.now() - timedelta(days=max_age_days):
        return pd.read_csv(f, dtype=str)
    df = parse_corp_codes(client.get_zip("corpCode.xml", {}))
    f.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(f, index=False)
    return df


# ---------------- 공시 목록 ----------------

def list_disclosures(client, corp_code: str, bgn: date, end: date, max_pages: int = 20) -> tuple[list[dict], list]:
    """한 회사의 기간 내 공시 목록 (모든 페이지). 반환: (공시 목록, 원본 응답 목록)."""
    items, raws = [], []
    page = 1
    while page <= max_pages:
        resp = client.get_json("list.json", {"corp_code": corp_code, "bgn_de": bgn.strftime("%Y%m%d"),
                                             "end_de": end.strftime("%Y%m%d"), "page_no": page,
                                             "page_count": 100})
        raws.append(resp)
        items.extend(check(resp, "list.json"))
        total_page = int(resp.get("total_page", 1) or 1)
        if page >= total_page:
            break
        page += 1
    return items, raws


def major_report(client, endpoint: str, corp_code: str, around: date, days: int = 30) -> tuple[list[dict], dict]:
    """주요사항보고서 구조화 API (piicDecsn, cvbdIsDecsn 등). 접수일 앞뒤 기간으로 조회한다."""
    resp = client.get_json(endpoint, {"corp_code": corp_code,
                                      "bgn_de": (around - timedelta(days=days)).strftime("%Y%m%d"),
                                      "end_de": around.strftime("%Y%m%d")})
    return check(resp, endpoint), resp


class FixtureClient:
    """저장된 응답으로 동작하는 클라이언트 (테스트·재현용).

    responses: {(endpoint, corp_code 또는 ""): 응답 dict 또는 [페이지별 응답]}
    """

    def __init__(self, responses: dict, zips: dict | None = None):
        self.responses = responses
        self.zips = zips or {}
        self.calls: list[tuple[str, dict]] = []

    def get_json(self, endpoint: str, params: dict) -> dict:
        self.calls.append((endpoint, params))
        r = self.responses.get((endpoint, params.get("corp_code", "")))
        if r is None:
            return {"status": "013", "message": "조회된 데이타가 없습니다."}
        if isinstance(r, list):
            return r[int(params.get("page_no", 1)) - 1]
        return r

    def get_zip(self, endpoint: str, params: dict) -> bytes:
        self.calls.append((endpoint, params))
        return self.zips[endpoint]


def load_raw_dir(raw_dir: Path) -> FixtureClient:
    """run 폴더 raw/ 에 저장된 응답으로 FixtureClient 를 만든다 (네트워크 없이 재분석)."""
    import json

    responses: dict = {}
    for f in sorted(raw_dir.glob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        key = (rec["endpoint"], rec["corp_code"])
        if rec["endpoint"] == "list.json":
            responses.setdefault(key, []).append(rec["response"])
        else:
            responses[key] = rec["response"]
    return FixtureClient(responses)
