from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import random
import threading
from uuid import UUID, uuid4

from app.core.config import settings
from app.domain.currency import Currency
from app.domain.money import CURRENCY_SCALES, quantize_money, quantize_rate
from app.domain.quote_lifecycle import QuoteStatus, normalize_utc
from app.schemas.common import CurrencyPairRate, RatesResponse

__all__ = [
    "CURRENCY_SCALES",
    "CalculatedQuote",
    "FXEngine",
    "quantize_money",
    "quantize_rate",
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class CalculatedQuote:
    quote_id: UUID
    source_currency: Currency
    target_currency: Currency
    source_amount: Decimal
    mid_market_rate: Decimal
    client_rate: Decimal
    spread_percentage: Decimal
    fee_percentage: Decimal
    flat_fee_source: Decimal
    total_fee_source: Decimal
    net_source_amount: Decimal
    target_amount: Decimal
    status: QuoteStatus
    created_at: datetime
    expires_at: datetime
    ttl_seconds: int


class FXEngine:
    """Rate provider and deterministic quote-pricing service."""

    ANCHOR_USD_RATES: dict[Currency, Decimal] = {
        Currency.USD: Decimal("1.000000"),
        Currency.NGN: Decimal("1550.000000"),
        Currency.GBP: Decimal("0.785000"),
        Currency.EUR: Decimal("0.920000"),
    }

    def __init__(
        self,
        spread_percentage: Decimal = settings.spread_percentage,
        fee_percentage: Decimal = settings.fee_percentage,
        quote_ttl_seconds: int = settings.quote_ttl_seconds,
        rate_refresh_seconds: int = settings.rate_refresh_seconds,
        seed: int | None = None,
        clock: Callable[[], datetime] = utc_now,
        flat_fees_by_source: Mapping[Currency | str, Decimal] | None = None,
    ) -> None:
        self.spread_percentage = spread_percentage
        self.fee_percentage = fee_percentage
        self.quote_ttl_seconds = quote_ttl_seconds
        self.rate_refresh_seconds = rate_refresh_seconds
        self.flat_fees_by_source = {
            Currency(currency): amount
            for currency, amount in settings.flat_fees_by_source.items()
        }
        if flat_fees_by_source is not None:
            for currency, amount in flat_fees_by_source.items():
                try:
                    normalized_currency = Currency(currency)
                except ValueError as exc:
                    raise ValueError(f"Unsupported currency: {currency!r}.") from exc
                self.flat_fees_by_source[normalized_currency] = amount
        self._clock = clock
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self._last_tick_at: datetime | None = None
        self._current_usd_rates: dict[Currency, Decimal] = dict(self.ANCHOR_USD_RATES)

    def current_time_utc(self) -> datetime:
        return normalize_utc(self._clock())

    def _refresh_rates_if_due_locked(self, now: datetime) -> None:
        if self._last_tick_at is None:
            self._current_usd_rates = dict(self.ANCHOR_USD_RATES)
            self._last_tick_at = now
            return

        elapsed = (now - self._last_tick_at).total_seconds()
        if elapsed < self.rate_refresh_seconds:
            return

        ticks = int(elapsed // self.rate_refresh_seconds)
        for _ in range(ticks):
            for currency, anchor in self.ANCHOR_USD_RATES.items():
                if currency == Currency.USD:
                    continue
                jitter_bps = self._rng.randint(-40, 40)
                jitter_factor = Decimal("1") + (
                    Decimal(jitter_bps) / Decimal("10000")
                )
                mean_reversion = (anchor - self._current_usd_rates[currency]) * Decimal(
                    "0.15"
                )
                updated = (
                    self._current_usd_rates[currency] * jitter_factor
                ) + mean_reversion
                self._current_usd_rates[currency] = quantize_rate(
                    max(updated, anchor * Decimal("0.50"))
                )

        self._last_tick_at += timedelta(
            seconds=ticks * self.rate_refresh_seconds
        )

    def get_mid_market_rate(
        self, source: Currency, target: Currency, now: datetime | None = None
    ) -> tuple[Decimal, datetime]:
        if source == target:
            raise ValueError("Source and target currencies must differ.")

        current_time = normalize_utc(now if now is not None else self._clock())
        with self._lock:
            self._refresh_rates_if_due_locked(current_time)
            usd_per_source = self._current_usd_rates[source]
            usd_per_target = self._current_usd_rates[target]
            raw_cross_rate = usd_per_target / usd_per_source
            return quantize_rate(raw_cross_rate), current_time

    def apply_spread_to_rate(self, mid_market_rate: Decimal) -> Decimal:
        spread_multiplier = Decimal("1") - (
            self.spread_percentage / Decimal("100")
        )
        return quantize_rate(mid_market_rate * spread_multiplier)

    def get_all_rates(self, base_currency: Currency = Currency.USD) -> RatesResponse:
        now = self.current_time_utc()
        with self._lock:
            self._refresh_rates_if_due_locked(now)
            tick_time = self._last_tick_at or now

        pairs: list[CurrencyPairRate] = []
        spread_bps = int(
            (self.spread_percentage * Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        for target in Currency:
            if target == base_currency:
                continue
            mid_rate, _ = self.get_mid_market_rate(
                base_currency, target, now=tick_time
            )
            client_rate = self.apply_spread_to_rate(mid_rate)
            pairs.append(
                CurrencyPairRate(
                    pair=f"{base_currency.value}/{target.value}",
                    source_currency=base_currency,
                    target_currency=target,
                    mid_market_rate=mid_rate,
                    client_rate=client_rate,
                    spread_bps=spread_bps,
                    spread_percentage=self.spread_percentage,
                    as_of=tick_time,
                )
            )

        return RatesResponse(
            base_currency=base_currency,
            spread_percentage=self.spread_percentage,
            refresh_interval_seconds=self.rate_refresh_seconds,
            rates=pairs,
        )

    def build_quote(
        self,
        source_currency: Currency,
        target_currency: Currency,
        source_amount: Decimal,
    ) -> CalculatedQuote:
        """Calculate a quote with deterministic, currency-aware rounding.

        Quantize the source amount first, calculate the raw percentage fee
        from that amount, then quantize the flat fee, percentage fee, and
        total fee in the source currency. Reject fees greater than or equal
        to the source amount, subtract and quantize the net amount, quantize
        the client rate to six decimal places before multiplication, and
        finally quantize the target amount to its currency scale. All
        quantization uses ROUND_HALF_UP.
        """
        if source_amount <= Decimal("0"):
            raise ValueError("source_amount must be greater than zero.")
        if source_currency == target_currency:
            raise ValueError("source_currency and target_currency must be different.")

        source_amount = quantize_money(source_amount, source_currency)
        mid_rate, created_at = self.get_mid_market_rate(
            source_currency, target_currency
        )
        client_rate = quantize_rate(self.apply_spread_to_rate(mid_rate))

        flat_fee = quantize_money(
            self.flat_fees_by_source[source_currency], source_currency
        )
        percentage_fee_raw = source_amount * (
            self.fee_percentage / Decimal("100")
        )
        percentage_fee = quantize_money(percentage_fee_raw, source_currency)
        total_fee = quantize_money(flat_fee + percentage_fee, source_currency)

        if total_fee >= source_amount:
            raise ValueError("source_amount is too small to cover transfer fees.")

        net_source_amount = quantize_money(
            source_amount - total_fee, source_currency
        )
        target_amount = quantize_money(
            net_source_amount * client_rate, target_currency
        )
        expires_at = created_at + timedelta(seconds=self.quote_ttl_seconds)

        return CalculatedQuote(
            quote_id=uuid4(),
            source_currency=source_currency,
            target_currency=target_currency,
            source_amount=source_amount,
            mid_market_rate=mid_rate,
            client_rate=client_rate,
            spread_percentage=self.spread_percentage,
            fee_percentage=self.fee_percentage,
            flat_fee_source=flat_fee,
            total_fee_source=total_fee,
            net_source_amount=net_source_amount,
            target_amount=target_amount,
            status=QuoteStatus.ACTIVE,
            created_at=created_at,
            expires_at=expires_at,
            ttl_seconds=self.quote_ttl_seconds,
        )
