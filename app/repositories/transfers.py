from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.quote_lifecycle import TransferStatus
from app.models.quote_record import QuoteRecord
from app.models.transfer_record import TransferRecord


class TransferRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_idempotency_key(self, key: str) -> TransferRecord | None:
        statement = select(TransferRecord).where(
            TransferRecord.idempotency_key == key
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def get_completed_for_quote(
        self, quote_id: UUID
    ) -> TransferRecord | None:
        statement = select(TransferRecord).where(
            TransferRecord.quote_id == quote_id,
            TransferRecord.status == TransferStatus.SETTLED,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def get_by_id(self, transfer_id: UUID) -> TransferRecord | None:
        statement = select(TransferRecord).where(
            TransferRecord.transfer_id == transfer_id
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def create_for_quote(
        self, quote: QuoteRecord, idempotency_key: str
    ) -> TransferRecord:
        transfer = TransferRecord(
            quote_id=quote.quote_id,
            idempotency_key=idempotency_key,
            source_currency=quote.source_currency,
            target_currency=quote.target_currency,
            source_amount=quote.source_amount,
            total_fee_source=quote.total_fee_source,
            net_source_amount=quote.net_source_amount,
            client_rate=quote.client_rate,
            target_amount=quote.target_amount,
            status=TransferStatus.SETTLED,
        )
        self._session.add(transfer)
        await self._session.flush()
        return transfer
