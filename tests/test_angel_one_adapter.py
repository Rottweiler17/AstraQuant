"""ADR-010 phase 1: read-only Angel One candle adapter, guards and owner CLI.

All responses here are SYNTHETIC and only shaped like Angel One responses. No test
contacts Angel One: every request goes to an in-memory fake transport.
"""

from __future__ import annotations

import ast
import io
import json
import logging
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import CapabilityError
from backend.app.core.logging import JsonLogFormatter, SecretMaskingFilter, redact_secrets
from backend.app.db.models import (
    DataCapabilityProfileModel,
    InstrumentSnapshotModel,
    OhlcvBarModel,
    ProviderEntitlementModel,
)
from backend.app.db.session import get_engine, get_session_factory
from backend.app.domain.enums import EntitlementVerificationStatus, VerificationStatus
from backend.app.ingestion import angel_one, angel_one_cli
from backend.app.ingestion.angel_one import (
    ALLOWED_REQUESTS,
    ANGEL_SOURCE_ID,
    API_HOST,
    CANDLE_PATH,
    LOGIN_PATH,
    LOGOUT_PATH,
    SCRIP_MASTER_URL,
    AngelOneCandleAdapter,
    AngelOneClient,
    AngelOneCredentials,
    AngelOneDataError,
    AngelOneError,
    GuardedTransport,
    HttpResponse,
    RateLimiter,
    TransportRefusedError,
    _NoRedirectHandler,
    build_capability_profile,
    build_entitlement,
    chunk_date_range,
    decode_json,
    parse_candle_rows,
    parse_scrip_master_futures,
)
from backend.app.ingestion.pipeline import IngestionPipeline
from backend.app.storage.parquet_store import ParquetArchiveStore

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_APP = REPO_ROOT / "backend" / "app"
FAKE_KEY = "FAKEKEY123"
FAKE_CLIENT = "Z99999"
FAKE_PIN = "4321"
FAKE_TOTP = "654321"
FAKE_JWT = "eyJFAKE.header.signature"
INSTRUMENT = angel_one.angel_uuid("test.instrument")
SYMBOL = "NSE:FUTURE:BANKNIFTY:2026-12-29"


# --------------------------------------------------------------------------------------
# Fakes
# --------------------------------------------------------------------------------------


class FakeTransport:
    """Records requests and answers from a routing table keyed by path."""

    def __init__(self, routes: Mapping[str, list[HttpResponse]] | None = None) -> None:
        self.calls: list[tuple[str, str, dict[str, str], Any]] = []
        self._routes = {k: list(v) for k, v in (routes or {}).items()}

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> HttpResponse:
        decoded = json.loads(body) if body else None
        self.calls.append((method, url, dict(headers), decoded))
        path = url.split(".in", 1)[1]
        queue = self._routes.get(path)
        if not queue:
            raise AssertionError(f"unexpected request {method} {url}")
        return queue.pop(0) if len(queue) > 1 else queue[0]


def ok(data: Any) -> HttpResponse:
    return HttpResponse(
        200,
        json.dumps({"status": True, "message": "SUCCESS", "errorcode": "", "data": data}).encode(),
    )


def fail(code: str, message: str = "Invalid totp FAKE-DETAIL-SHOULD-NOT-LEAK") -> HttpResponse:
    return HttpResponse(
        200,
        json.dumps({"status": False, "message": message, "errorcode": code, "data": None}).encode(),
    )


LOGIN_OK = ok(
    {"jwtToken": f"Bearer {FAKE_JWT}", "refreshToken": "REFRESHFAKE", "feedToken": "FEEDFAKE"}
)
LOGOUT_OK = ok(None)

CANDLES = [
    ["2026-12-15T09:15:00+05:30", 51000.05, 51010, 50990.5, 51005.25, 900],
    ["2026-12-15T09:16:00+05:30", 51005.25, 51020.0, 51000, 51015.1, 450],
]

SCRIP_MASTER = [
    {
        "token": "40001",
        "symbol": "BANKNIFTY26JAN27FUT",
        "name": "BANKNIFTY",
        "expiry": "29DEC2026",
        "strike": "-1.000000",
        "lotsize": "30",
        "instrumenttype": "FUTIDX",
        "exch_seg": "NFO",
        "tick_size": "20.000000",
    },
    {
        "token": "40002",
        "symbol": "NIFTY26JAN27FUT",
        "name": "NIFTY",
        "expiry": "29DEC2026",
        "strike": "-1.000000",
        "lotsize": "75",
        "instrumenttype": "FUTIDX",
        "exch_seg": "NFO",
        "tick_size": "10.000000",
    },
    {
        "token": "40003",
        "symbol": "NIFTY26JAN2725000CE",
        "name": "NIFTY",
        "expiry": "29DEC2026",
        "strike": "2500000.000000",
        "lotsize": "75",
        "instrumenttype": "OPTIDX",
        "exch_seg": "NFO",
        "tick_size": "5.000000",
    },
    {
        "token": "40004",
        "symbol": "RELIANCE26JAN27FUT",
        "name": "RELIANCE",
        "expiry": "29DEC2026",
        "strike": "-1.000000",
        "lotsize": "500",
        "instrumenttype": "FUTSTK",
        "exch_seg": "NFO",
        "tick_size": "10.000000",
    },
    {
        "token": "99926000",
        "symbol": "Nifty 50",
        "name": "NIFTY",
        "expiry": "",
        "strike": "0",
        "lotsize": "1",
        "instrumenttype": "AMXIDX",
        "exch_seg": "NSE",
        "tick_size": "0",
    },
]


