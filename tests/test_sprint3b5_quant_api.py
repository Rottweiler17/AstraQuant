"""Sprint 3B.5: read-only ``/api/v1/quant`` endpoints over the approved 3B.1-3B.4 engines.

Every fixture below is synthetic (``is_synthetic`` sources, seeded GBM bars, simulated VERIFIED
rate records labelled TEST_ONLY). The tests check the HTTP contract, validation, provenance,
point-in-time and entitlement gates, resource limits, error mapping and that API values equal
direct calls to the approved services (regression: the API adds no mathematics).
"""

import math
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import (
    DataSourceModel,
    InstrumentModel,
    OhlcvBarModel,
    ProviderEntitlementModel,
)
from backend.app.db.session import get_engine, get_session_factory
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import (
    ContractType,
    EntitlementApprovalStatus,
    VerificationStatus,
)
from backend.app.domain.quant import (
    MacroRateObservation,
    PricingModel,
    RateBenchmarkId,
    RatePolicy,
)
from backend.app.domain.risk import (
    HorizonMethod,
    MarketInput,
    ProbabilityMeasure,
    UnderlyingKind,
    UnderlyingPosition,
)
from backend.app.main import create_app
from backend.app.services.quant import monte_carlo, risk_metrics, statistics, volatility
from backend.app.services.quant.facade import load_bar_window
from backend.app.services.quant.rates import RateSelectionService, record_macro_rate
from backend.app.services.quant.valuation import value_option

Q = "/api/v1/quant"
IDX = "TESTIDX_SPOT"
FUT = "TESTIDX_FUT"
OPT = "TESTIDX_OPT_ROW"
OHLCV_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a3b51")
UNENTITLED_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a3b52")
BAD_DATA_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a3b53")
RBI_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a3b5b")
N_BARS = 620
FIRST_DAY = date(2023, 1, 2)
TEST_REF = "TEST_ONLY_SIMULATED_VERIFIED_RECORD (synthetic, not real RBI data)"


def _bar_days() -> list[date]:
    days: list[date] = []
    d = FIRST_DAY
    while len(days) < N_BARS:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


DAYS = _bar_days()
LAST_TS = datetime(DAYS[-1].year, DAYS[-1].month, DAYS[-1].day, 10, 0, tzinfo=UTC)
AS_OF = LAST_TS.isoformat()


def _bar_ts(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 10, 0, tzinfo=UTC)


def _closes(seed: int) -> list[float]:
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0002, 0.011, N_BARS - 1)
    return [float(x) for x in 20_000.0 * np.exp(np.concatenate([[0.0], np.cumsum(r)]))]


def _ent(source_id: uuid.UUID, product: str, display: bool = True) -> ProviderEntitlementModel:
    return ProviderEntitlementModel(
        entitlement_id=uuid.uuid4(),
        source_id=source_id,
        data_product=product,
        permitted_use="NON_COMMERCIAL_RESEARCH",
        permitted_storage=True,
        permitted_display=display,
        permitted_simulation=False,
        redistribution_allowed=False,
        agreement_reference="SYNTHETIC-TEST-AGREEMENT-3B5",
        approval_status="APPROVED",
        effective_from=date(2020, 1, 1),
    )


def _instrument(symbol: str, asset_class: str) -> InstrumentModel:
    return InstrumentModel(
        instrument_id=uuid.uuid4(),
        canonical_symbol=symbol,
        venue="NSE",
        segment="TEST",
        asset_class=asset_class,
        base_symbol="TESTIDX",
        tick_size=Decimal("0.05"),
    )


def _add_bars(
    session: Session, inst: InstrumentModel, source: uuid.UUID, closes: list[float]
) -> None:
    for d, c in zip(DAYS, closes, strict=True):
        session.add(
            OhlcvBarModel(
                ts_exchange_utc=_bar_ts(d),
                instrument_id=inst.instrument_id,
                timeframe="1d",
                source_id=source,
                open=Decimal(f"{c * 0.999:.6f}"),
                high=Decimal(f"{c * 1.006:.6f}"),
                low=Decimal(f"{c * 0.994:.6f}"),
                close=Decimal(f"{c:.6f}"),
                volume=1_000,
                quality_flags=0,
            )
        )


