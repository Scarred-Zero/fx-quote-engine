from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI, Request

from app.api.dependencies import default_fx_engine, get_fx_engine
from app.api.errors import register_exception_handlers
from app.api.routes import api_router
from app.core.config import settings
from app.core.database import engine, init_db
from app.core.observability import (
    MetricsRegistry,
    ObservabilityAndSecurityMiddleware,
    configure_logging,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging()
    if not hasattr(app.state, "fx_engine"):
        app.state.fx_engine = default_fx_engine
    if not hasattr(app.state, "metrics"):
        app.state.metrics = MetricsRegistry()
    try:
        await init_db()
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    configure_logging()
    metrics = MetricsRegistry()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "High-precision FX rate engine, 60s TTL quote locking, and "
            "idempotent transfer settlement."
        ),
        lifespan=lifespan,
    )
    application.state.metrics = metrics
    application.add_middleware(
        ObservabilityAndSecurityMiddleware,
        metrics=metrics,
    )
    register_exception_handlers(application)
    application.include_router(api_router)

    @application.get("/metrics", tags=["System"])
    async def get_metrics(request: Request) -> dict[str, object]:
        registry = getattr(request.app.state, "metrics", metrics)
        return registry.snapshot()

    return application


app = create_app()

__all__ = ["app", "create_app", "get_fx_engine"]
