"""공시 검토용 학습 펀드. 실제 식별자와 가상 보유 데이터를 명확히 구분한다."""
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from ..core import paths


class Holding(BaseModel):
    stock_code: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1)
    quantity: int = Field(gt=0, strict=True)
    valuation_price_krw: int = Field(gt=0, strict=True)


class Fund(BaseModel):
    fund_id: str = Field(pattern=r"^[A-Z0-9-]{1,32}$")
    name: str = Field(min_length=1)
    asof: date
    cash_krw: int = Field(ge=0, strict=True)
    positions: list[Holding] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_positions(self):
        if len({p.stock_code for p in self.positions}) != len(self.positions):
            raise ValueError("펀드 안의 종목코드는 중복될 수 없습니다")
        return self


def list_funds() -> list[dict]:
    file = paths.config_dir() / "disclosure_funds.yaml"
    if not file.exists():
        return []
    funds = [Fund.model_validate(f) for f in paths.load_yaml("disclosure_funds.yaml")["funds"]]
    if len({f.fund_id for f in funds}) != len(funds):
        raise ValueError("펀드 ID가 중복되었습니다")
    out = []
    for f in funds:
        nav = f.cash_krw + sum(p.quantity * p.valuation_price_krw for p in f.positions)
        out.append({**f.model_dump(mode="json"), "is_demo": True, "nav_krw": nav,
                    "source": "disclosure_funds.yaml · 가상 보유 수량 및 평가가격",
                    "positions": [{**p.model_dump(), "value_krw": p.quantity * p.valuation_price_krw,
                                   "weight": float(Decimal(p.quantity * p.valuation_price_krw) / Decimal(nav))}
                                  for p in f.positions]})
    return out


def snapshot(fund_id: str) -> dict:
    for fund in list_funds():
        if fund["fund_id"] == fund_id:
            return fund
    raise ValueError(f"공시 검토용 펀드가 없습니다: {fund_id}")
