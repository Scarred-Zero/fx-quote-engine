from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, field_validator

from app.domain.currency import Currency
from app.domain.money import CURRENCY_SCALES
from app.domain.quote_lifecycle import QuoteStatus, TransferStatus

__all__ = [
    "CURRENCY_SCALES",
    "Currency",
    "CurrencyPairRate",
    "ErrorDetail",
    "ErrorResponse",
    "QuoteStatus",
    "RatesResponse",
    "TransferStatus",
]


class CurrencyPairRate(BaseModel):
    pair: str
    source_currency: Currency
    target_currency: Currency
    mid_market_rate: Decimal
    client_rate: Decimal
    spread_bps: int
    spread_percentage: Decimal
    as_of: datetime


class RatesResponse(BaseModel):
    base_currency: Currency
    spread_percentage: Decimal
    refresh_interval_seconds: int
    rates: list[CurrencyPairRate]


class ErrorDetail(BaseModel):
    code: str
    message: str
    field: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
    request_id: str | None = None
    timestamp: datetime
    literal_check: Literal["ERROR"] = "ERROR"

    @field_validator("literal_check", mode="before")
    @classmethod
    def force_error_literal(cls, _value: object) -> str:
        return "ERROR"