def creds() -> AngelOneCredentials:
    return AngelOneCredentials(api_key=FAKE_KEY, client_code=FAKE_CLIENT)


def no_sleep_limiter() -> RateLimiter:
    return RateLimiter(sleep=lambda _s: None)


# --------------------------------------------------------------------------------------
# Transport guard and execution isolation
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("POST", f"https://{API_HOST}/rest/secure/angelbroking/order/v1/placeOrder"),
        ("POST", f"https://{API_HOST}/rest/secure/angelbroking/order/v1/cancelOrder"),
        ("GET", f"https://{API_HOST}/rest/secure/angelbroking/order/v1/getPosition"),
        ("GET", f"https://{API_HOST}/rest/secure/angelbroking/portfolio/v1/getHolding"),
        ("GET", f"https://{API_HOST}/rest/secure/angelbroking/user/v1/getRMS"),
        ("POST", f"http://{API_HOST}{CANDLE_PATH}"),
        ("POST", f"https://evil.example{CANDLE_PATH}"),
        ("POST", f"https://{API_HOST}.evil.example{CANDLE_PATH}"),
        ("POST", f"https://{API_HOST}:8443{CANDLE_PATH}"),
        ("POST", f"https://user:pw@{API_HOST}{CANDLE_PATH}"),
        ("POST", f"https://{API_HOST}{CANDLE_PATH}?x=1"),
        ("POST", f"https://{API_HOST}{CANDLE_PATH}/"),
        ("GET", f"https://{API_HOST}{CANDLE_PATH}"),
        ("PUT", f"https://{API_HOST}{CANDLE_PATH}"),
        ("post", f"https://{API_HOST}{CANDLE_PATH}"),
        ("POST", SCRIP_MASTER_URL),
        ("POST", f"https://APICONNECT.ANGELONE.IN{CANDLE_PATH}"),
        ("POST", f"HTTPS://{API_HOST}{CANDLE_PATH}"),
        ("POST", f"https://{API_HOST}{CANDLE_PATH}?"),
        ("POST", f"https://{API_HOST}{CANDLE_PATH}#"),
        ("POST", f" https://{API_HOST}{CANDLE_PATH}"),
        ("POST", f"https://{API_HOST}/rest/secure/angelbroking/\thistorical/v1/getCandleData"),
        ("POST", f"https://{API_HOST}.{CANDLE_PATH}"),
        ("POST", f"https://{API_HOST}//rest/secure/angelbroking/historical/v1/getCandleData"),
        ("POST", f"https://{API_HOST}/rest/secure/angelbroking%2Fhistorical/v1/getCandleData"),
    ],
)
def test_transport_guard_refuses_before_network(method: str, url: str) -> None:
    inner = FakeTransport()
    with pytest.raises(TransportRefusedError):
        GuardedTransport(inner)(method, url, {}, None)
    assert inner.calls == []


def test_transport_guard_allows_exact_allowlist() -> None:
    inner = FakeTransport(
        {
            CANDLE_PATH: [ok([])],
            "/OpenAPI_File/files/OpenAPIScripMaster.json": [HttpResponse(200, b"[]")],
        }
    )
    guarded = GuardedTransport(inner)
    assert guarded("POST", f"https://{API_HOST}{CANDLE_PATH}", {}, b"{}").status == 200
    assert guarded("GET", SCRIP_MASTER_URL, {}, None).status == 200
    assert len(inner.calls) == 2


def test_allowlist_contains_only_read_only_paths() -> None:
    assert {path for _m, _h, path in ALLOWED_REQUESTS} == {
        LOGIN_PATH,
        LOGOUT_PATH,
        CANDLE_PATH,
        "/OpenAPI_File/files/OpenAPIScripMaster.json",
    }


def test_redirects_are_refused() -> None:
    import urllib.request

    req = urllib.request.Request(f"https://{API_HOST}{CANDLE_PATH}", method="POST")
    with pytest.raises(TransportRefusedError):
        _NoRedirectHandler().redirect_request(req, None, 302, "Found", {}, "https://evil.example/")


_FORBIDDEN_ENDPOINT_WORDS = (
    "placeorder",
    "modifyorder",
    "cancelorder",
    "/order/",
    "getorderbook",
    "gettradebook",
    "getposition",
    "convertposition",
    "getholding",
    "getrms",
    "gtt",
    "margin/v1",
)


@pytest.mark.parametrize("module_file", ["angel_one.py", "angel_one_cli.py"])
def test_source_scan_has_no_execution_endpoints(module_file: str) -> None:
    text = (BACKEND_APP / "ingestion" / module_file).read_text(encoding="utf-8").lower()
    for word in _FORBIDDEN_ENDPOINT_WORDS:
        assert word not in text, f"{module_file} mentions forbidden endpoint fragment {word!r}"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"relative import in {path}"
            assert node.module is not None
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def test_import_boundary_only_cli_imports_adapter() -> None:
    offenders = []
    for path in BACKEND_APP.rglob("*.py"):
        rel = path.relative_to(REPO_ROOT).as_posix()
        mods = _imported_modules(path)
        if rel != "backend/app/ingestion/angel_one_cli.py" and any(
            m.startswith("backend.app.ingestion.angel_one") for m in mods
        ):
            offenders.append(rel)
    assert offenders == []


