"""Slice 4.3 order-flow facade: gates, point-in-time reference data and data loading.

This module performs no order-flow mathematics; the engines in this package do. It:

- resolves the instrument, the data source and its capability profile in force on the request
  date, and enforces the display entitlement (spec §2, ADR-003);
- loads exchange sessions with the tick size (spec §4.2) and contract lot size (spec §4.4) in
  force on each session date, and data-quality gap intervals (spec §6.4);
- loads trades and quotes through the ``ExactTradeStore`` port and OHLCV bars from the
  database for the coarse profile (spec §7.6).

Fail-closed defaults (deferral register, slice 4.3):

- The Parquet writer does not yet persist exact prices and order-match lineage (deferred to
  4.5), so the default ``ExactTradeStore`` reports ``UNAVAILABLE`` (``CAPABILITY``) instead of
  building engine inputs from Parquet.
- The quantity unit and OHLCV bar-label convention are properties of the verified source
  profile (spec §4.4, §7.6). The capability-profile table has no columns for them and slice
  4.3 adds no migration (D-S4), so the default ``SourceDeclarations`` declares nothing and the
  engines return ``QTY_UNIT_UNKNOWN`` / ``BAR_LABEL_UNKNOWN``.

Request errors raise ``OrderFlowRequestError`` (HTTP 422). Conditions that make the result
unavailable raise ``OrderFlowUnavailable`` (HTTP 200 with status ``UNAVAILABLE``).
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    DerivativesContractModel,
    ExchangeSessionModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    OhlcvBarModel,
    TickSizeHistoryModel,
)
from backend.app.domain.enums import VerificationStatus
from backend.app.domain.market_data import BBOQuoteRecord, OHLCVRecord, TickTradeRecord
from backend.app.services.capability_gates import require_source_display_entitlement
from backend.app.services.contract_discovery import ContractDiscoveryService
from backend.app.services.orderflow.classification import ClassificationParams, classify_trades
from backend.app.services.orderflow.cvd import CVDResult, compute_cvd
from backend.app.services.orderflow.footprint import (
    FootprintParams,
    FootprintResult,
    build_footprint,
)
from backend.app.services.orderflow.grid import to_minor_units
from backend.app.services.orderflow.models import (
    OFStatus,
    OrderFlowInputError,
    OrderFlowTrade,
    OrderFlowUnavailable,
    Quote,
    Reason,
    SessionSpec,
    normalize_trades,
    status_for,
)
from backend.app.services.orderflow.profile import (
    InitialBalance,
    Migration,
    ProfileFidelity,
    ProfileParams,
    ProfileResult,
    build_coarse_profile,
    build_exact_profile,
    coarse_bars_from_ohlcv,
    initial_balance,
    value_area_migration,
)

FACADE_VERSION = "orderflow-facade-4.3.0"
TIERED_FUTIDX_TICK_START = date(2025, 4, 15)  # NSE/FAOP/67135 (same date as contract discovery)
GAP_SEVERITIES = ("WARN", "ERROR", "CRITICAL")
# Exchange-local offset used only to give a trade or bar its session date. NSE and BSE keep
# IST all year (no daylight saving).
VENUE_UTC_OFFSET: dict[str, timedelta] = {
    "NSE": timedelta(hours=5, minutes=30),
    "BSE": timedelta(hours=5, minutes=30),
}
TRADE_CAPABLE_TIERS = frozenset({"L1", "L2", "L3"})

QuantityUnit = Literal["LOTS", "UNITS"]


class OrderFlowRequestError(OrderFlowInputError):
    """Malformed or unserviceable request (HTTP 422, status ``INVALID_INPUT``)."""

    def __init__(self, message: str, *, code: str = "INVALID_INPUT") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


# --------------------------------------------------------------------------------- ports
@dataclass(frozen=True, slots=True)
class SourceDeclaration:
    """Source properties the engines need that the capability profile does not record yet."""

    quantity_unit: QuantityUnit | None = None
    ohlcv_label_is_start: bool | None = None
    native_side_verified: bool = False


class SourceDeclarations(Protocol):
    def get(self, source_id: UUID) -> SourceDeclaration | None: ...


class NoSourceDeclarations:
    """Default: nothing is declared, so unit- and label-dependent results are UNAVAILABLE."""

    def get(self, source_id: UUID) -> SourceDeclaration | None:
        return None


class ExactTradeStore(Protocol):
    """Trades and quotes with exact prices and stable keys for one instrument and window."""

    def load_trades(
        self, *, source_id: UUID, canonical_symbol: str, start_utc: datetime, end_utc: datetime
    ) -> Sequence[TickTradeRecord]: ...

    def load_quotes(
        self, *, source_id: UUID, canonical_symbol: str, start_utc: datetime, end_utc: datetime
    ) -> Sequence[BBOQuoteRecord]: ...


class NoExactTradeStore:
    """Default until slice 4.5 persists exact prices and lineage: always UNAVAILABLE."""

    def load_trades(
        self, *, source_id: UUID, canonical_symbol: str, start_utc: datetime, end_utc: datetime
    ) -> Sequence[TickTradeRecord]:
        raise OrderFlowUnavailable(Reason.CAPABILITY)

    def load_quotes(
        self, *, source_id: UUID, canonical_symbol: str, start_utc: datetime, end_utc: datetime
    ) -> Sequence[BBOQuoteRecord]:
        raise OrderFlowUnavailable(Reason.CAPABILITY)


# ------------------------------------------------------------------------------- context
@dataclass(frozen=True, slots=True)
class SourceContext:
    instrument_id: UUID
    canonical_symbol: str
    venue: str
    base_symbol: str
    asset_class: str
    source_id: UUID
    provider_name: str
    is_synthetic: bool
    capability_tier: str
    trades_available: bool
    quotes_available: bool
    entitlement_id: UUID
    declaration: SourceDeclaration

    def provenance(self) -> dict[str, Any]:
        return {
            "canonical_symbol": self.canonical_symbol,
            "source_id": str(self.source_id),
            "provider_name": self.provider_name,
            "is_synthetic": self.is_synthetic,
            "capability_tier": self.capability_tier,
            "entitlement_id": str(self.entitlement_id),
            "facade_version": FACADE_VERSION,
        }


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def _effective(start: date, end: date | None, on: date) -> bool:
    return start <= on and (end is None or on <= end)


def _live_profile(
    db: Session,
    *,
    source_id: UUID,
    venue: str,
    instrument_id: UUID,
    on_date: date,
    need_trades: bool,
) -> DataCapabilityProfileModel:
    """The VERIFIED capability profile in force on ``on_date``; fail closed (``CAPABILITY``)."""
    rows = (
        db.execute(
            select(DataCapabilityProfileModel).where(
                DataCapabilityProfileModel.source_id == source_id,
                DataCapabilityProfileModel.venue == venue,
                or_(
                    DataCapabilityProfileModel.instrument_id == instrument_id,
                    DataCapabilityProfileModel.instrument_id.is_(None),
                ),
            )
        )
        .scalars()
        .all()
    )
    live = [r for r in rows if _effective(r.effective_from, r.effective_to, on_date)]
    # An instrument-specific profile overrides a venue-wide one.
    live.sort(key=lambda r: (r.instrument_id is None, -r.effective_from.toordinal()))
    if not live or live[0].entitlement_status != VerificationStatus.VERIFIED.value:
        raise OrderFlowUnavailable(Reason.CAPABILITY)
    prof = live[0]
    trades_ok = bool(prof.trade_data_available and prof.historical_trade_available)
    if need_trades and (prof.capability_tier not in TRADE_CAPABLE_TIERS or not trades_ok):
        raise OrderFlowUnavailable(Reason.CAPABILITY)
    return prof


def _local_date(venue: str, ts: datetime) -> date:
    offset = VENUE_UTC_OFFSET.get(venue.upper())
    if offset is None:  # no exchange-local calendar for this venue: no sessions (fail closed)
        raise OrderFlowUnavailable(Reason.NO_SESSION)
    return (_utc(ts) + offset).date()


def resolve_context(
    db: Session,
    *,
    canonical_symbol: str,
    source_id: UUID,
    on_date: date | datetime,
    display_at: datetime,
    declarations: SourceDeclarations,
    need_trades: bool,
) -> SourceContext:
    """Instrument, source, capability profile in force on ``on_date`` (the data date) and the
    display entitlement in force on the exchange-local date of ``display_at`` (now).

    Messages never echo the submitted symbol or source id (S43-SEC-03).
    """
    inst = db.execute(
        select(InstrumentModel).where(InstrumentModel.canonical_symbol == canonical_symbol)
    ).scalar_one_or_none()
    if inst is None:
        raise OrderFlowRequestError("instrument is not registered", code="INSTRUMENT_NOT_FOUND")
    source = db.get(DataSourceModel, source_id)
    if source is None:
        raise OrderFlowRequestError("data source does not exist", code="DATA_SOURCE_NOT_FOUND")
    if isinstance(on_date, datetime):  # a time: its exchange-local date
        on_date = _local_date(inst.venue, on_date)
    prof = _live_profile(
        db,
        source_id=source_id,
        venue=inst.venue,
        instrument_id=inst.instrument_id,
        on_date=on_date,
        need_trades=need_trades,
    )
    try:
        ent = require_source_display_entitlement(db, source_id, _local_date(inst.venue, display_at))
    except CapabilityError as exc:
        raise OrderFlowUnavailable(Reason.NOT_ENTITLED) from exc
    return SourceContext(
        instrument_id=inst.instrument_id,
        canonical_symbol=inst.canonical_symbol,
        venue=inst.venue,
        base_symbol=inst.base_symbol,
        asset_class=inst.asset_class,
        source_id=source_id,
        provider_name=source.provider_name,
        is_synthetic=bool(source.is_synthetic),
        capability_tier=prof.capability_tier,
        trades_available=bool(prof.trade_data_available and prof.historical_trade_available),
        quotes_available=bool(prof.bbo_quotes_available),
        entitlement_id=ent.entitlement_id,
        declaration=declarations.get(source_id) or SourceDeclaration(),
    )


def require_capability_on(
    db: Session, ctx: SourceContext, dates: Sequence[date], *, need_trades: bool
) -> None:
    """Every session date a result uses must have the same VERIFIED profile tier (S43-SEC-05).

    A profile that lapses, is revoked or changes tier inside a span makes the result
    UNAVAILABLE (``CAPABILITY``) instead of mixing capabilities.
    """
    for d in sorted(set(dates)):
        prof = _live_profile(
            db,
            source_id=ctx.source_id,
            venue=ctx.venue,
            instrument_id=ctx.instrument_id,
            on_date=d,
            need_trades=need_trades,
        )
        if prof.capability_tier != ctx.capability_tier:
            raise OrderFlowUnavailable(Reason.CAPABILITY)


# ------------------------------------------------------------------ reference data (§4)
def session_date_of(ctx: SourceContext, ts: datetime) -> date:
    return _local_date(ctx.venue, ts)


def _tick_minor(value: Decimal) -> int | None:
    minor, exact = to_minor_units(value)
    return minor if exact and minor > 0 else None


def _tick_in_force(
    db: Session, ctx: SourceContext, contract: DerivativesContractModel | None, on: date
) -> tuple[int | None, bool]:
    """Spec §4.2: (tick in paise or None, verified)."""
    if contract is None:  # spec §4.2 defines ticks for derivatives contracts only
        return None, False
    venue, base = ctx.venue.upper(), ctx.base_symbol.upper()
    if contract.contract_type == "FUT" and on >= TIERED_FUTIDX_TICK_START:
        underlying = db.get(InstrumentModel, contract.underlying_id)
        if underlying is not None and underlying.asset_class == "INDEX":
            det = ContractDiscoveryService().resolve_futures_tick_determination(
                db, venue=venue, base_symbol=base, as_of_date=on
            )
            if det is None:
                return None, False
            tick = _tick_minor(det.determined_tick_size)
            return tick, det.verification_status == VerificationStatus.VERIFIED
    types = ["FUT"] if contract.contract_type == "FUT" else [contract.contract_type, "OPT"]
    for ctype in types:  # options: CE/PE first, then OPT (MS-22)
        rows = [
            r
            for r in db.execute(
                select(TickSizeHistoryModel).where(
                    TickSizeHistoryModel.venue == venue,
                    TickSizeHistoryModel.base_symbol == base,
                    TickSizeHistoryModel.contract_type == ctype,
                )
            )
            .scalars()
            .all()
            if _effective(r.effective_from, r.effective_to, on)
        ]
        if not rows:
            continue
        ticks = {_tick_minor(r.tick_size) for r in rows}
        if len(ticks) != 1:  # tiered or conflicting rows: no single flat rule in force
            return None, False
        verified = all(r.verification_status == VerificationStatus.VERIFIED.value for r in rows)
        return ticks.pop(), verified
    return None, False


def _lot_in_force(
    db: Session, ctx: SourceContext, contract: DerivativesContractModel | None, on: date
) -> tuple[int | None, bool]:
    """Spec §4.4: contract-specific lot size via the existing resolver (expiry cycle and date)."""
    if contract is None:
        return None, False
    snap = db.execute(
        select(InstrumentSnapshotModel)
        .where(
            InstrumentSnapshotModel.instrument_id == ctx.instrument_id,
            InstrumentSnapshotModel.as_of_date <= on,
        )
        .order_by(InstrumentSnapshotModel.as_of_date.desc())
        .limit(1)
    ).scalar_one_or_none()
    rev = ContractDiscoveryService().resolve_contract_lot_size(
        db,
        venue=ctx.venue,
        base_symbol=ctx.base_symbol,
        as_of_date=on,
        expiry_cycle=contract.expiry_cycle,
        expiry_date=contract.expiry_date,
        master_snapshot=snap,
    )
    if rev is None:
        return None, False
    return rev.lot_size, rev.verification_status == VerificationStatus.VERIFIED


def load_sessions(db: Session, ctx: SourceContext, first: date, last: date) -> list[SessionSpec]:
    """One ``SessionSpec`` per calendar date in ``[first, last]``, point-in-time.

    A date without an ``exchange_sessions`` row is returned with session type ``NONE`` so the
    engines report ``NO_SESSION`` for it (spec §6.2).
    """
    if last < first:
        raise OrderFlowRequestError("the date range is inverted", code="INVALID_RANGE")
    rows = {
        r.session_date: r
        for r in db.execute(
            select(ExchangeSessionModel).where(
                ExchangeSessionModel.venue == ctx.venue.upper(),
                ExchangeSessionModel.session_date >= first,
                ExchangeSessionModel.session_date <= last,
            )
        )
        .scalars()
        .all()
    }
    contract = db.get(DerivativesContractModel, ctx.instrument_id)
    out: list[SessionSpec] = []
    d = first
    while d <= last:
        row = rows.get(d)
        if row is None:
            out.append(SessionSpec(d, "NONE", None, None, None, None))
        else:
            tick, tick_ok = _tick_in_force(db, ctx, contract, d)
            lot, lot_ok = _lot_in_force(db, ctx, contract, d)
            out.append(
                SessionSpec(
                    session_date=d,
                    session_type=row.session_type,
                    regular_start_utc=(
                        _utc(row.regular_start_utc) if row.regular_start_utc else None
                    ),
                    regular_end_utc=_utc(row.regular_end_utc) if row.regular_end_utc else None,
                    tick_minor=tick,
                    lot_size=lot,
                    tick_verified=tick_ok,
                    lot_size_verified=lot_ok,
                )
            )
        d += timedelta(days=1)
    return out


# ------------------------------------------------------------------------- gaps (§6.4)
_UNREADABLE = object()  # a non-null range that cannot be read: fail closed (whole window)


def _parse_range(value: Any) -> tuple[datetime | None, datetime | None] | None | object:
    """A TSTZRANGE (PostgreSQL ``Range``) or its text form ``[a,b)``.

    Returns ``None`` for no range, ``(None, None)`` for an unbounded range, ``()`` for an
    empty range (no gap) and ``_UNREADABLE`` for a value that cannot be parsed. Bounds are
    treated as half-open ``[lo, hi)`` whatever the inclusivity flags: bars are half-open too,
    and a gap is a flag, so the conservative reading is kept (S43-QA-05).
    """
    if value is None:
        return None
    if not isinstance(value, str) and hasattr(value, "lower") and hasattr(value, "upper"):
        if getattr(value, "isempty", False):
            return ()
        lo, hi = value.lower, value.upper
        return (_utc(lo) if lo else None, _utc(hi) if hi else None)
    text = str(value).strip()
    if text.lower() == "empty":
        return ()
    if len(text) < 3 or text[0] not in "[(" or text[-1] not in ")]" or "," not in text:
        return _UNREADABLE
    lo_s, hi_s = (p.strip().strip('"') for p in text[1:-1].split(",", 1))
    try:
        lo = _utc(datetime.fromisoformat(lo_s)) if lo_s else None
        hi = _utc(datetime.fromisoformat(hi_s)) if hi_s else None
    except ValueError:
        return _UNREADABLE
    return lo, hi


def load_gaps(
    db: Session, ctx: SourceContext, start: datetime, end: datetime, *, known_at: datetime
) -> list[tuple[datetime, datetime | None]]:
    """Gap intervals overlapping the window ``[start, end)`` known at ``known_at`` (spec §6.4,
    §10a).

    ``known_at`` is the request's ``as_of``: rows whose event time is at or after it are not
    used (S43-SEC-04), while a row recorded later than the window itself (an end-of-day audit
    row) still flags the bars its range overlaps (R2-01). Rows count whatever their recovery status.
    Instrument rows and source-wide rows (no instrument, no symbol) count; source-wide rows of
    any dataset count, which over-flags but never hides a gap (S43-QA-06, recorded). A row
    without a range is the instant of its event time; an unreadable range flags the whole
    window (fail closed); an empty range is no gap; unbounded ends are clipped to the window.
    """
    known_at = _utc(known_at)
    cutoff = known_at.replace(tzinfo=None) if db.get_bind().dialect.name == "sqlite" else known_at
    rows = (
        db.execute(
            select(DataQualityEventModel).where(
                DataQualityEventModel.source_id == ctx.source_id,
                DataQualityEventModel.severity.in_(GAP_SEVERITIES),
                DataQualityEventModel.event_ts_utc < cutoff,
                or_(
                    DataQualityEventModel.instrument_id == ctx.instrument_id,
                    DataQualityEventModel.canonical_symbol == ctx.canonical_symbol,
                    (DataQualityEventModel.instrument_id.is_(None))
                    & (DataQualityEventModel.canonical_symbol.is_(None)),
                ),
            )
        )
        .scalars()
        .all()
    )
    out: list[tuple[datetime, datetime | None]] = []
    for r in rows:
        if _utc(r.event_ts_utc) >= known_at:
            continue
        rng = _parse_range(r.affected_range)
        if rng is None:
            t = _utc(r.event_ts_utc)
            if start <= t < end:
                out.append((t, None))
            continue
        if rng == ():
            continue
        if rng is _UNREADABLE:
            out.append((start, end))
            continue
        assert isinstance(rng, tuple)
        lo = rng[0] or start
        hi = rng[1] or end
        if lo < end and hi > start:
            out.append((max(lo, start), min(hi, end)))
    return sorted(out, key=lambda g: (g[0], g[1] or g[0]))


# ------------------------------------------------------------------------ market data
def quotes_from_records(records: Sequence[BBOQuoteRecord]) -> tuple[list[Quote], bool]:
    """BBOQuoteRecord → engine ``Quote`` in exact minor units (deferral, slice 4.3).

    Returns the quotes and whether every price was exact. The exact fields are used when
    present; otherwise the float is read through ``Decimal(repr(float))`` (spec §1 rule 2).
    """
    out: list[Quote] = []
    all_exact = True
    for q in sorted(records, key=lambda r: _utc(r.ts_exchange_utc)):
        bid, b_ok = to_minor_units(q.bid_px_exact if q.bid_px_exact is not None else q.bid_px)
        ask, a_ok = to_minor_units(q.ask_px_exact if q.ask_px_exact is not None else q.ask_px)
        all_exact = all_exact and b_ok and a_ok
        out.append(Quote(_utc(q.ts_exchange_utc), bid, ask, q.bid_qty, q.ask_qty))
    return out, all_exact


def load_ohlcv(
    db: Session,
    ctx: SourceContext,
    *,
    timeframe: str,
    start: datetime,
    end: datetime,
    interval: timedelta,
) -> list[OHLCVRecord]:
    """Committed bars that start in ``[start - interval, end)`` (the engine drops straddlers)."""
    lo, hi = start - interval, end
    if db.get_bind().dialect.name == "sqlite":
        lo_q: datetime = lo.replace(tzinfo=None)
        hi_q: datetime = hi.replace(tzinfo=None)
    else:
        lo_q, hi_q = lo, hi
    rows = (
        db.execute(
            select(OhlcvBarModel)
            .where(
                OhlcvBarModel.instrument_id == ctx.instrument_id,
                OhlcvBarModel.source_id == ctx.source_id,
                OhlcvBarModel.timeframe == timeframe,
                OhlcvBarModel.ts_exchange_utc >= lo_q,
                OhlcvBarModel.ts_exchange_utc < hi_q,
            )
            .order_by(OhlcvBarModel.ts_exchange_utc.asc())
        )
        .scalars()
        .all()
    )
    out: list[OHLCVRecord] = []
    for r in rows:
        try:
            out.append(
                OHLCVRecord(
                    instrument_id=r.instrument_id,
                    canonical_symbol=ctx.canonical_symbol,
                    timeframe=r.timeframe,
                    ts_exchange_utc=_utc(r.ts_exchange_utc),
                    open=r.open,
                    high=r.high,
                    low=r.low,
                    close=r.close,
                    volume=r.volume,
                    source_id=r.source_id,
                    quality_flags=r.quality_flags,
                )
            )
        except ValueError as exc:  # never repair or drop bad stored bars silently
            raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE) from exc
    return out


# ------------------------------------------------------------------------ orchestration
MAX_SPAN_CALENDAR_DAYS = 45  # CVD span and profile range: at most 45 calendar days loaded
MAX_PROFILE_SESSIONS = 31  # SPRINT4_ARCHITECTURE §4 limit


@dataclass(frozen=True, slots=True)
class ExcludedSession:
    session_date: date
    reason: Reason


def _with_tier_and_flags[R: (FootprintResult, CVDResult, ProfileResult, InitialBalance)](
    result: R, tier: str | None, extra: set[Reason]
) -> R:
    """Set the capability tier from the verified profile and merge facade-level flags."""
    changes: dict[str, Any] = {}
    if tier is not None:
        changes["capability_tier"] = tier
    if extra and result.status != OFStatus.UNAVAILABLE:
        reasons = set(result.reasons) | extra
        changes["reasons"] = frozenset(reasons)
        changes["status"] = status_for(reasons)
    return replace(result, **changes) if changes else result


def _in_window(records: Sequence[Any], start: datetime, end: datetime) -> list[Any]:
    """Point-in-time defence: keep only records with ``start <= ts < end``."""
    return [r for r in records if start <= _utc(r.ts_exchange_utc) < end]


def _session_by_date(sessions: Sequence[SessionSpec]) -> dict[date, SessionSpec]:
    return {s.session_date: s for s in sessions}


def _lot_lookup(ctx: SourceContext, sessions: Sequence[SessionSpec]) -> Any:
    by_date = _session_by_date(sessions)

    def lot_for(rec: Any) -> int | None:
        s = by_date.get(session_date_of(ctx, rec.ts_exchange_utc))
        return s.lot_size if s is not None else None

    return lot_for


def _load_engine_trades(
    ctx: SourceContext,
    store: ExactTradeStore,
    sessions: Sequence[SessionSpec],
    start: datetime,
    end: datetime,
) -> tuple[list[OrderFlowTrade], set[Reason]]:
    if not ctx.trades_available:
        raise OrderFlowUnavailable(Reason.CAPABILITY)
    records = store.load_trades(
        source_id=ctx.source_id,
        canonical_symbol=ctx.canonical_symbol,
        start_utc=start,
        end_utc=end,
    )
    records = _in_window(records, start, end)
    # A store that returns another source's or instrument's rows is a data fault, not a
    # caller error: the result is UNAVAILABLE, never mixed (S43-SEC-07).
    if any(
        r.source_id != ctx.source_id or r.canonical_symbol != ctx.canonical_symbol for r in records
    ):
        raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE)
    try:
        return normalize_trades(
            records,
            quantity_unit=ctx.declaration.quantity_unit,
            lot_size_for=_lot_lookup(ctx, sessions),
            is_synthetic=ctx.is_synthetic,
        )
    except OrderFlowInputError as exc:  # incomplete stable keys in stored data
        raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE) from exc


def footprint_for_session(
    db: Session,
    ctx: SourceContext,
    store: ExactTradeStore,
    *,
    session: SessionSpec,
    params: FootprintParams,
    as_of: datetime,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    max_quote_age: timedelta = timedelta(seconds=1),
) -> FootprintResult:
    """Classify and bin one session's trades known at ``as_of`` (spec §3, §5)."""
    cls_params = ClassificationParams(
        native_side_verified=ctx.declaration.native_side_verified, max_quote_age=max_quote_age
    )
    if not session.is_trading:
        empty = classify_trades([], sessions=[session], params=cls_params)
        return _with_tier_and_flags(
            build_footprint(empty, session=session, params=params), ctx.capability_tier, set()
        )
    assert session.regular_start_utc is not None and session.regular_end_utc is not None
    end = min(session.regular_end_utc, as_of)
    if window_end is not None:
        end = min(end, window_end)
    start = session.regular_start_utc
    if end <= start:
        raise OrderFlowRequestError(
            "as_of or window_end is at or before the session start", code="INVALID_RANGE"
        )
    trades, flags = _load_engine_trades(ctx, store, [session], start, end)
    quotes: list[Quote] | None = None
    if ctx.quotes_available:
        q_records = store.load_quotes(
            source_id=ctx.source_id,
            canonical_symbol=ctx.canonical_symbol,
            start_utc=start - max_quote_age,
            end_utc=end,
        )
        q_records = _in_window(q_records, start - max_quote_age, end)
        if any(
            q.source_id != ctx.source_id or q.canonical_symbol != ctx.canonical_symbol
            for q in q_records
        ):
            raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE)  # S43-QA-10
        quotes, exact = quotes_from_records(q_records)
        if not exact:
            flags.add(Reason.PRICE_NOT_EXACT)
    try:
        classified = classify_trades(trades, sessions=[session], params=cls_params, quotes=quotes)
    except OrderFlowInputError as exc:  # duplicate stable keys in stored data (S43-SEC-07)
        raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE) from exc
    fp = build_footprint(
        classified,
        session=session,
        params=params,
        window_start=window_start,
        window_end=end,
        gaps=load_gaps(db, ctx, start, end, known_at=as_of),  # S43-SEC-04, R2-01
    )
    return _with_tier_and_flags(fp, ctx.capability_tier, flags)


