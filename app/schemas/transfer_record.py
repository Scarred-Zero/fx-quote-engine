from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.common import Currency, TransferStatus


class TransferExecuteRequest(BaseModel):
    quote_id: UUID


class TransferReceiptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transfer_id: UUID
    quote_id: UUID
    idempotency_key: str
    source_currency: Currency
    target_currency: Currency
    source_amount: Decimal
    total_fee_source: Decimal
    net_source_amount: Decimal
    client_rate: Decimal
    target_amount: Decimal
    status: TransferStatus
    executed_at: datetime
    idempotent_replay: bool = False