def test_adapter_modules_import_no_api_or_virtual_trading_code() -> None:
    for name in ("angel_one.py", "angel_one_cli.py"):
        mods = _imported_modules(BACKEND_APP / "ingestion" / name)
        assert not any(m.startswith(("backend.app.api", "fastapi")) for m in mods)
        assert not any("virtual" in m or "paper" in m or "execution" in m for m in mods)


def test_global_settings_never_load_angel_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASTRAQUANT_ANGEL_API_KEY", FAKE_KEY)
    monkeypatch.setenv("ASTRAQUANT_ANGEL_CLIENT_CODE", FAKE_CLIENT)
    get_settings.cache_clear()
    settings = get_settings()
    assert not any("angel" in field for field in Settings.model_fields)
    assert FAKE_KEY not in repr(settings.model_dump())


def test_credentials_repr_hides_values() -> None:
    c = creds()
    for text in (repr(c), str(c), repr(AngelOneClient(c))):
        assert FAKE_KEY not in text and FAKE_CLIENT not in text


# --------------------------------------------------------------------------------------
# Redaction
# --------------------------------------------------------------------------------------


def test_redaction_masks_fake_login_exchange_in_logs() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(SecretMaskingFilter())
    logger = logging.getLogger("astraquant.test.angel_redaction")
    logger.disabled = False  # alembic's fileConfig in other tests disables existing loggers
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        request_body = json.dumps(
            {"clientcode": FAKE_CLIENT, "password": FAKE_PIN, "totp": FAKE_TOTP}
        )
        logger.info("login request %s", request_body)
        logger.info("login response %s", LOGIN_OK.body.decode())
        logger.info("headers X-PrivateKey: %s Authorization: Bearer %s", FAKE_KEY, FAKE_JWT)
        logger.info(
            "extras", extra={"jwtToken": FAKE_JWT, "totp": FAKE_TOTP, "clientcode": FAKE_CLIENT}
        )
    finally:
        logger.removeHandler(handler)
    output = stream.getvalue()
    for secret in (FAKE_CLIENT, FAKE_PIN, FAKE_TOTP, FAKE_JWT, "REFRESHFAKE", "FEEDFAKE", FAKE_KEY):
        assert secret not in output, secret


def test_redaction_leaves_ordinary_words() -> None:
    assert redact_secrets("spinning top pinned=ok") == "spinning top pinned=ok"


def test_error_messages_carry_no_response_body_or_secret() -> None:
    transport = FakeTransport({LOGIN_PATH: [fail("AB1050")]})
    client = AngelOneClient(creds(), transport=transport, rate_limiter=no_sleep_limiter())
    with pytest.raises(AngelOneError) as excinfo:
        client.login(pin=FAKE_PIN, totp=FAKE_TOTP)
    text = str(excinfo.value)
    assert excinfo.value.code == "AB1050"
    assert "FAKE-DETAIL-SHOULD-NOT-LEAK" not in text
    for secret in (FAKE_PIN, FAKE_TOTP, FAKE_KEY, FAKE_CLIENT):
        assert secret not in text
    assert not client.is_logged_in


def test_non_alphanumeric_error_code_is_not_echoed() -> None:
    transport = FakeTransport({LOGIN_PATH: [fail("<script>")]})
    client = AngelOneClient(creds(), transport=transport, rate_limiter=no_sleep_limiter())
    with pytest.raises(AngelOneError) as excinfo:
        client.login(pin=FAKE_PIN, totp=FAKE_TOTP)
    assert excinfo.value.code == "UNKNOWN"
    assert "<script>" not in str(excinfo.value)


# --------------------------------------------------------------------------------------
# Client
# --------------------------------------------------------------------------------------


def test_client_login_fetch_logout_sequence() -> None:
    transport = FakeTransport(
        {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [ok(CANDLES)], LOGOUT_PATH: [LOGOUT_OK]}
    )
    client = AngelOneClient(creds(), transport=transport, rate_limiter=no_sleep_limiter())
    client.login(pin=FAKE_PIN, totp=FAKE_TOTP)
    rows = client.get_candles(
        symbol_token="40001",
        interval="ONE_MINUTE",
        start=datetime(2026, 12, 15, 9, 0),
        end=datetime(2026, 12, 15, 15, 30),
    )
    client.logout()
    assert len(rows) == 2
    assert not client.is_logged_in
    login_call, candle_call, logout_call = transport.calls
    assert login_call[3] == {"clientcode": FAKE_CLIENT, "password": FAKE_PIN, "totp": FAKE_TOTP}
    assert "Authorization" not in login_call[2]
    assert login_call[2]["X-PrivateKey"] == FAKE_KEY
    assert candle_call[2]["Authorization"] == f"Bearer {FAKE_JWT}"
    assert candle_call[3] == {
        "exchange": "NFO",
        "symboltoken": "40001",
        "interval": "ONE_MINUTE",
        "fromdate": "2026-12-15 09:00",
        "todate": "2026-12-15 15:30",
    }
    assert logout_call[1].endswith(LOGOUT_PATH)


