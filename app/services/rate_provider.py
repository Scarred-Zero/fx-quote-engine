from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import random
import threading
from typing import Protocol

from app.domain.currency import Currency
from app.domain.money import quantize_rate
from app.domain.quote_lifecycle import normalize_utc


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


ANCHOR_USD_RATES: dict[Currency, Decimal] = {
    Currency.USD: Decimal("1.000000"),
    Currency.NGN: Decimal("1550.000000"),
    Currency.GBP: Decimal("0.785000"),
    Currency.EUR: Decimal("0.920000"),
}


@dataclass(frozen=True)
class RateFetchResult:
    rates_by_usd: dict[Currency, Decimal]
    as_of: datetime
    provider_name: str
    is_stale: bool = False
    from_cache: bool = False


class RateProvider(Protocol):
    @property
    def provider_name(self) -> str: ...

    def fetch_usd_rates(self, now: datetime) -> dict[Currency, Decimal]: ...


class SimulatedRateProvider:
    """Thread-safe simulated FX feed with periodic jitter and mean reversion."""

    def __init__(
        self,
        *,
        refresh_seconds: int = 15,
        seed: int | None = None,
        anchor_rates: dict[Currency, Decimal] | None = None,
        name: str = "simulated_fx_feed",
    ) -> None:
        if refresh_seconds <= 0:
            raise ValueError("refresh_seconds must be greater than zero.")
        self._provider_name = name
        self.refresh_seconds = refresh_seconds
        self._anchors = dict(anchor_rates or ANCHOR_USD_RATES)
        self._anchors[Currency.USD] = Decimal("1.000000")
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self._last_tick_at: datetime | None = None
        self._current_usd_rates: dict[Currency, Decimal] = dict(self._anchors)

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def _refresh_if_due_locked(self, now: datetime) -> None:
        if self._last_tick_at is None:
            self._current_usd_rates = dict(self._anchors)
            self._last_tick_at = now
            return

        elapsed = (now - self._last_tick_at).total_seconds()
        if elapsed < self.refresh_seconds:
            return

        ticks = int(elapsed // self.refresh_seconds)
        for _ in range(ticks):
            for currency, anchor in self._anchors.items():
                if currency == Currency.USD:
                    continue
                jitter_bps = self._rng.randint(-40, 40)
                jitter_factor = Decimal("1") + (Decimal(jitter_bps) / Decimal("10000"))
                mean_reversion = (anchor - self._current_usd_rates[currency]) * Decimal(
                    "0.15"
                )
                updated = (
                    self._current_usd_rates[currency] * jitter_factor
                ) + mean_reversion
                self._current_usd_rates[currency] = quantize_rate(
                    max(updated, anchor * Decimal("0.50"))
                )

        self._last_tick_at += timedelta(seconds=ticks * self.refresh_seconds)

    def fetch_usd_rates(self, now: datetime) -> dict[Currency, Decimal]:
        current_time = normalize_utc(now)
        with self._lock:
            self._refresh_if_due_locked(current_time)
            return dict(self._current_usd_rates)


class ResilientRateProvider:
    """Wraps a RateProvider with short-TTL caching, timeout protection, and fallback."""

    def __init__(
        self,
        upstream: RateProvider,
        *,
        cache_ttl_seconds: int = 15,
        max_stale_seconds: int = 120,
        fetch_timeout_seconds: float = 2.0,
        fallback_rates: dict[Currency, Decimal] | None = None,
    ) -> None:
        if cache_ttl_seconds < 0:
            raise ValueError("cache_ttl_seconds must be non-negative.")
        if max_stale_seconds < 0:
            raise ValueError("max_stale_seconds must be non-negative.")
        if fetch_timeout_seconds <= 0:
            raise ValueError("fetch_timeout_seconds must be greater than zero.")

        self._upstream = upstream
        self.cache_ttl_seconds = cache_ttl_seconds
        self.max_stale_seconds = max_stale_seconds
        self.fetch_timeout_seconds = fetch_timeout_seconds
        self._fallback_rates = dict(fallback_rates or ANCHOR_USD_RATES)
        self._fallback_rates[Currency.USD] = Decimal("1.000000")

        self._lock = threading.Lock()
        self._cached_rates: dict[Currency, Decimal] | None = None
        self._cached_at: datetime | None = None
        self._last_result: RateFetchResult | None = None

    @property
    def provider_name(self) -> str:
        return self._upstream.provider_name

    @property
    def last_result(self) -> RateFetchResult | None:
        with self._lock:
            return self._last_result

    def _call_upstream_with_timeout(self, now: datetime) -> dict[Currency, Decimal]:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self._upstream.fetch_usd_rates, now)
            try:
                rates = future.result(timeout=self.fetch_timeout_seconds)
            except FuturesTimeoutError as exc:
                future.cancel()
                raise TimeoutError(
                    f"Rate provider {self._upstream.provider_name!r} timed out "
                    f"after {self.fetch_timeout_seconds}s."
                ) from exc

        if not rates:
            raise ValueError("Rate provider returned an empty rate map.")

        normalized = dict(rates)
        normalized[Currency.USD] = Decimal("1.000000")
        for currency in Currency:
            if currency not in normalized or normalized[currency] <= Decimal("0"):
                raise ValueError(f"Invalid or missing rate for {currency.value}.")
        return normalized

    def get_rates(self, now: datetime) -> RateFetchResult:
        current_time = normalize_utc(now)

        with self._lock:
            if (
                self._cached_rates is not None
                and self._cached_at is not None
                and self.cache_ttl_seconds > 0
            ):
                age_seconds = (current_time - self._cached_at).total_seconds()
                if 0 <= age_seconds < self.cache_ttl_seconds:
                    result = RateFetchResult(
                        rates_by_usd=dict(self._cached_rates),
                        as_of=self._cached_at,
                        provider_name=self._upstream.provider_name,
                        is_stale=False,
                        from_cache=True,
                    )
                    self._last_result = result
                    return result

        try:
            fresh_rates = self._call_upstream_with_timeout(current_time)
            with self._lock:
                self._cached_rates = dict(fresh_rates)
                self._cached_at = current_time
                result = RateFetchResult(
                    rates_by_usd=dict(fresh_rates),
                    as_of=current_time,
                    provider_name=self._upstream.provider_name,
                    is_stale=False,
                    from_cache=False,
                )
                self._last_result = result
                return result
        except Exception:
            with self._lock:
                if self._cached_rates is not None and self._cached_at is not None:
                    stale_age = (current_time - self._cached_at).total_seconds()
                    if stale_age <= self.max_stale_seconds:
                        result = RateFetchResult(
                            rates_by_usd=dict(self._cached_rates),
                            as_of=self._cached_at,
                            provider_name=self._upstream.provider_name,
                            is_stale=True,
                            from_cache=True,
                        )
                        self._last_result = result
                        return result

                result = RateFetchResult(
                    rates_by_usd=dict(self._fallback_rates),
                    as_of=current_time,
                    provider_name=f"{self._upstream.provider_name}_fallback",
                    is_stale=True,
                    from_cache=False,
                )
                self._last_result = result
                return result
