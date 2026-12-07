from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.domain.currency import Currency
from app.domain.quote_lifecycle import TransferStatus

if TYPE_CHECKING:
    from app.models.quote_record import QuoteRecord


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TransferRecord(Base):
    __tablename__ = "transfers"

    transfer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    quote_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("quotes.quote_id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True, index=True
    )
    source_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    target_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    source_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    total_fee_source: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    net_source_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    client_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    status: Mapped[TransferStatus] = mapped_column(
        SAEnum(TransferStatus, name="transfer_status_enum", native_enum=False),
        nullable=False,
        default=TransferStatus.SETTLED,
    )
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    quote: Mapped["QuoteRecord"] = relationship(back_populates="transfer")
