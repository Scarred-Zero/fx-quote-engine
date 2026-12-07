from decimal import Decimal

import pytest

from app.domain.money import (
    CURRENCY_SCALES,
    get_currency_scale,
    quantize_money,
    quantize_rate,
    validate_currency_precision,
)


def test_currency_specific_quantization_uses_half_up() -> None:
    assert quantize_money(Decimal("1.005"), "USD") == Decimal("1.01")
    assert quantize_money(Decimal("1.025"), "NGN") == Decimal("1.03")
    assert quantize_rate(Decimal("1.2345675")) == Decimal("1.234568")


def test_scales_support_zero_and_three_decimal_currencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(CURRENCY_SCALES, "JPY", Decimal("1"))
    monkeypatch.setitem(CURRENCY_SCALES, "KWD", Decimal("0.001"))

    assert get_currency_scale("JPY") == Decimal("1")
    assert quantize_money(Decimal("2.5"), "JPY") == Decimal("3")
    assert quantize_money(Decimal("1.2345"), "KWD") == Decimal("1.235")


def test_currency_precision_is_validated_without_external_dependencies() -> None:
    validate_currency_precision(Decimal("12.34"), "USD")

    with pytest.raises(ValueError, match="decimal places"):
        validate_currency_precision(Decimal("12.345"), "USD")
    with pytest.raises(ValueError, match="Unsupported currency"):
        get_currency_scale("XYZ")
