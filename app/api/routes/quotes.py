from uuid import UUID

from fastapi import APIRouter, Depends, Path, status

from app.api.dependencies import (
    get_optional_idempotency_key,
    get_quote_service,
)
from app.schemas.quote_record import QuoteCreateRequest, QuoteResponse
from app.services.quote_service import QuoteService

router = APIRouter()


@router.post(
    "/api/v1/quotes",
    response_model=QuoteResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Quotes"],
)
async def create_quote(
    payload: QuoteCreateRequest,
    idempotency_key: str | None = Depends(get_optional_idempotency_key),
    quote_service: QuoteService = Depends(get_quote_service),
) -> QuoteResponse:
    """Create a quote; source_amount precision may not exceed its currency scale."""
    return await quote_service.create_quote(
        source_currency=payload.source_currency,
        target_currency=payload.target_currency,
        source_amount=payload.source_amount,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/api/v1/quotes/{quote_id}/audit",
    tags=["Quotes"],
)
async def get_quote_audit_trail(
    quote_id: UUID = Path(..., description="UUID of the quote."),
    quote_service: QuoteService = Depends(get_quote_service),
) -> dict:
    """Retrieve immutable audit events and snapshot link for a quote."""
    return await quote_service.get_audit_trail(quote_id)
