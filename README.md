# Real-Time FX & Cross-Border Quote Engine

A production-grade **FastAPI** backend service for real-time FX rate quoting, time-bound rate locking (60-second default TTL), deterministic `Decimal` spread and fee calculations, resilient rate provider fallback, immutable audit logging, and idempotent cross-border transfer settlement across `USD`, `NGN`, `GBP`, and `EUR`.

---

## Key Engineering Highlights

- **Exact Financial Arithmetic:** Uses Python `Decimal` and `ROUND_HALF_UP` across source amounts, flat and percentage fees, spread-adjusted client rates, and target amounts—avoiding binary floating-point drift.
- **Idempotency & Concurrency Safety:** Supports `Idempotency-Key` replay and payload/quote conflict detection (`409 Conflict`) on quote creation and transfer execution, paired with row-level locking (`SELECT ... FOR UPDATE` on PostgreSQL) and strict state transition rules.
- **Persistence, Migrations & Immutable Audit Trail:** Persists rate snapshots, quotes, transfers, and append-only `QuoteAuditEvent` records via async SQLAlchemy 2.0 and Alembic migrations against PostgreSQL (with SQLite supported for local/test workflows).
- **Resilient Rate Provider Layer:** Isolates upstream rate fetching behind a provider interface with short-TTL caching, fetch timeouts, stale-cache recovery, and anchor fallback rates.
- **Observability & Security Hygiene:** Propagates `X-Request-ID`, emits structured JSON request/error logs with latency metrics, exposes `/metrics`, sets defensive HTTP security headers, and returns a normalized error envelope without leaking internal details.
- **Deterministic Containerization:** Uses `uv` with lockfile-frozen multi-stage Docker builds (`prod` and `test` targets) and Docker Compose with PostgreSQL healthchecks and `alembic upgrade head` on startup.

---

## Architecture & Transfer Flow

```mermaid
sequenceDiagram
    autonumber
    participant Client
    participant API as FastAPI + Observability/Security Middleware
    participant QuoteSvc as QuoteService & FXEngine
    participant Provider as ResilientRateProvider
    participant UoW as SqlAlchemyUnitOfWork (PostgreSQL)
    participant TransferSvc as TransferService

    Client->>API: POST /api/v1/quotes (Idempotency-Key, pair, amount)
    API->>QuoteSvc: create_quote()
    QuoteSvc->>Provider: fetch rates (cache -> upstream w/ timeout -> stale/fallback)
    Provider-->>QuoteSvc: USD cross-rates & timestamp
    QuoteSvc->>UoW: persist RateSnapshot, QuoteRecord (ACTIVE) & QUOTE_CREATED audit event
    UoW-->>Client: 201 Created (QuoteResponse)

    Client->>API: POST /api/v1/transfers/execute (Idempotency-Key, quote_id)
    API->>TransferSvc: execute()
    TransferSvc->>UoW: check idempotency replay / acquire FOR UPDATE lock on QuoteRecord
    alt Quote expired past TTL
        TransferSvc->>UoW: transition ACTIVE -> EXPIRED + QUOTE_EXPIRED audit event
        UoW-->>Client: 410 Gone (QUOTE_EXPIRED)
    else Quote valid & ACTIVE
        TransferSvc->>UoW: transition ACTIVE -> USED, insert TransferRecord & QUOTE_USED_FOR_TRANSFER event
        UoW-->>Client: 201 Created (TransferReceiptResponse)
    end
```

## Repository Structure

```
fx-quote-engine/
├── app/
│   ├── alembic/
│   │   ├── versions/
│   │   └── env.py
│   ├── alembic.ini
│   ├── api/
│   │   ├── dependencies.py
│   │   ├── errors.py
│   │   └── routes/
│   │       ├── health.py
│   │       ├── quotes.py
│   │       ├── rates.py
│   │       └── transfers.py
│   ├── core/
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── observability.py
│   │   └── schema_migrations.py
│   ├── domain/
│   │   ├── currency.py
│   │   ├── exceptions.py
│   │   ├── money.py
│   │   └── quote_lifecycle.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── quote_audit_event.py
│   │   ├── quote_record.py
│   │   ├── rate_snapshot.py
│   │   └── transfer_record.py
│   ├── repositories/
│   │   ├── quotes.py
│   │   ├── transfers.py
│   │   └── unit_of_work.py
│   ├── schemas/
│   │   ├── common.py
│   │   ├── quote_record.py
│   │   └── transfer_record.py
│   ├── services/
│   │   ├── fx_engine.py
│   │   ├── quote_service.py
│   │   ├── rate_provider.py
│   │   └── transfer_service.py
│   └── tests/
│       ├── __init__.py
│       ├── test_fx_engine.py
│       ├── test_money.py
│       ├── test_quote_lifecycle.py
│       └── test_resilience_and_audit.py
├── docker/
│   ├── .dockerignore
│   ├── Dockerfile
│   └── docker-compose.yml
├── .env.example
├── .gitignore
├── LICENSE
├── main.py
├── pyproject.toml
├── uv.lock
└── README.md
```

