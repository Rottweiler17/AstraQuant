"""Sprint 4 slice 4.3: order-flow facade and read-only GET API (compute on read, D-S4).

Every fixture is synthetic: ``is_synthetic`` sources, generated trades served by an in-memory
exact-trade store, and test-only reference data. The tests check the HTTP contract (GET only,
sanitized 422/500, no-store headers, query-size guard), the capability, entitlement and
reference-data gates, the deferral-register items assigned to 4.3, and that API values equal
direct engine calls (the API adds no mathematics).
"""

import hashlib
import json
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.api.v1 import orderflow as api
from backend.app.core.config import get_settings
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    DerivativesContractModel,
    ExchangeSessionModel,
    InstrumentModel,
    LotSizeHistoryModel,
    MonthlyIndexTickDeterminationModel,
    OhlcvBarModel,
    ProviderEntitlementModel,
    TickSizeHistoryModel,
)
from backend.app.db.session import get_engine, get_session_factory
from backend.app.domain.market_data import BBOQuoteRecord, TickTradeRecord
from backend.app.main import create_app
from backend.app.services.orderflow import facade
from backend.app.services.orderflow.classification import ClassificationParams, classify_trades
from backend.app.services.orderflow.footprint import FootprintParams, build_footprint
from backend.app.services.orderflow.models import (
    OrderFlowUnavailable,
    Reason,
    SessionSpec,
    normalize_trades,
)
from backend.app.services.orderflow.profile import ProfileParams, build_exact_profile

OF = "/api/v1/orderflow"
VP = "/api/v1/volume-profile"
GOLDEN = Path(__file__).resolve().parent / "golden" / "sprint4_3"
NOW = datetime(2025, 5, 6, 12, 0, tzinfo=UTC)
IST = timedelta(hours=5, minutes=30)

L1_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a4301")
OHLCV_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a4302")
NO_ENT_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a4303")
PENDING_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a4304")
QUOTE_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a4305")
UNKNOWN_SOURCE = uuid.UUID("00000000-0000-0000-0000-0000000a43ff")

IDX = "TESTIDX_SPOT"
FUT = "TESTIDX25JANFUT"
FUT_MAY = "TESTIDX25MAYFUT"
FUT_NOLOT = "OTHERIDX25JANFUT"
LOT = 75

TRADE_DAYS = (date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 8), date(2025, 5, 5))
EMPTY_DAY = date(2025, 1, 7)  # trading session without trades
SESSION_DAYS = (*TRADE_DAYS, EMPTY_DAY)
GAP_DAY = date(2025, 1, 8)


def _sid(key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"astraquant-test-4.3/{key}")


def s_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 3, 45, tzinfo=UTC)


def s_end(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 10, 0, tzinfo=UTC)


# ----------------------------------------------------------------------- synthetic data
def _trades(symbol: str, source: uuid.UUID, d: date, n: int = 300) -> list[TickTradeRecord]:
    base = s_start(d)
    out = []
    for i in range(n):
        ticks = ((i * 7) % 23) - 11 + (d.toordinal() % 5)
        price = Decimal("23500.00") + Decimal("0.05") * ticks
        out.append(
            TickTradeRecord(
                ts_exchange_utc=base + timedelta(seconds=75 * i),
                exchange_seq_id=i + 1,
                canonical_symbol=symbol,
                price=float(price),
                price_exact=price,
                qty=1 + (i % 4),
                source_id=source,
                source_stream_id="trades",
            )
        )
    return out


class MemoryStore:
    """In-memory exact-trade store over synthetic records (test double for the 4.5 store)."""

    def __init__(
        self, trades: Sequence[TickTradeRecord], quotes: Sequence[BBOQuoteRecord] = ()
    ) -> None:
        self.trades = list(trades)
        self.quotes = list(quotes)
        self.calls: list[tuple[datetime, datetime]] = []

    def load_trades(
        self, *, source_id: uuid.UUID, canonical_symbol: str, start_utc: datetime, end_utc: datetime
    ) -> list[TickTradeRecord]:
        self.calls.append((start_utc, end_utc))
        return [
            t
            for t in self.trades
            if t.source_id == source_id
            and t.canonical_symbol == canonical_symbol
            and start_utc <= t.ts_exchange_utc < end_utc
        ]

    def load_quotes(
        self, *, source_id: uuid.UUID, canonical_symbol: str, start_utc: datetime, end_utc: datetime
    ) -> list[BBOQuoteRecord]:
        return [
            q
            for q in self.quotes
            if q.source_id == source_id
            and q.canonical_symbol == canonical_symbol
            and start_utc <= q.ts_exchange_utc < end_utc
        ]


class Declared:
    def __init__(self, decl: facade.SourceDeclaration) -> None:
        self.decl = decl

    def get(self, source_id: uuid.UUID) -> facade.SourceDeclaration | None:
        return self.decl


LOTS_DECL = facade.SourceDeclaration(quantity_unit="LOTS", ohlcv_label_is_start=True)


def _all_trades() -> list[TickTradeRecord]:
    out: list[TickTradeRecord] = []
    for d in TRADE_DAYS:
        sym = FUT_MAY if d.month == 5 else FUT
        for src in (L1_SOURCE, NO_ENT_SOURCE, PENDING_SOURCE, QUOTE_SOURCE):
            out += _trades(sym, src, d)
        if d.month == 1:
            out += _trades(FUT_NOLOT, L1_SOURCE, d)
            out += _trades(IDX, L1_SOURCE, d)
    return out


def _quotes() -> list[BBOQuoteRecord]:
    out = []
    for t in _trades(FUT, QUOTE_SOURCE, date(2025, 1, 6)):
        mid = t.price_exact
        assert mid is not None
        out.append(
            BBOQuoteRecord(
                ts_exchange_utc=t.ts_exchange_utc - timedelta(milliseconds=200),
                canonical_symbol=FUT,
                bid_px=float(mid - Decimal("0.05")),
                bid_qty=10,
                ask_px=float(mid + Decimal("0.05")),
                ask_qty=10,
                source_id=QUOTE_SOURCE,
                bid_px_exact=mid - Decimal("0.05"),
                ask_px_exact=mid + Decimal("0.05"),
            )
        )
    return out


def _source(sid: uuid.UUID, tier: str, name: str) -> DataSourceModel:
    return DataSourceModel(
        source_id=sid,
        provider_name=name,
        capability_tier=tier,
        default_granularity="tick" if tier != "OHLCV" else "5m",
        is_synthetic=True,
    )


def _profile(
    sid: uuid.UUID, tier: str, status: str = "VERIFIED", bbo: bool = False
) -> DataCapabilityProfileModel:
    trades = tier != "OHLCV"
    return DataCapabilityProfileModel(
        profile_id=_sid(f"profile/{sid}"),
        source_id=sid,
        venue="NSE",
        segment="FO",
        capability_tier=tier,
        trade_data_available=trades,
        historical_trade_available=trades,
        bbo_quotes_available=bbo,
        effective_from=date(2024, 1, 1),
        entitlement_status=status,
    )


def _entitlement(sid: uuid.UUID) -> ProviderEntitlementModel:
    return ProviderEntitlementModel(
        entitlement_id=_sid(f"entitlement/{sid}"),
        source_id=sid,
        data_product="SYNTHETIC_TRADES",
        permitted_use="NON_COMMERCIAL_RESEARCH",
        permitted_storage=True,
        permitted_display=True,
        permitted_simulation=False,
        redistribution_allowed=False,
        agreement_reference="SYNTHETIC-TEST-AGREEMENT-4.3",
        approval_status="APPROVED",
        effective_from=date(2020, 1, 1),
    )


