"""Slice 4.3 read-only order-flow API (``/api/v1/orderflow`` and ``/api/v1/volume-profile``).

Every route is GET and computes on read (D-S4: nothing is written, no migration). Handlers
validate the request, resolve gates and data through ``services.orderflow.facade`` and call the
approved slice 4.1-4.2 engines; they implement no mathematics.

Error contract (same envelopes as ``/api/v1/quant``):
- malformed request, out-of-range parameter, naive or future time, inverted range -> HTTP 422
  ``{"error", "message", "status": "INVALID_INPUT", "details"}``;
- unsupported capability, missing entitlement, missing reference data or no trades -> HTTP 200
  with ``status: "UNAVAILABLE"`` and the spec §9 reason codes (never a substituted value);
- anything unexpected -> HTTP 500 with a generic body (no exception text, no internal names).

Every response carries ``Cache-Control: no-store, private`` and ``Pragma: no-cache``; the
route class below sets them on the responses it builds, and the prefix middleware registered
in ``main.py`` covers responses produced outside the routes (405, 404, CORS preflight).
"""

import json
import logging
import re
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import fields, is_dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.services.orderflow import facade
from backend.app.services.orderflow.cvd import LOOKBACK_MAX, LOOKBACK_MIN
from backend.app.services.orderflow.footprint import FootprintParams, parse_rational
from backend.app.services.orderflow.models import (
    OFStatus,
    OrderFlowInputError,
    OrderFlowUnavailable,
    SessionSpec,
)
from backend.app.services.orderflow.profile import ProfileFidelity, ProfileParams

logger = logging.getLogger(__name__)

MAX_QUERY_BYTES = 8 * 1024  # same limit as /api/v1/quant (R14)
MAX_RESPONSE_BYTES = 5 * 1024 * 1024  # SPRINT4_ARCHITECTURE §4
NO_STORE_HEADERS: dict[str, str] = {"Cache-Control": "no-store, private", "Pragma": "no-cache"}
_INTERNAL_ERROR = b'{"error":"INTERNAL_ERROR","message":"internal error","status":"UNAVAILABLE"}'


# ------------------------------------------------------------------ guarded route class
def _invalid(code: str, message: str, details: list[dict[str, object]] | None = None) -> Response:
    return JSONResponse(
        status_code=422,
        content={
            "error": code,
            "message": message,
            "status": "INVALID_INPUT",
            "details": details or [],
        },
    )


