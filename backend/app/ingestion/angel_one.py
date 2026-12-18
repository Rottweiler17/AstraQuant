"""Read-only Angel One SmartAPI historical-candle adapter (ADR-010, phase 1).

Scope: NFO index-futures candles into canonical ``OHLCVRecord`` (capability tier OHLCV).
This module never places, modifies or cancels orders and never reads positions, holdings
or funds. Every HTTP call goes through :class:`GuardedTransport`, which allows only a fixed
host and exact method/path pairs and refuses everything else before any network I/O.

Credentials: only the API key and client code are read from the local git-ignored ``.env``
by :class:`AngelOneCredentials`, which is used only by the owner-run CLI. The PIN and the
TOTP code are passed in per run and never stored. Session tokens live in memory only.

Facts marked UNVERIFIED below come from Angel One forum posts and documentation read on
2026-12-18 and must be confirmed against the first real responses (ADR-010 phase 1b).
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from datetime import time as dt_time
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.app.domain.capabilities import (
    DataCapabilityProfile,
    FeatureCapability,
    ProviderEntitlement,
)
from backend.app.domain.contracts import InstrumentMasterSnapshotRecord
from backend.app.domain.enums import (
    CapabilityTier,
    ContractType,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    VerificationStatus,
)
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)
from backend.app.ingestion.port import MarketDataPort

PROVIDER_NAME = "ANGEL_ONE_SMARTAPI"
SCRIP_MASTER_PROVIDER_ID = "ANGEL_ONE_SCRIP_MASTER"
DATA_PRODUCT = "SMARTAPI_HISTORICAL_CANDLES"
PERMITTED_USE = "PERSONAL_RESEARCH"

API_HOST = "apiconnect.angelone.in"
MASTER_HOST = "margincalculator.angelone.in"

LOGIN_PATH = "/rest/auth/angelbroking/user/v1/loginByPassword"
LOGOUT_PATH = "/rest/secure/angelbroking/user/v1/logout"
CANDLE_PATH = "/rest/secure/angelbroking/historical/v1/getCandleData"
SCRIP_MASTER_PATH = "/OpenAPI_File/files/OpenAPIScripMaster.json"

#: The complete set of requests this adapter may ever make. Anything else is refused.
ALLOWED_REQUESTS: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("POST", API_HOST, LOGIN_PATH),
        ("POST", API_HOST, LOGOUT_PATH),
        ("POST", API_HOST, CANDLE_PATH),
        ("GET", MASTER_HOST, SCRIP_MASTER_PATH),
    }
)

SCRIP_MASTER_URL = f"https://{MASTER_HOST}{SCRIP_MASTER_PATH}"

IST = timezone(timedelta(hours=5, minutes=30))
_IST_OFFSET = timedelta(hours=5, minutes=30)

Timeframe = Literal["1m", "5m", "15m", "1h", "1d"]

#: Angel One interval name -> canonical timeframe (only intervals the canonical model holds).
INTERVAL_TIMEFRAMES: Mapping[str, Timeframe] = {
    "ONE_MINUTE": "1m",
    "FIVE_MINUTE": "5m",
    "FIFTEEN_MINUTE": "15m",
    "ONE_HOUR": "1h",
    "ONE_DAY": "1d",
}

#: Maximum calendar days per getCandleData request (UNVERIFIED, Angel One docs/forum).
INTERVAL_MAX_DAYS: Mapping[str, int] = {
    "ONE_MINUTE": 30,
    "FIVE_MINUTE": 100,
    "FIFTEEN_MINUTE": 200,
    "ONE_HOUR": 400,
    "ONE_DAY": 2000,
}

SUPPORTED_BASE_SYMBOLS: frozenset[str] = frozenset({"NIFTY", "BANKNIFTY"})

_NS = UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")
_PAISE = Decimal("0.01")
_HTTP_TIMEOUT_SEC = 30.0


# --------------------------------------------------------------------------------------
# Errors (messages are fixed text plus provider error codes; never response bodies,
# headers, tokens or credentials)
# --------------------------------------------------------------------------------------


class AngelOneError(Exception):
    """Base error for the Angel One adapter. Carries no secret material."""

    def __init__(self, message: str, *, code: str = "ANGEL_ONE_ERROR") -> None:
        super().__init__(message)
        self.code = code


class TransportRefusedError(AngelOneError):
    """Raised before any network call when a request is outside the allowlist."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="TRANSPORT_REFUSED")


