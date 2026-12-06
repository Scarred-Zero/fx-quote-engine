from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, field_validator


class Currency(str, Enum):
    NGN = "NGN"
    USD = "USD"
    GBP = "GBP"
    EUR = "EUR"


class QuoteStatus(str, Enum):
    ACTIVE = "ACTIVE"
    USED = "USED"
    EXPIRED = "EXPIRED"


class TransferStatus(str, Enum):
    SETTLED = "SETTLED"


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