class SpanUnavailable(OrderFlowUnavailable):  # noqa: N818 - a status, like its base
    """A session inside a CVD span is unavailable for a reason other than no trades."""

    def __init__(self, reason: Reason, session_date: date) -> None:
        super().__init__(reason)
        self.session_date = session_date


@dataclass(frozen=True, slots=True)
class CVDOutcome:
    result: CVDResult
    excluded: list[ExcludedSession]
    effective_anchor: datetime | None


def cvd_for(
    db: Session,
    ctx: SourceContext,
    store: ExactTradeStore,
    *,
    session_date: date,
    as_of: datetime,
    params: FootprintParams,
    anchor: datetime | None,
    span_sessions: bool,
    lookback: int,
) -> CVDOutcome:
    """Session or anchored CVD (spec §6).

    In a span, sessions without a session row (``NO_SESSION``) or without trades
    (``NO_TRADES``) are left out and reported; any other unavailable session makes the whole
    span UNAVAILABLE and names that session. An anchor on a left-out day moves to the start of
    the first included session, which is the first bar start at or after it (spec §6.3,
    S43-QA-01); the response reports the effective anchor.
    """
    first = session_date
    if span_sessions:
        if anchor is None:
            raise OrderFlowRequestError("span_sessions=true needs an anchor")
        anchor_day = session_date_of(ctx, anchor)
        if anchor_day > session_date:
            raise OrderFlowRequestError("the anchor is after the requested session")
        if (session_date - anchor_day).days > MAX_SPAN_CALENDAR_DAYS:
            raise OrderFlowRequestError(
                f"an anchored span covers at most {MAX_SPAN_CALENDAR_DAYS} calendar days",
                code="LIMIT_EXCEEDED",
            )
        first = anchor_day
    sessions = load_sessions(db, ctx, first, session_date)
    require_capability_on(
        db, ctx, [s.session_date for s in sessions if s.is_trading], need_trades=True
    )
    footprints: list[FootprintResult] = []
    excluded: list[ExcludedSession] = []
    for s in sessions:
        last = s.session_date == session_date
        if not s.is_trading and not last:
            excluded.append(ExcludedSession(s.session_date, Reason.NO_SESSION))
            continue
        try:
            fp = footprint_for_session(db, ctx, store, session=s, params=params, as_of=as_of)
        except SpanUnavailable:
            raise
        except OrderFlowUnavailable as exc:
            raise SpanUnavailable(exc.reason, s.session_date) from exc
        if fp.status == OFStatus.UNAVAILABLE:
            if not last and fp.reasons == frozenset({Reason.NO_TRADES}):
                excluded.append(ExcludedSession(s.session_date, Reason.NO_TRADES))
                continue
            raise SpanUnavailable(min(fp.reasons), s.session_date)
        footprints.append(fp)
    effective = anchor
    if span_sessions and anchor is not None and footprints:
        first_fp = footprints[0].session
        if first_fp is not None and first_fp.regular_start_utc is not None:
            effective = max(anchor, first_fp.regular_start_utc)
    result = compute_cvd(
        footprints, anchor=effective, span_sessions=span_sessions, lookback=lookback
    )
    # Report the anchor the series really starts from: the first bar start the engine used,
    # after its rounding to the bar grid (spec §6.3, R2-03). Spanned sessions the engine
    # leaves out because they end before the anchor are listed as excluded.
    used_anchor = result.points[0].start_utc if anchor is not None and result.points else None
    if span_sessions and result.points:
        used_days = {p.session_date for p in result.points}
        for fp in footprints:
            if fp.session is not None and fp.session.session_date not in used_days:
                excluded.append(ExcludedSession(fp.session.session_date, Reason.SESSION_BOUNDARY))
        excluded.sort(key=lambda e: e.session_date)
    return CVDOutcome(
        _with_tier_and_flags(result, ctx.capability_tier, set()), excluded, used_anchor
    )


