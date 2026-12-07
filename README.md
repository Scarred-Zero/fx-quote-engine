# Real-Time FX & Cross-Border Quote Engine

A modular **FastAPI** backend service for real-time FX rate quoting, 60-second TTL rate locking, exact `Decimal` spread/fee math, and idempotent cross-border transfer execution across `NGN`, `USD`, `GBP`, and `EUR`. 


## Repository Structure

```
fx-quote-engine/
├── app/
│   ├── api/
│   │   ├── __init__.py
│   │   ├── dependencies.py
│   │   ├── errors.py
│   │   └── routes/
│   │       ├── __init__.py
│   │       ├── health.py
│   │       ├── quotes.py
│   │       ├── rates.py
│   │       └── transfers.py
│   ├── core/
│   │   ├── config.py
│   │   └── database.py
│   ├── domain/
│   │   ├── __init__.py
│   │   ├── currency.py
│   │   ├── exceptions.py
│   │   ├── money.py
│   │   └── quote_lifecycle.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── quote_record.py
│   │   └── transfer_record.py
│   ├── repositories/
│   │   ├── __init__.py
│   │   ├── quotes.py
│   │   └── transfers.py
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── common.py
│   │   ├── quote_record.py
│   │   └── transfer_record.py
│   ├── services/
│   │   ├── __init__.py
│   │   ├── fx_engine.py
│   │   ├── quote_service.py
│   │   └── transfer_service.py
│   └── tests/
│       ├── __init__.py
│       ├── test_fx_engine.py
│       ├── test_money.py
│       └── test_quote_lifecycle.py
├── .gitignore
├── .env.example
├── docker-compose.yml
├── Dockerfile
├── LICENSE
├── main.py
├── pyproject.toml
├── uv.lock
└── README.md
```

## Architecture & Transfer Flow

```mermaid

```

## Project Layout

- `app/core/`: Runtime configuration (`config.py`) and async SQLAlchemy database session/engine management (`database.py`).
- `app/models/`: ORM persistence models (`quote_record.py`, `transfer_record.py`).
- `app/schemas/`: Pydantic v2 request/response contracts (`common.py`, `quote_record.py`, `transfer_record.py`).
- `app/api/`: FastAPI dependencies, error handlers, and thin route adapters.
- `app/domain/`: Framework-independent currency math and quote lifecycle rules.
- `app/repositories/`: SQLAlchemy persistence for quotes and transfers.
- `app/services/`: FX pricing, quote creation, and transfer orchestration.
- `app/tests/`: Pure domain unit tests and async API integration tests.
- `main.py`: FastAPI application factory, lifespan, and router registration.

## Why `Decimal` and TTL Quote-Locking Matter

1. **`Decimal` + `ROUND_HALF_UP`:** Binary floats (`float`) introduce rounding drift on currency conversions and fee math. Exact `Decimal` arithmetic prevents silent reconciliation gaps in multi-currency settlement (`USD`, `NGN`, `GBP`, `EUR`).
2. **60-Second TTL Quote-Locking:** Locking `client_rate` and `target_amount` for 60 seconds protects senders from mid-checkout rate swings while rejecting stale quotes (`410 Gone`) once `expires_at` passes.
3. **Idempotent Settlement & Single-Use Quotes:** Replaying the same `Idempotency-Key` returns the original receipt without double execution, while marking quotes `USED` blocks re-execution under a new key (`409 Conflict`).

Quote amounts must not contain more fractional digits than the source currency's minor-unit scale. Calculations round the source amount first, then source-currency fees, then the client rate to six decimal places before multiplication, and finally the target amount to its currency scale; all rounding uses `ROUND_HALF_UP`.

## Running Locally & With Docker

```bash
uv sync --group dev
pytest -v
uvicorn main:app --reload