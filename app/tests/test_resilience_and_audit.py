import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import time
from pathlib import Path
from uuid import UUID

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db_session
from app.domain.currency import Currency
from app.models.quote_audit_event import QuoteAuditEvent
from app.models.quote_record import QuoteRecord
from app.models.rate_snapshot import RateSnapshot
from app.models.transfer_record import TransferRecord
from app.services.fx_engine import FXEngine
from app.services.rate_provider import ResilientRateProvider, SimulatedRateProvider
from main import app, get_fx_engine


class Clock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        self.current = self.current + timedelta(seconds=seconds)


class FlakyProvider:
    def __init__(self, inner: SimulatedRateProvider) -> None:
        self.provider_name = "flaky_upstream"
        self._inner = inner
        self.should_fail = False
        self.delay_seconds = 0.0

    def fetch_usd_rates(self, now: datetime) -> dict[Currency, Decimal]:
        if self.delay_seconds > 0:
            time.sleep(self.delay_seconds)
        if self.should_fail:
            raise RuntimeError("upstream FX feed unavailable")
        return self._inner.fetch_usd_rates(now)


def test_resilient_provider_caches_and_falls_back_to_stale_or_anchor() -> None:
    clock = Clock(datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc))
    upstream = FlakyProvider(SimulatedRateProvider(refresh_seconds=15, seed=7))
    provider = ResilientRateProvider(
        upstream=upstream,
        cache_ttl_seconds=15,
        max_stale_seconds=60,
        fetch_timeout_seconds=0.2,
    )

    first = provider.get_rates(clock.now())
    assert first.is_stale is False
    assert first.from_cache is False

    # Within cache TTL, served from cache without hitting upstream again
    upstream.should_fail = True
    clock.advance(5)
    cached = provider.get_rates(clock.now())
    assert cached.from_cache is True
    assert cached.is_stale is False
    assert cached.rates_by_usd == first.rates_by_usd

    # Cache TTL elapsed, upstream failing, within max_stale_seconds -> stale cache
    clock.advance(15)
    stale = provider.get_rates(clock.now())
    assert stale.from_cache is True
    assert stale.is_stale is True
    assert stale.rates_by_usd == first.rates_by_usd

    # Beyond max_stale_seconds with upstream failing -> anchor fallback
    clock.advance(60)
    fallback = provider.get_rates(clock.now())
    assert fallback.is_stale is True
    assert fallback.from_cache is False
    assert fallback.provider_name.endswith("_fallback")
    assert fallback.rates_by_usd[Currency.NGN] == Decimal("1550.000000")


def test_resilient_provider_times_out_slow_upstream() -> None:
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    upstream = FlakyProvider(SimulatedRateProvider(refresh_seconds=15, seed=7))
    upstream.delay_seconds = 0.5
    provider = ResilientRateProvider(
        upstream=upstream,
        cache_ttl_seconds=0,
        max_stale_seconds=0,
        fetch_timeout_seconds=0.05,
    )

    result = provider.get_rates(now)
    assert result.is_stale is True
    assert result.provider_name.endswith("_fallback")


