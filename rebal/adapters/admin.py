"""사무관리회사 보유내역 xlsx 어댑터.

원본: 시트 '보유종목'·'현금', 상단에 머리글 몇 줄, 숫자가 문자열("12,345")로 저장, 일부 코드가 숫자.
정규화: holdings(fund_id, ticker, quantity), cash(fund_id, cash_krw)
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .common import AdapterError, normalize_ticker, to_int


def _read_table(path: Path, sheet: str, header_first_col: str) -> tuple[pd.DataFrame, int]:
    """머리글 줄 수가 파일마다 다를 수 있으므로, 첫 컬럼이 header_first_col인 행을 찾아 표의 시작으로 본다."""
    raw = pd.read_excel(path, sheet_name=sheet, header=None, dtype=object)
    hits = raw.index[raw.iloc[:, 0].astype(str).str.strip() == header_first_col].tolist()
    if not hits:
        raise AdapterError(f"{path.name}[{sheet}]: '{header_first_col}' 머리글 행을 찾지 못함")
    h = hits[0]
    df = raw.iloc[h + 1 :].copy()
    df.columns = [str(c).strip() for c in raw.iloc[h]]
    df = df.dropna(how="all")
    return df, h + 2  # 엑셀 행 번호 = 인덱스 + 1, 다음 행부터 데이터


def load_holdings(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    hdf, first_row = _read_table(path, "보유종목", "펀드코드")
    holdings = []
    for offset, (_, r) in enumerate(hdf.iterrows()):
        try:
            holdings.append(
                {
                    "fund_id": str(r["펀드코드"]).strip(),
                    "ticker": normalize_ticker(r["종목코드"]),
                    "quantity": to_int(r["보유수량"]),
                }
            )
        except (ValueError, KeyError) as e:
            raise AdapterError(f"{path.name}[보유종목] {first_row + offset}행: {e}") from e
    h = pd.DataFrame(holdings)
    if (h["quantity"] < 0).any():
        raise AdapterError(f"{path.name}: 음수 보유수량")
    dup = h.duplicated(["fund_id", "ticker"])
    if dup.any():
        raise AdapterError(f"{path.name}: 중복 보유 행 {h.loc[dup, ['fund_id', 'ticker']].values.tolist()}")

    cdf, first_row = _read_table(path, "현금", "펀드코드")
    cash = []
    for offset, (_, r) in enumerate(cdf.iterrows()):
        try:
            cash.append({"fund_id": str(r["펀드코드"]).strip(), "cash_krw": to_int(r["예수금"])})
        except (ValueError, KeyError) as e:
            raise AdapterError(f"{path.name}[현금] {first_row + offset}행: {e}") from e
    return (
        h.sort_values(["fund_id", "ticker"]).reset_index(drop=True),
        pd.DataFrame(cash).sort_values("fund_id").reset_index(drop=True),
    )
