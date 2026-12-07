from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_fx_engine
from app.schemas.common import Currency, RatesResponse
from app.services.fx_engine import FXEngine

router = APIRouter()


@router.get("/api/v1/rates", response_model=RatesResponse, tags=["FX Rates"])
async def get_rates(
    base_currency: Currency = Query(default=Currency.USD),
    fx_engine: FXEngine = Depends(get_fx_engine),
) -> RatesResponse:
    return fx_engine.get_all_rates(base_currency=base_currency)
