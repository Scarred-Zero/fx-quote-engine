from datetime import datetime, timezone

import pytest

from app.domain.exceptions import InvalidStateTransition
from app.domain.quote_lifecycle import (
    can_transition_quote_status,
    can_transition_transfer_status,
    is_quote_expired,
    normalize_utc,
    validate_quote_transition,
)


def test_naive_and_aware_datetimes_are_compared_as_utc() -> None:
    naive_expiry = datetime(2026, 12, 7, 12, 0)
    utc_expiry = naive_expiry.replace(tzinfo=timezone.utc)

    assert normalize_utc(naive_expiry) == utc_expiry
    assert is_quote_expired(naive_expiry, utc_expiry)
    assert not is_quote_expired(
        naive_expiry,
        datetime(2026, 12, 7, 11, 59, tzinfo=timezone.utc),
    )


def test_quote_transition_matrix_is_strict() -> None:
    assert can_transition_quote_status("ACTIVE", "USED")
    assert can_transition_quote_status("ACTIVE", "EXPIRED")
    assert not can_transition_quote_status("USED", "EXPIRED")
    assert not can_transition_quote_status("EXPIRED", "ACTIVE")

    with pytest.raises(InvalidStateTransition):
        validate_quote_transition("USED", "EXPIRED")


def test_settled_transfers_have_no_outgoing_transitions() -> None:
    assert not can_transition_transfer_status("SETTLED", "SETTLED")
