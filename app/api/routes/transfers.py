from uuid import UUID

from fastapi import APIRouter, Depends, Path, status

from app.api.dependencies import get_idempotency_key, get_transfer_service
from app.schemas.transfer_record import TransferExecuteRequest, TransferReceiptResponse
from app.services.transfer_service import TransferService

router = APIRouter()


@router.post(
    "/api/v1/transfers/execute",
    response_model=TransferReceiptResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Transfers"],
)
async def execute_transfer(
    payload: TransferExecuteRequest,
    idempotency_key: str = Depends(get_idempotency_key),
    transfer_service: TransferService = Depends(get_transfer_service),
) -> TransferReceiptResponse:
    return await transfer_service.execute(payload.quote_id, idempotency_key)


@router.get(
    "/api/v1/transfers/{transfer_id}",
    response_model=TransferReceiptResponse,
    tags=["Transfers"],
)
async def get_transfer_receipt(
    transfer_id: UUID = Path(..., description="UUID of the executed transfer."),
    transfer_service: TransferService = Depends(get_transfer_service),
) -> TransferReceiptResponse:
    return await transfer_service.get_receipt(transfer_id)
