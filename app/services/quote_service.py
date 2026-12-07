from decimal import Decimal

from app.domain.exceptions import InvalidQuoteParameters
from app.models.quote_record import QuoteRecord
from app.repositories.quotes import QuoteRepository
from app.schemas.common import Currency
from app.schemas.quote_record import QuoteResponse
from app.services.fx_engine import FXEngine


class QuoteService:
    def __init__(self, repository: QuoteRepository, fx_engine: FXEngine) -> None:
        self._repository = repository
        self._fx_engine = fx_engine

    async def create_quote(
        self,
        source_currency: Currency,
        target_currency: Currency,
        source_amount: Decimal,
    ) -> QuoteResponse:
        try:
            calculation = self._fx_engine.build_quote(
                source_currency, target_currency, source_amount
            )
        except ValueError as exc:
            raise InvalidQuoteParameters(str(exc)) from exc

        record = QuoteRecord(
            quote_id=calculation.quote_id,
            source_currency=calculation.source_currency,
            target_currency=calculation.target_currency,
            source_amount=calculation.source_amount,
            mid_market_rate=calculation.mid_market_rate,
            client_rate=calculation.client_rate,
            spread_percentage=calculation.spread_percentage,
            fee_percentage=calculation.fee_percentage,
            flat_fee_source=calculation.flat_fee_source,
            total_fee_source=calculation.total_fee_source,
            net_source_amount=calculation.net_source_amount,
            target_amount=calculation.target_amount,
            status=calculation.status,
            created_at=calculation.created_at,
            expires_at=calculation.expires_at,
        )
        record = await self._repository.create(record)
        return QuoteResponse(
            quote_id=record.quote_id,
            source_currency=record.source_currency,
            target_currency=record.target_currency,
            source_amount=record.source_amount,
            mid_market_rate=record.mid_market_rate,
            client_rate=record.client_rate,
            spread_percentage=record.spread_percentage,
            fee_percentage=record.fee_percentage,
            flat_fee_source=record.flat_fee_source,
            total_fee_source=record.total_fee_source,
            net_source_amount=record.net_source_amount,
            target_amount=record.target_amount,
            status=record.status,
            created_at=record.created_at,
            expires_at=record.expires_at,
            ttl_seconds=self._fx_engine.quote_ttl_seconds,
        )