def test_candle_fetch_requires_login_and_numeric_token() -> None:
    client = AngelOneClient(creds(), transport=FakeTransport(), rate_limiter=no_sleep_limiter())
    with pytest.raises(AngelOneError, match="Not logged in"):
        client.get_candles(
            symbol_token="40001",
            interval="ONE_MINUTE",
            start=datetime(2026, 12, 15, 9, 0),
            end=datetime(2026, 12, 15, 15, 30),
        )
    with pytest.raises(AngelOneError):
        client.get_candles(
            symbol_token="40001/../x",
            interval="ONE_MINUTE",
            start=datetime(2026, 12, 15, 9, 0),
            end=datetime(2026, 12, 15, 15, 30),
        )


def test_login_rejects_malformed_totp_without_network() -> None:
    transport = FakeTransport()
    client = AngelOneClient(creds(), transport=transport, rate_limiter=no_sleep_limiter())
    with pytest.raises(AngelOneError, match="6-digit"):
        client.login(pin=FAKE_PIN, totp="12ab56")
    assert transport.calls == []


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (HttpResponse(429, b"slow down"), "RATE_LIMITED"),
        (HttpResponse(401, b"no"), "AUTH"),
        (HttpResponse(500, b"boom"), "HTTP_ERROR"),
        (HttpResponse(200, b"not json"), "ANGEL_ONE_DATA_INVALID"),
    ],
)
def test_http_failures_are_not_retried(response: HttpResponse, code: str) -> None:
    transport = FakeTransport({LOGIN_PATH: [response]})
    client = AngelOneClient(creds(), transport=transport, rate_limiter=no_sleep_limiter())
    with pytest.raises(AngelOneError) as excinfo:
        client.login(pin=FAKE_PIN, totp=FAKE_TOTP)
    assert excinfo.value.code == code
    assert len(transport.calls) == 1


def test_rate_limiter_respects_second_and_minute_windows() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def sleep(s: float) -> None:
        sleeps.append(s)
        now[0] += s

    limiter = RateLimiter(per_second=2, per_minute=5, clock=lambda: now[0], sleep=sleep)
    stamps = []
    for _ in range(6):
        limiter.acquire()
        stamps.append(now[0])
    for i in range(2, len(stamps)):
        assert stamps[i] - stamps[i - 2] >= 1.0 - 1e-9
    assert stamps[5] - stamps[0] >= 60.0 - 1e-9


def test_default_rate_limits_match_adr() -> None:
    limiter = RateLimiter()
    assert (limiter._per_second, limiter._per_minute) == (2, 150)


def test_chunking_is_contiguous_and_bounded() -> None:
    start, end = datetime(2027, 1, 1, 9, 0), datetime(2027, 3, 6, 15, 30)
    windows = chunk_date_range(start, end, "ONE_MINUTE")
    assert windows[0][0] == start and windows[-1][1] == end
    assert len(windows) == 3
    for (_a, b), (c, _d) in zip(windows, windows[1:], strict=False):
        assert (c - b).total_seconds() == 60
    for a, b in windows:
        assert (b - a).days < 30
    with pytest.raises(AngelOneDataError):
        chunk_date_range(start, end, "THREE_MINUTE")


# --------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------


def _rows(raw: list[list[Any]]) -> Any:
    return decode_json(json.dumps(raw).encode())


def test_candles_convert_to_utc_with_exact_paise() -> None:
    recs = parse_candle_rows(
        _rows(CANDLES), instrument_id=INSTRUMENT, canonical_symbol=SYMBOL, interval="ONE_MINUTE"
    )
    assert [r.ts_exchange_utc for r in recs] == [
        datetime(2026, 12, 15, 3, 45, tzinfo=UTC),
        datetime(2026, 12, 15, 3, 46, tzinfo=UTC),
    ]
    first = recs[0]
    assert (first.open, first.high, first.low, first.close) == (
        Decimal("51000.05"),
        Decimal("51010.00"),
        Decimal("50990.50"),
        Decimal("51005.25"),
    )
    assert first.volume == 900 and first.timeframe == "1m" and first.source_id == ANGEL_SOURCE_ID


@pytest.mark.parametrize(
    "bad_row",
    [
        ["2026-12-15T09:15:00", 1, 1, 1, 1, 1],
        ["2026-12-15T09:15:00+00:00", 1, 1, 1, 1, 1],
        ["2026-12-15T09:15:00+05:30", 100.001, 101, 99, 100, 1],
        ["2026-12-15T09:15:00+05:30", 100, 101, 99, 100, 1.5],
        ["2026-12-15T09:15:00+05:30", 100, 101, 99, 100, -1],
        ["2026-12-15T09:15:00+05:30", 100, 99, 101, 100, 1],
        ["2026-12-15T09:15:00+05:30", 0, 101, 99, 100, 1],
        ["2026-12-15T09:15:00+05:30", 100, 101, 99, 100],
        ["2026-12-15T09:15:00+05:30", "abc", 101, 99, 100, 1],
        ["2026-12-15T09:15:00+05:30", True, 101, 99, 100, 1],
    ],
)
def test_candles_fail_closed_on_bad_rows(bad_row: list[Any]) -> None:
    with pytest.raises(AngelOneDataError):
        parse_candle_rows(
            _rows([bad_row]),
            instrument_id=INSTRUMENT,
            canonical_symbol=SYMBOL,
            interval="ONE_MINUTE",
        )


