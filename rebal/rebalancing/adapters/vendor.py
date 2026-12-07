"""데이터 제공사 가격 파일 어댑터.

원본: cp949, 한글 컬럼, 'A001230' 코드, '72,000' 같은 콤마 숫자.
정규화: ticker(str 6자리), name, price_krw(int), shares_outstanding(int)
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .common import AdapterError, normalize_ticker, to_int

COLUMNS = {"종목코드": "ticker", "종목명": "name", "종가": "price_krw", "상장주식수": "shares_outstanding"}


def load_prices(path: Path) -> pd.DataFrame:
    # dtype=str: 판다스가 '001230'을 숫자 1230으로 바꾸지 않게 모든 값을 문자열로 읽는다.
    raw = pd.read_csv(path, encoding="cp949", dtype=str)
    missing = set(COLUMNS) - set(raw.columns)
    if missing:
        raise AdapterError(f"{path.name}: 필수 컬럼 없음 {sorted(missing)}")
    df = raw[list(COLUMNS)].rename(columns=COLUMNS)
    rows = []
    for i, r in df.iterrows():
        line = i + 2  # 머리글 1줄 + 1-based
        try:
            rows.append(
                {
                    "ticker": normalize_ticker(r["ticker"]),
                    "name": str(r["name"]).strip(),
                    "price_krw": to_int(r["price_krw"]),
                    "shares_outstanding": to_int(r["shares_outstanding"]),
                }
            )
        except ValueError as e:
            raise AdapterError(f"{path.name} {line}행: {e}") from e
    out = pd.DataFrame(rows)
    if (out["price_krw"] <= 0).any():
        bad = out.loc[out["price_krw"] <= 0, "ticker"].tolist()
        raise AdapterError(f"{path.name}: 가격이 0 이하인 종목 {bad}")
    if out["ticker"].duplicated().any():
        raise AdapterError(f"{path.name}: 중복 종목 {out.loc[out['ticker'].duplicated(), 'ticker'].tolist()}")
    return out.sort_values("ticker").reset_index(drop=True)
