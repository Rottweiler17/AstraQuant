"""API v1 router assembly (strictly read-only health & research discovery routes)."""

from fastapi import APIRouter

from backend.app.api.v1.capabilities import router as capabilities_router
from backend.app.api.v1.contracts import router as contracts_router
from backend.app.api.v1.data_health import router as data_health_router
from backend.app.api.v1.health import router as health_router
from backend.app.api.v1.instruments import router as instruments_router
from backend.app.api.v1.market_data import router as market_data_router
from backend.app.api.v1.orderflow import orderflow_router, profile_router
from backend.app.api.v1.quant import router as quant_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(data_health_router)
api_v1_router.include_router(capabilities_router)
api_v1_router.include_router(contracts_router)
api_v1_router.include_router(instruments_router)
api_v1_router.include_router(market_data_router)
api_v1_router.include_router(quant_router)
api_v1_router.include_router(orderflow_router)
api_v1_router.include_router(profile_router)
