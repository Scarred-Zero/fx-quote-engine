from hashlib import sha256
import json
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.domain.exceptions import IdempotencyConflict, InvalidQuoteParameters
from app.domain.money import quantize_money
from app.domain.quote_lifecycle import normalize_utc
from app.models.quote_record import QuoteRecord
from app.repositories.unit_of_work import SqlAlchemyUnitOfWork
from app.schemas.common import Currency
from app.schemas.quote_record import QuoteResponse
from app.services.fx_engine import FXEngine


class QuoteService:
    def __init__(
        self, unit_of_work: SqlAlchemyUnitOfWork, fx_engine: FXEngine
    ) -> None:
        self._unit_of_work = unit_of_work
        self._fx_engine = fx_engine

    async def create_quote(
        self,
        source_currency: Currency,
        target_currency: Currency,
        source_amount: Decimal,
        idempotency_key: str | None = None,
    ) -> QuoteResponse:
        try:
            normalized_amount = quantize_money(source_amount, source_currency)
            request_hash = self._request_hash(
                source_currency, target_currency, normalized_amount
            )
            if idempotency_key is not None:
                existing = await self._unit_of_work.quotes.get_by_idempotency_key(
                    idempotency_key
                )
                if existing is not None:
                    return self._resolve_existing(existing, request_hash)

            calculation = self._fx_engine.build_quote(
                source_currency, target_currency, normalized_amount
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
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )

        try:
            await self._unit_of_work.quotes.add(record)
            await self._unit_of_work.commit()
            await self._unit_of_work.quotes.refresh(record)
        except IntegrityError:
            await self._unit_of_work.rollback()
            if idempotency_key is None:
                raise
            existing = await self._unit_of_work.quotes.get_by_idempotency_key(
                idempotency_key
            )
            if existing is None:
                raise
            return self._resolve_existing(existing, request_hash)

        return self._response_for_record(record)

    @staticmethod
    def _request_hash(
        source_currency: Currency,
        target_currency: Currency,
        source_amount: Decimal,
    ) -> str:
        canonical_request = json.dumps(
            [
                source_currency.value,
                target_currency.value,
                str(source_amount),
            ],
            separators=(",", ":"),
        )
        return sha256(canonical_request.encode("utf-8")).hexdigest()

    def _resolve_existing(
        self, record: QuoteRecord, request_hash: str
    ) -> QuoteResponse:
        if record.request_hash != request_hash:
            raise IdempotencyConflict(
                "Idempotency-Key was already used with a different quote request."
            )
        return self._response_for_record(record)

    @staticmethod
    def _response_for_record(record: QuoteRecord) -> QuoteResponse:
        ttl_seconds = int(
            (
                normalize_utc(record.expires_at)
                - normalize_utc(record.created_at)
            ).total_seconds()
        )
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
            ttl_seconds=ttl_seconds,
        )
