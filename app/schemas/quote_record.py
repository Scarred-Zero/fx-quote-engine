from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.money import validate_currency_precision
from app.schemas.common import Currency, QuoteStatus


class QuoteCreateRequest(BaseModel):
    source_currency: Currency
    target_currency: Currency
    source_amount: Decimal = Field(
        gt=Decimal("0"),
        max_digits=20,
        decimal_places=6,
        description=(
            "Positive source amount to convert. Fractional digits must not exceed "
            "the source currency's minor-unit precision."
        ),
    )

    @model_validator(mode="after")
    def validate_distinct_currencies(self) -> "QuoteCreateRequest":
        if self.source_currency == self.target_currency:
            raise ValueError("source_currency and target_currency must be different.")
        validate_currency_precision(
            self.source_amount, self.source_currency.value
        )
        return self


class QuoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    quote_id: UUID
    source_currency: Currency
    target_currency: Currency
    source_amount: Decimal
    mid_market_rate: Decimal
    client_rate: Decimal
    spread_percentage: Decimal
    fee_percentage: Decimal
    flat_fee_source: Decimal
    total_fee_source: Decimal
    net_source_amount: Decimal
    target_amount: Decimal
    status: QuoteStatus
    created_at: datetime
    expires_at: datetime
    ttl_seconds: int