def _seed(session: Session) -> None:
    for sid, name in (
        (OHLCV_SOURCE, "SYNTHETIC_3B5_OHLCV"),
        (UNENTITLED_SOURCE, "SYNTHETIC_3B5_NO_ENTITLEMENT"),
        (BAD_DATA_SOURCE, "SYNTHETIC_3B5_BAD_DATA"),
    ):
        session.add(
            DataSourceModel(
                source_id=sid,
                provider_name=name,
                capability_tier="OHLCV",
                default_granularity="1d",
                is_synthetic=True,
            )
        )
    session.add(
        DataSourceModel(
            source_id=RBI_SOURCE,
            provider_name="SYNTHETIC_3B5_RBI",
            capability_tier="OHLCV",
            default_granularity="1d",
            is_synthetic=True,
        )
    )
    session.flush()
    session.add(_ent(OHLCV_SOURCE, "OHLCV"))
    session.add(_ent(BAD_DATA_SOURCE, "OHLCV"))
    session.add(_ent(RBI_SOURCE, "REFERENCE_RATES"))
    idx = _instrument(IDX, "INDEX")
    fut = _instrument(FUT, "FUTURE")
    opt = _instrument(OPT, "OPTION")
    session.add_all([idx, fut, opt])
    session.flush()
    _add_bars(session, idx, OHLCV_SOURCE, _closes(11))
    _add_bars(session, fut, OHLCV_SOURCE, _closes(12))
    _add_bars(session, opt, OHLCV_SOURCE, _closes(13))
    _add_bars(session, idx, UNENTITLED_SOURCE, _closes(14))
    bad = _closes(15)
    bad[600] = 0.0
    _add_bars(session, idx, BAD_DATA_SOURCE, bad)
    rbi_ent = ProviderEntitlement(
        entitlement_id=uuid.uuid4(),
        source_id=RBI_SOURCE,
        data_product="REFERENCE_RATES",
        permitted_use="NON_COMMERCIAL_RESEARCH",
        permitted_storage=True,
        agreement_reference="SYNTHETIC-TEST-AGREEMENT-3B5",
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2020, 1, 1),
    )
    for d in DAYS[-30:]:
        if d.weekday() != 2:  # weekly auction (Wednesday)
            continue
        record_macro_rate(
            session,
            MacroRateObservation(
                source_id=RBI_SOURCE,
                benchmark_id=RateBenchmarkId.RBI_TBILL_91D,
                raw_yield_pct=Decimal("6.5"),
                tenor_days=91,
                observation_date=d,
                effective_date=d,
                publication_ts_utc=datetime(d.year, d.month, d.day, 12, 30, tzinfo=UTC),
                methodology_version="RBI_TBILL_91D_CUTOFF_YIELD_V1",
                source_reference=TEST_REF,
                verification_status=VerificationStatus.VERIFIED,
            ),
            rbi_ent,
        )
    session.commit()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    db_url = f"sqlite:///{tmp_path / 'quant_api.db'}"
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
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c


def _session() -> Session:
    return get_session_factory()()


def _err(resp: Any, code: str | None = None) -> dict[str, Any]:
    assert resp.status_code == 422, resp.text
    body: dict[str, Any] = resp.json()
    assert set(body) >= {"error", "message", "status"}
    if code is not None:
        assert body["error"] == code, body
    return body


PRICING = datetime(DAYS[-1].year, DAYS[-1].month, DAYS[-1].day, 9, 0, tzinfo=UTC)
EXPIRY = PRICING + timedelta(days=30)
EXPLICIT = {
    "rate_policy": "USER_EXPLICIT_CONSTANT",
    "explicit_rate_cc": 0.065,
    "explicit_reference": "analyst assumption 6.5% cc (test)",
}


