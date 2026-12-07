from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from unittest.mock import AsyncMock, Mock

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db_session
from app.core.schema_migrations import migrate_quote_idempotency_columns
from app.models.quote_record import QuoteRecord
from app.models.transfer_record import TransferRecord
from app.repositories.quotes import QuoteRepository
from app.schemas.common import Currency, QuoteStatus
from main import app, get_fx_engine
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
async def test_health_and_rates_routes_remain_available(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env

    health_response = await client.get("/health")
    rates_response = await client.get("/api/v1/rates")

    assert health_response.status_code == 200
    assert health_response.json() == {"status": "ok"}
    assert rates_response.status_code == 200
    assert rates_response.json()["base_currency"] == "USD"
    assert len(rates_response.json()["rates"]) == 3


@pytest.mark.asyncio
async def test_quote_idempotency_replays_matching_payload(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env
    headers = {"Idempotency-Key": "quote-idem-replay-001"}
    payload = {
        "source_currency": "USD",
        "target_currency": "GBP",
        "source_amount": "100.00",
    }

    original = await client.post("/api/v1/quotes", headers=headers, json=payload)
    replay = await client.post("/api/v1/quotes", headers=headers, json=payload)

    assert original.status_code == 201
    assert replay.status_code == 201
    assert replay.json() == original.json()


@pytest.mark.asyncio
async def test_quote_idempotency_rejects_different_payload(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env
    headers = {"Idempotency-Key": "quote-idem-conflict-001"}
    original = await client.post(
        "/api/v1/quotes",
        headers=headers,
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "100.00",
        },
    )
    conflicting = await client.post(
        "/api/v1/quotes",
        headers=headers,
        json={
            "source_currency": "USD",
            "target_currency": "EUR",
            "source_amount": "100.00",
        },
    )

    assert original.status_code == 201
    assert conflicting.status_code == 409
    assert conflicting.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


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


def test_flat_fee_overrides_are_isolated_per_engine() -> None:
    first_engine = FXEngine(
        flat_fees_by_source={Currency.USD: Decimal("3.25")}
    )
    second_engine = FXEngine(
        flat_fees_by_source={Currency.USD: Decimal("1.00")}
    )

    assert first_engine.flat_fees_by_source[Currency.USD] == Decimal("3.25")
    assert second_engine.flat_fees_by_source[Currency.USD] == Decimal("1.00")
    assert first_engine.build_quote(
        Currency.USD, Currency.GBP, Decimal("100.00")
    ).flat_fee_source == Decimal("3.25")


def test_quote_rounding_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = FXEngine(
        fee_percentage=Decimal("0.50"),
        flat_fees_by_source={Currency.USD: Decimal("0")},
    )
    quote_time = datetime(2026, 12, 6, 21, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        engine,
        "get_mid_market_rate",
        Mock(return_value=(Decimal("1"), quote_time)),
    )
    monkeypatch.setattr(
        engine,
        "apply_spread_to_rate",
        Mock(return_value=Decimal("1.23456749")),
    )

    quote = engine.build_quote(
        Currency.USD, Currency.GBP, Decimal("10.995")
    )
    assert quote.source_amount == Decimal("11.00")
    assert quote.total_fee_source == Decimal("0.06")
    assert quote.net_source_amount == Decimal("10.94")
    assert quote.client_rate == Decimal("1.234567")

    engine.fee_percentage = Decimal("0")
    rate_quote = engine.build_quote(
        Currency.USD, Currency.EUR, Decimal("100000")
    )
    assert rate_quote.target_amount == Decimal("123456.70")


def test_get_mid_market_rate_normalizes_naive_now() -> None:
    engine = FXEngine(seed=1)
    naive_now = datetime(2026, 12, 6, 21, 0)

    _, as_of = engine.get_mid_market_rate(
        Currency.USD, Currency.GBP, now=naive_now
    )

    assert as_of == naive_now.replace(tzinfo=timezone.utc)
    assert as_of.tzinfo == timezone.utc


@pytest.mark.asyncio
async def test_over_precision_quote_amount_returns_422(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env

    response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "10.129",
        },
    )

    assert response.status_code == 422
    assert "decimal places" in response.json()["error"]["message"]


@pytest.mark.asyncio
async def test_fee_at_or_above_source_amount_returns_400(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env

    response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "2.50",
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_QUOTE_PARAMETERS"


@pytest.mark.asyncio
async def test_transfer_executes_from_persisted_quote(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env
    quote_response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "100.00",
        },
    )
    assert quote_response.status_code == 201

    transfer_response = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "cold-cache-key-001"},
        json={"quote_id": quote_response.json()["quote_id"]},
    )

    assert transfer_response.status_code == 201


@pytest.mark.asyncio
async def test_used_quote_past_expiration_returns_409(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, clock, _ = test_env
    quote_response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "100.00",
        },
    )
    quote_id = quote_response.json()["quote_id"]
    first_transfer = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "used-quote-key-001"},
        json={"quote_id": quote_id},
    )
    assert first_transfer.status_code == 201
    clock.advance(61)

    response = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": "used-quote-key-002"},
        json={"quote_id": quote_id},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "QUOTE_ALREADY_USED"