def _instrument(symbol: str, asset_class: str, base: str = "TESTIDX") -> InstrumentModel:
    return InstrumentModel(
        instrument_id=_sid(f"instrument/{symbol}"),
        canonical_symbol=symbol,
        venue="NSE",
        segment="FO",
        asset_class=asset_class,
        base_symbol=base,
        tick_size=Decimal("0.05"),
    )


def _seed(session: Session) -> None:
    session.add_all(
        [
            _source(L1_SOURCE, "L1", "SYNTHETIC_4_3_L1"),
            _source(OHLCV_SOURCE, "OHLCV", "SYNTHETIC_4_3_OHLCV"),
            _source(NO_ENT_SOURCE, "L1", "SYNTHETIC_4_3_NO_ENTITLEMENT"),
            _source(PENDING_SOURCE, "L1", "SYNTHETIC_4_3_PENDING_PROFILE"),
            _source(QUOTE_SOURCE, "L1", "SYNTHETIC_4_3_BBO"),
        ]
    )
    session.flush()
    session.add_all(
        [
            _profile(L1_SOURCE, "L1"),
            _profile(OHLCV_SOURCE, "OHLCV"),
            _profile(NO_ENT_SOURCE, "L1"),
            _profile(PENDING_SOURCE, "L1", status="PENDING_VERIFICATION"),
            _profile(QUOTE_SOURCE, "L1", bbo=True),
            _entitlement(L1_SOURCE),
            _entitlement(OHLCV_SOURCE),
            _entitlement(PENDING_SOURCE),
            _entitlement(QUOTE_SOURCE),
        ]
    )
    idx = _instrument(IDX, "INDEX")
    other_idx = _instrument("OTHERIDX_SPOT", "INDEX", base="OTHERIDX")
    insts = [
        _instrument(FUT, "FUTURE"),
        _instrument(FUT_MAY, "FUTURE"),
        _instrument(FUT_NOLOT, "FUTURE", base="OTHERIDX"),
    ]
    session.add_all([idx, other_idx, *insts])
    session.flush()
    for inst, expiry, und in (
        (insts[0], date(2025, 1, 30), idx),
        (insts[1], date(2025, 5, 29), idx),
        (insts[2], date(2025, 1, 30), other_idx),
    ):
        session.add(
            DerivativesContractModel(
                instrument_id=inst.instrument_id,
                underlying_id=und.instrument_id,
                contract_type="FUT",
                expiry_date=expiry,
                expiry_cycle="MONTHLY",
            )
        )
    for base in ("TESTIDX", "OTHERIDX"):
        session.add(
            TickSizeHistoryModel(
                venue="NSE",
                base_symbol=base,
                contract_type="FUT",
                effective_from=date(2024, 1, 1),
                tick_size=Decimal("0.05"),
                source_circular_ref="TEST_ONLY",
            )
        )
    session.add(
        LotSizeHistoryModel(
            venue="NSE",
            base_symbol="TESTIDX",
            expiry_cycle="MONTHLY",
            effective_from=date(2024, 1, 1),
            lot_size=LOT,
            source_circular_ref="TEST_ONLY_LOT_RULE",
        )
    )
    session.add(
        MonthlyIndexTickDeterminationModel(
            venue="NSE",
            base_symbol="TESTIDX",
            applicable_year=2025,
            applicable_month=5,
            observation_date=date(2025, 4, 30),
            underlying_close_level=Decimal("24000"),
            determined_tick_size=Decimal("0.05"),
            observation_source="TEST_ONLY",
            source_reference="TEST_ONLY_SYNTHETIC",
            verification_status="UNVERIFIED",
        )
    )
    for d in SESSION_DAYS:
        session.add(
            ExchangeSessionModel(
                venue="NSE",
                session_date=d,
                session_type="REGULAR",
                regular_start_utc=s_start(d),
                regular_end_utc=s_end(d),
            )
        )
    session.add(
        DataQualityEventModel(
            quality_event_id=_sid("gap"),
            source_id=L1_SOURCE,
            instrument_id=_sid(f"instrument/{FUT}"),
            canonical_symbol=FUT,
            event_ts_utc=s_start(GAP_DAY) + timedelta(minutes=62),
            event_type="SEQ_GAP",
            severity="WARN",
            description="synthetic test gap",
            recovery_status="RESOLVED",
        )
    )
    for d in TRADE_DAYS[:3]:
        t = s_start(d)
        i = 0
        while t < s_end(d):
            px = Decimal("23500.00") + Decimal("0.05") * (i % 9)
            session.add(
                OhlcvBarModel(
                    ts_exchange_utc=t,
                    instrument_id=_sid(f"instrument/{FUT}"),
                    timeframe="5m",
                    source_id=OHLCV_SOURCE,
                    open=px,
                    high=px + Decimal("0.20"),
                    low=px - Decimal("0.10"),
                    close=px + Decimal("0.05"),
                    volume=10 + i % 7,
                    quality_flags=0,
                )
            )
            t += timedelta(minutes=5)
            i += 1
    session.commit()


@pytest.fixture()
def app_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    db_url = f"sqlite:///{tmp_path / 'orderflow_api.db'}"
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
    monkeypatch.setattr(api, "_utc_now", lambda: NOW)
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app_ref = app  # type: ignore[attr-defined]
        yield c


STORE = MemoryStore(_all_trades(), _quotes())


@pytest.fixture()
def client(app_client: TestClient) -> TestClient:
    """Client with the synthetic store and a LOTS / start-label declaration."""
    app = app_client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: STORE
    app.dependency_overrides[api.get_source_declarations] = lambda: Declared(LOTS_DECL)
    return app_client


def _db() -> Session:
    return get_session_factory()()


def _no_store(resp: Any) -> None:
    assert resp.headers.get("cache-control") == "no-store, private", resp.headers
    assert resp.headers.get("pragma") == "no-cache"


def _ok(resp: Any) -> dict[str, Any]:
    assert resp.status_code == 200, resp.text
    _no_store(resp)
    body: dict[str, Any] = resp.json()
    return body


def _err(resp: Any, code: str | None = None) -> dict[str, Any]:
    assert resp.status_code == 422, resp.text
    _no_store(resp)
    body: dict[str, Any] = resp.json()
    assert body["status"] == "INVALID_INPUT"
    assert set(body) == {"error", "message", "status", "details"}
    if code is not None:
        assert body["error"] == code, body
    return body


def _unavail(resp: Any, reason: str) -> dict[str, Any]:
    body = _ok(resp)
    assert body["status"] == "UNAVAILABLE", body
    assert body["reasons"] == [reason], body
    assert body["result"] is None
    return body


