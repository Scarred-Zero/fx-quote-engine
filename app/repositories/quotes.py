from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.quote_lifecycle import QuoteStatus, validate_quote_transition
from app.models.quote_record import QuoteRecord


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

    async def add(self, record: QuoteRecord) -> None:
        self._session.add(record)
        await self._session.flush()

    async def refresh(self, record: QuoteRecord) -> None:
        await self._session.refresh(record)

    async def expire(self, quote: QuoteRecord) -> None:
        validate_quote_transition(quote.status, QuoteStatus.EXPIRED)
        quote.status = QuoteStatus.EXPIRED
        await self._session.flush()