def _profile_sessions(
    db: Session,
    ctx: SourceContext,
    range_start: datetime,
    range_end: datetime,
    *,
    need_trades: bool,
) -> list[SessionSpec]:
    if range_end <= range_start:
        raise OrderFlowRequestError("range_end must be after range_start", code="INVALID_RANGE")
    first = session_date_of(ctx, range_start)
    last = session_date_of(ctx, range_end - timedelta(microseconds=1))
    if (last - first).days > MAX_SPAN_CALENDAR_DAYS:
        raise OrderFlowRequestError(
            f"a profile range covers at most {MAX_SPAN_CALENDAR_DAYS} calendar days",
            code="LIMIT_EXCEEDED",
        )
    sessions = load_sessions(db, ctx, first, last)
    if sum(1 for s in sessions if s.is_trading) > MAX_PROFILE_SESSIONS:
        raise OrderFlowRequestError(
            f"a profile range covers at most {MAX_PROFILE_SESSIONS} sessions",
            code="LIMIT_EXCEEDED",
        )
    require_capability_on(
        db, ctx, [s.session_date for s in sessions if s.is_trading], need_trades=need_trades
    )
    return sessions


def _developing(range_end: datetime, as_of: datetime) -> datetime | None:
    return as_of if as_of < range_end else None