def test_candles_reject_duplicates_and_unsupported_interval() -> None:
    with pytest.raises(AngelOneDataError, match="Duplicate"):
        parse_candle_rows(
            _rows([CANDLES[0], CANDLES[0]]),
            instrument_id=INSTRUMENT,
            canonical_symbol=SYMBOL,
            interval="ONE_MINUTE",
        )
    with pytest.raises(AngelOneDataError):
        parse_candle_rows(
            _rows(CANDLES), instrument_id=INSTRUMENT, canonical_symbol=SYMBOL, interval="TEN_MINUTE"
        )


def test_scrip_master_selects_index_futures_only() -> None:
    recs = parse_scrip_master_futures(SCRIP_MASTER, as_of_date=date(2026, 12, 14))
    assert [(r.base_symbol, r.provider_token, r.lot_size, r.tick_size) for r in recs] == [
        ("BANKNIFTY", "40001", 30, Decimal("0.2")),
        ("NIFTY", "40002", 75, Decimal("0.1")),
    ]
    assert all(r.expiry_date == date(2026, 12, 29) for r in recs)
    assert all(r.verification_status == VerificationStatus.UNVERIFIED for r in recs)
    assert all(not r.is_synthetic and not r.is_expired for r in recs)


@pytest.mark.parametrize(
    "patch",
    [{"token": "40x01"}, {"lotsize": "0"}, {"tick_size": "abc"}, {"expiry": "2026-12-29"}],
)
def test_scrip_master_fails_closed_on_bad_entries(patch: dict[str, str]) -> None:
    entry = {**SCRIP_MASTER[0], **patch}
    with pytest.raises(AngelOneDataError):
        parse_scrip_master_futures([entry], as_of_date=date(2026, 12, 14))


# --------------------------------------------------------------------------------------
# MarketDataPort adapter
# --------------------------------------------------------------------------------------


def test_adapter_fails_closed_beyond_ohlcv() -> None:
    profile = build_capability_profile(
        effective_from=date(2027, 1, 1), entitlement_status=EntitlementVerificationStatus.VERIFIED
    )
    adapter = AngelOneCandleAdapter(profile=profile, ohlcv=[])
    assert adapter.is_synthetic is False and adapter.load_ohlcv() == []
    assert adapter.load_option_chain() == []
    with pytest.raises(CapabilityError):
        profile.require_option_chain()
    for loader in (
        adapter.load_trades,
        adapter.load_bbo_quotes,
        adapter.load_l2_snapshots,
        adapter.load_l3_events,
    ):
        with pytest.raises(CapabilityError):
            loader()


def test_adapter_refuses_ohlcv_until_profile_verified() -> None:
    adapter = AngelOneCandleAdapter(
        profile=build_capability_profile(effective_from=date(2027, 1, 1)), ohlcv=[]
    )
    with pytest.raises(CapabilityError):
        adapter.load_ohlcv()


def test_governance_records_default_to_pending_and_no_simulation() -> None:
    ent = build_entitlement(effective_from=date(2027, 1, 1))
    assert ent.approval_status.value == "PENDING_REVIEW"
    assert ent.permitted_simulation is False and ent.redistribution_allowed is False
    assert build_capability_profile(effective_from=date(2027, 1, 1)).entitlement_status.value == (
        "PENDING_VERIFICATION"
    )


# --------------------------------------------------------------------------------------
# Owner CLI against a migrated database (fake transport, no network)
# --------------------------------------------------------------------------------------


@pytest.fixture()
def migrated_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    db_url = f"sqlite:///{tmp_path / 'angel.db'}"
    monkeypatch.setenv("ASTRAQUANT_DATABASE_URL", db_url)
    monkeypatch.setenv("ASTRAQUANT_PARQUET_ROOT_DIR", str(tmp_path / "parquet"))
    get_settings.cache_clear()
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend/app/db/migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return get_session_factory()()


def _master_transport() -> FakeTransport:
    body = json.dumps(SCRIP_MASTER).encode()
    return FakeTransport({"/OpenAPI_File/files/OpenAPIScripMaster.json": [HttpResponse(200, body)]})


def _fetch(session: Session, out: io.StringIO, transport: FakeTransport, *, ingest: bool) -> int:
    return angel_one_cli.cmd_fetch(
        session,
        out,
        symbol="banknifty",
        expiry=date(2026, 12, 29),
        interval="ONE_MINUTE",
        start=date(2026, 12, 15),
        end=date(2026, 12, 15),
        ingest=ingest,
        prompt_secret=lambda prompt: FAKE_TOTP if "TOTP" in prompt else FAKE_PIN,
        credentials_factory=creds,
        transport=transport,
    )


