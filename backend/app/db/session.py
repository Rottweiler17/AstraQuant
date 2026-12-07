"""Database engine, session factory, and health-check utilities."""

import logging
from collections.abc import Generator
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy engine using application settings."""
    settings = get_settings()
    return create_engine(
        settings.database_url.get_secret_value(),
        echo=settings.db_echo,
        pool_pre_ping=settings.db_pool_pre_ping,
    )


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Return cached SQLAlchemy session factory."""
    return sessionmaker(
        bind=get_engine(), autoflush=False, autocommit=False, expire_on_commit=False
    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_health(engine: Engine | None = None) -> dict[str, Any]:
    """Check PostgreSQL connectivity and TimescaleDB extension readiness."""
    target_engine = engine or get_engine()
    try:
        with target_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            dialect = conn.dialect.name
            if dialect == "postgresql":
                ext = conn.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'")
                ).scalar_one_or_none()
                if ext is None:
                    logger.warning("PostgreSQL responded but TimescaleDB extension is missing")
                    return {
                        "status": "unhealthy",
                        "dialect": dialect,
                        "timescaledb_installed": False,
                        "timescaledb_version": None,
                        "error": "TimescaleDBExtensionMissing",
                    }
                return {
                    "status": "ok",
                    "dialect": dialect,
                    "timescaledb_installed": True,
                    "timescaledb_version": ext,
                }
            return {
                "status": "ok",
                "dialect": dialect,
                "timescaledb_installed": False,
                "timescaledb_version": None,
            }
    except SQLAlchemyError as exc:
        logger.warning("Database health check failed", extra={"error_type": type(exc).__name__})
        return {
            "status": "unhealthy",
            "dialect": target_engine.dialect.name,
            "timescaledb_installed": False,
            "error": type(exc).__name__,
        }
