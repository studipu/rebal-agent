"""원본 파일 어댑터: 현업 파일의 함정(cp949, A코드, 콤마, 앞자리 0)을 정규화하는지."""

import pytest

from rebal.rebalancing.adapters.common import AdapterError, normalize_ticker, to_int


@pytest.mark.parametrize("raw,expected", [
    ("A001230", "001230"), ("001230", "001230"), (1230, "001230"), (1230.0, "001230"), ("a105630", "105630"),
])
def test_normalize_ticker(raw, expected):
    assert normalize_ticker(raw) == expected


def test_normalize_ticker_rejects_garbage():
    with pytest.raises(ValueError):
        normalize_ticker("ABC")


def test_to_int_commas_and_fraction():
    assert to_int("12,345") == 12345
    with pytest.raises(ValueError):
        to_int("12.5")


def test_vendor_file_is_cp949_and_normalized(home):
    from rebal.rebalancing import portfolio

    f = portfolio.input_paths(portfolio.paths.DEFAULT_ASOF)["vendor_prices"]
    with pytest.raises(UnicodeDecodeError):
        f.read_text(encoding="utf-8")  # 원본은 정말 cp949 다
    md = portfolio.load_market_data()
    assert md.prices["ticker"].str.len().eq(6).all()
    assert md.prices.set_index("ticker").loc["001230", "price_krw"] == 72_000


def test_admin_holdings_keep_leading_zero(home):
    """사무관리사 파일에 1230(숫자)으로 저장된 코드도 '001230'으로 복원된다."""
    from openpyxl import load_workbook

    from rebal.rebalancing import portfolio

    f = portfolio.input_paths(portfolio.paths.DEFAULT_ASOF)["admin_holdings"]
    ws = load_workbook(f)["보유종목"]
    assert any(isinstance(c.value, int) for c in ws["B"]), "원본에 숫자로 저장된 코드가 있어야 함정 재현"
    md = portfolio.load_market_data()
    assert "001230" in set(md.holdings["ticker"])
    assert md.holdings["ticker"].str.len().eq(6).all()


def test_admin_bad_row_reports_row_number(home):
    from openpyxl import load_workbook

    from rebal.rebalancing import portfolio
    from rebal.rebalancing.adapters import admin

    f = portfolio.input_paths(portfolio.paths.DEFAULT_ASOF)["admin_holdings"]
    wb = load_workbook(f)
    wb["보유종목"]["D6"] = "열두개"
    wb.save(f)
    with pytest.raises(AdapterError, match="6행"):
        admin.load_holdings(f)
