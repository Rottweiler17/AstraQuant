"""Application and database health endpoints (strictly read-only)."""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict

from backend.app.core.config import Settings, get_settings
from backend.app.db.session import check_database_health
from backend.app.domain.enums import ExecutionMode

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Liveness response schema."""

    model_config = ConfigDict(frozen=True)

    status: str
    app_name: str
    version: str
    environment: str
    execution_mode: ExecutionMode
    ts_utc: datetime


class ReadinessResponse(BaseModel):
    """Readiness response schema including database + TimescaleDB checks."""

    model_config = ConfigDict(frozen=True)

    status: str
    app_name: str
    version: str
    environment: str
    execution_mode: ExecutionMode
    database: dict[str, Any]
    ts_utc: datetime


@router.get("/health", response_model=HealthResponse)
def get_health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Return application liveness metadata and virtual-only mode confirmation."""
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        execution_mode=ExecutionMode(settings.execution_mode),
        ts_utc=datetime.now(UTC),
    )


@router.get("/health/ready", response_model=ReadinessResponse)
def get_readiness(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadinessResponse:
    """Verify PostgreSQL/TimescaleDB connectivity and return 503 if unavailable."""
    db_status = check_database_health()
    ready = db_status.get("status") == "ok"
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status="ok" if ready else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        execution_mode=ExecutionMode(settings.execution_mode),
        database=db_status,
        ts_utc=datetime.now(UTC),
    )
