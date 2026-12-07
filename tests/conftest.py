"""Shared Pytest fixtures for AstraQuant Sprint 1 tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from backend.app.core.config import get_settings
from backend.app.db.session import get_engine, get_session_factory


@pytest.fixture(autouse=True)
def _reset_caches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Reset settings and DB engine caches around each test for isolation."""
    monkeypatch.setenv("ASTRAQUANT_ENVIRONMENT", "test")
    monkeypatch.setenv("ASTRAQUANT_DATABASE_URL", f"sqlite:///{tmp_path / 'test_default.db'}")
    monkeypatch.setenv("ASTRAQUANT_PARQUET_ROOT_DIR", str(tmp_path / "parquet"))
    get_settings.cache_clear()
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    yield
    get_settings.cache_clear()
    get_session_factory.cache_clear()
    get_engine.cache_clear()