def test_cli_refuses_angel_contact_until_owner_approves(migrated_session: Session) -> None:
    out = io.StringIO()
    assert angel_one_cli.cmd_register(migrated_session, out, as_of=date(2026, 12, 14)) == 0
    assert "PENDING_REVIEW" in out.getvalue() and "PENDING_VERIFICATION" in out.getvalue()

    transport = _master_transport()
    with pytest.raises(angel_one_cli.CliError, match="NOT_ENTITLED"):
        angel_one_cli.cmd_master(
            migrated_session, out, as_of=date(2026, 12, 14), ingest=True, transport=transport
        )
    assert transport.calls == []

    fetch_transport = FakeTransport()
    with pytest.raises(angel_one_cli.CliError, match="NOT_ENTITLED"):
        _fetch(migrated_session, out, fetch_transport, ingest=True)
    assert fetch_transport.calls == []

    # A wrong confirmation word changes nothing.
    rc = angel_one_cli.cmd_approve(
        migrated_session,
        out,
        agreement_reference="SmartAPI terms v1 read 2026-12-14",
        confirm=lambda _p: "yes",
    )
    assert rc == 1
    ent = migrated_session.get(ProviderEntitlementModel, angel_one.ANGEL_ENTITLEMENT_ID)
    assert ent is not None and ent.approval_status == "PENDING_REVIEW"


def test_pipeline_refuses_storage_while_entitlement_pending(
    migrated_session: Session, tmp_path: Path
) -> None:
    angel_one_cli.cmd_register(migrated_session, io.StringIO(), as_of=date(2026, 12, 14))
    profile = build_capability_profile(
        effective_from=date(2026, 12, 14), entitlement_status=EntitlementVerificationStatus.VERIFIED
    )
    adapter = AngelOneCandleAdapter(profile=profile, ohlcv=[])
    pipeline = IngestionPipeline(migrated_session, ParquetArchiveStore(tmp_path / "pq"))
    with pytest.raises(CapabilityError) as excinfo:
        pipeline.ingest_adapter(adapter=adapter, as_of_date=date(2026, 12, 15))
    assert excinfo.value.code == "ENTITLEMENT_NOT_APPROVED"


def test_cli_end_to_end_after_approval(migrated_session: Session) -> None:
    out = io.StringIO()
    angel_one_cli.cmd_register(migrated_session, out, as_of=date(2026, 12, 14))
    assert (
        angel_one_cli.cmd_approve(
            migrated_session,
            out,
            agreement_reference="SmartAPI terms v1 read 2026-12-14",
            confirm=lambda _p: "APPROVE",
        )
        == 0
    )
    prof = migrated_session.get(DataCapabilityProfileModel, angel_one.ANGEL_PROFILE_ID)
    assert prof is not None and prof.entitlement_status == "VERIFIED"

    assert (
        angel_one_cli.cmd_master(
            migrated_session,
            out,
            as_of=date(2026, 12, 14),
            ingest=True,
            transport=_master_transport(),
        )
        == 0
    )
    snaps = (
        migrated_session.execute(
            select(InstrumentSnapshotModel).where(
                InstrumentSnapshotModel.provider_id == angel_one.SCRIP_MASTER_PROVIDER_ID
            )
        )
        .scalars()
        .all()
    )
    assert sorted(str(s.provider_token) for s in snaps) == ["40001", "40002"]
    assert all(s.verification_status == "UNVERIFIED" for s in snaps)

    transport = FakeTransport(
        {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [ok(CANDLES)], LOGOUT_PATH: [LOGOUT_OK]}
    )
    out = io.StringIO()
    assert _fetch(migrated_session, out, transport, ingest=True) == 0
    assert "2 bars" in out.getvalue()
    bars = (
        migrated_session.execute(
            select(OhlcvBarModel).where(OhlcvBarModel.source_id == ANGEL_SOURCE_ID)
        )
        .scalars()
        .all()
    )
    assert len(bars) == 2
    assert {b.volume for b in bars} == {900, 450}
    assert [c[1].rsplit("/", 1)[1] for c in transport.calls] == [
        "loginByPassword",
        "getCandleData",
        "logout",
    ]
    for secret in (FAKE_PIN, FAKE_TOTP, FAKE_KEY, FAKE_CLIENT, FAKE_JWT):
        assert secret not in out.getvalue()

    # A re-fetch with a revised bar is reported and never overwrites the stored bar.
    revised = [CANDLES[0][:5] + [901], CANDLES[1]]
    transport2 = FakeTransport(
        {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [ok(revised)], LOGOUT_PATH: [LOGOUT_OK]}
    )
    out2 = io.StringIO()
    assert _fetch(migrated_session, out2, transport2, ingest=True) == 0
    assert "REVISED" in out2.getvalue() and "revised bars reported: 1" in out2.getvalue()
    migrated_session.expire_all()
    vols = {
        b.volume
        for b in migrated_session.execute(
            select(OhlcvBarModel).where(OhlcvBarModel.source_id == ANGEL_SOURCE_ID)
        ).scalars()
    }
    assert vols == {900, 450}


def test_cli_logs_out_even_when_candle_fetch_fails(migrated_session: Session) -> None:
    out = io.StringIO()
    angel_one_cli.cmd_register(migrated_session, out, as_of=date(2026, 12, 14))
    angel_one_cli.cmd_approve(
        migrated_session,
        out,
        agreement_reference="SmartAPI terms v1 read 2026-12-14",
        confirm=lambda _p: "APPROVE",
    )
    angel_one_cli.cmd_master(
        migrated_session, out, as_of=date(2026, 12, 14), ingest=True, transport=_master_transport()
    )
    transport = FakeTransport(
        {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [fail("AB2001")], LOGOUT_PATH: [LOGOUT_OK]}
    )
    with pytest.raises(AngelOneError):
        _fetch(migrated_session, io.StringIO(), transport, ingest=False)
    assert transport.calls[-1][1].endswith(LOGOUT_PATH)


