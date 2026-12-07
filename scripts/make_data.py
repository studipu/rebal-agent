"""가상 시연 데이터 생성.

일부러 "현업 원본 파일"처럼 만든다 (SPEC 4-2):
- 데이터 제공사 가격 파일: cp949 인코딩, 한글 컬럼, 'A001230' 형식 코드, 천 단위 콤마
- 사무관리회사 보유내역 xlsx: 상단 머리글 몇 줄, 숫자가 문자열("12,345")로 저장, 일부 코드가 숫자(1230)로 저장
- 목표 비중 csv: 자체 알고리즘 산출물(정상 형식)

펀드별 시연 장면 (SPEC 4-3):
- FUND-A: 두세 종목이 목표에서 크게 벗어남 (정상 흐름)
- FUND-B: 현금이 빠듯함 (매수 축소)
- FUND-C: 목표 비중이 한 종목에 12%로 잘못 입력됨 (C1 위반)

실행: uv run python scripts/make_data.py [--asof 2026-12-10]
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rebal.core import paths  # noqa: E402

# 가상 종목: 코드, 종목명, 종가, 상장주식수. 앞자리 0 코드를 일부러 섞는다.
STOCKS = [
    ("001230", "한빛전자", 72_000, 120_000_000),
    ("002710", "다온화학", 145_000, 40_000_000),
    ("004560", "서해조선", 38_500, 90_000_000),
    ("011470", "누리바이오", 210_000, 25_000_000),
    ("023590", "가람은행", 58_000, 150_000_000),
    ("035810", "별빛소프트", 96_000, 60_000_000),
    ("047120", "미래모빌리티", 31_500, 80_000_000),
    ("051930", "청솔에너지", 265_000, 20_000_000),
    ("068440", "하늘제약", 112_000, 45_000_000),
    ("079260", "동해건설", 17_800, 110_000_000),
    ("091540", "바른유통", 44_300, 70_000_000),
    ("105630", "새솔통신", 26_900, 130_000_000),
]
PRICE = {t: p for t, _, p, _ in STOCKS}

# (펀드, 대략 NAV, 목표 비중, 현재 비중). 현재 비중으로 보유 수량을 만들고 남는 돈이 현금이 된다.
FUNDS = {
    "FUND-A": (
        12_000_000_000,
        {  # 목표: 주식 95% + 현금 5%
            "001230": 0.09, "002710": 0.09, "004560": 0.08, "011470": 0.09,
            "023590": 0.09, "035810": 0.09, "047120": 0.08, "051930": 0.09,
            "068440": 0.09, "079260": 0.08, "091540": 0.08,
        },
        {  # 현재: 011470 +3.5%p 과다(현재 단일종목 12.5%), 047120 -3%p, 079260 -2%p, 나머지는 1%p 미만 이탈
            "001230": 0.093, "002710": 0.095, "004560": 0.082, "011470": 0.125,
            "023590": 0.088, "035810": 0.092, "047120": 0.05, "051930": 0.087,
            "068440": 0.091, "079260": 0.06, "091540": 0.078,
        },
    ),
    "FUND-B": (
        5_000_000_000,
        {  # 목표: 11종목 8.6%씩(94.6%) + 현금 5.4%
            "001230": 0.086, "002710": 0.086, "004560": 0.086, "011470": 0.086,
            "023590": 0.086, "035810": 0.086, "047120": 0.086, "068440": 0.086,
            "051930": 0.086, "091540": 0.086, "105630": 0.086,
        },
        {  # 현재: 현금 약 1%. 8종목은 +0.85%p(1%p 미만이라 거래 안 함, 10% 미만)
           # 051930 +2.4%p 과다 → 매도, 105630 -3.6%p·091540 -1.2%p 부족 → 매수 자금 부족
            "001230": 0.0945, "002710": 0.0945, "004560": 0.0945, "011470": 0.0945,
            "023590": 0.0945, "035810": 0.0945, "047120": 0.0945, "068440": 0.0945,
            "051930": 0.11, "105630": 0.05, "091540": 0.074,
        },
    ),
    "FUND-C": (
        8_000_000_000,
        {  # 목표: 068440을 12%로 잘못 입력 (C1 10% 위반 유도). 나머지는 9.5%로 한도에서 여유를 둔다
           # (처음에 10%로 뒀더니 매매 비용으로 NAV가 줄어 10.0001%가 되며 같이 위반됨 → DEVLOG 참고)
            "068440": 0.12, "001230": 0.095, "002710": 0.095, "023590": 0.095,
            "035810": 0.095, "047120": 0.095, "051930": 0.095, "079260": 0.095,
            "105630": 0.095,
        },
        {
            "068440": 0.08, "001230": 0.095, "002710": 0.095, "023590": 0.095,
            "035810": 0.095, "047120": 0.095, "051930": 0.095, "079260": 0.095,
            "105630": 0.095,
        },
    ),
}


def build_holdings():
    holdings, cash = [], {}
    for fund_id, (nav, _target, current) in FUNDS.items():
        invested = 0
        for ticker, w in current.items():
            qty = round(w * nav / PRICE[ticker])
            holdings.append((fund_id, ticker, qty))
            invested += qty * PRICE[ticker]
        cash[fund_id] = nav - invested
    return holdings, cash


def write_vendor_prices(asof, out: Path):
    """데이터 제공사 원본 형식 (cp949, 한글 컬럼, A코드, 콤마)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="cp949", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_NONNUMERIC)
        w.writerow(["기준일자", "종목코드", "종목명", "종가", "상장주식수"])
        for ticker, name, price, shares in STOCKS:
            w.writerow([asof.strftime("%Y/%m/%d"), f"A{ticker}", name, f"{price:,}", f"{shares:,}"])