def exact_profile_for(
    db: Session,
    ctx: SourceContext,
    store: ExactTradeStore,
    *,
    range_start: datetime,
    range_end: datetime,
    as_of: datetime,
    params: ProfileParams,
) -> ProfileResult:
    """EXACT_TICK profile of ``[range_start, range_end)`` known at ``as_of`` (spec §7.1)."""
    if as_of <= range_start:
        raise OrderFlowRequestError("as_of is at or before range_start", code="INVALID_RANGE")
    sessions = _profile_sessions(db, ctx, range_start, range_end, need_trades=True)
    end = min(range_end, as_of)
    trades, flags = _load_engine_trades(ctx, store, sessions, range_start, end)
    try:  # request values are validated before; errors here come from stored data (R2-02)
        result = build_exact_profile(
            trades,
            sessions=sessions,
            params=params,
            range_start=range_start,
            range_end=range_end,
            as_of=_developing(range_end, as_of),
        )
    except OrderFlowInputError as exc:
        raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE) from exc
    return _with_tier_and_flags(result, ctx.capability_tier, flags)


OHLCV_TIMEFRAMES: dict[str, timedelta] = {
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
}


def coarse_profile_for(
    db: Session,
    ctx: SourceContext,
    *,
    timeframe: str,
    range_start: datetime,
    range_end: datetime,
    as_of: datetime,
    params: ProfileParams,
) -> ProfileResult:
    """INFERRED_COARSE profile from committed OHLCV bars (spec §7.6); tier stays ``OHLCV``."""
    if timeframe not in OHLCV_TIMEFRAMES:
        raise OrderFlowRequestError("timeframe must be one of 1m, 5m, 15m, 1h")
    if as_of <= range_start:
        raise OrderFlowRequestError("as_of is at or before range_start", code="INVALID_RANGE")
    sessions = _profile_sessions(db, ctx, range_start, range_end, need_trades=False)
    interval = OHLCV_TIMEFRAMES[timeframe]
    records = load_ohlcv(
        db,
        ctx,
        timeframe=timeframe,
        start=range_start,
        end=min(range_end, as_of),
        interval=interval,
    )
    try:  # errors here come from stored bars, not from the request (R2-02)
        bars = coarse_bars_from_ohlcv(
            records,
            label_is_start=ctx.declaration.ohlcv_label_is_start,
            quantity_unit=ctx.declaration.quantity_unit,
            lot_size_for=_lot_lookup(ctx, sessions),
            is_synthetic=ctx.is_synthetic,
        )
        return build_coarse_profile(
            bars,
            sessions=sessions,
            params=params,
            range_start=range_start,
            range_end=range_end,
            as_of=_developing(range_end, as_of),
        )
    except OrderFlowInputError as exc:
        raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE) from exc