def _pg_params(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "model": "BLACK76",
        "contract_type": "CE",
        "underlying": 20_000,
        "strike": 20_100,
        "pricing_ts_utc": PRICING.isoformat(),
        "expiry_ts_utc": EXPIRY.isoformat(),
        "volatility": 0.15,
        **EXPLICIT,
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


# ------------------------------------------------------------------ route inventory / safety
FORBIDDEN_FRAGMENTS = (
    "/orders",
    "/place-order",
    "/modify-order",
    "/cancel-order",
    "/broker",
    "/execute",
)


def _openapi_paths(client: TestClient) -> dict[str, set[str]]:
    # FastAPI 0.165 nests included routers (``app.routes`` no longer lists ``APIRoute``s), so the
    # full route surface is read from the generated OpenAPI document instead.
    spec = client.get("/api/v1/openapi.json").json()
    return {path: set(ops) for path, ops in spec["paths"].items()}


def test_quant_routes_are_get_only_and_registered(client: TestClient) -> None:
    paths = {p: m for p, m in _openapi_paths(client).items() if p.startswith(Q)}
    assert set(paths) == {
        f"{Q}/rates/resolve",
        f"{Q}/options/price-and-greeks",
        f"{Q}/options/implied-volatility",
        f"{Q}/volatility/historical",
        f"{Q}/statistics/series",
        f"{Q}/monte-carlo/simulate",
        f"{Q}/risk/var-es",
        f"{Q}/risk/backtest",
    }
    for methods in paths.values():
        assert methods == {"get"}


def test_whole_api_surface_is_read_only(client: TestClient) -> None:
    paths = _openapi_paths(client)
    assert len(paths) >= 20  # non-vacuous: every v1 route is enumerated
    for path, methods in paths.items():
        assert methods <= {"get", "head", "options"}, path
        assert not any(f in path.lower() for f in FORBIDDEN_FRAGMENTS), path


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_quant_write_methods_rejected(client: TestClient, method: str) -> None:
    resp = getattr(client, method)(f"{Q}/options/price-and-greeks")
    assert resp.status_code == 405


# ------------------------------------------------------------------------------ rates
def test_rate_resolve_published_benchmark(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "RBI_TBILL_91D_LATEST_PUBLISHED",
            "pricing_ts_utc": AS_OF,
            "contract_days": 30,
        },
    )
    assert resp.status_code == 200, resp.text
    prov = resp.json()["rate_provenance"]
    assert prov["benchmark_id"] == "RBI_TBILL_91D"
    assert prov["source_reference"] == TEST_REF
    assert datetime.fromisoformat(prov["publication_ts_utc"]) <= LAST_TS


def test_rate_resolve_never_uses_future_publication(client: TestClient) -> None:
    early = _bar_ts(DAYS[-40]).isoformat()  # before every seeded publication
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "RBI_TBILL_91D_LATEST_PUBLISHED",
            "pricing_ts_utc": early,
            "contract_days": 30,
        },
    )
    _err(resp, "RATE_BENCHMARK_UNAVAILABLE")


def test_rate_resolve_stale_benchmark_rejected(client: TestClient) -> None:
    later = (LAST_TS + timedelta(days=60)).isoformat()
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "RBI_TBILL_91D_LATEST_PUBLISHED",
            "pricing_ts_utc": later,
            "contract_days": 30,
        },
    )
    _err(resp, "RATE_BENCHMARK_STALE")


def test_rate_resolve_unlicensed_fbil_unavailable(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "FBIL_ON_MIBOR_LATEST_PUBLISHED",
            "pricing_ts_utc": AS_OF,
            "contract_days": 1,
        },
    )
    body = _err(resp)
    assert body["status"] == "UNAVAILABLE"


def test_rate_explicit_params_rejected_for_published_policy(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "RBI_TBILL_91D_LATEST_PUBLISHED",
            "pricing_ts_utc": AS_OF,
            "contract_days": 30,
            "explicit_rate_cc": 0.05,
        },
    )
    _err(resp, "INVALID_INPUT")


@pytest.mark.parametrize("ref", ["", "   ", "UNKNOWN", "n/a"])
def test_rate_explicit_constant_requires_real_reference(client: TestClient, ref: str) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "USER_EXPLICIT_CONSTANT",
            "pricing_ts_utc": AS_OF,
            "contract_days": 30,
            "explicit_rate_cc": 0.05,
            "explicit_reference": ref,
        },
    )
    _err(resp)


def test_naive_timestamp_rejected(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/rates/resolve",
        params={
            "rate_policy": "USER_EXPLICIT_CONSTANT",
            "pricing_ts_utc": "2025-05-01T10:00:00",
            "contract_days": 30,
            **{k: v for k, v in EXPLICIT.items() if k != "rate_policy"},
        },
    )
    body = _err(resp, "INVALID_INPUT")
    assert "timezone-aware" in body["message"]


# --------------------------------------------------------------------- pricing / greeks / IV
def test_price_and_greeks_equals_direct_service(client: TestClient) -> None:
    resp = client.get(f"{Q}/options/price-and-greeks", params=_pg_params())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rate = RateSelectionService().select(
        RatePolicy.USER_EXPLICIT_CONSTANT,
        pricing_ts_utc=PRICING,
        contract_days=body["contract_days"],
        explicit_rate_cc=0.065,
        explicit_reference="analyst assumption 6.5% cc (test)",
    )
    direct = value_option(
        PricingModel.BLACK76,
        ContractType.CE,
        underlying=20_000,
        strike=20_100,
        pricing_ts_utc=PRICING,
        expiry_ts_utc=EXPIRY,
        volatility=0.15,
        rate=rate,
    )
    assert body["valuation"] == direct.model_dump(mode="json")
    assert body["greek_conventions"]["theta_daily"].startswith("INR change")
    assert (
        body["valuation"]["rate_provenance"]["source_reference"]
        == "analyst assumption 6.5% cc (test)"
    )