def write_admin_holdings(asof, holdings, cash, out: Path):
    """사무관리회사 원본 형식: 머리글 3줄, 문자열 숫자, 일부 코드는 숫자로 저장 (엑셀이 0을 지운 상황)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    name_of = {t: n for t, n, _, _ in STOCKS}
    wb = Workbook()
    ws = wb.active
    ws.title = "보유종목"
    ws.append(["[가상사무관리] 펀드별 보유종목 현황"])
    ws.append([f"기준일: {asof.isoformat()}"])
    ws.append([])
    ws.append(["펀드코드", "종목코드", "종목명", "보유수량"])
    for i, (fund_id, ticker, qty) in enumerate(holdings):
        # 홀수 행 일부는 코드를 숫자로 저장: "001230" -> 1230
        code = int(ticker) if (i % 3 == 0 and ticker.startswith("0")) else ticker
        ws.append([fund_id, code, name_of[ticker], f"{qty:,}"])
    wc = wb.create_sheet("현금")
    wc.append(["[가상사무관리] 펀드별 예수금"])
    wc.append([f"기준일: {asof.isoformat()}"])
    wc.append([])
    wc.append(["펀드코드", "예수금"])
    for fund_id, c in cash.items():
        wc.append([fund_id, f"{c:,}"])
    wb.properties.creator = "make_data.py"
    wb.save(out)


def write_targets(out: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["fund_id", "ticker", "target_weight"])
        for fund_id, (_nav, target, _cur) in FUNDS.items():
            for ticker, tw in target.items():
                w.writerow([fund_id, ticker, f"{tw:.4f}"])
            w.writerow([fund_id, "CASH", f"{1 - sum(target.values()):.4f}"])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", default=None)
    args = ap.parse_args(argv)
    asof = paths.parse_asof(args.asof)
    d = paths.data_dir()
    holdings, cash = build_holdings()
    write_vendor_prices(asof, d / "vendor" / f"prices_{paths.ymd(asof)}.csv")
    write_admin_holdings(asof, holdings, cash, d / "admin" / f"holdings_{paths.ymd(asof)}.xlsx")
    write_targets(d / "model" / f"target_weights_{paths.ymd(asof)}.csv")
    for fund_id, c in cash.items():
        print(f"{fund_id}: 현금 {c:,}원")
    print(f"생성 완료: {d}")


if __name__ == "__main__":
    main()
