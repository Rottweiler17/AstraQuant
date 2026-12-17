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
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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

# R14: maximum raw (percent-encoded) query-string size for /api/v1/quant requests. Checked on the
# ASGI scope before routing, parameter parsing or any computation; larger requests get a 422.
MAX_QUANT_QUERY_BYTES = 8_192


class QuantQueryLimitMiddleware:
    """Reject oversized ``/quant`` query strings before they are parsed (pure ASGI, no deps)."""

    def __init__(self, app: ASGIApp, *, path_prefix: str, max_query_bytes: int) -> None:
        self.app = app
        self.path_prefix = path_prefix
        self.max_query_bytes = max_query_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and str(scope.get("path", "")).startswith(self.path_prefix):
            size = len(scope.get("query_string", b""))
            if size > self.max_query_bytes:
                response = JSONResponse(
                    status_code=422,
                    content={
                        "error": "QUERY_TOO_LARGE",
                        "message": (
                            f"query string is {size} bytes; the /quant limit is "
                            f"{self.max_query_bytes} bytes (nothing was parsed or computed)"
                        ),
                        "status": "INVALID_INPUT",
                        "details": {"query_bytes": size, "max_query_bytes": self.max_query_bytes},
                    },
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


# R15: quant responses can carry portfolio positions, risk estimates and valuation assumptions;
# shared caches must never retain them.
QUANT_NO_STORE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-store, private",
    "Pragma": "no-cache",
}


class QuantNoStoreMiddleware:
    """Set no-store cache headers on every ``/quant`` HTTP response (pure ASGI, no deps).

    Registered as the outermost middleware so it also covers responses produced by inner layers,
    including the early R14 rejection from ``QuantQueryLimitMiddleware`` and CORS preflights.
    Any cache headers set further in are replaced, never merged.
    """

    def __init__(self, app: ASGIApp, *, path_prefix: str) -> None:
        self.app = app
        self.path_prefix = path_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not str(scope.get("path", "")).startswith(self.path_prefix):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in QUANT_NO_STORE_HEADERS.items():
                    headers[name] = value
            await send(message)

        await self.app(scope, receive, send_no_store)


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

    quant_prefix = f"{resolved_settings.api_v1_prefix}/quant"
    orderflow_prefixes = (
        f"{resolved_settings.api_v1_prefix}/orderflow",
        f"{resolved_settings.api_v1_prefix}/volume-profile",
    )
    # Added before CORS so CORS wraps it and also decorates the 422 it returns.
    app.add_middleware(
        QuantQueryLimitMiddleware,
        path_prefix=quant_prefix,
        max_query_bytes=MAX_QUANT_QUERY_BYTES,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "HEAD", "OPTIONS"],
        allow_headers=["*"],
    )
    # R15: added last, so it is the outermost user middleware and sees every /quant response.
    app.add_middleware(QuantNoStoreMiddleware, path_prefix=quant_prefix)
    # Slice 4.3 (O-ARCH-1): the unchanged R15 middleware, outermost, also covers responses built
    # outside the order-flow routes (405, 404, CORS preflight). The routes guard query size and
    # sanitize errors themselves (backend/app/api/v1/orderflow.py).
    for prefix in orderflow_prefixes:
        app.add_middleware(QuantNoStoreMiddleware, path_prefix=prefix)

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
            # Starlette sends this response from ServerErrorMiddleware, outside every user
            # middleware, so the R15 no-store headers are set here explicitly.
            return PlainTextResponse(
                '{"error":"INTERNAL_ERROR","message":"internal error","status":"UNAVAILABLE"}',
                status_code=500,
                media_type="application/json",
                headers=QUANT_NO_STORE_HEADERS,
            )
        return PlainTextResponse("Internal Server Error", status_code=500)

    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return app


app = create_app()