@pytest_asyncio.fixture
async def audit_env(
    tmp_path: Path,
) -> AsyncGenerator[tuple[AsyncClient, Clock, async_sessionmaker[AsyncSession]], None]:
    db_path = tmp_path / "audit_test.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
        future=True,
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    clock = Clock(datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc))
    fx_engine = FXEngine(
        spread_percentage=Decimal("1.50"),
        fee_percentage=Decimal("0.50"),
        quote_ttl_seconds=60,
        rate_refresh_seconds=15,
        seed=42,
        clock=clock.now,
    )
    app.state.fx_engine = fx_engine

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    def override_get_fx_engine() -> FXEngine:
        return fx_engine

    app.dependency_overrides[get_db_session] = override_get_db
    app.dependency_overrides[get_fx_engine] = override_get_fx_engine

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, clock, session_factory

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_audit_trail_records_creation_and_transfer_settlement(
    audit_env: tuple[AsyncClient, Clock, async_sessionmaker[AsyncSession]],
) -> None:
    client, _, session_factory = audit_env

    quote_res = await client.post(
        "/api/v1/quotes",
        headers={"Idempotency-Key": "audit-quote-key-001"},
        json={
            "source_currency": "USD",
            "target_currency": "NGN",
            "source_amount": "200.00",
        },
    )
    assert quote_res.status_code == 201
    quote_id = UUID(quote_res.json()["quote_id"])

    exec_res = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "audit-transfer-key-001"},
        json={"quote_id": str(quote_id)},
    )
    assert exec_res.status_code == 201

    async with session_factory() as session:
        quote = (
            await session.execute(
                select(QuoteRecord).where(QuoteRecord.quote_id == quote_id)
            )
        ).scalar_one()
        snapshots = (await session.execute(select(RateSnapshot))).scalars().all()
        events = (
            (
                await session.execute(
                    select(QuoteAuditEvent)
                    .where(QuoteAuditEvent.quote_id == quote_id)
                    .order_by(QuoteAuditEvent.occurred_at.asc())
                )
            )
            .scalars()
            .all()
        )

    assert len(snapshots) == 1
    assert quote.rate_snapshot_id == snapshots[0].snapshot_id
    assert [event.event_type for event in events] == [
        "QUOTE_CREATED",
        "QUOTE_USED_FOR_TRANSFER",
    ]
    assert events[-1].to_status.value == "USED"
    assert events[-1].idempotency_key == "audit-transfer-key-001"


@pytest.mark.asyncio
async def test_audit_trail_records_expiration_event(
    audit_env: tuple[AsyncClient, Clock, async_sessionmaker[AsyncSession]],
) -> None:
    client, clock, session_factory = audit_env

    quote_res = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "150.00",
        },
    )
    assert quote_res.status_code == 201
    quote_id = UUID(quote_res.json()["quote_id"])

    clock.advance(61)
    exec_res = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "audit-expired-key-001"},
        json={"quote_id": str(quote_id)},
    )
    assert exec_res.status_code == 410

    async with session_factory() as session:
        events = (
            (
                await session.execute(
                    select(QuoteAuditEvent)
                    .where(QuoteAuditEvent.quote_id == quote_id)
                    .order_by(QuoteAuditEvent.occurred_at.asc())
                )
            )
            .scalars()
            .all()
        )

    assert [event.event_type for event in events] == [
        "QUOTE_CREATED",
        "QUOTE_EXPIRED",
    ]
    assert events[-1].to_status.value == "EXPIRED"


@pytest.mark.asyncio
async def test_concurrent_transfer_attempts_on_same_quote_allow_only_one_settlement(
    audit_env: tuple[AsyncClient, Clock, async_sessionmaker[AsyncSession]],
) -> None:
    client, _, session_factory = audit_env

    quote_res = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "EUR",
            "source_amount": "300.00",
        },
    )
    assert quote_res.status_code == 201
    quote_id = quote_res.json()["quote_id"]

    responses = await asyncio.gather(
        client.post(
            "/api/v1/transfers/execute",
            headers={"Idempotency-Key": "concurrent-key-alpha"},
            json={"quote_id": quote_id},
        ),
        client.post(
            "/api/v1/transfers/execute",
            headers={"Idempotency-Key": "concurrent-key-beta"},
            json={"quote_id": quote_id},
        ),
    )

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [201, 409]

    succeeded = [r for r in responses if r.status_code == 201]
    assert len(succeeded) == 1
    transfer_id = UUID(succeeded[0].json()["transfer_id"])

    receipt_res = await client.get(f"/api/v1/transfers/{transfer_id}")
    assert receipt_res.status_code == 200

    async with session_factory() as session:
        by_quote = (
            (
                await session.execute(
                    select(TransferRecord).where(
                        TransferRecord.quote_id == UUID(quote_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        by_id = (
            (
                await session.execute(
                    select(TransferRecord).where(
                        TransferRecord.transfer_id == transfer_id
                    )
                )
            )
            .scalars()
            .all()
        )

    assert len(by_id) == 1
    assert len(by_quote) == 1
