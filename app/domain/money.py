from decimal import Decimal, ROUND_HALF_UP

from app.domain.currency import Currency

CURRENCY_SCALES: dict[str, Decimal] = {
    "NGN": Decimal("0.01"),
    "USD": Decimal("0.01"),
    "GBP": Decimal("0.01"),
    "EUR": Decimal("0.01"),
}


def get_currency_scale(currency: Currency | str) -> Decimal:
    try:
        currency_code = currency.value if isinstance(currency, Currency) else currency
        return CURRENCY_SCALES[currency_code]
    except KeyError as exc:
        raise ValueError(f"Unsupported currency: {currency!r}.") from exc


def quantize_money(value: Decimal, currency: Currency | str) -> Decimal:
    return value.quantize(get_currency_scale(currency), rounding=ROUND_HALF_UP)


def quantize_rate(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def validate_currency_precision(amount: Decimal, currency: Currency | str) -> None:
    scale = get_currency_scale(currency)
    if amount.as_tuple().exponent < scale.as_tuple().exponent:
        decimal_places = -scale.as_tuple().exponent
        raise ValueError(
            f"source_amount must not have more than {decimal_places} decimal "
            f"places for {currency}."
        )
