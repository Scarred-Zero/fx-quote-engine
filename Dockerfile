FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/usr/local

COPY pyproject.toml uv.lock* ./

RUN if [ -f uv.lock ]; then uv sync --frozen --no-dev --no-install-project; else uv pip install --system --no-cache $(python -c "import tomllib; d=tomllib.load(open('pyproject.toml','rb')); print(' '.join(d['project']['dependencies']))"); fi

RUN uv sync --locked --no-install-project --group dev

COPY app ./app
COPY main.py ./main.py
RUN uv sync --locked --group dev

COPY app/alembic.ini ./alembic.ini
COPY app/alembic ./alembic
COPY README.md LICENSE ./

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]