def fp_params(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "symbol": FUT,
        "source_id": str(L1_SOURCE),
        "session_date": "2025-01-06",
        "v_min_lots": 2,
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


def vp_params(d: date = date(2025, 1, 6), **over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "symbol": FUT,
        "source_id": str(L1_SOURCE),
        "range_start": s_start(d).isoformat(),
        "range_end": s_end(d).isoformat(),
    }
    p.update(over)
    return {k: v for k, v in p.items() if v is not None}


def _session_spec(d: date, tick: int | None = 5, lot: int | None = LOT) -> SessionSpec:
    return SessionSpec(d, "REGULAR", s_start(d), s_end(d), tick, lot, True, True)


def _engine_trades(d: date, symbol: str = FUT) -> list[Any]:
    recs = [t for t in STORE.trades if t.source_id == L1_SOURCE and t.canonical_symbol == symbol]
    recs = [t for t in recs if s_start(d) <= t.ts_exchange_utc < s_end(d)]
    trades, _ = normalize_trades(
        recs, quantity_unit="LOTS", lot_size_for=lambda r: LOT, is_synthetic=True
    )
    return trades


# ------------------------------------------------------------------------ HTTP contract
ROUTES = (f"{OF}/footprint", f"{OF}/delta", f"{OF}/cvd", VP, f"{VP}/levels")


def test_new_routes_are_get_only_and_registered(client: TestClient) -> None:
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    for route in ROUTES:
        assert set(paths[route]) == {"get"}, route
    app = client.app_ref  # type: ignore[attr-defined]
    for r in app.routes:
        if isinstance(r, APIRoute) and r.path.startswith(("/api/v1/orderflow", "/api/v1/volume")):
            assert r.methods is not None and r.methods <= {"GET", "HEAD"}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_mutating_methods_405_with_no_store(client: TestClient, route: str, method: str) -> None:
    resp = client.request(method.upper(), route)
    assert resp.status_code == 405
    _no_store(resp)


def test_unknown_path_and_cors_preflight_carry_no_store(client: TestClient) -> None:
    resp = client.get(f"{OF}/does-not-exist")
    assert resp.status_code == 404
    _no_store(resp)
    pre = client.options(
        f"{OF}/footprint",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    _no_store(pre)


def test_query_string_size_guard(client: TestClient) -> None:
    resp = client.get(f"{OF}/footprint", params=fp_params(pad="x" * (9 * 1024)))
    body = _err(resp, "QUERY_TOO_LARGE")
    assert "x" * 50 not in json.dumps(body)


def test_validation_errors_are_sanitized(client: TestClient) -> None:
    body = _err(client.get(f"{OF}/footprint", params=fp_params(v_min_lots="SECRET_INPUT")))
    text = json.dumps(body)
    assert "SECRET_INPUT" not in text
    assert all(set(d) == {"loc", "type", "msg"} for d in body["details"])
    _err(client.get(f"{OF}/footprint", params=fp_params(v_min_lots=None)))


def test_unexpected_error_is_generic_500(client: TestClient) -> None:
    class Boom(MemoryStore):
        def load_trades(self, **_: Any) -> list[TickTradeRecord]:
            raise RuntimeError("SECRET internal detail /srv/path")

    app = client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: Boom([])
    resp = client.get(f"{OF}/footprint", params=fp_params())
    assert resp.status_code == 500
    _no_store(resp)
    assert "SECRET" not in resp.text and "Traceback" not in resp.text
    assert resp.json() == {
        "error": "INTERNAL_ERROR",
        "message": "internal error",
        "status": "UNAVAILABLE",
    }


def test_response_size_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "MAX_RESPONSE_BYTES", 1000)
    _err(client.get(f"{OF}/footprint", params=fp_params()), "LIMIT_EXCEEDED")


# ---------------------------------------------------------------------- request validation
@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"as_of": "2025-01-06T12:00:00"}, "INVALID_INPUT"),  # naive
        ({"as_of": "2025-05-07T00:00:00+00:00"}, "FUTURE_TIME"),
        ({"session_date": "2025-05-07"}, "FUTURE_TIME"),
        ({"as_of": "2025-01-06T03:00:00+00:00"}, "INVALID_RANGE"),  # before the session
        ({"bar_minutes": 7}, "INVALID_INPUT"),
        ({"ratio": "abc"}, "INVALID_INPUT"),
        ({"ratio": "0.5"}, "INVALID_INPUT"),
        ({"ratio": "1e400"}, "INVALID_INPUT"),
        ({"ratio": "101"}, "INVALID_INPUT"),
        ({"u_max": "1.5"}, "INVALID_INPUT"),
        ({"n_stack": 1}, "INVALID_INPUT"),
        ({"max_quote_age_ms": 0}, "INVALID_INPUT"),
        ({"symbol": "NOPE_SYMBOL"}, "INSTRUMENT_NOT_FOUND"),
        ({"source_id": str(UNKNOWN_SOURCE)}, "DATA_SOURCE_NOT_FOUND"),
        (
            {
                "window_start": "2025-01-06T06:00:00+00:00",
                "window_end": "2025-01-06T05:00:00+00:00",
            },
            "INVALID_RANGE",
        ),
    ],
)
def test_footprint_request_rejections(
    client: TestClient, over: dict[str, Any], code: str | None
) -> None:
    resp = client.get(f"{OF}/footprint", params=fp_params(**over))
    if code is None:  # must be 422 or a computed result, never a 500
        assert resp.status_code in (200, 422), resp.text
        _no_store(resp)
    else:
        _err(resp, code)


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"range_end": s_start(date(2025, 1, 6)).isoformat()}, "INVALID_RANGE"),
        ({"as_of": "2025-01-06T03:00:00+00:00"}, "FUTURE_TIME"),  # range_start after as_of
        ({"range_start": "2025-01-06T03:45:00"}, "INVALID_INPUT"),
        ({"range_start": "2024-11-01T03:45:00+00:00"}, "LIMIT_EXCEEDED"),
        ({"alpha": "0.99"}, "INVALID_INPUT"),
        ({"sigma": 11}, "INVALID_INPUT"),
        ({"rho": "0"}, "INVALID_INPUT"),
        ({"fidelity": "MADE_UP"}, "INVALID_INPUT"),
    ],
)
def test_profile_request_rejections(client: TestClient, over: dict[str, Any], code: str) -> None:
    _err(client.get(VP, params=vp_params(**over)), code)


def test_cvd_anchor_rules(client: TestClient) -> None:
    base = {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"}
    # Anchor in an earlier session without span_sessions -> 422 (spec §6.3, MS-13).
    _err(client.get(f"{OF}/cvd", params=base | {"anchor": "2025-01-03T05:00:00+00:00"}))
    # span_sessions without an anchor -> 422.
    _err(client.get(f"{OF}/cvd", params=base | {"span_sessions": "true"}))
    # Span longer than the limit -> 422.
    far = base | {"span_sessions": "true", "anchor": "2024-11-01T05:00:00+00:00"}
    _err(client.get(f"{OF}/cvd", params=far), "LIMIT_EXCEEDED")
    _err(client.get(f"{OF}/cvd", params=base | {"lookback": 2}))


# ------------------------------------------------------------------ gates (UNAVAILABLE)
def test_default_store_is_unavailable_capability(app_client: TestClient) -> None:
    """Deferral: no exact-trade store until 4.5, so nothing is built from Parquet."""
    for route in (f"{OF}/footprint", f"{OF}/delta", f"{OF}/cvd"):
        body = _unavail(app_client.get(route, params=fp_params()), "CAPABILITY")
        assert body["provenance"]["is_synthetic"] is True
    _unavail(app_client.get(VP, params=vp_params()), "CAPABILITY")


def test_undeclared_quantity_unit_is_unavailable(app_client: TestClient) -> None:
    app = app_client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: STORE
    _unavail(app_client.get(f"{OF}/footprint", params=fp_params()), "QTY_UNIT_UNKNOWN")
    _unavail(app_client.get(VP, params=vp_params()), "QTY_UNIT_UNKNOWN")


def test_undeclared_bar_label_is_unavailable(app_client: TestClient) -> None:
    params = vp_params(source_id=str(OHLCV_SOURCE), fidelity="INFERRED_COARSE")
    _unavail(app_client.get(VP, params=params), "BAR_LABEL_UNKNOWN")


@pytest.mark.parametrize(
    ("source", "reason"),
    [(NO_ENT_SOURCE, "NOT_ENTITLED"), (PENDING_SOURCE, "CAPABILITY"), (OHLCV_SOURCE, "CAPABILITY")],
)
def test_capability_and_entitlement_gates(
    client: TestClient, source: uuid.UUID, reason: str
) -> None:
    _unavail(client.get(f"{OF}/footprint", params=fp_params(source_id=str(source))), reason)
    _unavail(client.get(VP, params=vp_params(source_id=str(source))), reason)


def test_missing_lot_and_tick_rules_are_unavailable(client: TestClient) -> None:
    body = _unavail(
        client.get(f"{OF}/footprint", params=fp_params(symbol=FUT_NOLOT)), "NO_LOT_SIZE"
    )
    assert body["provenance"]["canonical_symbol"] == FUT_NOLOT
    # An index has no derivatives tick rule (spec §4.2 covers contracts only). In lots it
    # already fails on the lot size; in units the engine reports the missing tick rule.
    _unavail(client.get(f"{OF}/footprint", params=fp_params(symbol=IDX)), "NO_LOT_SIZE")
    app = client.app_ref  # type: ignore[attr-defined]
    units = facade.SourceDeclaration(quantity_unit="UNITS")
    app.dependency_overrides[api.get_source_declarations] = lambda: Declared(units)
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(symbol=IDX)))
    assert body["status"] == "UNAVAILABLE"
    assert body["reasons"] == ["NO_TICK_RULE"]


