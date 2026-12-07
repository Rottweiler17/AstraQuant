"""Tests for FastAPI /api/v1/health and /api/v1/health/ready endpoints."""

import pytest
from fastapi.testclient import TestClient

from backend.app.api.v1 import health as health_module
from backend.app.main import create_app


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