@dataclass(frozen=True, slots=True)
class SessionLevels:
    profile: ProfileResult
    initial_balance: InitialBalance | None
    initial_balance_reasons: frozenset[Reason]
    previous_session_date: date | None
    migration: Migration | None
    poc_shift_minor: int | None
    migration_status: OFStatus
    migration_reasons: frozenset[Reason]


PREVIOUS_SESSION_SEARCH_DAYS = 10


def session_levels_for(
    db: Session,
    ctx: SourceContext,
    store: ExactTradeStore,
    *,
    session_date: date,
    as_of: datetime,
    params: ProfileParams,
    ib_minutes: int,
    fidelity: ProfileFidelity,
    timeframe: str = "5m",
) -> SessionLevels:
    """One session's POC, value area, HVN/LVN, initial balance and value-area migration."""
    session = load_sessions(db, ctx, session_date, session_date)[0]
    if not session.is_trading:
        raise OrderFlowUnavailable(Reason.NO_SESSION)
    assert session.regular_start_utc is not None and session.regular_end_utc is not None

    def profile_of(s: SessionSpec, cutoff: datetime) -> ProfileResult:
        assert s.regular_start_utc is not None and s.regular_end_utc is not None
        if fidelity == ProfileFidelity.EXACT_TICK:
            return exact_profile_for(
                db,
                ctx,
                store,
                range_start=s.regular_start_utc,
                range_end=s.regular_end_utc,
                as_of=cutoff,
                params=params,
            )
        return coarse_profile_for(
            db,
            ctx,
            timeframe=timeframe,
            range_start=s.regular_start_utc,
            range_end=s.regular_end_utc,
            as_of=cutoff,
            params=params,
        )

    current = profile_of(session, as_of)
    ib: InitialBalance | None = None
    ib_reasons: frozenset[Reason] = frozenset()
    if fidelity == ProfileFidelity.EXACT_TICK:
        end = min(session.regular_end_utc, as_of)
        trades, _ = _load_engine_trades(ctx, store, [session], session.regular_start_utc, end)
        ib_as_of = as_of if as_of < session.regular_end_utc else None
        try:
            ib = initial_balance(trades, session=session, ib_minutes=ib_minutes, as_of=ib_as_of)
        except OrderFlowInputError as exc:  # stored-data fault (R2-02)
            raise OrderFlowUnavailable(Reason.INCOMPLETE_SOURCE) from exc
        ib = _with_tier_and_flags(ib, ctx.capability_tier, set())
    else:  # IB needs trade prices; OHLCV bars only give a coarse profile (S43-QA-13)
        ib_reasons = frozenset({Reason.COARSE})
    prev_sessions = load_sessions(
        db,
        ctx,
        session_date - timedelta(days=PREVIOUS_SESSION_SEARCH_DAYS),
        session_date - timedelta(days=1),
    )
    previous = next((s for s in reversed(prev_sessions) if s.is_trading), None)
    migration: Migration | None = None
    shift: int | None = None
    m_status, m_reasons = OFStatus.UNAVAILABLE, frozenset({Reason.NO_SESSION})
    if previous is not None:
        try:
            prev_profile = profile_of(previous, as_of)
        except OrderFlowUnavailable as exc:  # the previous day never fails the session's levels
            prev_profile = None
            m_reasons = frozenset({exc.reason})
        if prev_profile is not None:
            if prev_profile.value_area is None or current.value_area is None:
                missing = prev_profile if prev_profile.value_area is None else current
                m_reasons = missing.reasons or frozenset({Reason.NO_TRADES})
            else:
                migration, shift = value_area_migration(prev_profile, current)
                m_reasons = frozenset(prev_profile.reasons | current.reasons)
                m_status = status_for(m_reasons)
    return SessionLevels(
        current,
        ib,
        ib_reasons,
        previous.session_date if previous else None,
        migration,
        shift,
        m_status,
        m_reasons,
    )