def test_no_session_and_no_trades(client: TestClient) -> None:
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(session_date="2025-01-04")))
    assert body["status"] == "UNAVAILABLE" and body["reasons"] == ["NO_SESSION"]
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(session_date="2025-01-07")))
    assert body["status"] == "UNAVAILABLE" and body["reasons"] == ["NO_TRADES"]


# ---------------------------------------------------------------------- computed results
def test_footprint_equals_direct_engine_call(client: TestClient) -> None:
    body = _ok(client.get(f"{OF}/footprint", params=fp_params()))
    d = date(2025, 1, 6)
    session = _session_spec(d)
    classified = classify_trades(
        _engine_trades(d), sessions=[session], params=ClassificationParams()
    )
    direct = build_footprint(
        classified, session=session, params=FootprintParams(v_min_lots=2), window_end=s_end(d)
    )
    result = body["result"]
    assert result["input_hash"] == direct.input_hash
    assert body["status"] == direct.status.value
    assert result["capability_tier"] == "L1"
    assert len(result["bars"]) == len(direct.bars) == 75
    assert [b["delta"] for b in result["bars"]] == [b.delta for b in direct.bars]
    assert body["provenance"]["provider_name"] == "SYNTHETIC_4_3_L1"
    assert body["provenance"]["is_synthetic"] is True
    assert result["is_synthetic"] is True
    # Volumes are units: lots x the contract lot size from lot_size_history.
    assert sum(b["total_volume"] for b in result["bars"]) == sum(
        t.qty * LOT
        for t in STORE.trades
        if t.source_id == L1_SOURCE
        and t.canonical_symbol == FUT
        and s_start(d) <= t.ts_exchange_utc < s_end(d)
    )
    assert "LOT_SIZE_UNVERIFIED" not in body["reasons"]


def test_footprint_point_in_time(client: TestClient) -> None:
    as_of = s_start(date(2025, 1, 6)) + timedelta(minutes=62, seconds=30)
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(as_of=as_of.isoformat())))
    bars = body["result"]["bars"]
    assert len(bars) == 12  # the bar in progress at as_of is not emitted
    assert all(datetime.fromisoformat(b["end_utc"]) <= as_of for b in bars)
    _, end = STORE.calls[-1]
    assert end <= as_of


def test_delta_route_matches_footprint(client: TestClient) -> None:
    fp = _ok(client.get(f"{OF}/footprint", params=fp_params(v_min_lots=1)))
    dl = _ok(client.get(f"{OF}/delta", params=fp_params(v_min_lots=None)))
    assert [b["delta"] for b in dl["result"]["bars"]] == [b["delta"] for b in fp["result"]["bars"]]
    assert all("levels" not in b and "stacks" not in b for b in dl["result"]["bars"])
    assert dl["result"]["input_hash"] == fp["result"]["input_hash"]


def test_session_cvd(client: TestClient) -> None:
    fp = _ok(client.get(f"{OF}/delta", params=fp_params(v_min_lots=None)))
    cvd = _ok(client.get(f"{OF}/cvd", params=fp_params(v_min_lots=None)))
    deltas = [b["delta"] for b in fp["result"]["bars"]]
    assert [p["cvd"] for p in cvd["result"]["points"]][-1] == sum(deltas)
    assert cvd["result"]["capability_tier"] == "L1"
    assert cvd["excluded_sessions"] == []


def test_anchored_span_excludes_holidays_and_empty_sessions(client: TestClient) -> None:
    params = {
        "symbol": FUT,
        "source_id": str(L1_SOURCE),
        "session_date": "2025-01-08",
        "anchor": (s_start(date(2025, 1, 3)) + timedelta(minutes=30)).isoformat(),
        "span_sessions": "true",
    }
    body = _ok(client.get(f"{OF}/cvd", params=params))
    excluded = {(e["session_date"], e["reason"]) for e in body["excluded_sessions"]}
    assert excluded == {
        ("2025-01-04", "NO_SESSION"),
        ("2025-01-05", "NO_SESSION"),
        ("2025-01-07", "NO_TRADES"),
    }
    days = {p["session_date"] for p in body["result"]["points"]}
    assert days == {"2025-01-03", "2025-01-06", "2025-01-08"}
    # The gap recorded on 2025-01-08 degrades the CVD after it (spec §6.4).
    assert body["status"] == "DEGRADED"
    assert {"CVD_AFTER_GAP", "GAP"} <= set(body["reasons"])


def test_gap_event_flags_bar(client: TestClient) -> None:
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(session_date="2025-01-08")))
    flagged = [b for b in body["result"]["bars"] if "GAP" in b["flags"]]
    assert len(flagged) == 1
    assert flagged[0]["start_utc"] == (s_start(GAP_DAY) + timedelta(minutes=60)).isoformat()
    assert body["status"] == "DEGRADED"


def test_quotes_converted_exactly_and_used(client: TestClient) -> None:
    quotes, exact = facade.quotes_from_records(_quotes()[:3])
    assert exact
    assert quotes[0].bid_minor + 10 == quotes[0].ask_minor
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(source_id=str(QUOTE_SOURCE))))
    methods = body["result"]["inference_methods"]
    # Trades print at the quote midpoint, so the quote rule hands over to Lee-Ready (spec §3.3);
    # without quotes the tick rule would be used.
    assert set(methods) == {"INFERRED_LEE_READY"}
    plain = _ok(client.get(f"{OF}/footprint", params=fp_params()))
    assert set(plain["result"]["inference_methods"]) == {"INFERRED_TICK_RULE"}


def test_futidx_monthly_tick_determination(client: TestClient) -> None:
    body = _ok(
        client.get(f"{OF}/footprint", params=fp_params(symbol=FUT_MAY, session_date="2025-05-05"))
    )
    assert body["result"]["tick_minor"] == 5
    assert "TICK_UNVERIFIED" in body["reasons"]  # the determination row is UNVERIFIED


