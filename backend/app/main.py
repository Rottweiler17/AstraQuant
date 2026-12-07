"""FastAPI application factory and entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import CapabilityError, VirtualExecutionProhibitedError
from backend.app.core.logging import configure_logging
from backend.app.domain.virtual import assert_virtual_only

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown hooks enforcing virtual-only mode and structured logging."""
    settings = get_settings()
    assert_virtual_only(settings.execution_mode)
    logger.info(
        "AstraQuant API started",
        extra={
            "environment": settings.environment,
            "execution_mode": settings.execution_mode,
            "database_url_masked": settings.masked_database_url(),
        },
    )
    yield
    logger.info("AstraQuant API shutting down")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct the FastAPI application with versioned routes and fail-closed handlers."""
    resolved_settings = settings or get_settings()
    assert_virtual_only(resolved_settings.execution_mode)
    configure_logging(
        log_level=resolved_settings.log_level,
        log_format=resolved_settings.log_format,
    )

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="Research-first, virtual-trading-only quantitative & order-flow platform.",
        docs_url=f"{resolved_settings.api_v1_prefix}/docs",
        openapi_url=f"{resolved_settings.api_v1_prefix}/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "HEAD", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.exception_handler(CapabilityError)
    async def handle_capability_error(_request: Request, exc: CapabilityError) -> JSONResponse:
        return JSONResponse(status_code=422, content=exc.to_payload())

    @app.exception_handler(VirtualExecutionProhibitedError)
    async def handle_virtual_only_error(
        _request: Request, exc: VirtualExecutionProhibitedError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"error": "VIRTUAL_ONLY_VIOLATION", "message": str(exc)},
        )

    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return app


app = create_app()
