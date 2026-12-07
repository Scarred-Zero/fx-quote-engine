from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.domain.currency import Currency
from app.domain.quote_lifecycle import QuoteStatus

if TYPE_CHECKING:
    from app.models.quote_audit_event import QuoteAuditEvent
    from app.models.rate_snapshot import RateSnapshot
    from app.models.transfer_record import TransferRecord


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class QuoteRecord(Base):
    __tablename__ = "quotes"

    quote_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    rate_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("rate_snapshots.snapshot_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    target_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    source_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    mid_market_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    client_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    spread_percentage: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    fee_percentage: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    flat_fee_source: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    total_fee_source: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    net_source_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    status: Mapped[QuoteStatus] = mapped_column(
        SAEnum(QuoteStatus, name="quote_status_enum", native_enum=False),
        nullable=False,
        default=QuoteStatus.ACTIVE,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    rate_snapshot: Mapped["RateSnapshot | None"] = relationship()
    transfer: Mapped["TransferRecord | None"] = relationship(
        back_populates="quote", uselist=False
    )
    audit_events: Mapped[list["QuoteAuditEvent"]] = relationship(
        back_populates="quote",
        order_by="QuoteAuditEvent.occurred_at",
    )