def test_exact_profile_equals_direct_engine_call(client: TestClient) -> None:
    body = _ok(client.get(VP, params=vp_params()))
    d = date(2025, 1, 6)
    direct = build_exact_profile(
        _engine_trades(d),
        sessions=[_session_spec(d)],
        params=ProfileParams(),
        range_start=s_start(d),
        range_end=s_end(d),
    )
    result = body["result"]
    assert result["input_hash"] == direct.input_hash
    assert result["profile_fidelity"] == "EXACT_TICK"
    assert result["capability_tier"] == "L1"
    assert result["value_area"]["poc_minor"] == direct.value_area.poc_minor  # type: ignore[union-attr]
    assert result["developing"] is False


def test_developing_profile_has_no_lookahead(client: TestClient) -> None:
    d = date(2025, 1, 6)
    as_of = s_start(d) + timedelta(hours=2)
    body = _ok(client.get(VP, params=vp_params(as_of=as_of.isoformat())))
    assert body["result"]["developing"] is True
    expected = sum(
        t.qty * LOT
        for t in STORE.trades
        if t.source_id == L1_SOURCE
        and t.canonical_symbol == FUT
        and s_start(d) <= t.ts_exchange_utc < as_of
    )
    assert body["result"]["total_volume"] == expected


def test_coarse_profile_from_ohlcv(client: TestClient) -> None:
    params = vp_params(source_id=str(OHLCV_SOURCE), fidelity="INFERRED_COARSE", timeframe="5m")
    body = _ok(client.get(VP, params=params))
    result = body["result"]
    assert result["profile_fidelity"] == "INFERRED_COARSE"
    assert result["capability_tier"] == "OHLCV"
    with _db() as db:
        bars = db.query(OhlcvBarModel).filter(OhlcvBarModel.source_id == OHLCV_SOURCE).all()
        d = date(2025, 1, 6)
        vol = sum(
            b.volume for b in bars if s_start(d) <= b.ts_exchange_utc.replace(tzinfo=UTC) < s_end(d)
        )
    assert result["total_volume"] == vol * LOT