@pytest.mark.asyncio
async def test_idempotency_key_for_different_quote_returns_conflict_before_lookup(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env
    quote_response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "100.00",
        },
    )
    idempotency_key = "missing-quote-key-001"
    first_transfer = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": idempotency_key},
        json={"quote_id": quote_response.json()["quote_id"]},
    )
    assert first_transfer.status_code == 201

    response = await client.post(
        "/api/v1/transfers/execute",
        headers={"Idempotency-Key": idempotency_key},
        json={"quote_id": "00000000-0000-0000-0000-000000000001"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "QUOTE_CONFLICT"


@pytest.mark.asyncio
async def test_transfer_idempotency_replay_skips_quote_lock(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, _ = test_env
    quote_response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "100.00",
        },
    )
    quote_id = quote_response.json()["quote_id"]
    headers = {"Idempotency-Key": "transfer-fast-replay-001"}
    original = await client.post(
        "/api/v1/transfers/execute",
        headers=headers,
        json={"quote_id": quote_id},
    )
    assert original.status_code == 201

    async def fail_if_quote_is_looked_up(
        *_args: object, **_kwargs: object
    ) -> QuoteRecord | None:
        pytest.fail("idempotency replay must not query or lock the quote")

    monkeypatch.setattr(QuoteRepository, "get_by_id", fail_if_quote_is_looked_up)
    replay = await client.post(
        "/api/v1/transfers/execute",
        headers=headers,
        json={"quote_id": quote_id},
    )

    assert replay.status_code == 201
    assert replay.json()["transfer_id"] == original.json()["transfer_id"]
    assert replay.json()["idempotent_replay"] is True


@pytest.mark.asyncio
async def test_transfer_idempotency_key_cannot_replay_another_quote(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
) -> None:
    client, _, _ = test_env
    quote_ids = []
    for target_currency in ("GBP", "EUR"):
        response = await client.post(
            "/api/v1/quotes",
            json={
                "source_currency": "USD",
                "target_currency": target_currency,
                "source_amount": "100.00",
            },
        )
        quote_ids.append(response.json()["quote_id"])

    headers = {"Idempotency-Key": "transfer-mismatch-key-001"}
    first = await client.post(
        "/api/v1/transfers/execute",
        headers=headers,
        json={"quote_id": quote_ids[0]},
    )
    mismatch = await client.post(
        "/api/v1/transfers/execute",
        headers=headers,
        json={"quote_id": quote_ids[1]},
    )

    assert first.status_code == 201
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "QUOTE_CONFLICT"


@pytest.mark.asyncio
async def test_failed_quote_commit_does_not_persist_quote(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, _ = test_env

    monkeypatch.setattr(
        AsyncSession,
        "commit",
        AsyncMock(side_effect=RuntimeError("simulated commit failure")),
    )

    with pytest.raises(RuntimeError, match="simulated commit failure"):
        await client.post(
            "/api/v1/quotes",
            json={
                "source_currency": "USD",
                "target_currency": "GBP",
                "source_amount": "100.00",
            },
        )

    session_generator = app.dependency_overrides[get_db_session]()
    session = await anext(session_generator)
    try:
        records = (await session.execute(select(QuoteRecord))).scalars().all()
    finally:
        await session_generator.aclose()

    assert records == []


@pytest.mark.asyncio
async def test_failed_transfer_commit_rolls_back_quote_state(
    test_env: tuple[AsyncClient, MutableClock, FXEngine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, _ = test_env
    quote_response = await client.post(
        "/api/v1/quotes",
        json={
            "source_currency": "USD",
            "target_currency": "GBP",
            "source_amount": "100.00",
        },
    )
    quote_id = quote_response.json()["quote_id"]

    monkeypatch.setattr(
        AsyncSession,
        "commit",
        AsyncMock(
            side_effect=RuntimeError("simulated transfer commit failure")
        ),
    )
    with pytest.raises(RuntimeError, match="simulated transfer commit failure"):
        await client.post(
            "/api/v1/transfers/execute",
            headers={"Idempotency-Key": "failed-transfer-key-001"},
            json={"quote_id": quote_id},
        )

    session_generator = app.dependency_overrides[get_db_session]()
    session = await anext(session_generator)
    try:
        quote = (
            await session.execute(
                select(QuoteRecord).where(QuoteRecord.quote_id == UUID(quote_id))
            )
        ).scalar_one()
        transfer = (
            await session.execute(
                select(TransferRecord).where(
                    TransferRecord.quote_id == UUID(quote_id)
                )
            )
        ).scalar_one_or_none()
    finally:
        await session_generator.aclose()

    assert quote.status == QuoteStatus.ACTIVE
    assert transfer is None


def test_existing_quotes_table_gets_idempotency_schema() -> None:
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE quotes (quote_id VARCHAR(36) PRIMARY KEY)"
            )
            migrate_quote_idempotency_columns(connection)

            columns = {
                column["name"] for column in inspect(connection).get_columns("quotes")
            }
            unique_indexes = inspect(connection).get_indexes("quotes")

        assert {"idempotency_key", "request_hash"} <= columns
        assert any(
            index["name"] == "uq_quotes_idempotency_key" and index["unique"]
            for index in unique_indexes
        )
    finally:
        engine.dispose()
