"""API v1 router assembly (strictly read-only / health endpoints in Sprint 1)."""

from fastapi import APIRouter

from backend.app.api.v1.health import router as health_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
