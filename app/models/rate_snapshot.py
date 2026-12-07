from datetime import datetime, timezone
from decimal import Decimal
import uuid

from sqlalchemy import DateTime, Enum as SAEnum, Index, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.domain.currency import Currency


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RateSnapshot(Base):
    __tablename__ = "rate_snapshots"
    __table_args__ = (
        Index(
            "ix_rate_snapshots_pair_captured",
            "source_currency",
            "target_currency",
            "captured_at",
        ),
    )

    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    source_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    target_currency: Mapped[Currency] = mapped_column(
        SAEnum(Currency, name="currency_enum", native_enum=False), nullable=False
    )
    mid_market_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    client_rate: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    spread_percentage: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    provider_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="fx_engine"
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
