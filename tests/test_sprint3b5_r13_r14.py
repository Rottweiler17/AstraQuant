"""Slice 3B.5 corrections R13 (future-dated valuation timestamps) and R14 (query-size limit).

The server clock is injected (``backend.app.api.v1.quant._utc_now``) so the exact current-time
boundary is deterministic. All rate rows are synthetic, labelled TEST_ONLY.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import backend.app.api.v1.quant as quant_api
from backend.app.core.config import get_settings
from backend.app.db.models import DataSourceModel, ProviderEntitlementModel
from backend.app.db.session import get_engine, get_session_factory
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import EntitlementApprovalStatus, VerificationStatus
from backend.app.domain.quant import MacroRateObservation, RateBenchmarkId
from backend.app.main import MAX_QUANT_QUERY_BYTES, create_app
from backend.app.services.quant.rates import record_macro_rate

Q = "/api/v1/quant"
NOW = datetime(2025, 5, 21, 12, 0, tzinfo=UTC)  # injected server time (a Wednesday)
PAST = NOW - timedelta(days=2)
FUTURE = NOW + timedelta(microseconds=1)
RBI_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a3b61")
TEST_REF = "TEST_ONLY_SIMULATED_VERIFIED_RECORD (synthetic, not real RBI data)"
EXPLICIT = {
    "rate_policy": "USER_EXPLICIT_CONSTANT",
    "explicit_rate_cc": 0.065,
    "explicit_reference": "analyst assumption 6.5% cc (test)",
}


def _rbi(obs: date, pct: str, published: datetime) -> MacroRateObservation:
    return MacroRateObservation(
        source_id=RBI_SOURCE,
        benchmark_id=RateBenchmarkId.RBI_TBILL_91D,
        raw_yield_pct=Decimal(pct),
        tenor_days=91,
        observation_date=obs,
        effective_date=obs,
        publication_ts_utc=published,
        methodology_version="RBI_TBILL_91D_CUTOFF_YIELD_V1",
        source_reference=TEST_REF,
        verification_status=VerificationStatus.VERIFIED,
    )


def _seed(session: Session) -> None:
    session.add(
        DataSourceModel(
            source_id=RBI_SOURCE,
            provider_name="SYNTHETIC_R13_RBI",
            capability_tier="OHLCV",
            default_granularity="1d",
            is_synthetic=True,
        )
    )
    session.flush()
    ent = ProviderEntitlement(
        entitlement_id=uuid.uuid4(),
        source_id=RBI_SOURCE,
        data_product="REFERENCE_RATES",
        permitted_use="NON_COMMERCIAL_RESEARCH",
        permitted_storage=True,
        agreement_reference="SYNTHETIC-TEST-AGREEMENT-R13",
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2020, 1, 1),
    )
    session.add(
        ProviderEntitlementModel(
            entitlement_id=ent.entitlement_id,
            source_id=RBI_SOURCE,
            data_product="REFERENCE_RATES",
            permitted_use="NON_COMMERCIAL_RESEARCH",
            permitted_storage=True,
            permitted_display=True,
            agreement_reference="SYNTHETIC-TEST-AGREEMENT-R13",
            approval_status="APPROVED",
            effective_from=date(2020, 1, 1),
        )
    )
    # published before NOW (6.5 %) and 30 minutes after NOW (9.0 %): the latter is "future".
    record_macro_rate(
        session, _rbi(date(2025, 5, 14), "6.5", datetime(2025, 5, 14, 12, 30, tzinfo=UTC)), ent
    )
    record_macro_rate(
        session, _rbi(date(2025, 5, 21), "9.0", datetime(2025, 5, 21, 12, 30, tzinfo=UTC)), ent
    )
    session.commit()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    db_url = f"sqlite:///{tmp_path / 'r13_r14.db'}"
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
    engine = create_engine(db_url)
    with Session(engine) as session:
        _seed(session)
    engine.dispose()
    monkeypatch.setattr(quant_api, "_utc_now", lambda: NOW)
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c


def _err(resp: Any, code: str) -> dict[str, Any]:
    assert resp.status_code == 422, resp.text
    body: dict[str, Any] = resp.json()
    assert body["error"] == code, body
    assert body["status"] == "INVALID_INPUT"
    return body


def _iso(ts: datetime) -> str:
    return ts.isoformat()


def _rate(ts: datetime, **over: Any) -> dict[str, Any]:
    return {**EXPLICIT, "pricing_ts_utc": _iso(ts), "contract_days": 30, **over}


def _price(ts: datetime) -> dict[str, Any]:
    return {
        "model": "BLACK76",
        "contract_type": "CE",
        "underlying": 20_000,
        "strike": 20_100,
        "pricing_ts_utc": _iso(ts),
        "expiry_ts_utc": _iso(NOW + timedelta(days=30)),
        "volatility": 0.15,
        **EXPLICIT,
    }


def _iv(ts: datetime) -> dict[str, Any]:
    p = _price(ts)
    del p["volatility"]
    return {
        **p,
        "quote_ts_utc": _iso(ts - timedelta(seconds=30)),
        "price_source": "BBO_MID",
        "bid": 300.0,
        "ask": 304.0,
    }


def _mc(ts: datetime) -> dict[str, Any]:
    return {
        "measure": "P",
        "underlying_kind": "SPOT",
        "s0": 20_000,
        "s0_observed_ts_utc": _iso(min(ts, NOW)),
        "s0_source_reference": "test close",
        "sigma": 0.15,
        "sigma_observed_ts_utc": _iso(min(ts, NOW)),
        "sigma_source_reference": "test vol assumption",
        "horizon_years": 30 / 365,
        "as_of_utc": _iso(ts),
        "seed": 1,
        "n_paths": 1_000,
        "real_world_drift": 0.05,
        "drift_source": "test drift assumption",
    }


CASES = [
    ("/rates/resolve", _rate, "pricing_ts_utc"),
    ("/options/price-and-greeks", _price, "pricing_ts_utc"),
    ("/options/implied-volatility", _iv, "pricing_ts_utc"),
    ("/monte-carlo/simulate", _mc, "as_of_utc"),
]


# ------------------------------------------------------------------------------------- R13
@pytest.mark.parametrize(("path", "build", "field"), CASES)
def test_r13_future_timestamp_rejected(
    client: TestClient, path: str, build: Any, field: str
) -> None:
    body = _err(
        client.get(f"{Q}{path}", params=build(NOW + timedelta(days=1))), "FUTURE_DATED_INPUT"
    )
    assert field in body["message"]


@pytest.mark.parametrize(("path", "build", "field"), CASES)
def test_r13_exact_boundary(client: TestClient, path: str, build: Any, field: str) -> None:
    ok = client.get(f"{Q}{path}", params=build(NOW))  # equal to server time: allowed
    assert ok.status_code == 200, ok.text
    _err(client.get(f"{Q}{path}", params=build(FUTURE)), "FUTURE_DATED_INPUT")  # +1 µs


@pytest.mark.parametrize(("path", "build", "field"), CASES)
def test_r13_historical_timestamp_accepted(
    client: TestClient, path: str, build: Any, field: str
) -> None:
    resp = client.get(f"{Q}{path}", params=build(PAST))
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize(("path", "build", "field"), CASES)
def test_r13_naive_timestamp_rejected(
    client: TestClient, path: str, build: Any, field: str
) -> None:
    params = build(PAST)
    params[field] = PAST.replace(tzinfo=None).isoformat()
    body = _err(client.get(f"{Q}{path}", params=params), "INVALID_INPUT")
    assert "timezone-aware" in body["message"]


@pytest.mark.parametrize(("path", "build", "field"), CASES)
def test_r13_offset_timestamp_normalized_to_utc(
    client: TestClient, path: str, build: Any, field: str
) -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    params = build(NOW)
    params[field] = NOW.astimezone(ist).isoformat()  # same instant written as +05:30
    assert client.get(f"{Q}{path}", params=params).status_code == 200
    params[field] = (NOW + timedelta(seconds=1)).astimezone(ist).isoformat()
    _err(client.get(f"{Q}{path}", params=params), "FUTURE_DATED_INPUT")


def test_r13_future_rate_publication_not_usable(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "RBI_TBILL_91D_LATEST_PUBLISHED",
            "pricing_ts_utc": _iso(NOW),
            "contract_days": 91,
        },
    )
    assert resp.status_code == 200, resp.text
    prov = resp.json()["rate_provenance"]
    assert Decimal(prov["raw_yield_pct"]) == Decimal("6.5")
    assert datetime.fromisoformat(prov["publication_ts_utc"]) <= NOW
    # asking at the later publication time is itself a future valuation time
    later = datetime(2025, 5, 21, 12, 30, tzinfo=UTC)
    _err(
        client.get(
            f"{Q}/rates/resolve",
            params={
                "rate_policy": "RBI_TBILL_91D_LATEST_PUBLISHED",
                "pricing_ts_utc": _iso(later),
                "contract_days": 91,
            },
        ),
        "FUTURE_DATED_INPUT",
    )


def test_r13_future_market_input_not_valid(client: TestClient) -> None:
    params = _mc(NOW)
    params["sigma_observed_ts_utc"] = _iso(NOW + timedelta(minutes=5))
    resp = client.get(f"{Q}/monte-carlo/simulate", params=params)
    assert resp.status_code == 200, resp.text  # engine status preserved (approved engine rule)
    assert resp.json()["summary"]["status"] == "INVALID_INPUT"
    assert resp.json()["summary"]["mean_terminal"] is None


def test_r13_rejection_happens_before_engine(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def spy(*_a: Any, **_k: Any) -> Any:
        calls.append("called")
        raise AssertionError("engine must not run")

    monkeypatch.setattr(quant_api, "value_option", spy)
    monkeypatch.setattr(quant_api.monte_carlo, "simulate_gbm", spy)
    _err(client.get(f"{Q}/options/price-and-greeks", params=_price(FUTURE)), "FUTURE_DATED_INPUT")
    _err(client.get(f"{Q}/monte-carlo/simulate", params=_mc(FUTURE)), "FUTURE_DATED_INPUT")
    assert calls == []


# ------------------------------------------------------------------------------------- R14
def _sized_query(params: dict[str, Any], target: int) -> str:
    base = urlencode(params)
    pad = target - len(base) - len("&pad=")
    assert pad >= 0
    qs = f"{base}&pad={'x' * pad}"
    assert len(qs.encode()) == target
    return qs


def test_r14_query_at_limit_passes_guard(client: TestClient) -> None:
    qs = _sized_query(_mc(PAST), MAX_QUANT_QUERY_BYTES)
    resp = client.get(f"{Q}/monte-carlo/simulate?{qs}")
    assert resp.status_code == 200, resp.text[:300]


def test_r14_query_above_limit_rejected(client: TestClient) -> None:
    qs = _sized_query(_mc(PAST), MAX_QUANT_QUERY_BYTES + 1)
    body = _err(client.get(f"{Q}/monte-carlo/simulate?{qs}"), "QUERY_TOO_LARGE")
    assert body["details"] == {
        "query_bytes": MAX_QUANT_QUERY_BYTES + 1,
        "max_query_bytes": MAX_QUANT_QUERY_BYTES,
    }


def test_r14_oversized_option_legs_rejected_in_full(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def spy(*_a: Any, **_k: Any) -> Any:
        calls.append("called")
        raise AssertionError("must not run")

    for target, name in (
        (quant_api, "load_bar_window"),
        (quant_api, "_option_positions"),
        (quant_api.risk_metrics, "historical_var_es"),
        (quant_api.risk_metrics, "monte_carlo_var_es"),
        (quant_api.monte_carlo, "simulate_gbm"),
    ):
        monkeypatch.setattr(target, name, spy)
    expiry = _iso(NOW + timedelta(days=30))
    legs = [("option_leg", f"CE,{20_000 + i},{expiry},1,0.16") for i in range(200)]
    qs = urlencode(
        [
            ("canonical_symbol", "X"),
            ("source_id", str(uuid.uuid4())),
            ("as_of_utc", _iso(PAST)),
            ("method", "HISTORICAL"),
            ("confidence", "0.95"),
            ("horizon_calendar_hours", "24"),
            *legs,
        ]
    )
    assert len(qs) > MAX_QUANT_QUERY_BYTES
    _err(client.get(f"{Q}/risk/var-es?{qs}"), "QUERY_TOO_LARGE")
    assert calls == []


def test_r14_cors_headers_on_rejection(client: TestClient) -> None:
    origin = get_settings().cors_origins[0] if get_settings().cors_origins else None
    if origin is None:
        pytest.skip("no CORS origins configured")
    qs = _sized_query(_mc(PAST), MAX_QUANT_QUERY_BYTES + 1)
    resp = client.get(f"{Q}/monte-carlo/simulate?{qs}", headers={"Origin": origin})
    assert resp.status_code == 422
    assert resp.headers.get("access-control-allow-origin") == origin


def test_r14_non_quant_routes_unaffected(client: TestClient) -> None:
    qs = urlencode({"pad": "x" * (MAX_QUANT_QUERY_BYTES * 2)})
    resp = client.get(f"/api/v1/health?{qs}")
    assert resp.status_code == 200
    assert "QUERY_TOO_LARGE" not in resp.text