## Financial Math, Lifecycle & Resilience Rules

### Deterministic Rounding Pipeline: 
Source amounts must not exceed the source currency's minor-unit scale (USD/GBP/EUR: 0.01, NGN: 0.01 at 2 decimals; rates quantized to 6 decimal places). FXEngine.build_quote quantizes source_amount first, calculates percentage and flat fees in the source currency, rejects fees >= source_amount, computes net_source_amount, quantizes client_rate, and quantizes target_amount to the target currency scale—using ROUND_HALF_UP at each step.

### Quote Lifecycle & TTL Enforcement: 
Quotes start ACTIVE with expires_at = created_at + quote_ttl_seconds (default 60s). Attempting to execute an expired quote transitions it to EXPIRED (with an audit event) and returns 410 Gone (QUOTE_EXPIRED). Once settled (USED), a quote cannot be reused under a different Idempotency-Key (409 Conflict).

### Idempotent Retries: 
Replaying an Idempotency-Key with the same request payload/quote returns the original resource (idempotent_replay: true on transfer receipts); reusing the same key with a conflicting payload or different quote_id raises 409 Conflict (IDEMPOTENCY_CONFLICT or QUOTE_CONFLICT).

### Rate Provider Resilience: 
ResilientRateProvider serves fresh cached rates within cache_ttl_seconds, enforces fetch_timeout_seconds around upstream calls, falls back to cached rates within max_stale_seconds (is_stale=True), and ultimately falls back to anchor USD rates if upstream remains unavailable.

## API Endpoints

| Method | Path                              | Purpose                                                                                    |
| ------ | --------------------------------- | ------------------------------------------------------------------------------------------ |
| `GET`  | `/health`                         | Service liveness check (`{"status": "ok"`).                                                |
| `GET`  | `/metrics`                        | Request counts, status breakdowns, and latency summary.                                    |
| `GET`  | `/api/v1/rates`                   | Returns mid-market and spread-adjusted client rates for a base currency (default `USD`).   |
| `POST` | `/api/v1/quotes`                  | Creates a rate-locked quote; supports an optional `Idempotency-Key` header.                |
| `GET`  | `/api/v1/quotes/{quote_id}/audit` | Returns the snapshot reference and chronological audit history for a quote.                |
| `POST` | `/api/v1/transfers/execute`       | Atomically executes a quote into a settled transfer; requires an `Idempotency-Key` header. |
| `GET`  | `/api/v1/transfers/{transfer_id}` | Fetches a transfer receipt by transfer ID.                                                 |

## Configuration

Configure settings via environment variables or a local .env file (see .env.example):
| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://fx_user:fx_password@localhost:5432/fx_quote_engine` | Async database URL (PostgreSQL or SQLite). |
| `AUTO_CREATE_TABLES` | `true` (`false` in Compose prod) | Runs `Base.metadata.create_all` on startup when enabled; use Alembic in production. |
| `SPREAD_PERCENTAGE` | `1.50` | Percentage spread deducted from the mid-market rate to form `client_rate`. |
| `FEE_PERCENTAGE` | `0.50` | Percentage transfer fee applied to the quantized `source_amount`. |
| `QUOTE_TTL_SECONDS` | `60` | Quote validity window in seconds before expiration. |
| `RATE_REFRESH_SECONDS` | `15` | Simulated rate tick refresh interval in seconds. |
| `FLAT_FEE_USD / GBP / EUR / NGN` | `2.50 / 2.00 / 2.00 / 1500.00` | Source-currency flat fees. |
| `POSTGRES_USER / PASSWORD / DB` | — | Credentials used by the PostgreSQL service in `docker/docker-compose.yml`. |

## Running Locally & With Docker

Local Development (uv)

```
uv sync --group dev
pytest -v
uvicorn main:app --reload
```

## Docker Compose (prod & test Targets)

Ensure .env defines POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, and DATABASE_URL (pointing to @postgres:5432/... inside the Compose network):

```
# Build and start PostgreSQL + prod API (runs `alembic upgrade head` before Uvicorn)
docker compose -f docker/docker-compose.yml up --build -d prod
docker compose -f docker/docker-compose.yml logs -f prod

# Run the test suite in the `test` build target
docker compose -f docker/docker-compose.yml --profile test run --rm --build test

# Stop and remove containers/network
docker compose -f docker/docker-compose.yml down --remove-orphans
```
