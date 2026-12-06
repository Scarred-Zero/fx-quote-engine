from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID

from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db_session, init_db
from app.models.quote_record import QuoteRecord
from app.models.transfer_record import TransferRecord
from app.schemas.common import (
    Currency,
    ErrorDetail,
    ErrorResponse,
    QuoteStatus,
    RatesResponse,
    TransferStatus,
)
from app.schemas.quote_record import QuoteCreateRequest, QuoteResponse
from app.schemas.transfer_record import TransferExecuteRequest, TransferReceiptResponse
from app.services.fx_engine import FXEngine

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not hasattr(app.state, "fx_engine"):
        app.state.fx_engine = default_fx_engine
    await init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="High-precision FX rate engine, 60s TTL quote locking, and idempotent transfer settlement.",
    lifespan=lifespan,
)


def _error_payload(
    code: str,
    message: str,
    request_id: str | None = None,
    field: str | None = None,
) -> dict:
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message, field=field),
        request_id=request_id,
        timestamp=datetime.now(timezone.utc),
    )
    return payload.model_dump(mode="json")


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    request_id = request.headers.get("X-Request-ID")
    detail = exc.detail
    if isinstance(detail, dict):
        code = detail.get("code", f"HTTP_{exc.status_code}")
        message = detail.get("message", str(detail))
        field = detail.get("field")
    else:
        code = f"HTTP_{exc.status_code}"
        message = str(detail)
        field = None

    return JSONResponse(
        status_code=exc.status_code,
        content=_error_payload(
            code=code, message=message, request_id=request_id, field=field
        ),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    request_id = request.headers.get("X-Request-ID")
    first_error = exc.errors()[0] if exc.errors() else {}
    loc = first_error.get("loc", [])
    field = ".".join(str(part) for part in loc if part != "body") or None
    message = first_error.get("msg", "Validation failed.")

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=_error_payload(
            code="VALIDATION_ERROR",
            message=message,
            request_id=request_id,
            field=field,
        ),
    )


