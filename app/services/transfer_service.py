from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.domain.exceptions import (
    QuoteAlreadyUsed,
    QuoteConflict,
    QuoteExpired,
    QuoteNotFound,
    TransferNotFound,
)
from app.domain.quote_lifecycle import (
    QuoteStatus,
    is_quote_expired,
    validate_quote_transition,
)
from app.models.transfer_record import TransferRecord
from app.repositories.unit_of_work import SqlAlchemyUnitOfWork
from app.schemas.transfer_record import TransferReceiptResponse


class TransferService:
    def __init__(
        self,
        unit_of_work: SqlAlchemyUnitOfWork,
        clock: Callable[[], datetime],
    ) -> None:
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, quote_id: UUID, idempotency_key: str
    ) -> TransferReceiptResponse:
        replay = await self._replay_if_present(quote_id, idempotency_key)
        if replay is not None:
            return replay

        quote = await self._unit_of_work.quotes.get_by_id(quote_id, for_update=True)
        if quote is None:
            raise QuoteNotFound("Quote does not exist.")

        if quote.status == QuoteStatus.USED:
            replay = await self._replay_if_present(quote_id, idempotency_key)
            if replay is not None:
                return replay
            raise QuoteAlreadyUsed(
                "Quote has already been executed and cannot be reused."
            )

        completed_transfer = await self._unit_of_work.transfers.get_completed_for_quote(
            quote.quote_id
        )
        if completed_transfer is not None:
            replay = await self._replay_if_present(quote_id, idempotency_key)
            if replay is not None:
                return replay
            raise QuoteAlreadyUsed(
                "Quote has already been executed and cannot be reused."
            )

        if quote.status == QuoteStatus.EXPIRED:
            raise QuoteExpired(
                "Quote expired. Request a new quote to lock current FX rates."
            )

        if quote.status != QuoteStatus.ACTIVE:
            raise QuoteConflict("Quote is not in an executable state.")

        now = self._clock()
        if is_quote_expired(quote.expires_at, now):
            await self._unit_of_work.quotes.expire(quote, occurred_at=now)
            await self._unit_of_work.commit()
            raise QuoteExpired(
                "Quote expired. Request a new quote to lock current FX rates."
            )

        previous_status = quote.status
        validate_quote_transition(previous_status, QuoteStatus.USED)
        quote.status = QuoteStatus.USED
        await self._unit_of_work.flush()

        try:
            transfer = await self._unit_of_work.transfers.create_for_quote(
                quote,
                idempotency_key,
                previous_status=previous_status,
                executed_at=now,
            )
            await self._unit_of_work.commit()
        except IntegrityError as exc:
            await self._unit_of_work.rollback()
            try:
                replay = await self._replay_if_present(quote_id, idempotency_key)
            except QuoteConflict as conflict:
                raise conflict from exc
            if replay is not None:
                return replay
            raise QuoteConflict(
                "Quote was concurrently executed or idempotency conflict occurred."
            ) from exc

        return self._to_response(transfer, replay=False)

    async def _replay_if_present(
        self, quote_id: UUID, idempotency_key: str
    ) -> TransferReceiptResponse | None:
        transfer = await self._unit_of_work.transfers.get_by_idempotency_key(
            idempotency_key
        )
        if transfer is None:
            return None
        if transfer.quote_id != quote_id:
            raise QuoteConflict(
                "Idempotency-Key was already used for a different quote."
            )
        return self._to_response(transfer, replay=True)

    async def get_receipt(self, transfer_id: UUID) -> TransferReceiptResponse:
        transfer = await self._unit_of_work.transfers.get_by_id(transfer_id)
        if transfer is None:
            raise TransferNotFound("Transfer receipt not found.")
        return self._to_response(transfer, replay=False)

    @staticmethod
    def _to_response(
        transfer: TransferRecord, *, replay: bool
    ) -> TransferReceiptResponse:
        return TransferReceiptResponse.model_validate(transfer).model_copy(
            update={"idempotent_replay": replay}
        )
