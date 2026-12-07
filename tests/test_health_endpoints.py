"""Tests for FastAPI /api/v1/health and /api/v1/health/ready endpoints."""

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app.api.v1 import health as health_module
from backend.app.db.session import check_database_health
from backend.app.main import create_app


class _FakeScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _FakePgConnection:
    def __init__(self, ext_version: str | None) -> None:
        self._ext_version = ext_version
        self.dialect = SimpleNamespace(name="postgresql")

    def __enter__(self) -> "_FakePgConnection":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, statement: Any) -> _FakeScalarResult:
        sql = str(statement)
        if "pg_extension" in sql:
            return _FakeScalarResult(self._ext_version)
        return _FakeScalarResult(1)


class _FakePgEngine:
    def __init__(self, ext_version: str | None) -> None:
        self._ext_version = ext_version
        self.dialect = SimpleNamespace(name="postgresql")

    def connect(self) -> _FakePgConnection:
        return _FakePgConnection(self._ext_version)


def test_health_liveness_returns_virtual_only_metadata() -> None:
    """GET /api/v1/health must return 200 with VIRTUAL_ONLY metadata."""
    client = TestClient(create_app())
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["app_name"] == "AstraQuant"
    assert body["execution_mode"] == "VIRTUAL_ONLY"
    assert "ts_utc" in body


def test_readiness_returns_200_when_database_healthy() -> None:
    """GET /api/v1/health/ready must return 200 when check_database_health succeeds."""
    client = TestClient(create_app())
    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["execution_mode"] == "VIRTUAL_ONLY"
    assert body["database"]["status"] == "ok"


def test_readiness_returns_503_when_database_unhealthy(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /api/v1/health/ready must return 503 when database connectivity fails."""
    monkeypatch.setattr(
        health_module,
        "check_database_health",
        lambda: {"status": "unhealthy", "dialect": "postgresql", "error": "OperationalError"},
    )
    client = TestClient(create_app())
    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"]["status"] == "unhealthy"


def test_readiness_postgresql_with_timescaledb_returns_200(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PostgreSQL responding with TimescaleDB installed must report healthy (HTTP 200)."""
    fake_engine = _FakePgEngine(ext_version="2.20.3")
    health_result = check_database_health(engine=fake_engine)  # type: ignore[arg-type]
    assert health_result == {
        "status": "ok",
        "dialect": "postgresql",
        "timescaledb_installed": True,
        "timescaledb_version": "2.20.3",
    }

    monkeypatch.setattr(
        health_module,
        "check_database_health",
        lambda: check_database_health(engine=fake_engine),  # type: ignore[arg-type]
    )
    client = TestClient(create_app())
    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"]["timescaledb_installed"] is True
    assert body["database"]["timescaledb_version"] == "2.20.3"


def test_readiness_postgresql_without_timescaledb_returns_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PostgreSQL responding without TimescaleDB must report unhealthy/degraded (HTTP 503)."""
    fake_engine = _FakePgEngine(ext_version=None)
    health_result = check_database_health(engine=fake_engine)  # type: ignore[arg-type]
    assert health_result == {
        "status": "unhealthy",
        "dialect": "postgresql",
        "timescaledb_installed": False,
        "timescaledb_version": None,
        "error": "TimescaleDBExtensionMissing",
    }

    monkeypatch.setattr(
        health_module,
        "check_database_health",
        lambda: check_database_health(engine=fake_engine),  # type: ignore[arg-type]
    )
    client = TestClient(create_app())
    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"]["status"] == "unhealthy"
    assert body["database"]["timescaledb_installed"] is False
