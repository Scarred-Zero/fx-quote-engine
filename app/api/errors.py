from datetime import datetime, timezone
from typing import Type

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.observability import log_event
from app.domain.exceptions import (
    DomainError,
    IdempotencyConflict,
    InvalidQuoteParameters,
    InvalidStateTransition,
    QuoteAlreadyUsed,
    QuoteConflict,
    QuoteExpired,
    QuoteNotFound,
    TransferNotFound,
)
from app.schemas.common import ErrorDetail, ErrorResponse

_DOMAIN_ERROR_DETAILS: dict[Type[DomainError], tuple[int, str]] = {
    InvalidQuoteParameters: (
        status.HTTP_400_BAD_REQUEST,
        "INVALID_QUOTE_PARAMETERS",
    ),
    IdempotencyConflict: (
        status.HTTP_409_CONFLICT,
        "IDEMPOTENCY_CONFLICT",
    ),
    QuoteNotFound: (status.HTTP_404_NOT_FOUND, "QUOTE_NOT_FOUND"),
    TransferNotFound: (status.HTTP_404_NOT_FOUND, "TRANSFER_NOT_FOUND"),
    QuoteAlreadyUsed: (status.HTTP_409_CONFLICT, "QUOTE_ALREADY_USED"),
    QuoteConflict: (status.HTTP_409_CONFLICT, "QUOTE_CONFLICT"),
    InvalidStateTransition: (status.HTTP_409_CONFLICT, "QUOTE_CONFLICT"),
    QuoteExpired: (status.HTTP_410_GONE, "QUOTE_EXPIRED"),
}


def _resolve_request_id(request: Request) -> str | None:
    state_id = getattr(request.state, "request_id", None)
    if isinstance(state_id, str) and state_id:
        return state_id
    return request.headers.get("X-Request-ID")


def _resolve_domain_error(exc: DomainError) -> tuple[int, str]:
    for cls in type(exc).__mro__:
        if cls in _DOMAIN_ERROR_DETAILS:
            return _DOMAIN_ERROR_DETAILS[cls]
    return (status.HTTP_400_BAD_REQUEST, "DOMAIN_ERROR")


def _error_payload(
    code: str,
    message: str,
    request_id: str | None = None,
    field: str | None = None,
) -> dict[str, object]:
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message, field=field),
        request_id=request_id,
        timestamp=datetime.now(timezone.utc),
    )
    return payload.model_dump(mode="json")


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    request_id = _resolve_request_id(request)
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
            code=str(code),
            message=str(message),
            request_id=request_id,
            field=str(field) if field is not None else None,
        ),
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    request_id = _resolve_request_id(request)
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


async def domain_exception_handler(request: Request, exc: DomainError) -> JSONResponse:
    request_id = _resolve_request_id(request)
    status_code, code = _resolve_domain_error(exc)
    return JSONResponse(
        status_code=status_code,
        content=_error_payload(
            code=code,
            message=str(exc),
            request_id=request_id,
        ),
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = _resolve_request_id(request)
    log_event(
        "unhandled_exception",
        request_id=request_id,
        path=request.url.path,
        error_type=type(exc).__name__,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=_error_payload(
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected error occurred while processing the request.",
            request_id=request_id,
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(DomainError, domain_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