def test_bsm_requires_explicit_dividend_yield(client: TestClient) -> None:
    _err(client.get(f"{Q}/options/price-and-greeks", params=_pg_params(model="BSM")))
    ok = client.get(
        f"{Q}/options/price-and-greeks", params=_pg_params(model="BSM", dividend_yield=0)
    )
    assert ok.status_code == 200, ok.text


@pytest.mark.parametrize(
    "over",
    [
        {"underlying": -1},
        {"strike": 0},
        {"volatility": 0},
        {"volatility": "nan"},
        {"underlying": "inf"},
        {"contract_type": "XX"},
        {"model": "HESTON"},
        {"rate_policy": "MADE_UP"},
    ],
)
def test_price_invalid_inputs_return_structured_422(
    client: TestClient, over: dict[str, Any]
) -> None:
    body = _err(client.get(f"{Q}/options/price-and-greeks", params=_pg_params(**over)))
    assert body["status"] == "INVALID_INPUT"
    for e in body["details"]["errors"]:
        assert set(e) == {"loc", "msg", "type"}  # no raw input echo


def test_price_missing_rate_policy_is_rejected(client: TestClient) -> None:
    p = _pg_params()
    del p["rate_policy"]
    _err(client.get(f"{Q}/options/price-and-greeks", params=p), "INVALID_INPUT")


def test_expired_option_status_preserved(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/options/price-and-greeks",
        params=_pg_params(expiry_ts_utc=(PRICING - timedelta(days=1)).isoformat()),
    )
    assert resp.status_code == 200, resp.text  # engine status preserved, not an HTTP error
    assert resp.json()["valuation"]["status"] != "VALID"