@app.get("/health", tags=["System"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/rates", response_model=RatesResponse, tags=["FX Rates"])
async def get_rates(
    base_currency: Currency = Query(default=Currency.USD),
    fx_engine: FXEngine = Depends(get_fx_engine),
) -> RatesResponse:
    return fx_engine.get_all_rates(base_currency=base_currency)


@app.post(
    "/api/v1/quotes",
    response_model=QuoteResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Quotes"],
)
async def create_quote(
    payload: QuoteCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    fx_engine: FXEngine = Depends(get_fx_engine),
) -> QuoteResponse:
    try:
        calc = fx_engine.build_quote(
            source_currency=payload.source_currency,
            target_currency=payload.target_currency,
            source_amount=payload.source_amount,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_QUOTE_PARAMETERS", "message": str(exc)},
        ) from exc

    record = QuoteRecord(
        quote_id=calc.quote_id,
        source_currency=calc.source_currency,
        target_currency=calc.target_currency,
        source_amount=calc.source_amount,
        mid_market_rate=calc.mid_market_rate,
        client_rate=calc.client_rate,
        spread_percentage=calc.spread_percentage,
        fee_percentage=calc.fee_percentage,
        flat_fee_source=calc.flat_fee_source,
        total_fee_source=calc.total_fee_source,
        net_source_amount=calc.net_source_amount,
        target_amount=calc.target_amount,
        status=calc.status,
        created_at=calc.created_at,
        expires_at=calc.expires_at,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return QuoteResponse(
        quote_id=record.quote_id,
        source_currency=record.source_currency,
        target_currency=record.target_currency,
        source_amount=record.source_amount,
        mid_market_rate=record.mid_market_rate,
        client_rate=record.client_rate,
        spread_percentage=record.spread_percentage,
        fee_percentage=record.fee_percentage,
        flat_fee_source=record.flat_fee_source,
        total_fee_source=record.total_fee_source,
        net_source_amount=record.net_source_amount,
        target_amount=record.target_amount,
        status=record.status,
        created_at=record.created_at,
        expires_at=record.expires_at,
        ttl_seconds=fx_engine.quote_ttl_seconds,
    )


@app.post(
    "/api/v1/transfers/execute",
    response_model=TransferReceiptResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Transfers"],
)
async def execute_transfer(
    payload: TransferExecuteRequest,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        description="Unique client key ensuring idempotent transfer execution.",
    ),
    db: AsyncSession = Depends(get_db_session),
    fx_engine: FXEngine = Depends(get_fx_engine),
) -> TransferReceiptResponse:
    existing_transfer_stmt = select(TransferRecord).where(
        TransferRecord.idempotency_key == idempotency_key
    )
    existing_transfer = (await db.execute(existing_transfer_stmt)).scalar_one_or_none()
    if existing_transfer is not None:
        return TransferReceiptResponse.model_validate(
            existing_transfer, update={"idempotent_replay": True}
        )

    quote_stmt = select(QuoteRecord).where(QuoteRecord.quote_id == payload.quote_id)
    quote = (await db.execute(quote_stmt)).scalar_one_or_none()
    if quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUOTE_NOT_FOUND", "message": "Quote does not exist."},
        )

    if quote.status == QuoteStatus.USED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "QUOTE_ALREADY_USED",
                "message": "Quote has already been executed and cannot be reused.",
            },
        )

    cached_entry = fx_engine.ttl_cache.get(quote.quote_id)
    expired_in_cache = (
        cached_entry is not None and cached_entry.status == QuoteStatus.EXPIRED
    )
    expired_by_clock = fx_engine.is_quote_expired(quote.expires_at)

    if quote.status == QuoteStatus.EXPIRED or expired_in_cache or expired_by_clock:
        quote.status = QuoteStatus.EXPIRED
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={
                "code": "QUOTE_EXPIRED",
                "message": "Quote expired. Request a new quote to lock current FX rates.",
            },
        )

    quote.status = QuoteStatus.USED
    fx_engine.ttl_cache.mark_used(quote.quote_id)

    transfer = TransferRecord(
        quote_id=quote.quote_id,
        idempotency_key=idempotency_key,
        source_currency=quote.source_currency,
        target_currency=quote.target_currency,
        source_amount=quote.source_amount,
        total_fee_source=quote.total_fee_source,
        net_source_amount=quote.net_source_amount,
        client_rate=quote.client_rate,
        target_amount=quote.target_amount,
        status=TransferStatus.SETTLED,
    )
    db.add(transfer)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raced_transfer = (
            await db.execute(
                select(TransferRecord).where(
                    TransferRecord.idempotency_key == idempotency_key
                )
            )
        ).scalar_one_or_none()
        if raced_transfer is not None:
            return TransferReceiptResponse.model_validate(
                raced_transfer, update={"idempotent_replay": True}
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "QUOTE_CONFLICT",
                "message": "Quote was concurrently executed or idempotency conflict occurred.",
            },
        ) from exc

    await db.refresh(transfer)
    return TransferReceiptResponse.model_validate(
        transfer, update={"idempotent_replay": False}
    )


@app.get(
    "/api/v1/transfers/{transfer_id}",
    response_model=TransferReceiptResponse,
    tags=["Transfers"],
)
async def get_transfer_receipt(
    transfer_id: UUID = Path(..., description="UUID of the executed transfer."),
    db: AsyncSession = Depends(get_db_session),
) -> TransferReceiptResponse:
    stmt = select(TransferRecord).where(TransferRecord.transfer_id == transfer_id)
    transfer = (await db.execute(stmt)).scalar_one_or_none()
    if transfer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "TRANSFER_NOT_FOUND",
                "message": "Transfer receipt not found.",
            },
        )
    return TransferReceiptResponse.model_validate(
        transfer, update={"idempotent_replay": False}
    )
