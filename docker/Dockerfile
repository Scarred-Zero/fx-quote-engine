FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app

# Install uv from the official Astral image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Install production dependencies into /opt/venv using lockfile
COPY --from=repo pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project


FROM base AS prod

COPY --from=repo app/alembic.ini ./alembic.ini
COPY --from=repo app/alembic ./alembic
COPY --from=repo app ./app
COPY --from=repo main.py README.md LICENSE ./

RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM base AS test

# Install runtime + dev dependencies (pytest, pytest-asyncio, httpx) into /opt/venv
RUN uv sync --frozen --no-install-project

COPY --from=repo app/alembic.ini ./alembic.ini
COPY --from=repo app/alembic ./alembic
COPY --from=repo app ./app
COPY --from=repo main.py pyproject.toml ./

CMD ["pytest"]