def _iv_params(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "model": "BLACK76",
        "contract_type": "CE",
        "underlying": 20_000,
        "strike": 20_100,
        "pricing_ts_utc": PRICING.isoformat(),
        "expiry_ts_utc": EXPIRY.isoformat(),
        "quote_ts_utc": (PRICING - timedelta(seconds=30)).isoformat(),
        "price_source": "BBO_MID",
        "bid": 300.0,
        "ask": 304.0,
        **EXPLICIT,
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


def test_implied_volatility_round_trip(client: TestClient) -> None:
    price = client.get(f"{Q}/options/price-and-greeks", params=_pg_params()).json()
    p = price["valuation"]["theoretical_price"]
    resp = client.get(
        f"{Q}/options/implied-volatility",
        params=_iv_params(price_source="EXPLICIT_PRICE", bid=None, ask=None, market_price=p),
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert result["status"] in ("VALID", "DEGRADED")
    assert result["implied_vol"] == pytest.approx(0.15, abs=2e-3)


def test_iv_future_quote_rejected(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/options/implied-volatility",
        params=_iv_params(quote_ts_utc=(PRICING + timedelta(seconds=1)).isoformat()),
    )
    _err(resp, "FUTURE_DATED_INPUT")


def test_iv_stale_quote_flagged_not_hidden(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/options/implied-volatility",
        params=_iv_params(quote_ts_utc=(PRICING - timedelta(hours=2)).isoformat()),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["quote_is_stale"] is True
    assert body["quote_age_seconds"] == 7200
    assert body["result"]["status"] != "VALID"


# --------------------------------------------------------------------- data-window endpoints
def _w(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "canonical_symbol": IDX,
        "source_id": str(OHLCV_SOURCE),
        "as_of_utc": AS_OF,
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


def test_historical_volatility_equals_direct_service(client: TestClient) -> None:
    resp = client.get(f"{Q}/volatility/historical", params=_w(lookback_bars=253))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["data"]["n_bars"] == 253
    assert body["data"]["is_synthetic"] is True
    assert body["data"]["last_bar_ts_utc"].startswith(DAYS[-1].isoformat())
    assert body["time_basis"] == "TRADING_252"
    with _session() as db:
        w = load_bar_window(
            db,
            canonical_symbol=IDX,
            timeframe="1d",
            source_id=OHLCV_SOURCE,
            as_of_utc=LAST_TS,
            lookback_bars=253,
            display_date=datetime.now(UTC).date(),
        )
    direct = volatility.close_to_close_volatility(
        w.closes(),
        periods_per_year=252.0,
        time_basis="TRADING_252",
        max_gap=timedelta(days=5),
        as_of_utc=LAST_TS,
        min_returns=volatility.MIN_RETURNS,
    )
    assert direct is not None
    assert body["close_to_close"] == direct.model_dump(mode="json")


def test_point_in_time_excludes_later_bars(client: TestClient) -> None:
    cut = _bar_ts(DAYS[400])
    body = client.get(
        f"{Q}/volatility/historical", params=_w(as_of_utc=cut.isoformat(), lookback_bars=100)
    ).json()
    assert body["data"]["last_bar_ts_utc"].startswith(DAYS[400].isoformat())
    mid = cut + timedelta(hours=5)  # between two bars: the later bar must not appear
    body2 = client.get(
        f"{Q}/volatility/historical", params=_w(as_of_utc=mid.isoformat(), lookback_bars=100)
    ).json()
    assert body2["data"]["last_bar_ts_utc"] == body["data"]["last_bar_ts_utc"]


def test_future_as_of_rejected(client: TestClient) -> None:
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    _err(
        client.get(f"{Q}/volatility/historical", params=_w(as_of_utc=future)), "FUTURE_DATED_INPUT"
    )


def test_no_data_before_as_of_is_unavailable(client: TestClient) -> None:
    body = _err(
        client.get(f"{Q}/volatility/historical", params=_w(as_of_utc="2020-01-01T00:00:00Z")),
        "DATA_UNAVAILABLE",
    )
    assert body["status"] == "UNAVAILABLE"


def test_missing_entitlement_blocks_display(client: TestClient) -> None:
    body = _err(
        client.get(f"{Q}/volatility/historical", params=_w(source_id=str(UNENTITLED_SOURCE))),
        "ENTITLEMENT_NOT_REGISTERED",
    )
    assert body["status"] == "UNAVAILABLE"


def test_bad_observation_rejected_not_repaired(client: TestClient) -> None:
    _err(
        client.get(f"{Q}/volatility/historical", params=_w(source_id=str(BAD_DATA_SOURCE))),
        "DATA_QUALITY_REJECTED",
    )


def test_unknown_instrument_and_source(client: TestClient) -> None:
    _err(
        client.get(f"{Q}/volatility/historical", params=_w(canonical_symbol="NOPE")),
        "INSTRUMENT_NOT_FOUND",
    )
    _err(
        client.get(f"{Q}/volatility/historical", params=_w(source_id=str(uuid.uuid4()))),
        "DATA_SOURCE_NOT_FOUND",
    )


def test_intraday_requires_explicit_annualization(client: TestClient) -> None:
    _err(client.get(f"{Q}/volatility/historical", params=_w(timeframe="1m")), "INVALID_INPUT")


def test_lookback_limit_enforced(client: TestClient) -> None:
    _err(client.get(f"{Q}/volatility/historical", params=_w(lookback_bars=5001)), "INVALID_INPUT")


def test_insufficient_sample_status_preserved(client: TestClient) -> None:
    resp = client.get(f"{Q}/volatility/historical", params=_w(lookback_bars=10))
    assert resp.status_code == 200, resp.text
    cc = resp.json()["close_to_close"]
    assert cc is None or cc["status"] == "INSUFFICIENT_SAMPLE"


def test_statistics_series_equals_direct_services(client: TestClient) -> None:
    resp = client.get(f"{Q}/statistics/series", params=_w(lookback_bars=600))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["caveat"] == "DESCRIPTIVE_FEATURE_NOT_SIGNAL"
    with _session() as db:
        w = load_bar_window(
            db,
            canonical_symbol=IDX,
            timeframe="1d",
            source_id=OHLCV_SOURCE,
            as_of_utc=LAST_TS,
            lookback_bars=600,
            display_date=datetime.now(UTC).date(),
        )
    r = w.log_returns()
    assert body["n_returns"] == len(r) == 599
    assert body["hurst_dfa"] == statistics.hurst_exponent(r, method="DFA").model_dump(mode="json")
    assert body["hurst_rs"] == statistics.hurst_exponent(r, method="RS").model_dump(mode="json")
    assert body["variance_ratio"] == statistics.variance_ratio(r, q=5).model_dump(mode="json")


def test_statistics_bootstrap_limits(client: TestClient) -> None:
    _err(client.get(f"{Q}/statistics/series", params=_w(hurst_bootstrap_samples=5)))
    _err(client.get(f"{Q}/statistics/series", params=_w(hurst_bootstrap_samples=5000)))


# ---------------------------------------------------------------------------- Monte Carlo
def _mc(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "measure": "P",
        "underlying_kind": "SPOT",
        "s0": 20_000,
        "s0_observed_ts_utc": AS_OF,
        "s0_source_reference": "ohlcv_bars:test:last_close",
        "sigma": 0.15,
        "sigma_observed_ts_utc": AS_OF,
        "sigma_source_reference": "analyst volatility assumption (test)",
        "horizon_years": 30 / 365,
        "as_of_utc": AS_OF,
        "seed": 42,
        "n_paths": 2_000,
        "real_world_drift": 0.08,
        "drift_source": "analyst drift assumption (test)",
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


def test_mc_p_measure_equals_direct_service(client: TestClient) -> None:
    resp = client.get(f"{Q}/monte-carlo/simulate", params=_mc())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["measure"] == "P"
    assert "not a forecast" in body["measure_note"]
    assert body["rate_provenance"] is None
    direct = monte_carlo.simulate_gbm(
        measure=ProbabilityMeasure.P,
        underlying_kind=UnderlyingKind.SPOT,
        s0=MarketInput(
            value=20_000, observed_ts_utc=LAST_TS, source_reference="ohlcv_bars:test:last_close"
        ),
        sigma=MarketInput(
            value=0.15,
            observed_ts_utc=LAST_TS,
            source_reference="analyst volatility assumption (test)",
        ),
        horizon_years=30 / 365,
        time_basis="ACT/365F",
        as_of_utc=LAST_TS,
        seed=42,
        n_paths=2_000,
        n_steps=1,
        real_world_drift=0.08,
        drift_source="analyst drift assumption (test)",
        store_paths=False,
    )
    assert body["summary"] == direct.summary.model_dump(mode="json")


def test_mc_is_seed_deterministic(client: TestClient) -> None:
    a = client.get(f"{Q}/monte-carlo/simulate", params=_mc()).json()
    b = client.get(f"{Q}/monte-carlo/simulate", params=_mc()).json()
    c = client.get(f"{Q}/monte-carlo/simulate", params=_mc(seed=43)).json()
    assert a == b
    assert a["summary"] != c["summary"]


def test_mc_q_measure_requires_rate_and_values_option(client: TestClient) -> None:
    _err(
        client.get(
            f"{Q}/monte-carlo/simulate",
            params=_mc(measure="Q", real_world_drift=None, drift_source=None),
        )
    )
    resp = client.get(
        f"{Q}/monte-carlo/simulate",
        params=_mc(
            measure="Q",
            real_world_drift=None,
            drift_source=None,
            carry_yield=0.0,
            option_contract_type="CE",
            option_strike=20_000,
            **EXPLICIT,
        ),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["measure"] == "Q"
    assert body["measure_note"].startswith("Q (risk-neutral)")
    assert body["rate_provenance"]["source_reference"] == EXPLICIT["explicit_reference"]
    assert body["valuation"] is not None


def test_mc_p_measure_refuses_rate_policy(client: TestClient) -> None:
    _err(client.get(f"{Q}/monte-carlo/simulate", params=_mc(**EXPLICIT)), "UNSUPPORTED_ASSUMPTION")


def test_mc_resource_limits(client: TestClient) -> None:
    _err(
        client.get(f"{Q}/monte-carlo/simulate", params=_mc(n_paths=200_000, n_steps=100)),
        "RESOURCE_LIMIT_EXCEEDED",
    )
    _err(client.get(f"{Q}/monte-carlo/simulate", params=_mc(n_paths=10**9)), "INVALID_INPUT")


def test_mc_sentinel_source_rejected(client: TestClient) -> None:
    resp = client.get(f"{Q}/monte-carlo/simulate", params=_mc(sigma_source_reference="UNKNOWN"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["summary"]["status"] == "INVALID_INPUT"
    assert resp.json()["summary"]["mean_terminal"] is None


def test_mc_future_input_not_valid(client: TestClient) -> None:
    later = (LAST_TS + timedelta(hours=1)).isoformat()
    resp = client.get(f"{Q}/monte-carlo/simulate", params=_mc(sigma_observed_ts_utc=later))
    assert resp.status_code == 200, resp.text
    assert resp.json()["summary"]["status"] == "INVALID_INPUT"
    assert resp.json()["summary"]["mean_terminal"] is None


# ------------------------------------------------------------------------------- VaR / ES
def _var(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        **_w(lookback_bars=501),
        "method": "HISTORICAL",
        "confidence": 0.95,
        "horizon_calendar_hours": 24,
        "underlying_quantity": 50,
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


def test_historical_var_es_equals_direct_service(client: TestClient) -> None:
    resp = client.get(f"{Q}/risk/var-es", params=_var())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["conventions"]["measure"].startswith("P (real world)")
    with _session() as db:
        w = load_bar_window(
            db,
            canonical_symbol=IDX,
            timeframe="1d",
            source_id=OHLCV_SOURCE,
            as_of_utc=LAST_TS,
            lookback_bars=501,
            display_date=datetime.now(UTC).date(),
        )
    direct = risk_metrics.historical_var_es(
        w.simple_returns(),
        positions=[UnderlyingPosition(position_id="underlying", quantity=50)],
        underlying=w.last_close_input(),
        underlying_kind=UnderlyingKind.SPOT,
        as_of_utc=LAST_TS,
        confidence=0.95,
        horizon_method=HorizonMethod.SINGLE_PERIOD,
        horizon_periods=1,
        horizon_calendar=timedelta(hours=24),
        option_rates={},
        min_observations=250,
        max_gap=timedelta(days=5),
    )
    assert body["result"] == direct.model_dump(mode="json")
    assert body["result"]["status"] in ("VALID", "DEGRADED")
    assert body["result"]["confidence_level"] == 0.95


@pytest.mark.parametrize("method", ["PARAMETRIC_NORMAL", "PARAMETRIC_STUDENT_T"])
def test_parametric_var_es(client: TestClient, method: str) -> None:
    resp = client.get(f"{Q}/risk/var-es", params=_var(method=method))
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["method"] == method


def test_var_with_option_leg_full_repricing(client: TestClient) -> None:
    expiry = (LAST_TS + timedelta(days=30)).isoformat()
    resp = client.get(
        f"{Q}/risk/var-es",
        params=_var(
            canonical_symbol=FUT,
            underlying_quantity=0,
            option_leg=[f"CE,20000,{expiry},-50,0.16", f"PE,19500,{expiry},50,0.17"],
            iv_observed_ts_utc=AS_OF,
            iv_source_reference="analyst IV assumption (test)",
            **EXPLICIT,
        ),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body["option_rates"]) == {"leg1_CE_20000", "leg2_PE_19500"}
    assert body["data"]["underlying_kind"] == "FUTURES"


def test_var_option_leg_requires_iv_provenance_and_rate(client: TestClient) -> None:
    expiry = (LAST_TS + timedelta(days=30)).isoformat()
    _err(client.get(f"{Q}/risk/var-es", params=_var(option_leg=[f"CE,20000,{expiry},1,0.16"])))
    _err(
        client.get(
            f"{Q}/risk/var-es",
            params=_var(
                option_leg=[f"CE,20000,{expiry},1,0.16"],
                iv_observed_ts_utc=AS_OF,
                iv_source_reference="N/A",
                **EXPLICIT,
            ),
        )
    )
    _err(client.get(f"{Q}/risk/var-es", params=_var(option_leg=["garbage"])))


def test_var_leg_count_limit(client: TestClient) -> None:
    expiry = (LAST_TS + timedelta(days=30)).isoformat()
    legs = [f"CE,{20000 + i},{expiry},1,0.16" for i in range(11)]
    _err(
        client.get(
            f"{Q}/risk/var-es",
            params=_var(
                option_leg=legs,
                iv_observed_ts_utc=AS_OF,
                iv_source_reference="analyst IV assumption (test)",
                **EXPLICIT,
            ),
        )
    )


def test_var_unsupported_confidence_and_underlying(client: TestClient) -> None:
    _err(client.get(f"{Q}/risk/var-es", params=_var(confidence=0.9)), "INVALID_INPUT")
    _err(
        client.get(f"{Q}/risk/var-es", params=_var(canonical_symbol=OPT)), "UNSUPPORTED_UNDERLYING"
    )
    _err(client.get(f"{Q}/risk/var-es", params=_var(underlying_quantity=0)), "INVALID_INPUT")


def test_var_insufficient_sample_preserved(client: TestClient) -> None:
    resp = client.get(f"{Q}/risk/var-es", params=_var(lookback_bars=40, min_observations=250))
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["status"] == "INSUFFICIENT_SAMPLE"


def test_monte_carlo_var_requires_explicit_volatility(client: TestClient) -> None:
    _err(client.get(f"{Q}/risk/var-es", params=_var(method="MONTE_CARLO_GBM", seed=1)))
    resp = client.get(
        f"{Q}/risk/var-es",
        params=_var(
            method="MONTE_CARLO_GBM",
            seed=7,
            n_paths=5_000,
            horizon_years=1 / 365,
            time_basis="ACT/365F",
            sigma=0.15,
            sigma_observed_ts_utc=AS_OF,
            sigma_source_reference="analyst volatility assumption (test)",
            real_world_drift=0.0,
            drift_source="zero-drift assumption (test)",
        ),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["simulation"]["measure"] == "P"
    assert body["result"]["method"] == "MONTE_CARLO_GBM"


# ------------------------------------------------------------------------------ backtest
def test_backtest_uses_only_prior_data(client: TestClient) -> None:
    resp = client.get(
        f"{Q}/risk/backtest",
        params={
            **_w(),
            "confidence": 0.95,
            "horizon_calendar_hours": 24,
            "estimation_window": 250,
            "max_forecasts": 250,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["n_forecasts_attempted"] == 250
    assert (
        body["n_forecasts_used"]
        + sum(v for k, v in body["forecast_statuses"].items() if k not in ("VALID", "DEGRADED"))
        == 250
    )
    assert datetime.fromisoformat(body["last_forecast_ts_utc"]) < LAST_TS
    res = body["result"]
    assert res["n_observations"] == body["n_forecasts_used"]
    assert 0 <= res["n_exceptions"] <= res["n_observations"]


def test_backtest_limits(client: TestClient) -> None:
    base = {**_w(), "confidence": 0.95, "horizon_calendar_hours": 24}
    _err(client.get(f"{Q}/risk/backtest", params={**base, "max_forecasts": 501}))
    _err(client.get(f"{Q}/risk/backtest", params={**base, "estimation_window": 1001}))
    _err(client.get(f"{Q}/risk/backtest", params={**base, "underlying_quantity": 0}))


# ---------------------------------------------------------------------- errors / disclosure
def test_unexpected_error_is_generic_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import backend.app.api.v1.quant as quant_api

    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("secret-dsn postgresql://user:pw@host/db")

    monkeypatch.setattr(quant_api, "load_bar_window", boom)
    resp = client.get(f"{Q}/volatility/historical", params=_w())
    assert resp.status_code == 500
    assert "secret" not in resp.text and "postgresql" not in resp.text
    assert resp.json()["error"] == "INTERNAL_ERROR"


def test_non_quant_validation_errors_unchanged(client: TestClient) -> None:
    resp = client.get("/api/v1/ohlcv", params={"limit": "not-an-int"})
    if resp.status_code == 422:
        assert "detail" in resp.json()


def test_no_nan_or_inf_in_any_response(client: TestClient) -> None:
    for path, params in (
        ("/options/price-and-greeks", _pg_params()),
        ("/volatility/historical", _w()),
        ("/risk/var-es", _var()),
        ("/monte-carlo/simulate", _mc()),
    ):
        text = client.get(f"{Q}{path}", params=params).text
        assert "NaN" not in text and "Infinity" not in text


def test_float_regression_is_exact(client: TestClient) -> None:
    a = client.get(f"{Q}/risk/var-es", params=_var()).json()["result"]
    b = client.get(f"{Q}/risk/var-es", params=_var()).json()["result"]
    assert a == b
    assert math.isfinite(a["var_loss"]) and a["es_loss"] >= a["var_loss"]


# ------------------------------------------------------------------- frontend contract sync
def test_frontend_quant_types_match_backend_schemas(client: TestClient) -> None:
    """Every field of every /quant response schema is declared in ``quantTypes.ts``."""
    spec = client.get("/api/v1/openapi.json").json()
    schemas = spec["components"]["schemas"]
    ts_source = (
        Path(__file__).resolve().parent.parent / "frontend/src/lib/quantTypes.ts"
    ).read_text(encoding="utf-8")
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str):
                name = ref.rsplit("/", 1)[-1]
                if name not in seen:
                    seen.add(name)
                    walk(schemas[name])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path, item in spec["paths"].items():
        if path.startswith(Q):
            walk(item["get"]["responses"]["200"])
    assert "VaRESResponse" in seen and "SimulationSummary" in seen
    for name in seen:
        schema = schemas[name]
        if "enum" in schema:
            assert f"export type {name} =" in ts_source, name
            for member in schema["enum"]:
                assert f'"{member}"' in ts_source, f"{name}.{member}"
            continue
        start = ts_source.index(f"export interface {name} {{")
        block = ts_source[start : ts_source.index("\n}", start)]
        for field in schema.get("properties", {}):
            assert f"  readonly {field}:" in block, f"{name}.{field} missing in quantTypes.ts"
