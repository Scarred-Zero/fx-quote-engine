from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID, uuid4

from app.core.config import settings
from app.domain.currency import Currency
from app.domain.money import CURRENCY_SCALES, quantize_money, quantize_rate
from app.domain.quote_lifecycle import QuoteStatus, normalize_utc
from app.schemas.common import CurrencyPairRate, RatesResponse
from app.services.rate_provider import (
    ANCHOR_USD_RATES,
    RateFetchResult,
    RateProvider,
    ResilientRateProvider,
    SimulatedRateProvider,
)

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
    """Resilient FX rate consumer and deterministic quote-pricing service."""

    ANCHOR_USD_RATES: dict[Currency, Decimal] = dict(ANCHOR_USD_RATES)

    def __init__(
        self,
        spread_percentage: Decimal = settings.spread_percentage,
        fee_percentage: Decimal = settings.fee_percentage,
        quote_ttl_seconds: int = settings.quote_ttl_seconds,
        rate_refresh_seconds: int = settings.rate_refresh_seconds,
        seed: int | None = None,
        clock: Callable[[], datetime] = utc_now,
        flat_fees_by_source: Mapping[Currency | str, Decimal] | None = None,
        rate_provider: RateProvider | ResilientRateProvider | None = None,
        cache_ttl_seconds: int | None = None,
        max_stale_seconds: int = 120,
        fetch_timeout_seconds: float = 2.0,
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

        effective_cache_ttl = (
            cache_ttl_seconds if cache_ttl_seconds is not None else rate_refresh_seconds
        )
        if isinstance(rate_provider, ResilientRateProvider):
            self._rate_provider = rate_provider
        else:
            upstream = rate_provider or SimulatedRateProvider(
                refresh_seconds=rate_refresh_seconds,
                seed=seed,
                anchor_rates=self.ANCHOR_USD_RATES,
            )
            self._rate_provider = ResilientRateProvider(
                upstream=upstream,
                cache_ttl_seconds=effective_cache_ttl,
                max_stale_seconds=max_stale_seconds,
                fetch_timeout_seconds=fetch_timeout_seconds,
                fallback_rates=self.ANCHOR_USD_RATES,
            )

    def current_time_utc(self) -> datetime:
        return normalize_utc(self._clock())

    @property
    def rate_status(self) -> RateFetchResult | None:
        return self._rate_provider.last_result

    def _fetch_rate_snapshot(self, now: datetime | None = None) -> RateFetchResult:
        current_time = normalize_utc(now if now is not None else self._clock())
        return self._rate_provider.get_rates(current_time)

    def get_mid_market_rate(
        self, source: Currency, target: Currency, now: datetime | None = None
    ) -> tuple[Decimal, datetime]:
        if source == target:
            raise ValueError("Source and target currencies must differ.")

        current_time = normalize_utc(now if now is not None else self._clock())
        snapshot = self._fetch_rate_snapshot(current_time)
        usd_per_source = snapshot.rates_by_usd[source]
        usd_per_target = snapshot.rates_by_usd[target]
        raw_cross_rate = usd_per_target / usd_per_source
        return quantize_rate(raw_cross_rate), snapshot.as_of

    def apply_spread_to_rate(self, mid_market_rate: Decimal) -> Decimal:
        spread_multiplier = Decimal("1") - (self.spread_percentage / Decimal("100"))
        return quantize_rate(mid_market_rate * spread_multiplier)

    def get_all_rates(self, base_currency: Currency = Currency.USD) -> RatesResponse:
        now = self.current_time_utc()
        snapshot = self._fetch_rate_snapshot(now)
        as_of = snapshot.as_of

        pairs: list[CurrencyPairRate] = []
        spread_bps = int(
            (self.spread_percentage * Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        for target in Currency:
            if target == base_currency:
                continue
            usd_per_base = snapshot.rates_by_usd[base_currency]
            usd_per_target = snapshot.rates_by_usd[target]
            mid_rate = quantize_rate(usd_per_target / usd_per_base)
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
                    as_of=as_of,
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
        """Calculate a quote with deterministic, currency-aware rounding."""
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
        percentage_fee_raw = source_amount * (self.fee_percentage / Decimal("100"))
        percentage_fee = quantize_money(percentage_fee_raw, source_currency)
        total_fee = quantize_money(flat_fee + percentage_fee, source_currency)

        if total_fee >= source_amount:
            raise ValueError("source_amount is too small to cover transfer fees.")

        net_source_amount = quantize_money(source_amount - total_fee, source_currency)
        target_amount = quantize_money(net_source_amount * client_rate, target_currency)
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