def _sanitized(errors: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
    """Location, type and message only: never the submitted input or internal context."""
    return [
        {
            "loc": [str(p) for p in e.get("loc", ())],
            "type": str(e.get("type", "")),
            "msg": str(e.get("msg", "")),
        }
        for e in errors
    ]


class OrderFlowRoute(APIRoute):
    """Query-size guard, sanitized 422/500 envelopes and no-store headers for every response
    a route of this module builds. The global handlers in ``main.py`` are never reached."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            response = await _guarded(original, request)
            for name, value in NO_STORE_HEADERS.items():
                response.headers[name] = value
            return response

        return handler


async def _guarded(
    original: Callable[[Request], Coroutine[Any, Any, Response]], request: Request
) -> Response:
    size = len(request.scope.get("query_string", b""))
    if size > MAX_QUERY_BYTES:
        return _invalid(
            "QUERY_TOO_LARGE", f"query string is {size} bytes; the limit is {MAX_QUERY_BYTES}"
        )
    try:
        response = await original(request)
    except RequestValidationError as exc:
        return _invalid("INVALID_INPUT", "request validation failed", _sanitized(exc.errors()))
    except facade.OrderFlowRequestError as exc:
        return _invalid(exc.code, exc.message)
    except OrderFlowInputError as exc:
        return _invalid("INVALID_INPUT", f"input rejected: {exc}")
    except Exception:
        logger.exception("Unhandled order-flow error", extra={"path": request.url.path})
        return Response(_INTERNAL_ERROR, status_code=500, media_type="application/json")
    body = getattr(response, "body", b"")
    if len(body) > MAX_RESPONSE_BYTES:
        return _invalid(
            "LIMIT_EXCEEDED",
            f"response would be {len(body)} bytes; the limit is {MAX_RESPONSE_BYTES}; "
            "narrow the window or use longer bars",
        )
    return response


orderflow_router = APIRouter(prefix="/orderflow", tags=["orderflow"], route_class=OrderFlowRoute)
profile_router = APIRouter(
    prefix="/volume-profile", tags=["volume-profile"], route_class=OrderFlowRoute
)


# ----------------------------------------------------------------------------- ports
def get_trade_store() -> facade.ExactTradeStore:
    """Default exact-trade port: UNAVAILABLE until slice 4.5 (deferral register)."""
    return facade.NoExactTradeStore()


def get_source_declarations() -> facade.SourceDeclarations:
    """Default declarations: none (quantity unit and bar label unknown, spec §4.4, §7.6)."""
    return facade.NoSourceDeclarations()


def _utc_now() -> datetime:
    return datetime.now(UTC)


DB = Annotated[Session, Depends(get_db)]
Store = Annotated[facade.ExactTradeStore, Depends(get_trade_store)]
Declarations = Annotated[facade.SourceDeclarations, Depends(get_source_declarations)]
Symbol = Annotated[str, Query(min_length=3, max_length=128)]
SourceId = Annotated[UUID, Query()]
OptTime = Annotated[datetime | None, Query()]


# ------------------------------------------------------------------------ serializing
def _plain(value: Any) -> Any:
    """Exact, deterministic JSON: Decimals and Fractions as strings, reasons sorted."""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (Decimal, Fraction, UUID)):
        return str(value)
    if isinstance(value, (frozenset, set)):
        return sorted(_plain(v) for v in value)
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _json(payload: dict[str, Any]) -> Response:
    body = json.dumps(_plain(payload), sort_keys=True, separators=(",", ":"))
    return Response(body, media_type="application/json")


def _unavailable(
    exc: OrderFlowUnavailable, ctx: facade.SourceContext | None, request: dict[str, Any]
) -> Response:
    payload: dict[str, Any] = {
        "status": OFStatus.UNAVAILABLE,
        "reasons": [exc.reason],
        "request": request,
        "provenance": ctx.provenance() if ctx is not None else None,
        "result": None,
    }
    if isinstance(exc, facade.SpanUnavailable):
        payload["failed_session_date"] = exc.session_date
    return _json(payload)


def _ok(
    result: Any,
    ctx: facade.SourceContext,
    request: dict[str, Any],
    *,
    result_override: Any = None,
    **extra: Any,
) -> Response:
    return _json(
        {
            "status": result.status,
            "reasons": result.reasons,
            "request": request,
            "provenance": ctx.provenance(),
            "result": result if result_override is None else result_override,
            **extra,
        }
    )


# ------------------------------------------------------------------------ validation
MIN_YEAR, MAX_YEAR = 1970, 2100
_DECIMAL = re.compile(r"[0-9]{1,6}(\.[0-9]{1,6})?")  # ASCII digits only (R2-04)


def _aware(name: str, ts: datetime | None) -> datetime | None:
    if ts is None:
        return None
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise facade.OrderFlowRequestError(f"{name} must be timezone-aware")
    if not MIN_YEAR <= ts.year <= MAX_YEAR:  # also keeps UTC conversion in range (S43-SEC-06)
        raise facade.OrderFlowRequestError(f"{name} must be between {MIN_YEAR} and {MAX_YEAR}")
    return ts.astimezone(UTC)


def _decimal(name: str, value: str) -> str:
    """Plain decimal text only: no exponent, at most 6+6 digits (S43-SEC-01).

    ``Decimal("1e100000000")`` is 12 characters but turning it into a ``Fraction`` builds a
    100-million-digit integer, so the text is checked before any numeric conversion.
    """
    if not _DECIMAL.fullmatch(value):
        raise facade.OrderFlowRequestError(
            f"{name} must be a plain decimal such as 3 or 0.25 (at most 6 digits each side)"
        )
    return value


def _as_of(value: datetime | None) -> datetime:
    """Point-in-time cut-off: defaults to now; a future time is rejected (spec §9)."""
    now = _utc_now()
    ts = _aware("as_of", value) or now
    if ts > now:
        raise facade.OrderFlowRequestError("as_of is in the future", code="FUTURE_TIME")
    return ts


def _not_future(name: str, ts: datetime | None, as_of: datetime) -> datetime | None:
    value = _aware(name, ts)
    if value is not None and value > as_of:
        raise facade.OrderFlowRequestError(f"{name} is after as_of", code="FUTURE_TIME")
    return value


def _session(
    db: Session, ctx: facade.SourceContext, session_date: date, as_of: datetime
) -> SessionSpec:
    if session_date > facade.session_date_of(ctx, as_of):
        raise facade.OrderFlowRequestError("session_date is after as_of", code="FUTURE_TIME")
    return facade.load_sessions(db, ctx, session_date, session_date)[0]


MAX_RATIO = 100
CVD_LOOKBACK = (LOOKBACK_MIN, LOOKBACK_MAX)


def _footprint_params(
    v_min_lots: int, bar_minutes: int, ratio: str, n_stack: int, u_max: str
) -> FootprintParams:
    r = parse_rational(_decimal("ratio", ratio), "ratio")
    if r > MAX_RATIO:
        raise facade.OrderFlowRequestError(f"ratio must be at most {MAX_RATIO}")
    return FootprintParams(
        v_min_lots=v_min_lots,
        bar_minutes=bar_minutes,
        ratio=r,
        n_stack=n_stack,
        u_max=parse_rational(_decimal("u_max", u_max), "u_max"),
    )


def _profile_params(alpha: str, sigma: int, rho: str) -> ProfileParams:
    return ProfileParams.parse(_decimal("alpha", alpha), sigma, _decimal("rho", rho))


def _context(
    db: Session,
    declarations: facade.SourceDeclarations,
    *,
    symbol: str,
    source_id: UUID,
    on_date: date | datetime,
    need_trades: bool,
) -> facade.SourceContext:
    return facade.resolve_context(
        db,
        canonical_symbol=symbol,
        source_id=source_id,
        on_date=on_date,
        display_at=_utc_now(),
        declarations=declarations,
        need_trades=need_trades,
    )


def _footprint_payload(fp: Any, bars_only: bool) -> Any:
    if not bars_only:
        return fp
    data = _plain(fp)
    for bar in data["bars"]:
        bar.pop("levels", None)
        bar.pop("stacks", None)
    return data


def _footprint_like(
    db: Session,
    store: facade.ExactTradeStore,
    declarations: facade.SourceDeclarations,
    request: dict[str, Any],
    *,
    bars_only: bool,
) -> Response:
    as_of = _as_of(request["as_of"])
    window_start = _not_future("window_start", request["window_start"], as_of)
    window_end = _aware("window_end", request["window_end"])
    if window_start is not None and window_end is not None and window_end <= window_start:
        raise facade.OrderFlowRequestError(
            "window_end must be after window_start", code="INVALID_RANGE"
        )
    params = _footprint_params(
        request["v_min_lots"],
        request["bar_minutes"],
        request["ratio"],
        request["n_stack"],
        request["u_max"],
    )
    if not 1 <= request["max_quote_age_ms"] <= 60_000:
        raise facade.OrderFlowRequestError("max_quote_age_ms must be between 1 and 60000")
    request = request | {"as_of": as_of}
    ctx: facade.SourceContext | None = None
    try:
        ctx = _context(
            db,
            declarations,
            symbol=request["symbol"],
            source_id=request["source_id"],
            on_date=request["session_date"],
            need_trades=True,
        )
        session = _session(db, ctx, request["session_date"], as_of)
        fp = facade.footprint_for_session(
            db,
            ctx,
            store,
            session=session,
            params=params,
            as_of=as_of,
            window_start=window_start,
            window_end=window_end,
            max_quote_age=timedelta(milliseconds=request["max_quote_age_ms"]),
        )
    except OrderFlowUnavailable as exc:
        return _unavailable(exc, ctx, request)
    return _ok(fp, ctx, request, result_override=_footprint_payload(fp, bars_only))


BarMinutes = Annotated[int, Query()]
Ratio = Annotated[str, Query(max_length=32)]
NStack = Annotated[int, Query(ge=2, le=100)]
UMax = Annotated[str, Query(max_length=32)]
QuoteAge = Annotated[int, Query()]
SessionDate = Annotated[date, Query()]


# ---------------------------------------------------------------------- order-flow routes
@orderflow_router.get("/footprint")
def footprint(
    db: DB,
    store: Store,
    declarations: Declarations,
    symbol: Symbol,
    source_id: SourceId,
    session_date: SessionDate,
    v_min_lots: Annotated[int, Query(ge=1, le=1_000_000)],
    bar_minutes: BarMinutes = 5,
    ratio: Ratio = "3",
    n_stack: NStack = 3,
    u_max: UMax = "0.20",
    window_start: OptTime = None,
    window_end: OptTime = None,
    as_of: OptTime = None,
    max_quote_age_ms: QuoteAge = 1000,
) -> Response:
    """Footprint bars of one session with per-level volumes, imbalances and stacks (spec §5)."""
    request = {
        "symbol": symbol,
        "source_id": source_id,
        "session_date": session_date,
        "v_min_lots": v_min_lots,
        "bar_minutes": bar_minutes,
        "ratio": ratio,
        "n_stack": n_stack,
        "u_max": u_max,
        "window_start": window_start,
        "window_end": window_end,
        "as_of": as_of,
        "max_quote_age_ms": max_quote_age_ms,
    }
    return _footprint_like(db, store, declarations, request, bars_only=False)


@orderflow_router.get("/delta")
def delta(
    db: DB,
    store: Store,
    declarations: Declarations,
    symbol: Symbol,
    source_id: SourceId,
    session_date: SessionDate,
    bar_minutes: BarMinutes = 5,
    window_start: OptTime = None,
    window_end: OptTime = None,
    as_of: OptTime = None,
    max_quote_age_ms: QuoteAge = 1000,
) -> Response:
    """Bar delta series of one session: buy, sell, unknown, delta and delta ratio (spec §6.1)."""
    request = {
        "symbol": symbol,
        "source_id": source_id,
        "session_date": session_date,
        "v_min_lots": 1,  # imbalance parameters do not affect delta; recorded for the hash
        "bar_minutes": bar_minutes,
        "ratio": "3",
        "n_stack": 3,
        "u_max": "0.20",
        "window_start": window_start,
        "window_end": window_end,
        "as_of": as_of,
        "max_quote_age_ms": max_quote_age_ms,
    }
    return _footprint_like(db, store, declarations, request, bars_only=True)


@orderflow_router.get("/cvd")
def cvd(
    db: DB,
    store: Store,
    declarations: Declarations,
    symbol: Symbol,
    source_id: SourceId,
    session_date: SessionDate,
    bar_minutes: BarMinutes = 5,
    anchor: OptTime = None,
    span_sessions: Annotated[bool, Query()] = False,
    lookback: Annotated[int, Query()] = 20,
    as_of: OptTime = None,
) -> Response:
    """Session or anchored CVD with the cumulative unknown series and flags (spec §6)."""
    as_of_utc = _as_of(as_of)
    anchor_utc = _not_future("anchor", anchor, as_of_utc)
    params = _footprint_params(1, bar_minutes, "3", 3, "0.20")
    # Request rules checked before any data access, so they give 422 whatever the data
    # (spec §9, S43-QA-07); the engine repeats them.
    if not CVD_LOOKBACK[0] <= lookback <= CVD_LOOKBACK[1]:
        raise facade.OrderFlowRequestError("lookback must be between 5 and 200 bars")
    if span_sessions and anchor_utc is None:
        raise facade.OrderFlowRequestError("span_sessions=true needs an anchor")
    request: dict[str, Any] = {
        "symbol": symbol,
        "source_id": source_id,
        "session_date": session_date,
        "bar_minutes": bar_minutes,
        "anchor": anchor_utc,
        "span_sessions": span_sessions,
        "lookback": lookback,
        "as_of": as_of_utc,
    }
    ctx: facade.SourceContext | None = None
    try:
        ctx = _context(
            db,
            declarations,
            symbol=symbol,
            source_id=source_id,
            on_date=session_date,
            need_trades=True,
        )
        _session(db, ctx, session_date, as_of_utc)
        if (
            anchor_utc is not None
            and not span_sessions
            and facade.session_date_of(ctx, anchor_utc) != session_date
        ):
            raise facade.OrderFlowRequestError(
                "the anchor must lie in the requested session unless span_sessions=true"
            )
        outcome = facade.cvd_for(
            db,
            ctx,
            store,
            session_date=session_date,
            as_of=as_of_utc,
            params=params,
            anchor=anchor_utc,
            span_sessions=span_sessions,
            lookback=lookback,
        )
    except OrderFlowUnavailable as exc:
        return _unavailable(exc, ctx, request)
    return _ok(
        outcome.result,
        ctx,
        request,
        excluded_sessions=outcome.excluded,
        effective_anchor=outcome.effective_anchor,
    )


# -------------------------------------------------------------------- profile routes
Fidelity = Annotated[ProfileFidelity, Query()]
Timeframe = Annotated[Literal["1m", "5m", "15m", "1h"], Query()]
Alpha = Annotated[str, Query(max_length=32)]
Sigma = Annotated[int, Query()]
Rho = Annotated[str, Query(max_length=32)]


@profile_router.get("")
def volume_profile(
    db: DB,
    store: Store,
    declarations: Declarations,
    symbol: Symbol,
    source_id: SourceId,
    range_start: Annotated[datetime, Query()],
    range_end: Annotated[datetime, Query()],
    fidelity: Fidelity = ProfileFidelity.EXACT_TICK,
    timeframe: Timeframe = "5m",
    alpha: Alpha = "0.70",
    sigma: Sigma = 2,
    rho: Rho = "0.10",
    as_of: OptTime = None,
) -> Response:
    """Volume profile levels with POC, value area and HVN/LVN over a range (spec §7)."""
    as_of_utc = _as_of(as_of)
    start = _not_future("range_start", range_start, as_of_utc)
    end = _aware("range_end", range_end)
    assert start is not None and end is not None
    params = _profile_params(alpha, sigma, rho)
    request: dict[str, Any] = {
        "symbol": symbol,
        "source_id": source_id,
        "range_start": start,
        "range_end": end,
        "fidelity": fidelity,
        "timeframe": timeframe if fidelity == ProfileFidelity.INFERRED_COARSE else None,
        "alpha": alpha,
        "sigma": sigma,
        "rho": rho,
        "as_of": as_of_utc,
    }
    exact = fidelity == ProfileFidelity.EXACT_TICK
    ctx: facade.SourceContext | None = None
    try:
        ctx = _context(
            db,
            declarations,
            symbol=symbol,
            source_id=source_id,
            on_date=start,
            need_trades=exact,
        )
        if exact:
            result = facade.exact_profile_for(
                db, ctx, store, range_start=start, range_end=end, as_of=as_of_utc, params=params
            )
        else:
            result = facade.coarse_profile_for(
                db,
                ctx,
                timeframe=timeframe,
                range_start=start,
                range_end=end,
                as_of=as_of_utc,
                params=params,
            )
    except OrderFlowUnavailable as exc:
        return _unavailable(exc, ctx, request)
    return _ok(result, ctx, request)


@profile_router.get("/levels")
def volume_profile_levels(
    db: DB,
    store: Store,
    declarations: Declarations,
    symbol: Symbol,
    source_id: SourceId,
    session_date: SessionDate,
    fidelity: Fidelity = ProfileFidelity.EXACT_TICK,
    timeframe: Timeframe = "5m",
    alpha: Alpha = "0.70",
    sigma: Sigma = 2,
    rho: Rho = "0.10",
    ib_minutes: Annotated[int, Query()] = 60,
    as_of: OptTime = None,
) -> Response:
    """One session's POC, VAH, VAL, HVN, LVN, initial balance and value-area migration."""
    as_of_utc = _as_of(as_of)
    params = _profile_params(alpha, sigma, rho)
    if not 15 <= ib_minutes <= 120:
        raise facade.OrderFlowRequestError("ib_minutes must be between 15 and 120")
    request: dict[str, Any] = {
        "symbol": symbol,
        "source_id": source_id,
        "session_date": session_date,
        "fidelity": fidelity,
        "timeframe": timeframe if fidelity == ProfileFidelity.INFERRED_COARSE else None,
        "alpha": alpha,
        "sigma": sigma,
        "rho": rho,
        "ib_minutes": ib_minutes,
        "as_of": as_of_utc,
    }
    ctx: facade.SourceContext | None = None
    try:
        ctx = _context(
            db,
            declarations,
            symbol=symbol,
            source_id=source_id,
            on_date=session_date,
            need_trades=fidelity == ProfileFidelity.EXACT_TICK,
        )
        _session(db, ctx, session_date, as_of_utc)
        levels = facade.session_levels_for(
            db,
            ctx,
            store,
            session_date=session_date,
            as_of=as_of_utc,
            params=params,
            ib_minutes=ib_minutes,
            fidelity=fidelity,
            timeframe=timeframe,
        )
    except OrderFlowUnavailable as exc:
        return _unavailable(exc, ctx, request)
    prof = levels.profile
    summary = {
        "status": prof.status,
        "reasons": prof.reasons,
        "profile_fidelity": prof.profile_fidelity,
        "grid_minor": prof.grid_minor,
        "total_volume": prof.total_volume,
        "value_area": prof.value_area,
        "hvn": prof.hvn,
        "lvn": prof.lvn,
        "nodes_status": prof.nodes_status,
        "nodes_reasons": prof.nodes_reasons,
        "developing": prof.developing,
        "capability_tier": prof.capability_tier,
        "input_hash": prof.input_hash,
        "is_synthetic": prof.is_synthetic,
        "calculation_version": prof.calculation_version,
    }
    return _ok(
        prof,
        ctx,
        request,
        result_override=summary,
        initial_balance=levels.initial_balance,
        initial_balance_reasons=levels.initial_balance_reasons,
        previous_session_date=levels.previous_session_date,
        value_area_migration=levels.migration,
        migration_status=levels.migration_status,
        migration_reasons=levels.migration_reasons,
        poc_shift_minor=levels.poc_shift_minor,
    )
