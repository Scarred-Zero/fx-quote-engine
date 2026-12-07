# Real-Time FX & Cross-Border Quote Engine

A modular **FastAPI** backend service for real-time FX rate quoting, 60-second TTL rate locking, exact `Decimal` spread/fee math, and idempotent cross-border transfer execution across `NGN`, `USD`, `GBP`, and `EUR`.


## Repository Structure

```
fx-quote-engine/
├── app/
│   ├── core/
│   │   ├── config.py
│   │   └── database.py
│   ├── models/
│   │   ├── quote_record.py
│   │   ├── transfer_record.py
│   │   └── __init__.py
│   ├── schemas/
│   │   ├── common.py
│   │   ├── quote_record.py
│   │   ├── transfer_record.py
│   │   └── __init__.py
│   ├── services/
│   │   ├── fx_engine.py
│   │   └── __init__.py
│   └── tests/
│       ├── test_fx_engine.py
│       └── __init__.py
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

## Project Layout

- `app/core/`: Runtime configuration (`config.py`) and async SQLAlchemy database session/engine management (`database.py`).
- `app/models/`: ORM persistence models (`quote_record.py`, `transfer_record.py`).
- `app/schemas/`: Pydantic v2 request/response contracts (`common.py`, `quote_record.py`, `transfer_record.py`).
- `app/services/`: FX pricing engine, spread/fee calculator, and thread-safe TTL cache (`fx_engine.py`).
- `app/tests/`: Async `pytest` test suite covering `Decimal` rounding, quote TTL expiration, and idempotency.
- `main.py`: FastAPI application entry point with structured error handlers and API endpoints.

## Why `Decimal` and TTL Quote-Locking Matter

1. **`Decimal` + `ROUND_HALF_UP`:** Binary floats (`float`) introduce rounding drift on currency conversions and fee math. Exact `Decimal` arithmetic prevents silent reconciliation gaps in multi-currency settlement (`USD`, `NGN`, `GBP`, `EUR`).
2. **60-Second TTL Quote-Locking:** Locking `client_rate` and `target_amount` for 60 seconds protects senders from mid-checkout rate swings while rejecting stale quotes (`410 Gone`) once `expires_at` passes.
3. **Idempotent Settlement & Single-Use Quotes:** Replaying the same `Idempotency-Key` returns the original receipt without double execution, while marking quotes `USED` blocks re-execution under a new key (`409 Conflict`).

## Running Locally & With Docker

```bash
uv sync --group dev
pytest -v
uvicorn app.main:app --reload