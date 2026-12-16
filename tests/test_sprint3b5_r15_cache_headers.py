"""Slice 3B.5 correction R15: server-side cache prevention on every ``/api/v1/quant`` response.

Each response class named in the R15 finding is asserted to carry exactly one
``Cache-Control: no-store, private`` and one ``Pragma: no-cache`` header, and the non-quant health
route is asserted unchanged. All inputs are synthetic; the server clock is injected.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

import backend.app.api.v1.quant as quant_api
from backend.app.core.config import get_settings
from backend.app.db.session import get_engine, get_session_factory
from backend.app.main import MAX_QUANT_QUERY_BYTES, QUANT_NO_STORE_HEADERS, create_app

Q = "/api/v1/quant"
NOW = datetime(2025, 5, 21, 12, 0, tzinfo=UTC)  # injected server time
PAST = NOW - timedelta(days=2)
EXPLICIT = {
    "rate_policy": "USER_EXPLICIT_CONSTANT",
    "explicit_rate_cc": 0.065,
    "explicit_reference": "analyst assumption 6.5% cc (test)",
}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    db_url = f"sqlite:///{tmp_path / 'r15.db'}"
    monkeypatch.setenv("ASTRAQUANT_DATABASE_URL", db_url)
    monkeypatch.setenv("ASTRAQUANT_PARQUET_ROOT_DIR", str(tmp_path / "parquet"))
    get_settings.cache_clear()
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    repo_root = Path(__file__).resolve().parent.parent
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend/app/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    monkeypatch.setattr(quant_api, "_utc_now", lambda: NOW)
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c


def _assert_no_store(resp: httpx.Response) -> None:
    assert resp.headers.get_list("cache-control") == ["no-store, private"], resp.headers
    assert resp.headers.get_list("pragma") == ["no-cache"], resp.headers


def _price(ts: datetime) -> dict[str, Any]:
    return {
        "model": "BLACK76",
        "contract_type": "CE",
        "underlying": 20_000,
        "strike": 20_100,
        "pricing_ts_utc": ts.isoformat(),
        "expiry_ts_utc": (NOW + timedelta(days=30)).isoformat(),
        "volatility": 0.15,
        **EXPLICIT,
    }


def _mc(ts: datetime, sigma_ts: datetime | None = None) -> dict[str, Any]:
    return {
        "measure": "P",
        "underlying_kind": "SPOT",
        "s0": 20_000,
        "s0_observed_ts_utc": ts.isoformat(),
        "s0_source_reference": "test close",
        "sigma": 0.15,
        "sigma_observed_ts_utc": (sigma_ts or ts).isoformat(),
        "sigma_source_reference": "test vol assumption",
        "horizon_years": 30 / 365,
        "as_of_utc": ts.isoformat(),
        "seed": 1,
        "n_paths": 1_000,
        "real_world_drift": 0.05,
        "drift_source": "test drift assumption",
    }


def test_headers_constant_is_the_r15_contract() -> None:
    assert QUANT_NO_STORE_HEADERS == {"Cache-Control": "no-store, private", "Pragma": "no-cache"}


# ------------------------------------------------------------------------------ 200 responses
def test_successful_quant_response(client: TestClient) -> None:
    resp = client.get(f"{Q}/options/price-and-greeks", params=_price(PAST))
    assert resp.status_code == 200, resp.text
    _assert_no_store(resp)


def test_engine_status_response_with_http_200(client: TestClient) -> None:
    resp = client.get(f"{Q}/monte-carlo/simulate", params=_mc(PAST, PAST + timedelta(hours=1)))
    assert resp.status_code == 200, resp.text
    assert resp.json()["summary"]["status"] == "INVALID_INPUT"
    _assert_no_store(resp)


# ------------------------------------------------------------------------------ 422 responses
def test_request_validation_422(client: TestClient) -> None:
    resp = client.get(f"{Q}/options/price-and-greeks", params={**_price(PAST), "strike": "abc"})
    assert resp.status_code == 422
    assert resp.json()["status"] == "INVALID_INPUT"
    _assert_no_store(resp)


def test_quant_request_error_422(client: TestClient) -> None:
    naive = _price(PAST)
    naive["pricing_ts_utc"] = PAST.replace(tzinfo=None).isoformat()
    resp = client.get(f"{Q}/options/price-and-greeks", params=naive)
    assert resp.status_code == 422
    assert resp.json()["status"] == "INVALID_INPUT"
    _assert_no_store(resp)


def test_capability_error_422(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "FBIL_ON_MIBOR_LATEST_PUBLISHED",
            "pricing_ts_utc": PAST.isoformat(),
            "contract_days": 1,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["status"] == "UNAVAILABLE"
    _assert_no_store(resp)


def test_r13_future_timestamp_rejection(client: TestClient) -> None:
    resp = client.get(f"{Q}/options/price-and-greeks", params=_price(NOW + timedelta(days=1)))
    assert resp.status_code == 422
    assert resp.json()["error"] == "FUTURE_DATED_INPUT"
    _assert_no_store(resp)


def test_r14_query_too_large_rejection(client: TestClient) -> None:
    qs = urlencode({**_mc(PAST), "pad": "x" * MAX_QUANT_QUERY_BYTES})
    resp = client.get(f"{Q}/monte-carlo/simulate?{qs}")
    assert resp.status_code == 422
    assert resp.json()["error"] == "QUERY_TOO_LARGE"
    _assert_no_store(resp)


def test_r14_rejection_keeps_cors_and_no_store(client: TestClient) -> None:
    origins = get_settings().cors_origins
    if not origins:
        pytest.skip("no CORS origins configured")
    qs = urlencode({**_mc(PAST), "pad": "x" * MAX_QUANT_QUERY_BYTES})
    resp = client.get(f"{Q}/monte-carlo/simulate?{qs}", headers={"Origin": origins[0]})
    assert resp.status_code == 422
    assert resp.headers.get("access-control-allow-origin") == origins[0]
    _assert_no_store(resp)


def test_unknown_quant_path_404(client: TestClient) -> None:
    resp = client.get(f"{Q}/does-not-exist")
    assert resp.status_code == 404
    _assert_no_store(resp)


# ------------------------------------------------------------------------------ 500 responses
def test_unexpected_quant_error_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("secret-dsn postgresql://user:pw@host/db")

    monkeypatch.setattr(quant_api, "value_option", boom)
    resp = client.get(f"{Q}/options/price-and-greeks", params=_price(PAST))
    assert resp.status_code == 500
    assert resp.json()["error"] == "INTERNAL_ERROR"
    assert "secret" not in resp.text
    _assert_no_store(resp)


# ------------------------------------------------------------------------- non-quant routes
def test_health_route_caching_unchanged(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert "cache-control" not in resp.headers
    assert "pragma" not in resp.headers


def test_non_quant_error_caching_unchanged(client: TestClient) -> None:
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    assert "cache-control" not in resp.headers
    assert "pragma" not in resp.headers


def test_cors_preflight_on_quant_path(client: TestClient) -> None:
    origins = get_settings().cors_origins
    if not origins:
        pytest.skip("no CORS origins configured")
    resp = client.options(
        f"{Q}/options/price-and-greeks",
        headers={"Origin": origins[0], "Access-Control-Request-Method": "GET"},
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == origins[0]
    _assert_no_store(resp)
