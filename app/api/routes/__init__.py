from fastapi import APIRouter

from app.api.routes.health import router as health_router
from app.api.routes.quotes import router as quotes_router
from app.api.routes.rates import router as rates_router
from app.api.routes.transfers import router as transfers_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(rates_router)
api_router.include_router(quotes_router)
api_router.include_router(transfers_router)

__all__ = ["api_router"]
