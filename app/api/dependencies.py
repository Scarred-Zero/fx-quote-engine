from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db_session
from app.repositories.unit_of_work import SqlAlchemyUnitOfWork
from app.services.fx_engine import FXEngine
from app.services.quote_service import QuoteService
from app.services.transfer_service import TransferService


get_db = get_db_session

default_fx_engine = FXEngine(
    spread_percentage=settings.spread_percentage,
    fee_percentage=settings.fee_percentage,
    quote_ttl_seconds=settings.quote_ttl_seconds,
    rate_refresh_seconds=settings.rate_refresh_seconds,
)


def get_fx_engine(request: Request) -> FXEngine:
    engine_instance = getattr(request.app.state, "fx_engine", None)
    if isinstance(engine_instance, FXEngine):
        return engine_instance
    return default_fx_engine


def get_quote_service(
    db: AsyncSession = Depends(get_db),
    fx_engine: FXEngine = Depends(get_fx_engine),
) -> QuoteService:
    return QuoteService(SqlAlchemyUnitOfWork(db), fx_engine)


def get_transfer_service(
    db: AsyncSession = Depends(get_db),
    fx_engine: FXEngine = Depends(get_fx_engine),
) -> TransferService:
    return TransferService(
        SqlAlchemyUnitOfWork(db),
        clock=fx_engine.current_time_utc,
    )


def get_idempotency_key(
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        description="Unique client key ensuring idempotent transfer execution.",
    ),
) -> str:
    return idempotency_key


def get_optional_idempotency_key(
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        description="Optional unique client key for replay-safe quote creation.",
    ),
) -> str | None:
    return idempotency_key
