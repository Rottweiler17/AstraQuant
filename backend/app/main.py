"""FastAPI application factory and entry point."""

import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import (
    CapabilityError,
    QuantRequestError,
    VirtualExecutionProhibitedError,
)
from backend.app.core.logging import configure_logging
from backend.app.db.session import get_engine
from backend.app.domain.virtual import assert_virtual_only
from backend.app.ingestion.pipeline import reconcile_orphaned_parquet_batches
from backend.app.storage.parquet_store import ParquetArchiveStore

logger = logging.getLogger(__name__)

_MAX_ERROR_MESSAGE = 300


def _is_quant_path(request: Request, settings: Settings) -> bool:
    return request.url.path.startswith(f"{settings.api_v1_prefix}/quant")


def _invalid_input(message: str, errors: list[dict[str, object]]) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": "INVALID_INPUT",
            "message": message[:_MAX_ERROR_MESSAGE],
            "status": "INVALID_INPUT",
            "details": {"errors": errors},
        },
    )


def _sanitized(errors: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
    """Keep only location, message and type (never echo raw input or internal context)."""
    return [
        {
            "loc": [str(p) for p in e.get("loc", ())],
            "msg": str(e.get("msg", "")),
            "type": e.get("type"),
        }
        for e in errors
    ]


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown hooks enforcing virtual-only mode and structured logging."""
    settings = get_settings()
    assert_virtual_only(settings.execution_mode)
    try:
        engine = get_engine()
        if inspect(engine).has_table("ingestion_batches"):
            store = ParquetArchiveStore(settings.parquet_root_dir)
            with Session(engine) as session:
                report = reconcile_orphaned_parquet_batches(
                    session=session, parquet_store=store, quarantine_orphans=True
                )
                if report.quarantined_count > 0 or report.cleaned_staging_count > 0:
                    logger.warning(
                        "Reconciled uncommitted Parquet artifacts on startup",
                        extra={
                            "quarantined_orphans": report.quarantined_count,
                            "cleaned_staging": report.cleaned_staging_count,
                            "committed_files": report.committed_file_count,
                        },
                    )
    except SQLAlchemyError as exc:
        logger.warning(
            "Startup Parquet reconciliation skipped: database unavailable or unmigrated",
            extra={"error": str(exc)},
        )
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

    @app.exception_handler(QuantRequestError)
    async def handle_quant_request_error(_request: Request, exc: QuantRequestError) -> JSONResponse:
        return JSONResponse(status_code=422, content=exc.to_payload())

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        if not _is_quant_path(request, resolved_settings):
            return await request_validation_exception_handler(request, exc)
        return _invalid_input("request validation failed", _sanitized(exc.errors()))

    @app.exception_handler(ValueError)
    async def handle_quant_value_error(request: Request, exc: ValueError) -> JSONResponse:
        # Engine-side input validation on /quant routes -> 422; elsewhere keep default 500.
        if not _is_quant_path(request, resolved_settings):
            raise exc
        if isinstance(exc, ValidationError):
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            return _invalid_input("input validation failed", _sanitized(errors))
        return _invalid_input(f"input rejected: {exc}", [])

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> PlainTextResponse:
        logger.exception("Unhandled error", extra={"path": request.url.path})
        if _is_quant_path(request, resolved_settings):
            return PlainTextResponse(
                '{"error":"INTERNAL_ERROR","message":"internal error","status":"UNAVAILABLE"}',
                status_code=500,
                media_type="application/json",
            )
        return PlainTextResponse("Internal Server Error", status_code=500)

    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return app


app = create_app()