class AngelOneDataError(AngelOneError):
    """Raised when a response cannot be parsed into canonical records exactly."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="ANGEL_ONE_DATA_INVALID")


# --------------------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class HttpResponse:
    """Minimal HTTP response: status code and raw body bytes."""

    status: int
    body: bytes


class HttpTransport(Protocol):
    """Callable performing a single HTTP request."""

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> HttpResponse: ...


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect so a response can never steer a request off the allowlist."""

    def redirect_request(  # noqa: PLR0913 - signature fixed by urllib
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise TransportRefusedError("Redirects are refused by the Angel One transport guard")


def urllib_transport(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None
) -> HttpResponse:
    """Standard-library HTTPS transport with redirects disabled."""
    opener = urllib.request.build_opener(_NoRedirectHandler())
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with opener.open(request, timeout=_HTTP_TIMEOUT_SEC) as response:
            return HttpResponse(status=int(response.status), body=response.read())
    except urllib.error.HTTPError as exc:
        return HttpResponse(status=int(exc.code), body=exc.read() or b"")
    except urllib.error.URLError as exc:
        raise AngelOneError(
            f"Network error contacting Angel One ({type(exc.reason).__name__})",
            code="NETWORK_ERROR",
        ) from None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise AngelOneError(
            f"Network error contacting Angel One ({type(exc).__name__})", code="NETWORK_ERROR"
        ) from None


def check_request_allowed(method: str, url: str) -> None:
    """Raise TransportRefusedError unless (method, host, path) is exactly allowlisted."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise TransportRefusedError("Only HTTPS requests are allowed")
    if parts.username is not None or parts.password is not None or parts.port is not None:
        raise TransportRefusedError("Userinfo and explicit ports are refused")
    if parts.query or parts.fragment:
        raise TransportRefusedError("Query strings and fragments are refused")
    host = parts.hostname or ""
    if (method, host, parts.path) not in ALLOWED_REQUESTS or url != f"https://{host}{parts.path}":
        raise TransportRefusedError(
            f"Request {method[:8]!r} {host[:64]}{parts.path[:96]} is not on the read-only allowlist"
        )


class GuardedTransport:
    """Wrap a transport so that only allowlisted requests ever reach it."""

    def __init__(self, inner: HttpTransport | None = None) -> None:
        self._inner: HttpTransport = inner if inner is not None else urllib_transport

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> HttpResponse:
        check_request_allowed(method, url)
        return self._inner(method, url, headers, body)


# --------------------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------------------


class RateLimiter:
    """Client-side limiter: at most ``per_second`` and ``per_minute`` requests (ADR-010 §9)."""

    def __init__(
        self,
        *,
        per_second: int = 2,
        per_minute: int = 150,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if per_second <= 0 or per_minute <= 0:
            raise ValueError("Rate limits must be positive")
        self._per_second = per_second
        self._per_minute = per_minute
        self._clock = clock
        self._sleep = sleep
        self._history: deque[float] = deque()

    def acquire(self) -> None:
        """Block until one more request fits inside both windows, then record it."""
        while True:
            now = self._clock()
            while self._history and now - self._history[0] >= 60.0:
                self._history.popleft()
            last_second = [t for t in self._history if now - t < 1.0]
            wait = 0.0
            if len(last_second) >= self._per_second:
                wait = max(wait, 1.0 - (now - last_second[-self._per_second]))
            if len(self._history) >= self._per_minute:
                wait = max(wait, 60.0 - (now - self._history[-self._per_minute]))
            if wait <= 0.0:
                self._history.append(now)
                return
            self._sleep(wait)


# --------------------------------------------------------------------------------------
# Credentials (CLI only; never loaded by the API process)
# --------------------------------------------------------------------------------------


class AngelOneCredentials(BaseSettings):
    """API key and client code from the local git-ignored ``.env`` (ADR-010 §3)."""

    model_config = SettingsConfigDict(
        env_prefix="ASTRAQUANT_ANGEL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    api_key: SecretStr
    client_code: SecretStr

    def __repr__(self) -> str:
        return "AngelOneCredentials(api_key=***, client_code=***)"

    __str__ = __repr__


# --------------------------------------------------------------------------------------
# Deterministic identities and governance records
# --------------------------------------------------------------------------------------


def angel_uuid(key: str) -> UUID:
    """Deterministic UUIDv5 for Angel One governance records."""
    return uuid5(_NS, f"astraquant.provider.angel_one.{key}")


ANGEL_SOURCE_ID = angel_uuid("source")
ANGEL_PROFILE_ID = angel_uuid("profile.nfo")
ANGEL_ENTITLEMENT_ID = angel_uuid("entitlement.historical_candles")


def build_capability_profile(
    *,
    effective_from: date,
    entitlement_status: EntitlementVerificationStatus = (
        EntitlementVerificationStatus.PENDING_VERIFICATION
    ),
) -> DataCapabilityProfile:
    """OHLCV-tier profile: no trades, no quotes, no depth, no order events, no option chain."""
    return DataCapabilityProfile(
        profile_id=ANGEL_PROFILE_ID,
        source_id=ANGEL_SOURCE_ID,
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.OHLCV,
        trade_data_available=False,
        bbo_quotes_available=False,
        aggressor_side_available=False,
        depth_levels=0,
        order_event_stream_available=False,
        option_chain_available=False,
        historical_depth_available=False,
        historical_trade_available=False,
        effective_from=effective_from,
        entitlement_status=entitlement_status,
    )


def build_entitlement(
    *,
    effective_from: date,
    approval_status: EntitlementApprovalStatus = EntitlementApprovalStatus.PENDING_REVIEW,
    agreement_reference: str | None = None,
) -> ProviderEntitlement:
    """Entitlement created PENDING_REVIEW; only the owner may approve it (ADR-010 §5)."""
    return ProviderEntitlement(
        entitlement_id=ANGEL_ENTITLEMENT_ID,
        source_id=ANGEL_SOURCE_ID,
        data_product=DATA_PRODUCT,
        permitted_use=PERMITTED_USE,
        permitted_storage=True,
        permitted_display=True,
        permitted_simulation=False,
        redistribution_allowed=False,
        agreement_reference=agreement_reference,
        approval_status=approval_status,
        effective_from=effective_from,
    )


# --------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------


def decode_json(body: bytes) -> Any:
    """Decode JSON with exact decimals (never binary floats)."""
    try:
        return json.loads(body.decode("utf-8"), parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AngelOneDataError("Angel One response is not valid JSON") from None


def _exact_paise(value: Any, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal | str):
        raise AngelOneDataError(f"Candle field '{field}' is not numeric")
    try:
        dec = Decimal(value) if not isinstance(value, Decimal) else value
    except InvalidOperation:
        raise AngelOneDataError(f"Candle field '{field}' is not numeric") from None
    if not dec.is_finite() or dec <= 0:
        raise AngelOneDataError(f"Candle field '{field}' must be a positive finite price")
    if dec.quantize(_PAISE) != dec:
        raise AngelOneDataError(f"Candle field '{field}' is not a whole number of paise")
    return dec.quantize(_PAISE)


def _parse_ist_timestamp(raw: Any) -> datetime:
    if not isinstance(raw, str):
        raise AngelOneDataError("Candle timestamp is not a string")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise AngelOneDataError("Candle timestamp is not ISO-8601") from None
    if parsed.utcoffset() != _IST_OFFSET:
        raise AngelOneDataError("Candle timestamp must carry an explicit +05:30 offset")
    return parsed.astimezone(UTC)


def parse_candle_rows(
    rows: Iterable[Any],
    *,
    instrument_id: UUID,
    canonical_symbol: str,
    interval: str,
    source_id: UUID = ANGEL_SOURCE_ID,
    raw_source_ref: str | None = None,
) -> list[OHLCVRecord]:
    """Parse getCandleData rows ``[ts+05:30, o, h, l, c, v]`` into canonical bars (UTC).

    Fails closed on a missing offset, non-paise price, negative or fractional volume,
    or duplicate timestamps. The bar-label convention (start vs end) is not asserted
    here; it is declared separately with evidence (ADR-010 §7).
    """
    timeframe = INTERVAL_TIMEFRAMES.get(interval)
    if timeframe is None:
        raise AngelOneDataError(f"Interval '{interval}' is not supported in phase 1")
    records: list[OHLCVRecord] = []
    seen: set[datetime] = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            raise AngelOneDataError("Candle row must be a 6-element list")
        ts = _parse_ist_timestamp(row[0])
        if ts in seen:
            raise AngelOneDataError("Duplicate candle timestamp in one response")
        seen.add(ts)
        volume_raw = row[5]
        if isinstance(volume_raw, Decimal) and volume_raw == volume_raw.to_integral_value():
            volume_raw = int(volume_raw)
        if isinstance(volume_raw, bool) or not isinstance(volume_raw, int) or volume_raw < 0:
            raise AngelOneDataError("Candle volume must be a non-negative integer")
        try:
            record = OHLCVRecord(
                instrument_id=instrument_id,
                canonical_symbol=canonical_symbol,
                timeframe=timeframe,
                ts_exchange_utc=ts,
                open=_exact_paise(row[1], "open"),
                high=_exact_paise(row[2], "high"),
                low=_exact_paise(row[3], "low"),
                close=_exact_paise(row[4], "close"),
                volume=volume_raw,
                source_id=source_id,
                raw_source_ref=raw_source_ref,
            )
        except ValueError as exc:
            if isinstance(exc, AngelOneDataError):
                raise
            raise AngelOneDataError("Candle row violates OHLC bounds") from None
        records.append(record)
    records.sort(key=lambda r: r.ts_exchange_utc)
    return records


def _parse_master_expiry(raw: Any) -> date:
    if not isinstance(raw, str):
        raise AngelOneDataError("Scrip master expiry is not a string")
    try:
        return datetime.strptime(raw.strip().upper(), "%d%b%Y").date()
    except ValueError:
        raise AngelOneDataError("Scrip master expiry is not in DDMONYYYY form") from None


def parse_scrip_master_futures(
    entries: Iterable[Any],
    *,
    as_of_date: date,
    base_symbols: Iterable[str] = SUPPORTED_BASE_SYMBOLS,
    source_reference: str = SCRIP_MASTER_URL,
) -> list[InstrumentMasterSnapshotRecord]:
    """Select NFO index futures (FUTIDX) for the given base symbols from the scrip master.

    ``tick_size`` in the Angel One master is read as paise (UNVERIFIED); records are
    therefore marked ``UNVERIFIED`` until checked against NSE contract specifications.
    """
    wanted = {s.upper() for s in base_symbols}
    out: list[InstrumentMasterSnapshotRecord] = []
    seen_tokens: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("exch_seg") != "NFO" or entry.get("instrumenttype") != "FUTIDX":
            continue
        name = str(entry.get("name", "")).upper()
        if name not in wanted:
            continue
        token = str(entry.get("token", "")).strip()
        if not token.isdigit():
            raise AngelOneDataError("Scrip master token is not numeric")
        if token in seen_tokens:
            raise AngelOneDataError("Duplicate token in scrip master")
        seen_tokens.add(token)
        try:
            lot_size = int(str(entry.get("lotsize", "")).strip())
            tick_paise = Decimal(str(entry.get("tick_size", "")).strip())
        except (ValueError, InvalidOperation):
            raise AngelOneDataError("Scrip master lot or tick size is not numeric") from None
        if lot_size <= 0 or not tick_paise.is_finite() or tick_paise <= 0:
            raise AngelOneDataError("Scrip master lot and tick size must be positive")
        expiry = _parse_master_expiry(entry.get("expiry"))
        out.append(
            InstrumentMasterSnapshotRecord(
                venue="NSE",
                segment="NFO",
                base_symbol=name,
                contract_type=ContractType.FUT,
                expiry_date=expiry,
                as_of_date=as_of_date,
                provider_id=SCRIP_MASTER_PROVIDER_ID,
                provider_token=token,
                lot_size=lot_size,
                tick_size=(tick_paise / 100).normalize(),
                is_expired=expiry < as_of_date,
                is_synthetic=False,
                source_reference=source_reference,
                verification_status=VerificationStatus.UNVERIFIED,
            )
        )
    out.sort(key=lambda r: (r.base_symbol, r.expiry_date))
    return out


def chunk_date_range(
    start: datetime, end: datetime, interval: str
) -> list[tuple[datetime, datetime]]:
    """Split [start, end] (IST wall time) into windows no longer than the interval maximum."""
    max_days = INTERVAL_MAX_DAYS.get(interval)
    if max_days is None:
        raise AngelOneDataError(f"Interval '{interval}' is not supported in phase 1")
    if end < start:
        raise ValueError("end must not be earlier than start")
    windows: list[tuple[datetime, datetime]] = []
    cursor = start
    step = timedelta(days=max_days)
    while cursor <= end:
        window_end = min(cursor + step - timedelta(minutes=1), end)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(minutes=1)
    return windows


def session_window(start: date, end: date, interval: str) -> tuple[datetime, datetime]:
    """IST wall-clock request window: whole days for ONE_DAY, 09:00-15:30 otherwise."""
    if interval == "ONE_DAY":
        return datetime.combine(start, dt_time(0, 0)), datetime.combine(end, dt_time(23, 59))
    return datetime.combine(start, dt_time(9, 0)), datetime.combine(end, dt_time(15, 30))


#: Bar spacing for intraday intervals (used for in-session gap detection).
INTERVAL_STEP: Mapping[str, timedelta] = {
    "ONE_MINUTE": timedelta(minutes=1),
    "FIVE_MINUTE": timedelta(minutes=5),
    "FIFTEEN_MINUTE": timedelta(minutes=15),
    "ONE_HOUR": timedelta(hours=1),
}


@dataclass(frozen=True)
class BarGap:
    """Missing bars between two consecutive bars of the same IST trading day."""

    after_utc: datetime
    before_utc: datetime
    missing_bars: int


def find_intraday_gaps(records: Sequence[OHLCVRecord], interval: str) -> list[BarGap]:
    """Find in-session gaps between consecutive bars on the same IST date.

    Gaps at the session open or close need an official NSE session calendar and are
    deferred to ADR-010 phase 1b. Daily bars are not checked here.
    """
    step = INTERVAL_STEP.get(interval)
    if step is None:
        return []
    ordered = sorted(records, key=lambda r: r.ts_exchange_utc)
    gaps: list[BarGap] = []
    for prev, cur in zip(ordered, ordered[1:], strict=False):
        prev_ist = prev.ts_exchange_utc.astimezone(IST)
        cur_ist = cur.ts_exchange_utc.astimezone(IST)
        if prev_ist.date() != cur_ist.date():
            continue
        delta = cur.ts_exchange_utc - prev.ts_exchange_utc
        if delta > step:
            gaps.append(
                BarGap(
                    after_utc=prev.ts_exchange_utc,
                    before_utc=cur.ts_exchange_utc,
                    missing_bars=int(delta / step) - 1,
                )
            )
    return gaps


# --------------------------------------------------------------------------------------
# Client (in-memory session; read-only endpoints only)
# --------------------------------------------------------------------------------------


def _envelope_data(response: HttpResponse, *, action: str) -> Any:
    if response.status == 429:
        raise AngelOneError(f"Angel One rate limit hit during {action}", code="RATE_LIMITED")
    if response.status in (401, 403):
        raise AngelOneError(f"Angel One refused {action} (HTTP {response.status})", code="AUTH")
    if response.status != 200:
        raise AngelOneError(
            f"Angel One {action} failed (HTTP {response.status})", code="HTTP_ERROR"
        )
    payload = decode_json(response.body)
    if not isinstance(payload, dict):
        raise AngelOneDataError(f"Angel One {action} response is not an object")
    if payload.get("status") is not True:
        raw_code = payload.get("errorcode")
        code = raw_code if isinstance(raw_code, str) and raw_code.isalnum() else "UNKNOWN"
        raise AngelOneError(f"Angel One {action} failed (error code {code})", code=code)
    return payload.get("data")


class AngelOneClient:
    """Read-only SmartAPI client. Tokens are held in memory and dropped on logout."""

    #: Static header values. Local/public IP and MAC headers are placeholders (UNVERIFIED
    #: whether Angel One requires real values for historical-data apps).
    _STATIC_HEADERS: Mapping[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-UserType": "USER",
        "X-SourceID": "WEB",
        "X-ClientLocalIP": "127.0.0.1",
        "X-ClientPublicIP": "127.0.0.1",
        "X-MACAddress": "00:00:00:00:00:00",
    }

    def __init__(
        self,
        credentials: AngelOneCredentials,
        *,
        transport: HttpTransport | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._credentials = credentials
        self._transport = GuardedTransport(transport)
        self._limiter = rate_limiter or RateLimiter()
        self._jwt: str | None = None

    def __repr__(self) -> str:
        return f"AngelOneClient(logged_in={self._jwt is not None})"

    @property
    def is_logged_in(self) -> bool:
        return self._jwt is not None

    def _headers(self, *, authed: bool) -> dict[str, str]:
        headers = dict(self._STATIC_HEADERS)
        headers["X-PrivateKey"] = self._credentials.api_key.get_secret_value()
        if authed:
            if self._jwt is None:
                raise AngelOneError("Not logged in to Angel One", code="NOT_LOGGED_IN")
            headers["Authorization"] = f"Bearer {self._jwt}"
        return headers

    def _post(self, path: str, payload: Mapping[str, Any], *, authed: bool) -> HttpResponse:
        self._limiter.acquire()
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return self._transport(
            "POST", f"https://{API_HOST}{path}", self._headers(authed=authed), body
        )

    def login(self, *, pin: str, totp: str) -> None:
        """Log in with the PIN and current TOTP code typed by the owner (never stored)."""
        if not totp.isdigit() or len(totp) != 6:
            raise AngelOneError("TOTP must be the 6-digit code", code="BAD_TOTP_FORMAT")
        response = self._post(
            LOGIN_PATH,
            {
                "clientcode": self._credentials.client_code.get_secret_value(),
                "password": pin,
                "totp": totp,
            },
            authed=False,
        )
        data = _envelope_data(response, action="login")
        jwt = data.get("jwtToken") if isinstance(data, dict) else None
        if not isinstance(jwt, str) or not jwt:
            raise AngelOneDataError("Angel One login response has no session token")
        self._jwt = jwt.removeprefix("Bearer ").strip()

    def logout(self) -> None:
        """End the session at Angel One and drop the in-memory token."""
        if self._jwt is None:
            return
        try:
            response = self._post(
                LOGOUT_PATH,
                {"clientcode": self._credentials.client_code.get_secret_value()},
                authed=True,
            )
            _envelope_data(response, action="logout")
        finally:
            self._jwt = None

    def get_candles(
        self, *, symbol_token: str, interval: str, start: datetime, end: datetime
    ) -> list[Any]:
        """Fetch raw candle rows for one NFO token over [start, end] (IST wall time)."""
        if not symbol_token.isdigit():
            raise AngelOneError("Symbol token must be numeric", code="BAD_TOKEN")
        rows: list[Any] = []
        for window_start, window_end in chunk_date_range(start, end, interval):
            response = self._post(
                CANDLE_PATH,
                {
                    "exchange": "NFO",
                    "symboltoken": symbol_token,
                    "interval": interval,
                    "fromdate": window_start.strftime("%Y-%m-%d %H:%M"),
                    "todate": window_end.strftime("%Y-%m-%d %H:%M"),
                },
                authed=True,
            )
            data = _envelope_data(response, action="candle fetch")
            if data is None:
                continue
            if not isinstance(data, list):
                raise AngelOneDataError("Candle response data is not a list")
            rows.extend(data)
        return rows


def fetch_scrip_master(transport: HttpTransport | None = None) -> bytes:
    """Download the public scrip master JSON (no credentials sent)."""
    guarded = GuardedTransport(transport)
    response = guarded("GET", SCRIP_MASTER_URL, {"Accept": "application/json"}, None)
    if response.status != 200:
        raise AngelOneError(
            f"Scrip master download failed (HTTP {response.status})", code="HTTP_ERROR"
        )
    return response.body


# --------------------------------------------------------------------------------------
# MarketDataPort adapter (OHLCV only; every other dataset fails closed)
# --------------------------------------------------------------------------------------


class AngelOneCandleAdapter(MarketDataPort):
    """Holds already-fetched candles behind the OHLCV-tier capability profile."""

    def __init__(self, *, profile: DataCapabilityProfile, ohlcv: Sequence[OHLCVRecord]) -> None:
        if profile.source_id != ANGEL_SOURCE_ID:
            raise ValueError("Profile does not belong to the Angel One source")
        if profile.capability_tier != CapabilityTier.OHLCV:
            raise ValueError("Angel One phase 1 is OHLCV tier only")
        for record in ohlcv:
            if record.source_id != ANGEL_SOURCE_ID:
                raise ValueError("OHLCV record does not belong to the Angel One source")
        self._profile = profile
        self._ohlcv = list(ohlcv)

    @property
    def provider_name(self) -> str:
        return PROVIDER_NAME

    @property
    def is_synthetic(self) -> bool:
        return False

    @property
    def capability_profile(self) -> DataCapabilityProfile:
        return self._profile

    def load_ohlcv(self) -> Sequence[OHLCVRecord]:
        self._profile.require(FeatureCapability.COARSE_VOLUME_PROFILE)
        return list(self._ohlcv)

    def load_option_chain(self) -> Sequence[OptionChainSnapshotRecord]:
        # Phase 1 holds no option-chain data. Like the fixture adapter, an empty dataset
        # returns empty; the profile declares option_chain_available=False, so every
        # option-chain read path stays gated by require_option_chain().
        return []

    def load_trades(self) -> Sequence[TickTradeRecord]:
        self._profile.require(FeatureCapability.TICK_EXACT_VOLUME_PROFILE)
        return []

    def load_bbo_quotes(self) -> Sequence[BBOQuoteRecord]:
        self._profile.require(FeatureCapability.SPREAD_QUOTE_MONITORING)
        return []

    def load_l2_snapshots(self) -> Sequence[L2DepthSnapshotRecord]:
        self._profile.require(FeatureCapability.L2_ORDERBOOK_ANALYTICS)
        return []

    def load_l3_events(self) -> Sequence[L3OrderEventRecord]:
        self._profile.require(FeatureCapability.L3_ORDER_EVENT_REPLAY)
        return []