def test_cli_main_reports_errors_safely(migrated_session: Session) -> None:
    out = io.StringIO()
    rc = angel_one_cli.main(["status"], session_factory=lambda: migrated_session, out=out)
    assert rc == 1 and "NOT REGISTERED" in out.getvalue()
    out = io.StringIO()
    rc = angel_one_cli.main(
        [
            "fetch",
            "--symbol",
            "NIFTY",
            "--expiry",
            "2026-12-29",
            "--start",
            "2026-12-15",
            "--end",
            "2026-12-15",
        ],
        session_factory=get_session_factory(),
        out=out,
    )
    assert rc == 2 and out.getvalue().startswith("ERROR:")


def test_cli_missing_credentials_message_names_keys_only(
    migrated_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("ASTRAQUANT_ANGEL_API_KEY", raising=False)
    monkeypatch.delenv("ASTRAQUANT_ANGEL_CLIENT_CODE", raising=False)
    out = io.StringIO()
    angel_one_cli.cmd_register(migrated_session, out, as_of=date(2026, 12, 14))
    angel_one_cli.cmd_approve(
        migrated_session,
        out,
        agreement_reference="SmartAPI terms v1 read 2026-12-14",
        confirm=lambda _p: "APPROVE",
    )
    angel_one_cli.cmd_master(
        migrated_session, out, as_of=date(2026, 12, 14), ingest=True, transport=_master_transport()
    )
    with pytest.raises(angel_one_cli.CliError, match="ASTRAQUANT_ANGEL_API_KEY"):
        angel_one_cli.cmd_fetch(
            migrated_session,
            out,
            symbol="BANKNIFTY",
            expiry=date(2026, 12, 29),
            interval="ONE_MINUTE",
            start=date(2026, 12, 15),
            end=date(2026, 12, 15),
            ingest=False,
            prompt_secret=lambda _p: "",
            transport=FakeTransport(),
        )


# --------------------------------------------------------------------------------------
# Review round AO-01..AO-13 additions
# --------------------------------------------------------------------------------------


def _capture(fn: Any) -> str:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SecretMaskingFilter())
    logger = logging.getLogger("astraquant.test.angel_redaction2")
    logger.disabled = False  # alembic's fileConfig in other tests disables existing loggers
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        fn(logger)
    finally:
        logger.removeHandler(handler)
    return stream.getvalue()


def test_logging_dict_repr_and_mapping_args_are_masked() -> None:
    headers = {
        "X-PrivateKey": FAKE_KEY,
        "clientcode": FAKE_CLIENT,
        "password": FAKE_PIN,
        "totp": FAKE_TOTP,
    }
    out = _capture(
        lambda lg: (
            lg.info("headers %s", headers),
            lg.info("%(totp)s/%(note)s", {"totp": FAKE_TOTP, "note": "ok"}),
        )
    )
    for secret in (FAKE_KEY, FAKE_CLIENT, FAKE_PIN, FAKE_TOTP):
        assert secret not in out
    assert "ok" in out
    assert FAKE_KEY not in redact_secrets(str(headers))


def test_logging_bad_format_does_not_raise_into_caller() -> None:
    out = _capture(lambda lg: lg.info("%(token)s", {"tok": "a"}))
    assert "%(token)s" in out


def test_network_errors_are_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request

    class Boom:
        def open(self, *_a: Any, **_k: Any) -> Any:
            raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a: Boom())
    with pytest.raises(AngelOneError) as excinfo:
        angel_one.urllib_transport("GET", SCRIP_MASTER_URL, {}, None)
    assert excinfo.value.code == "NETWORK_ERROR"


def test_daily_window_covers_whole_days() -> None:
    assert angel_one.session_window(date(2026, 12, 1), date(2026, 12, 5), "ONE_DAY") == (
        datetime(2026, 12, 1, 0, 0),
        datetime(2026, 12, 5, 23, 59),
    )
    assert angel_one.session_window(date(2026, 12, 1), date(2026, 12, 1), "ONE_MINUTE") == (
        datetime(2026, 12, 1, 9, 0),
        datetime(2026, 12, 1, 15, 30),
    )


def test_intraday_gaps_found_within_a_day_only() -> None:
    rows = [
        ["2026-12-15T09:15:00+05:30", 100, 101, 99, 100, 1],
        ["2026-12-15T09:16:00+05:30", 100, 101, 99, 100, 1],
        ["2026-12-15T09:20:00+05:30", 100, 101, 99, 100, 1],
        ["2026-12-16T09:15:00+05:30", 100, 101, 99, 100, 1],
    ]
    recs = parse_candle_rows(
        _rows(rows), instrument_id=INSTRUMENT, canonical_symbol=SYMBOL, interval="ONE_MINUTE"
    )
    gaps = angel_one.find_intraday_gaps(recs, "ONE_MINUTE")
    assert [(g.missing_bars, g.after_utc.minute) for g in gaps] == [(3, 46)]
    assert angel_one.find_intraday_gaps(recs, "ONE_DAY") == []