def test_levels_with_initial_balance_and_migration(client: TestClient) -> None:
    params = {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"}
    body = _ok(client.get(f"{VP}/levels", params=params))
    assert body["previous_session_date"] == "2025-01-03"
    assert body["value_area_migration"] in ("HIGHER", "LOWER", "OVERLAPPING")
    assert isinstance(body["poc_shift_minor"], int)
    ib = body["initial_balance"]
    assert ib["status"] == "OK" and ib["high_minor"] >= ib["low_minor"]
    assert ib["capability_tier"] == "L1"
    assert set(body["result"]) >= {"value_area", "hvn", "lvn", "nodes_status"}
    # The previous trading session of 2025-01-08 is 2025-01-07, which has no trades.
    body = _ok(client.get(f"{VP}/levels", params=params | {"session_date": "2025-01-08"}))
    assert body["previous_session_date"] == "2025-01-07"
    assert body["value_area_migration"] is None


def test_levels_rejects_bad_ib(client: TestClient) -> None:
    params = {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"}
    _err(client.get(f"{VP}/levels", params=params | {"ib_minutes": 10}))
    _unavail(
        client.get(f"{VP}/levels", params=params | {"session_date": "2025-01-04"}), "NO_SESSION"
    )


# --------------------------------------------------------------------- facade unit tests
def test_facade_unavailable_reason_mapping() -> None:
    with pytest.raises(OrderFlowUnavailable) as err:
        facade.NoExactTradeStore().load_trades(
            source_id=L1_SOURCE, canonical_symbol=FUT, start_utc=NOW, end_utc=NOW
        )
    assert err.value.reason == Reason.CAPABILITY
    assert facade.NoSourceDeclarations().get(L1_SOURCE) is None


def test_parse_gap_range_text_and_open_ends() -> None:
    lo, hi = facade._parse_range('["2025-01-06 04:00:00+00","2025-01-06 04:10:00+00")')  # type: ignore[misc]
    assert lo == datetime(2025, 1, 6, 4, 0, tzinfo=UTC)
    assert hi == datetime(2025, 1, 6, 4, 10, tzinfo=UTC)
    assert facade._parse_range("[2025-01-06T04:00:00+00:00,)") == (
        datetime(2025, 1, 6, 4, 0, tzinfo=UTC),
        None,
    )
    assert facade._parse_range("garbage") is facade._UNREADABLE
    assert facade._parse_range("empty") == ()
    assert facade._parse_range(None) is None


def test_store_superset_is_clipped_point_in_time(client: TestClient) -> None:
    class Leaky(MemoryStore):
        def load_trades(self, **kw: Any) -> list[TickTradeRecord]:
            return [  # ignores the window
                t for t in self.trades if t.canonical_symbol == FUT and t.source_id == L1_SOURCE
            ]

    app = client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: Leaky(STORE.trades)
    as_of = s_start(date(2025, 1, 6)) + timedelta(hours=1)
    leaky = _ok(client.get(f"{OF}/footprint", params=fp_params(as_of=as_of.isoformat())))
    app.dependency_overrides[api.get_trade_store] = lambda: STORE
    clean = _ok(client.get(f"{OF}/footprint", params=fp_params(as_of=as_of.isoformat())))
    assert leaky["result"]["input_hash"] == clean["result"]["input_hash"]


def test_capability_tier_comes_from_profile(client: TestClient) -> None:
    with _db() as db:
        prof = db.get(DataCapabilityProfileModel, _sid(f"profile/{L1_SOURCE}"))
        assert prof is not None
        prof.capability_tier = "L2"
        db.commit()
    body = _ok(client.get(f"{OF}/footprint", params=fp_params()))
    assert body["result"]["capability_tier"] == "L2"
    assert body["provenance"]["capability_tier"] == "L2"
    body = _ok(client.get(VP, params=vp_params()))
    assert body["result"]["capability_tier"] == "L2"


# ---------------------------------------------------------------------- golden outputs
def _canonical(body: dict[str, Any]) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


GOLDEN_CASES = {
    "footprint": (f"{OF}/footprint", fp_params()),
    "cvd": (f"{OF}/cvd", fp_params(v_min_lots=None)),
    "profile": (VP, vp_params()),
    "levels": (
        f"{VP}/levels",
        {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"},
    ),
    "footprint_gap_day_degraded": (f"{OF}/footprint", fp_params(session_date="2025-01-08")),
    "cvd_span_with_exclusions": (
        f"{OF}/cvd",
        {
            "symbol": FUT,
            "source_id": str(L1_SOURCE),
            "session_date": "2025-01-08",
            "anchor": "2025-01-04T05:00:00+00:00",
            "span_sessions": "true",
        },
    ),
}


@pytest.mark.parametrize("name", sorted(GOLDEN_CASES))
def test_golden_outputs(client: TestClient, name: str) -> None:
    route, params = GOLDEN_CASES[name]
    body = _ok(client.get(route, params=params))
    text = _canonical(body)
    path = GOLDEN / f"{name}.json"
    if not path.exists():  # first generation only; committed files are compared afterwards
        pytest.fail(f"golden file missing: {path}")
    expected = path.read_text(encoding="utf-8").strip()
    assert (
        hashlib.sha256(text.encode()).hexdigest() == hashlib.sha256(expected.encode()).hexdigest()
    ), f"{name} output changed; review and regenerate the golden file deliberately"


def test_facade_and_api_have_no_broker_code_and_no_engine_math() -> None:
    root = Path(__file__).resolve().parents[1] / "backend" / "app"
    for path in (root / "services/orderflow/facade.py", root / "api/v1/orderflow.py"):
        text = path.read_text(encoding="utf-8")
        assert "broker" not in text.lower(), path.name
        assert "09:15" not in text and "9:15" not in text, path.name
        # The layers orchestrate; imbalance, CVD and value-area mathematics stay in the engines.
        for engine_name in (
            "def value_area",
            "def point_of_control",
            "def smooth",
            "def _build_bar",
        ):
            assert engine_name not in text, (path.name, engine_name)


# ------------------------------------------------------------------ review round 1 (S43)
def _add(*rows: Any) -> None:
    with _db() as db:
        db.add_all(rows)
        db.commit()


@pytest.mark.parametrize("value", ["1e100000000", "1e-100000000", "1E5", "-1", "3/1", " 3"])
@pytest.mark.parametrize(
    ("route", "name"),
    [(f"{OF}/footprint", "ratio"), (f"{OF}/footprint", "u_max"), (VP, "alpha"), (VP, "rho")],
)
def test_s43_sec_01_exponent_parameters_rejected_fast(
    client: TestClient, route: str, name: str, value: str
) -> None:
    import time

    params = fp_params() if route.endswith("footprint") else vp_params()
    t0 = time.perf_counter()
    _err(client.get(route, params=params | {name: value}))
    assert time.perf_counter() - t0 < 2.0


def test_s43_sec_02_handlers_run_in_threadpool() -> None:
    import inspect

    for fn in (api.footprint, api.delta, api.cvd, api.volume_profile, api.volume_profile_levels):
        assert not inspect.iscoroutinefunction(fn), fn.__name__


def test_s43_sec_03_submitted_values_not_echoed(client: TestClient) -> None:
    body = _err(client.get(f"{OF}/footprint", params=fp_params(symbol="SECRET<script>x")))
    assert "SECRET" not in json.dumps(body)
    body = _err(client.get(f"{OF}/footprint", params=fp_params(source_id=str(UNKNOWN_SOURCE))))
    assert str(UNKNOWN_SOURCE) not in json.dumps(body)


def test_s43_sec_04_gaps_after_as_of_are_not_used(client: TestClient) -> None:
    as_of = s_start(GAP_DAY) + timedelta(minutes=30)
    body = _ok(
        client.get(
            f"{OF}/footprint", params=fp_params(session_date="2025-01-08", as_of=as_of.isoformat())
        )
    )
    assert body["result"]["parameters"]["gaps"] == []
    assert "GAP" not in body["reasons"]


def test_s43_sec_05_capability_checked_on_every_session(client: TestClient) -> None:
    _add(
        DataCapabilityProfileModel(
            profile_id=_sid("profile/revoked-from-0108"),
            source_id=L1_SOURCE,
            venue="NSE",
            segment="FO",
            instrument_id=_sid(f"instrument/{FUT}"),
            capability_tier="L1",
            trade_data_available=True,
            historical_trade_available=True,
            effective_from=date(2025, 1, 8),
            entitlement_status="REVOKED",
        )
    )
    # The range starts on a covered day but reaches a day whose profile is revoked.
    params = vp_params(range_end=s_end(date(2025, 1, 8)).isoformat())
    _unavail(client.get(VP, params=params), "CAPABILITY")
    span = {
        "symbol": FUT,
        "source_id": str(L1_SOURCE),
        "session_date": "2025-01-06",
        "anchor": s_start(date(2025, 1, 3)).isoformat(),
        "span_sessions": "true",
    }
    assert _ok(client.get(f"{OF}/cvd", params=span))["status"] != "UNAVAILABLE"
    _unavail(client.get(f"{OF}/cvd", params=span | {"session_date": "2025-01-08"}), "CAPABILITY")


@pytest.mark.parametrize(
    "value",
    ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59.999999-14:00", "1969-12-31T00:00:00+00:00"],
)
def test_s43_sec_06_extreme_times_are_422(client: TestClient, value: str) -> None:
    _err(client.get(f"{OF}/footprint", params=fp_params(as_of=value)))
    _err(client.get(VP, params=vp_params(range_end=value)))


def test_s43_sec_07_store_faults_are_unavailable_not_422(client: TestClient) -> None:
    app = client.app_ref  # type: ignore[attr-defined]
    day = [t for t in STORE.trades if t.source_id == L1_SOURCE and t.canonical_symbol == FUT]
    dup = next(t for t in day if t.ts_exchange_utc.day == 6)
    app.dependency_overrides[api.get_trade_store] = lambda: MemoryStore([*day, dup])
    body = _unavail(client.get(f"{OF}/footprint", params=fp_params()), "INCOMPLETE_SOURCE")
    assert "stable" not in json.dumps(body)
    jan6 = [t for t in day if t.ts_exchange_utc.day == 6]
    other = [t.model_copy(update={"source_id": NO_ENT_SOURCE}) for t in jan6[:3]]

    class Mixed(MemoryStore):
        def load_trades(self, **kw: Any) -> list[TickTradeRecord]:
            return [*super().load_trades(**kw), *other]

    app.dependency_overrides[api.get_trade_store] = lambda: Mixed(day)
    _unavail(client.get(f"{OF}/footprint", params=fp_params()), "INCOMPLETE_SOURCE")


@pytest.mark.parametrize(
    ("anchor", "session_date", "effective"),
    [
        ("2025-01-04T04:45:00+00:00", "2025-01-06", s_start(date(2025, 1, 6))),  # holiday
        ("2025-01-07T05:00:00+00:00", "2025-01-08", s_start(date(2025, 1, 8))),  # no trades
    ],
)
def test_s43_qa_01_anchor_on_excluded_day(
    client: TestClient, anchor: str, session_date: str, effective: datetime
) -> None:
    params = {
        "symbol": FUT,
        "source_id": str(L1_SOURCE),
        "session_date": session_date,
        "anchor": anchor,
        "span_sessions": "true",
    }
    body = _ok(client.get(f"{OF}/cvd", params=params))
    assert body["result"] is not None
    assert body["effective_anchor"] == effective.isoformat()
    assert body["request"]["anchor"] == anchor
    assert body["result"]["points"][0]["start_utc"] == effective.isoformat()


def _footprint_gaps(client: TestClient, *rows: DataQualityEventModel) -> list[Any]:
    _add(*rows)
    body = _ok(client.get(f"{OF}/footprint", params=fp_params()))
    return [b["start_utc"] for b in body["result"]["bars"] if "GAP" in b["flags"]]


def _event(key: str, minutes: int, **kw: Any) -> DataQualityEventModel:
    d = date(2025, 1, 6)
    base: dict[str, Any] = {
        "quality_event_id": _sid(f"gap/{key}"),
        "source_id": L1_SOURCE,
        "instrument_id": _sid(f"instrument/{FUT}"),
        "canonical_symbol": FUT,
        "event_ts_utc": s_start(d) + timedelta(minutes=minutes),
        "event_type": "SEQ_GAP",
        "severity": "ERROR",
        "description": "synthetic",
        "recovery_status": "OPEN",
    }
    base.update(kw)
    return DataQualityEventModel(**base)


def bar_at(minutes: int) -> str:
    return (s_start(date(2025, 1, 6)) + timedelta(minutes=minutes)).isoformat()


def test_s43_qa_04_ranged_gap_flags_overlapping_bars(client: TestClient) -> None:
    lo = (s_start(date(2025, 1, 6)) + timedelta(minutes=12)).isoformat()
    hi = (s_start(date(2025, 1, 6)) + timedelta(minutes=21)).isoformat()
    flagged = _footprint_gaps(client, _event("ranged", 12, affected_range=f"[{lo},{hi})"))
    assert flagged == [bar_at(10), bar_at(15), bar_at(20)]


def test_s43_qa_04_gap_row_filters(client: TestClient) -> None:
    flagged = _footprint_gaps(
        client,
        _event("source-wide", 40, instrument_id=None, canonical_symbol=None),
        _event("info", 100, severity="INFO"),
        _event("other-instrument", 150, instrument_id=None, canonical_symbol="OTHER_SYMBOL"),
        _event("empty", 200, affected_range="empty"),
    )
    assert flagged == [bar_at(40)]


def test_s43_qa_05_unreadable_range_flags_whole_window(client: TestClient) -> None:
    flagged = _footprint_gaps(client, _event("unreadable", 5, affected_range="not a range"))
    assert len(flagged) == 75


def test_s43_qa_04_non_exact_quotes_degrade(client: TestClient) -> None:
    quotes = [
        q.model_copy(update={"bid_px_exact": None, "bid_px": float(q.bid_px) + 0.001})
        for q in _quotes()
    ]
    app = client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: MemoryStore(STORE.trades, quotes)
    body = _ok(client.get(f"{OF}/footprint", params=fp_params(source_id=str(QUOTE_SOURCE))))
    assert "PRICE_NOT_EXACT" in body["reasons"] and body["status"] == "DEGRADED"


def test_s43_qa_10_quotes_of_another_symbol_are_rejected(client: TestClient) -> None:
    quotes = [q.model_copy(update={"canonical_symbol": FUT_NOLOT}) for q in _quotes()]

    class Wrong(MemoryStore):
        def load_quotes(self, **kw: Any) -> list[BBOQuoteRecord]:
            return list(self.quotes)

    app = client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: Wrong(STORE.trades, quotes)
    _unavail(
        client.get(f"{OF}/footprint", params=fp_params(source_id=str(QUOTE_SOURCE))),
        "INCOMPLETE_SOURCE",
    )


def test_s43_qa_11_span_failure_names_the_session(client: TestClient) -> None:
    day3 = [
        t
        for t in STORE.trades
        if t.source_id == L1_SOURCE and t.canonical_symbol == FUT and t.ts_exchange_utc.day == 3
    ]
    app = client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: MemoryStore([*STORE.trades, day3[0]])
    params = {
        "symbol": FUT,
        "source_id": str(L1_SOURCE),
        "session_date": "2025-01-06",
        "anchor": s_start(date(2025, 1, 3)).isoformat(),
        "span_sessions": "true",
    }
    body = _unavail(client.get(f"{OF}/cvd", params=params), "INCOMPLETE_SOURCE")
    assert body["failed_session_date"] == "2025-01-03"


def test_s43_qa_04_option_tick_falls_back_to_opt_rule(client: TestClient) -> None:
    with _db() as db:
        opt = _instrument("TESTIDX25JAN23500CE", "OPTION")
        db.add(opt)
        db.flush()
        db.add(
            DerivativesContractModel(
                instrument_id=opt.instrument_id,
                underlying_id=_sid(f"instrument/{IDX}"),
                contract_type="CE",
                expiry_date=date(2025, 1, 30),
                expiry_cycle="MONTHLY",
                strike_price=Decimal("23500"),
            )
        )
        db.add(
            TickSizeHistoryModel(
                venue="NSE",
                base_symbol="TESTIDX",
                contract_type="OPT",
                effective_from=date(2024, 1, 1),
                tick_size=Decimal("0.05"),
                verification_status="UNVERIFIED",
            )
        )
        db.commit()
        ctx = facade.resolve_context(
            db,
            canonical_symbol="TESTIDX25JAN23500CE",
            source_id=L1_SOURCE,
            on_date=date(2025, 1, 6),
            display_at=NOW,
            declarations=Declared(LOTS_DECL),
            need_trades=True,
        )
        s = facade.load_sessions(db, ctx, date(2025, 1, 6), date(2025, 1, 6))[0]
    assert (s.tick_minor, s.tick_verified, s.lot_size) == (5, False, LOT)


def test_s43_qa_04_missing_futidx_determination_is_no_tick_rule(client: TestClient) -> None:
    with _db() as db:
        db.query(MonthlyIndexTickDeterminationModel).delete()
        db.commit()
    body = _ok(
        client.get(f"{OF}/footprint", params=fp_params(symbol=FUT_MAY, session_date="2025-05-05"))
    )
    assert body["status"] == "UNAVAILABLE" and body["reasons"] == ["NO_TICK_RULE"]


def test_s43_qa_04_lot_size_change_across_sessions(client: TestClient) -> None:
    _add(
        LotSizeHistoryModel(
            venue="NSE",
            base_symbol="TESTIDX",
            expiry_cycle="MONTHLY",
            effective_from=date(2025, 1, 8),
            lot_size=30,
            source_circular_ref="TEST_ONLY_LOT_CHANGE",
        )
    )
    params = vp_params(range_end=s_end(date(2025, 1, 8)).isoformat())
    body = _ok(client.get(VP, params=params))
    assert "LOT_SIZE_CHANGED" in body["reasons"]
    expected = sum(
        t.qty * (30 if t.ts_exchange_utc.day == 8 else LOT)
        for t in STORE.trades
        if t.source_id == L1_SOURCE
        and t.canonical_symbol == FUT
        and s_start(date(2025, 1, 6)) <= t.ts_exchange_utc < s_end(date(2025, 1, 8))
    )
    assert body["result"]["total_volume"] == expected


def test_s43_qa_04_bad_stored_bar_is_incomplete_source(client: TestClient) -> None:
    _add(
        OhlcvBarModel(
            ts_exchange_utc=s_start(date(2025, 1, 6)) + timedelta(seconds=30),
            instrument_id=_sid(f"instrument/{FUT}"),
            timeframe="5m",
            source_id=OHLCV_SOURCE,
            open=Decimal("0"),
            high=Decimal("1"),
            low=Decimal("0"),
            close=Decimal("1"),
            volume=1,
            quality_flags=0,
        )
    )
    params = vp_params(source_id=str(OHLCV_SOURCE), fidelity="INFERRED_COARSE")
    _unavail(client.get(VP, params=params), "INCOMPLETE_SOURCE")


def test_s43_qa_04_session_count_limit(client: TestClient) -> None:
    d = date(2024, 11, 1)
    rows = []
    while d < date(2025, 1, 3):
        if d not in SESSION_DAYS:
            rows.append(
                ExchangeSessionModel(
                    venue="NSE",
                    session_date=d,
                    session_type="REGULAR",
                    regular_start_utc=s_start(d),
                    regular_end_utc=s_end(d),
                )
            )
        d += timedelta(days=1)
    _add(*rows)
    params = vp_params(range_start=s_start(date(2024, 12, 1)).isoformat())
    _err(client.get(VP, params=params), "LIMIT_EXCEEDED")


def test_s43_qa_07_cvd_request_rules_before_data(app_client: TestClient) -> None:
    base = {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"}
    _err(app_client.get(f"{OF}/cvd", params=base | {"lookback": 2}))
    _err(app_client.get(f"{OF}/cvd", params=base | {"span_sessions": "true"}))


def test_s43_qa_08_migration_status_reported(client: TestClient) -> None:
    params = {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-08"}
    body = _ok(client.get(f"{VP}/levels", params=params))
    assert body["value_area_migration"] is None
    assert body["migration_status"] == "UNAVAILABLE"
    assert body["migration_reasons"] == ["NO_TRADES"]
    ok = _ok(client.get(f"{VP}/levels", params=params | {"session_date": "2025-01-06"}))
    assert ok["migration_status"] == "OK" and ok["migration_reasons"] == []


def test_s43_qa_13_coarse_levels_report_ib_reason(client: TestClient) -> None:
    params = {
        "symbol": FUT,
        "source_id": str(OHLCV_SOURCE),
        "session_date": "2025-01-06",
        "fidelity": "INFERRED_COARSE",
    }
    body = _ok(client.get(f"{VP}/levels", params=params))
    assert body["result"]["profile_fidelity"] == "INFERRED_COARSE"
    assert body["initial_balance"] is None and body["initial_balance_reasons"] == ["COARSE"]
    assert body["previous_session_date"] == "2025-01-03"


def test_s43_qa_09_daily_timeframe_rejected(client: TestClient) -> None:
    params = vp_params(source_id=str(OHLCV_SOURCE), fidelity="INFERRED_COARSE", timeframe="1d")
    _err(client.get(VP, params=params))


def test_s43_qa_04_cvd_and_ib_tier_from_profile(client: TestClient) -> None:
    with _db() as db:
        prof = db.get(DataCapabilityProfileModel, _sid(f"profile/{L1_SOURCE}"))
        assert prof is not None
        prof.capability_tier = "L3"
        db.commit()
    cvd = _ok(client.get(f"{OF}/cvd", params=fp_params(v_min_lots=None)))
    assert cvd["result"]["capability_tier"] == "L3"
    levels = _ok(
        client.get(
            f"{VP}/levels",
            params={"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"},
        )
    )
    assert levels["initial_balance"]["capability_tier"] == "L3"


def _legacy_canon(value: object) -> object:
    """The slice 4.1 ``_canon`` before the fast path, kept to prove hashes did not change."""
    from collections.abc import Mapping
    from enum import StrEnum

    if isinstance(value, datetime):
        return (value.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(
            microseconds=1
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Mapping):
        return {str(k): _legacy_canon(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_legacy_canon(v) for v in value]
    if isinstance(value, bool | int | str) or value is None:
        return value
    return str(value)


def test_s43_qa_14_canonical_form_and_hash_unchanged() -> None:
    from collections import OrderedDict
    from enum import IntEnum
    from fractions import Fraction

    from backend.app.services.orderflow.models import _canon, input_hash

    class Lvl(IntEnum):
        A = 1

    sample: list[object] = [
        1,
        True,
        None,
        "x",
        Reason.GAP,
        Lvl.A,
        Decimal("1.50"),
        Fraction(1, 3),
        1.25,
        uuid.UUID(int=7),
        datetime(2025, 1, 6, 9, 15, tzinfo=IST_TZ),
        date(2025, 1, 6),
        (1, "a"),
        frozenset({2}),
        OrderedDict(b=1, a=[2, {"z": Decimal("0.1")}]),
        {3: "k"},
    ]
    for v in sample:
        assert _canon(v) == _legacy_canon(v), v
    assert (
        input_hash("pin", {"a": 1, "when": date(2025, 1, 6)}, [[1, "x", None, True]]) == PINNED_HASH
    )


IST_TZ = __import__("datetime").timezone(IST)
PINNED_HASH = "e7eca36ab4386d47d259b511fc3d829db474596c202821e9eef4ffa5a3e4f7c4"


def test_s43_unavailable_envelope_golden(app_client: TestClient) -> None:
    body = _ok(app_client.get(f"{OF}/footprint", params=fp_params()))
    path = GOLDEN / "unavailable_envelope.json"
    assert _canonical(body) == path.read_text(encoding="utf-8").strip()


# ------------------------------------------------------------------ review round 2 (R2)
def test_r2_01_gap_recorded_after_the_window_still_flags(client: TestClient) -> None:
    d = date(2025, 1, 6)
    lo = (s_start(d) + timedelta(minutes=12)).isoformat()
    hi = (s_start(d) + timedelta(minutes=21)).isoformat()
    audit = _event("audit-eod", 0, affected_range=f"[{lo},{hi})")
    audit.event_ts_utc = datetime(2025, 1, 6, 12, 0, tzinfo=UTC)  # recorded after the close
    flagged = _footprint_gaps(client, audit)
    assert flagged == [bar_at(10), bar_at(15), bar_at(20)]
    # Window ending before the recording time: still flagged inside the window.
    body = _ok(
        client.get(
            f"{OF}/footprint",
            params=fp_params(window_end=(s_start(d) + timedelta(minutes=60)).isoformat()),
        )
    )
    assert [b["start_utc"] for b in body["result"]["bars"] if "GAP" in b["flags"]] == [
        bar_at(10),
        bar_at(15),
        bar_at(20),
    ]
    # Known only after as_of: not used.
    early = _ok(
        client.get(
            f"{OF}/footprint",
            params=fp_params(as_of=(s_start(d) + timedelta(hours=2)).isoformat()),
        )
    )
    assert "GAP" not in early["reasons"]


@pytest.mark.parametrize(
    ("route", "params"),
    [
        (VP, vp_params()),
        (
            f"{VP}/levels",
            {"symbol": FUT, "source_id": str(L1_SOURCE), "session_date": "2025-01-06"},
        ),
    ],
)
def test_r2_02_profile_data_faults_are_unavailable(
    client: TestClient, route: str, params: dict[str, Any]
) -> None:
    dup = next(
        t
        for t in STORE.trades
        if t.source_id == L1_SOURCE and t.canonical_symbol == FUT and t.ts_exchange_utc.day == 6
    )
    app = client.app_ref  # type: ignore[attr-defined]
    app.dependency_overrides[api.get_trade_store] = lambda: MemoryStore([*STORE.trades, dup])
    body = _unavail(client.get(route, params=params), "INCOMPLETE_SOURCE")
    assert "stable" not in json.dumps(body)


def test_r2_03_effective_anchor_is_the_first_bar_used(client: TestClient) -> None:
    base = {"symbol": FUT, "source_id": str(L1_SOURCE), "span_sessions": "true"}
    body = _ok(
        client.get(
            f"{OF}/cvd",
            params=base | {"session_date": "2025-01-06", "anchor": "2025-01-03T04:47:00+00:00"},
        )
    )
    assert body["effective_anchor"] == "2025-01-03T04:50:00+00:00"
    assert body["result"]["points"][0]["start_utc"] == body["effective_anchor"]
    late = _ok(
        client.get(
            f"{OF}/cvd",
            params=base | {"session_date": "2025-01-06", "anchor": "2025-01-03T11:00:00+00:00"},
        )
    )
    assert late["effective_anchor"] == s_start(date(2025, 1, 6)).isoformat()
    assert {"session_date": "2025-01-03", "reason": "SESSION_BOUNDARY"} in late["excluded_sessions"]


@pytest.mark.parametrize("value", ["３", "٣", "０.７"])
def test_r2_04_non_ascii_digits_rejected(client: TestClient, value: str) -> None:
    _err(client.get(f"{OF}/footprint", params=fp_params(ratio=value)))
    _err(client.get(VP, params=vp_params(alpha=value)))
