from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.quote_lifecycle import QuoteStatus, validate_quote_transition
from app.models.quote_audit_event import QuoteAuditEvent
from app.models.quote_record import QuoteRecord
from app.models.rate_snapshot import RateSnapshot


class QuoteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(
        self, quote_id: UUID, *, for_update: bool = False
    ) -> QuoteRecord | None:
        statement = select(QuoteRecord).where(QuoteRecord.quote_id == quote_id)
        if for_update and self._session.get_bind().dialect.name != "sqlite":
            statement = statement.with_for_update()
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def get_by_idempotency_key(self, key: str) -> QuoteRecord | None:
        statement = select(QuoteRecord).where(QuoteRecord.idempotency_key == key)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def add_snapshot(self, snapshot: RateSnapshot) -> RateSnapshot:
        self._session.add(snapshot)
        await self._session.flush()
        return snapshot

    async def add(self, record: QuoteRecord) -> None:
        self._session.add(record)
        await self._session.flush()

    async def refresh(self, record: QuoteRecord) -> None:
        await self._session.refresh(record)

    async def append_audit_event(
        self,
        quote: QuoteRecord,
        *,
        event_type: str,
        from_status: QuoteStatus | None,
        to_status: QuoteStatus,
        occurred_at: datetime,
        actor_type: str = "api",
        idempotency_key: str | None = None,
        event_metadata: dict | None = None,
    ) -> QuoteAuditEvent:
        event = QuoteAuditEvent(
            quote_id=quote.quote_id,
            event_type=event_type,
            from_status=from_status,
            to_status=to_status,
            source_currency=quote.source_currency,
            target_currency=quote.target_currency,
            source_amount=quote.source_amount,
            net_source_amount=quote.net_source_amount,
            target_amount=quote.target_amount,
            mid_market_rate=quote.mid_market_rate,
            client_rate=quote.client_rate,
            spread_percentage=quote.spread_percentage,
            total_fee_source=quote.total_fee_source,
            actor_type=actor_type,
            idempotency_key=idempotency_key,
            event_metadata=event_metadata,
            occurred_at=occurred_at,
        )
        self._session.add(event)
        await self._session.flush()
        return event

    async def expire(
        self, quote: QuoteRecord, *, occurred_at: datetime | None = None
    ) -> None:
        previous_status = quote.status
        validate_quote_transition(previous_status, QuoteStatus.EXPIRED)
        quote.status = QuoteStatus.EXPIRED
        await self._session.flush()
        await self.append_audit_event(
            quote,
            event_type="QUOTE_EXPIRED",
            from_status=previous_status,
            to_status=QuoteStatus.EXPIRED,
            occurred_at=occurred_at or quote.expires_at,
            actor_type="system",
            event_metadata={"expires_at": quote.expires_at.isoformat()},
        )

    async def get_audit_history(self, quote_id: UUID) -> list[QuoteAuditEvent]:
        statement = (
            select(QuoteAuditEvent)
            .where(QuoteAuditEvent.quote_id == quote_id)
            .order_by(QuoteAuditEvent.occurred_at.asc(), QuoteAuditEvent.event_id.asc())
        )
        return list((await self._session.execute(statement)).scalars().all())