def _approved(session: Session) -> None:
    out = io.StringIO()
    angel_one_cli.cmd_register(session, out, as_of=date(2026, 12, 14))
    angel_one_cli.cmd_approve(
        session,
        out,
        agreement_reference="SmartAPI terms v1 read 2026-12-14",
        confirm=lambda _p: "APPROVE",
    )
    angel_one_cli.cmd_master(
        session, out, as_of=date(2026, 12, 14), ingest=True, transport=_master_transport()
    )


def test_approval_stamps_time_and_tampered_terms_block_contact(migrated_session: Session) -> None:
    _approved(migrated_session)
    ent = migrated_session.get(ProviderEntitlementModel, angel_one.ANGEL_ENTITLEMENT_ID)
    assert ent is not None and "approved by owner via CLI at" in str(ent.agreement_reference)
    ent.permitted_simulation = True
    migrated_session.commit()
    transport = _master_transport()
    with pytest.raises(angel_one_cli.CliError, match="ADR-010"):
        angel_one_cli.cmd_master(
            migrated_session,
            io.StringIO(),
            as_of=date(2026, 12, 14),
            ingest=False,
            transport=transport,
        )
    assert transport.calls == []


def test_expired_entitlement_blocks_contact(migrated_session: Session) -> None:
    _approved(migrated_session)
    ent = migrated_session.get(ProviderEntitlementModel, angel_one.ANGEL_ENTITLEMENT_ID)
    assert ent is not None
    ent.effective_to = date(2026, 12, 14)
    ent.effective_from = date(2026, 12, 1)
    migrated_session.commit()
    with pytest.raises(CapabilityError):
        angel_one_cli.cmd_master(
            migrated_session,
            io.StringIO(),
            as_of=date(2026, 12, 14),
            ingest=False,
            transport=_master_transport(),
        )


def test_gaps_and_revisions_are_stored_as_quality_events(migrated_session: Session) -> None:
    from backend.app.db.models import DataQualityEventModel

    _approved(migrated_session)
    gapped = [CANDLES[0], ["2026-12-15T09:19:00+05:30", 51005.25, 51020.0, 51000, 51015.1, 450]]
    t1 = FakeTransport(
        {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [ok(gapped)], LOGOUT_PATH: [LOGOUT_OK]}
    )
    out = io.StringIO()
    assert _fetch(migrated_session, out, t1, ingest=True) == 0
    assert "in-session gaps: 1" in out.getvalue()
    revised = [CANDLES[0][:5] + [901], gapped[1]]
    t2 = FakeTransport(
        {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [ok(revised)], LOGOUT_PATH: [LOGOUT_OK]}
    )
    assert _fetch(migrated_session, io.StringIO(), t2, ingest=True) == 0
    events = (
        migrated_session.execute(
            select(DataQualityEventModel).where(DataQualityEventModel.source_id == ANGEL_SOURCE_ID)
        )
        .scalars()
        .all()
    )
    kinds = sorted(e.event_type for e in events)
    assert kinds == ["BAR_REVISED", "MISSING_BARS"]
    assert all(e.severity == "WARN" and e.resync_ref for e in events)


def test_logout_failure_does_not_mask_fetch_error(migrated_session: Session) -> None:
    _approved(migrated_session)
    transport = FakeTransport(
        {
            LOGIN_PATH: [LOGIN_OK],
            CANDLE_PATH: [fail("AB2001")],
            LOGOUT_PATH: [HttpResponse(500, b"")],
        }
    )
    out = io.StringIO()
    with pytest.raises(AngelOneError) as excinfo:
        _fetch(migrated_session, out, transport, ingest=False)
    assert excinfo.value.code == "AB2001"
    assert "WARNING: logout did not complete" in out.getvalue()


def test_angel_source_row_notes_are_not_local_file() -> None:
    text = (BACKEND_APP / "ingestion" / "pipeline.py").read_text(encoding="utf-8")
    assert "External source ({adapter.provider_name})" in text


def test_non_string_messages_and_tracebacks_are_masked() -> None:
    def emit(lg: logging.Logger) -> None:
        lg.error({"password": "hunter2"})
        lg.error(Exception("token=abc123"))
        try:
            raise RuntimeError("password=hunter3")
        except RuntimeError:
            lg.exception("failed")

    out = _capture(emit)
    for secret in ("hunter2", "abc123", "hunter3"):
        assert secret not in out
    assert "RuntimeError" in out


def test_gap_event_is_not_reopened_by_refetch(migrated_session: Session) -> None:
    from backend.app.db.models import DataQualityEventModel

    _approved(migrated_session)
    gapped = [CANDLES[0], ["2026-12-15T09:19:00+05:30", 51005.25, 51020.0, 51000, 51015.1, 450]]

    def run() -> None:
        t = FakeTransport(
            {LOGIN_PATH: [LOGIN_OK], CANDLE_PATH: [ok(gapped)], LOGOUT_PATH: [LOGOUT_OK]}
        )
        assert _fetch(migrated_session, io.StringIO(), t, ingest=True) == 0

    run()
    ev = migrated_session.execute(
        select(DataQualityEventModel).where(DataQualityEventModel.event_type == "MISSING_BARS")
    ).scalar_one()
    ev.recovery_status = "RESOLVED"
    migrated_session.commit()
    run()
    migrated_session.expire_all()
    rows = (
        migrated_session.execute(
            select(DataQualityEventModel).where(DataQualityEventModel.event_type == "MISSING_BARS")
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1 and rows[0].recovery_status == "RESOLVED"
