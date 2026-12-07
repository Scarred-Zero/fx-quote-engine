from collections.abc import Callable
from datetime import datetime
from uuid import UUID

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
from app.repositories.quotes import QuoteRepository
from app.repositories.transfers import TransferRepository
from app.schemas.transfer_record import TransferReceiptResponse


class TransferService:
    def __init__(
        self,
        quotes: QuoteRepository,
        transfers: TransferRepository,
        clock: Callable[[], datetime],
    ) -> None:
        self._quotes = quotes
        self._transfers = transfers
        self._clock = clock

    async def execute(
        self, quote_id: UUID, idempotency_key: str
    ) -> TransferReceiptResponse:
        quote = await self._quotes.get_by_id(quote_id, for_update=True)
        if quote is None:
            raise QuoteNotFound("Quote does not exist.")

        existing_transfer = await self._transfers.get_by_idempotency_key(
            idempotency_key
        )
        if existing_transfer is not None:
            return self._to_response(existing_transfer, replay=True)

        if quote.status == QuoteStatus.USED:
            raise QuoteAlreadyUsed(
                "Quote has already been executed and cannot be reused."
            )

        completed_transfer = await self._transfers.get_completed_for_quote(
            quote.quote_id
        )
        if completed_transfer is not None:
            raise QuoteAlreadyUsed(
                "Quote has already been executed and cannot be reused."
            )

        if quote.status == QuoteStatus.EXPIRED:
            raise QuoteExpired(
                "Quote expired. Request a new quote to lock current FX rates."
            )

        if quote.status != QuoteStatus.ACTIVE:
            raise QuoteConflict("Quote is not in an executable state.")

        if is_quote_expired(quote.expires_at, self._clock()):
            await self._quotes.expire(quote)
            raise QuoteExpired(
                "Quote expired. Request a new quote to lock current FX rates."
            )

        validate_quote_transition(quote.status, QuoteStatus.USED)
        transfer, replay = await self._transfers.create_for_quote(
            quote, idempotency_key
        )
        return self._to_response(transfer, replay=replay)

    async def get_receipt(self, transfer_id: UUID) -> TransferReceiptResponse:
        transfer = await self._transfers.get_by_id(transfer_id)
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
