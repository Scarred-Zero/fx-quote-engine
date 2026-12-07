from decimal import Decimal
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.domain.exceptions import (
    IdempotencyConflict,
    InvalidQuoteParameters,
    QuoteNotFound,
)
from app.domain.money import quantize_money
from app.domain.quote_lifecycle import QuoteStatus, normalize_utc
from app.models.quote_record import QuoteRecord
from app.models.rate_snapshot import RateSnapshot
from app.repositories.unit_of_work import SqlAlchemyUnitOfWork
from app.schemas.common import Currency
from app.schemas.quote_record import QuoteResponse
from app.services.fx_engine import FXEngine


class QuoteService:
    def __init__(self, unit_of_work: SqlAlchemyUnitOfWork, fx_engine: FXEngine) -> None:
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

        snapshot = RateSnapshot(
            source_currency=calculation.source_currency,
            target_currency=calculation.target_currency,
            mid_market_rate=calculation.mid_market_rate,
            client_rate=calculation.client_rate,
            spread_percentage=calculation.spread_percentage,
            captured_at=calculation.created_at,
        )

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
            await self._unit_of_work.quotes.add_snapshot(snapshot)
            record.rate_snapshot_id = snapshot.snapshot_id
            await self._unit_of_work.quotes.add(record)
            await self._unit_of_work.quotes.append_audit_event(
                record,
                event_type="QUOTE_CREATED",
                from_status=None,
                to_status=QuoteStatus.ACTIVE,
                occurred_at=record.created_at,
                actor_type="api",
                idempotency_key=idempotency_key,
                event_metadata={
                    "rate_snapshot_id": str(snapshot.snapshot_id),
                    "expires_at": record.expires_at.isoformat(),
                },
            )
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

    async def get_audit_trail(self, quote_id: UUID) -> dict:
        quote = await self._unit_of_work.quotes.get_by_id(quote_id)
        if quote is None:
            raise QuoteNotFound("Quote does not exist.")
        events = await self._unit_of_work.quotes.get_audit_history(quote_id)
        return {
            "quote_id": str(quote.quote_id),
            "rate_snapshot_id": (
                str(quote.rate_snapshot_id) if quote.rate_snapshot_id else None
            ),
            "current_status": quote.status.value,
            "events": [
                {
                    "event_id": str(event.event_id),
                    "event_type": event.event_type,
                    "from_status": (
                        event.from_status.value if event.from_status else None
                    ),
                    "to_status": event.to_status.value,
                    "source_currency": event.source_currency.value,
                    "target_currency": event.target_currency.value,
                    "source_amount": str(event.source_amount),
                    "net_source_amount": str(event.net_source_amount),
                    "target_amount": str(event.target_amount),
                    "mid_market_rate": str(event.mid_market_rate),
                    "client_rate": str(event.client_rate),
                    "spread_percentage": str(event.spread_percentage),
                    "total_fee_source": str(event.total_fee_source),
                    "actor_type": event.actor_type,
                    "idempotency_key": event.idempotency_key,
                    "metadata": event.event_metadata,
                    "occurred_at": event.occurred_at.isoformat(),
                }
                for event in events
            ],
        }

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
                normalize_utc(record.expires_at) - normalize_utc(record.created_at)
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
