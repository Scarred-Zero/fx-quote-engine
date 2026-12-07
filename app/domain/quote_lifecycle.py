from datetime import datetime, timezone
from enum import Enum

from app.domain.exceptions import InvalidStateTransition


class QuoteStatus(str, Enum):
    ACTIVE = "ACTIVE"
    USED = "USED"
    EXPIRED = "EXPIRED"


class TransferStatus(str, Enum):
    SETTLED = "SETTLED"


QUOTE_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "ACTIVE": frozenset({"USED", "EXPIRED"}),
    "USED": frozenset(),
    "EXPIRED": frozenset(),
}

TRANSFER_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "SETTLED": frozenset(),
}


def _status_value(status: str | Enum) -> str:
    return status.value if isinstance(status, Enum) else status


def can_transition_quote_status(current: str | Enum, target: str | Enum) -> bool:
    return _status_value(target) in QUOTE_STATUS_TRANSITIONS.get(
        _status_value(current), frozenset()
    )


def can_transition_transfer_status(current: str | Enum, target: str | Enum) -> bool:
    return _status_value(target) in TRANSFER_STATUS_TRANSITIONS.get(
        _status_value(current), frozenset()
    )


def validate_quote_transition(current: str | Enum, target: str | Enum) -> None:
    if not can_transition_quote_status(current, target):
        raise InvalidStateTransition(
            f"Quote status cannot transition from {_status_value(current)} "
            f"to {_status_value(target)}."
        )


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_quote_expired(expires_at: datetime, now: datetime) -> bool:
    return normalize_utc(expires_at) <= normalize_utc(now)
