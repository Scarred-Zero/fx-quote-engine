FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app

# Install uv from the official Astral image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Install production dependencies into /opt/venv using lockfile
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project


FROM base AS prod

COPY app/alembic.ini ./alembic.ini
COPY app/alembic ./alembic
COPY app ./app
COPY main.py README.md LICENSE ./

RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM base AS test

# Add dev/test dependencies (pytest, pytest-asyncio, httpx) into /opt/venv
RUN uv sync --frozen --only-dev --no-install-project

COPY app/alembic.ini ./alembic.ini
COPY app/alembic ./alembic
COPY app ./app
COPY main.py pyproject.toml ./

CMD ["pytest"]