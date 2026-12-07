from datetime import datetime, timezone
from decimal import Decimal
import uuid

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.domain.currency import Currency
from app.domain.quote_lifecycle import QuoteStatus


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class QuoteAuditEvent(Base):
    __tablename__ = "quote_audit_events"
    __table_args__ = (
        Index(
            "ix_quote_audit_events_quote_occurred",
            "quote_id",
            "occurred_at",
        ),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    quote_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("quotes.quote_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[QuoteStatus | None] = mapped_column(
        SAEnum(QuoteStatus, name="quote_status_enum", native_enum=False),
        nullable=True,
    )
    to_status: Mapped[QuoteStatus] = mapped_column(
        SAEnum(QuoteStatus, name="quote_status_enum", native_enum=False),
        nullable=False,
    )
    source_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    target_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    source_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    net_source_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    mid_market_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    client_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    spread_percentage: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    total_fee_source: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False, default="api")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    quote = relationship("QuoteRecord", back_populates="audit_events")
