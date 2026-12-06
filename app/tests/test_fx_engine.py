from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db_session
from app.main import app, get_fx_engine
from app.services.fx_engine import FXEngine


class MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.current = initial

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        self.current = self.current + timedelta(seconds=seconds)


@pytest_asyncio.fixture
async def test_env() -> (
    AsyncGenerator[tuple[AsyncClient, MutableClock, FXEngine], None]
):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )

    clock = MutableClock(datetime(2026, 12, 6, 21, 0, 0, tzinfo=timezone.utc))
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
        yield client, clock, fx_engine

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_exact_decimal_math_accuracy(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env

    response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "NGN",
            "source_amount": "1000.00",
        },
    )
    assert response.status_code == 201
    data = response.json()

    assert Decimal(data["mid_market_rate"]) == Decimal("1550.000000")
    assert Decimal(data["client_rate"]) == Decimal("1526.750000")
    assert Decimal(data["flat_fee_source"]) == Decimal("2.50")
    assert Decimal(data["total_fee_source"]) == Decimal("7.50")
    assert Decimal(data["net_source_amount"]) == Decimal("992.50")
    assert Decimal(data["target_amount"]) == Decimal("1515299.38")
    assert data["status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_quote_expiration_enforced_after_ttl(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, clock, _ = test_env

    quote_res = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "500.00",
        },
    )
    assert quote_res.status_code == 201
    quote_id = quote_res.json()["quote_id"]

    clock.advance(61)

    exec_res = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "idem-key-expired-001"},
        json={"quote_id": quote_id},
    )
    assert exec_res.status_code == 410
    assert exec_res.json()["error"]["code"] == "QUOTE_EXPIRED"


@pytest.mark.asyncio
async def test_idempotency_and_single_use_quote_enforcement(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env

    quote_res = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "EUR",
            "target_currency": "NGN",
            "source_amount": "250.00",
        },
    )
    assert quote_res.status_code == 201
    quote_id = quote_res.json()["quote_id"]

    headers = {"Idempotency-Key": "idem-key-transfer-777"}
    first_exec = await client.post(
        "/api/v1/transfers/execute",
        headers=headers,
        json={"quote_id": quote_id},
    )
    assert first_exec.status_code == 201
    first_receipt = first_exec.json()
    assert first_receipt["idempotent_replay"] is False

    replay_exec = await client.post(
        "/api/v1/transfers/execute",
        headers=headers,
        json={"quote_id": quote_id},
    )
    assert replay_exec.status_code == 201
    replay_receipt = replay_exec.json()
    assert replay_receipt["transfer_id"] == first_receipt["transfer_id"]
    assert replay_receipt["target_amount"] == first_receipt["target_amount"]
    assert replay_receipt["idempotent_replay"] is True

    second_quote_attempt = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "idem-key-different-888"},
        json={"quote_id": quote_id},
    )
    assert second_quote_attempt.status_code == 409
    assert second_quote_attempt.json()["error"]["code"] == "QUOTE_ALREADY_USED"

    get_res = await client.get(f"/api/v1/transfers/{first_receipt['transfer_id']}")
    assert get_res.status_code == 200
    assert get_res.json()["transfer_id"] == first_receipt["transfer_id"]
