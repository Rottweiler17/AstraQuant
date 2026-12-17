"""Engine input types, statuses, reason codes and the canonical input hash (spec §1, §9)."""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from backend.app.domain.enums import AggressorClassification, AggressorInferenceMethod
from backend.app.domain.market_data import TickTradeRecord
from backend.app.services.orderflow.grid import to_minor_units

CALCULATION_VERSION = "orderflow-4.1.0"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_ONE_MICROSECOND = timedelta(microseconds=1)
# Session types that are trading sessions (same set as contract discovery, spec §6.2).
TRADING_SESSION_TYPES = frozenset({"REGULAR", "SPECIAL_MUHURAT", "TRADING"})


class OrderFlowInputError(ValueError):
    """Invalid request or input (maps to HTTP 422 in slice 4.3)."""


class OrderFlowUnavailable(Exception):  # noqa: N818 - a status, not a failure of the caller
    """The source cannot support the computation; the result is UNAVAILABLE (spec §9).

    Raised by input converters (unknown quantity unit, missing lot size, unknown bar label).
    Slice 4.3 maps it to an ``UNAVAILABLE`` result with ``reason``, not to HTTP 422.
    """

    def __init__(self, reason: "Reason") -> None:
        super().__init__(reason.value)
        self.reason = reason


class OFStatus(StrEnum):
    OK = "OK"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"


class Reason(StrEnum):
    """Result-level reason codes (spec §9) and per-trade unknown reasons (spec §3)."""

    # UNAVAILABLE
    NO_TRADES = "NO_TRADES"
    NO_SESSION = "NO_SESSION"
    NO_TICK_RULE = "NO_TICK_RULE"
    NO_LOT_SIZE = "NO_LOT_SIZE"
    QTY_UNIT_UNKNOWN = "QTY_UNIT_UNKNOWN"
    NOT_ENTITLED = "NOT_ENTITLED"
    CAPABILITY = "CAPABILITY"
    INCOMPLETE_SOURCE = "INCOMPLETE_SOURCE"
    BAR_LABEL_UNKNOWN = "BAR_LABEL_UNKNOWN"  # coarse profile (spec §7.6)
    MIXED_TICK = "MIXED_TICK"  # HVN/LVN only (spec §4.3)
    THIN_PROFILE = "THIN_PROFILE"  # HVN/LVN only (spec §7.4)
    # DEGRADED
    OFF_TICK = "OFF_TICK"
    PRICE_NOT_EXACT = "PRICE_NOT_EXACT"
    GAP = "GAP"
    SEQUENCE_UNCERTAIN = "SEQUENCE_UNCERTAIN"
    CVD_AFTER_GAP = "CVD_AFTER_GAP"
    HIGH_UNKNOWN_SHARE = "HIGH_UNKNOWN_SHARE"
    TICK_CHANGED_INTRADAY = "TICK_CHANGED_INTRADAY"
    TIME_NOT_MONOTONIC = "TIME_NOT_MONOTONIC"
    STOP_ORDERS_UNDETECTABLE = "STOP_ORDERS_UNDETECTABLE"
    TICK_SIZE_CHANGED = "TICK_SIZE_CHANGED"  # profile over several ticks (spec §4.3)
    # Informational
    PARTIAL_BAR = "PARTIAL_BAR"
    SESSION_BOUNDARY = "SESSION_BOUNDARY"
    LOT_SIZE_UNVERIFIED = "LOT_SIZE_UNVERIFIED"
    TICK_UNVERIFIED = "TICK_UNVERIFIED"
    PRICE_MISMATCH = "PRICE_MISMATCH"
    LOT_SIZE_CHANGED = "LOT_SIZE_CHANGED"  # profile over several lot sizes (spec §4.4)
    SHORT_SESSION = "SHORT_SESSION"  # initial balance (spec §7.5)
    STRADDLING_BAR_EXCLUDED = "STRADDLING_BAR_EXCLUDED"  # coarse profile (spec §7.6)
    BAR_SNAPPED = "BAR_SNAPPED"  # coarse profile (spec §7.6)
    COARSE = "COARSE"  # HVN/LVN of a coarse profile (spec §7.6)
    # Per-trade unknown reasons
    AUCTION = "AUCTION"
    MISSING_ORDER = "MISSING_ORDER"
    STOP_ORDER = "STOP_ORDER"
    SPREAD_ORDER = "SPREAD_ORDER"
    TIE = "TIE"
    NO_TRIGGER_EVENT = "NO_TRIGGER_EVENT"
    STALE_QUOTE = "STALE_QUOTE"
    ONE_SIDED_QUOTE = "ONE_SIDED_QUOTE"
    CROSSED_BOOK = "CROSSED_BOOK"
    ZERO_TICK_START = "ZERO_TICK_START"
    NO_AGGRESSOR_SOURCE = "NO_AGGRESSOR_SOURCE"


DEGRADING_REASONS = frozenset(
    {
        Reason.OFF_TICK,
        Reason.PRICE_NOT_EXACT,
        Reason.GAP,
        Reason.SEQUENCE_UNCERTAIN,
        Reason.CVD_AFTER_GAP,
        Reason.HIGH_UNKNOWN_SHARE,
        Reason.TICK_CHANGED_INTRADAY,
        Reason.TIME_NOT_MONOTONIC,
        Reason.STOP_ORDERS_UNDETECTABLE,
        Reason.TICK_SIZE_CHANGED,
    }
)


def status_for(reasons: Sequence[Reason] | frozenset[Reason] | set[Reason]) -> OFStatus:
    return OFStatus.DEGRADED if any(r in DEGRADING_REASONS for r in reasons) else OFStatus.OK


def _utc(ts: datetime, name: str) -> datetime:
    if ts.tzinfo is None:
        raise OrderFlowInputError(f"{name} must be timezone-aware")
    return ts.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class SessionSpec:
    """One exchange session with the reference data in force on its session date.

    Supplied by the caller (the facade loads it point-in-time in slice 4.3): tick size from
    ``tick_size_history`` or the FUTIDX monthly determination (spec §4.2), lot size from
    ``resolve_contract_lot_size`` (spec §4.4).
    """

    session_date: date
    session_type: str
    regular_start_utc: datetime | None
    regular_end_utc: datetime | None
    tick_minor: int | None
    lot_size: int | None
    tick_verified: bool = True
    lot_size_verified: bool = True

    @property
    def is_trading(self) -> bool:
        return (
            self.session_type.upper() in TRADING_SESSION_TYPES
            and self.regular_start_utc is not None
            and self.regular_end_utc is not None
            and self.regular_end_utc > self.regular_start_utc
        )

    def contains(self, ts: datetime) -> bool:
        if not self.is_trading:
            return False
        assert self.regular_start_utc is not None and self.regular_end_utc is not None
        return self.regular_start_utc <= ts < self.regular_end_utc


@dataclass(frozen=True, slots=True)
class OrderFlowTrade:
    """A trade print in exact engine units (spec §1)."""

    canonical_symbol: str
    ts_utc: datetime
    raw_time: int
    stream_id: str
    record_offset: int
    price_minor: int
    qty_units: int
    price_exact: bool = True
    record_indicator: str | None = None  # "PO" pre-open/auction, "RM" regular market
    buy_order_id: str | None = None
    sell_order_id: str | None = None
    native_side: AggressorClassification | None = None  # exchange-native flag, if any
    is_synthetic: bool = True

    def __post_init__(self) -> None:
        if self.ts_utc.tzinfo is None:
            raise OrderFlowInputError("trade timestamps must be timezone-aware")
        if self.qty_units <= 0:
            raise OrderFlowInputError("trade quantity must be positive")
        if self.price_minor <= 0:
            raise OrderFlowInputError("trade price must be positive")

    @property
    def sort_key(self) -> tuple[int, str, int]:
        return (self.raw_time, self.stream_id, self.record_offset)


class OrderActivity(StrEnum):
    ENTRY = "ENTRY"
    MODIFY = "MODIFY"
    CANCEL = "CANCEL"


@dataclass(frozen=True, slots=True)
class OrderEvent:
    """One order-log event (spec §3.2). ``price_minor`` is None for market orders."""

    order_id: str
    side: AggressorClassification  # BUY or SELL
    activity: OrderActivity
    raw_time: int
    price_minor: int | None
    is_market: bool = False
    is_stop: bool | None = None  # None: the layout has no stop indicator
    is_spread: bool = False
    stream_id: str = "orders"
    record_offset: int = 0
    # Exchange orders are day orders. When set, events from another session date are ignored
    # (spec §3.2); when None, the caller must supply only the trades' session's events.
    session_date: date | None = None

    def __post_init__(self) -> None:
        if self.side not in (AggressorClassification.BUY, AggressorClassification.SELL):
            raise OrderFlowInputError("order side must be BUY or SELL")


@dataclass(frozen=True, slots=True)
class Quote:
    """Point-in-time best bid and offer in minor units."""

    ts_utc: datetime
    bid_minor: int
    ask_minor: int
    bid_qty: int
    ask_qty: int


def normalize_trades(
    records: Sequence[TickTradeRecord],
    *,
    quantity_unit: str | None,
    lot_size_for: Callable[[TickTradeRecord], int | None],
    is_synthetic: bool,
) -> tuple[list[OrderFlowTrade], set[Reason]]:
    """Convert canonical trade records to exact engine trades (spec §1 rules 2 and 4, §4.4).

    Raises ``OrderFlowUnavailable`` when the quantity unit is unknown or a lot size is missing
    (``QTY_UNIT_UNKNOWN`` / ``NO_LOT_SIZE``), and ``OrderFlowInputError`` when the stable key
    is incomplete.
    """
    if quantity_unit not in ("LOTS", "UNITS"):
        raise OrderFlowUnavailable(Reason.QTY_UNIT_UNKNOWN)
    flags: set[Reason] = set()
    out: list[OrderFlowTrade] = []
    has_raw = {rec.raw_exchange_time is not None for rec in records}
    if len(has_raw) > 1:
        raise OrderFlowInputError("raw exchange time must be present on all records or none")
    has_offset = {rec.record_offset is not None for rec in records}
    if len(has_offset) > 1:
        raise OrderFlowInputError("record_offset must be present on all records or none")
    if any(rec.record_offset is None and rec.exchange_seq_id is None for rec in records):
        raise OrderFlowInputError("each record needs record_offset or exchange_seq_id")
    for rec in records:
        price = rec.price_exact if rec.price_exact is not None else rec.price
        minor, exact = to_minor_units(price)
        if not exact:
            flags.add(Reason.PRICE_NOT_EXACT)
        qty = rec.qty
        if quantity_unit == "LOTS":
            lot = lot_size_for(rec)
            if lot is None or lot <= 0:
                raise OrderFlowUnavailable(Reason.NO_LOT_SIZE)
            qty = rec.qty * lot
        offset = rec.record_offset if rec.record_offset is not None else rec.exchange_seq_id
        assert offset is not None
        raw_time = rec.raw_exchange_time
        if raw_time is None:  # no raw exchange time: integer microseconds since the epoch
            raw_time = (rec.ts_exchange_utc - _EPOCH) // _ONE_MICROSECOND
        out.append(
            OrderFlowTrade(
                canonical_symbol=rec.canonical_symbol,
                ts_utc=rec.ts_exchange_utc,
                raw_time=raw_time,
                stream_id=rec.source_stream_id or str(rec.source_id),
                record_offset=offset,
                price_minor=minor,
                qty_units=qty,
                price_exact=exact,
                buy_order_id=rec.buy_order_id,
                sell_order_id=rec.sell_order_id,
                native_side=(
                    rec.aggressor_side
                    if rec.classification_method == AggressorInferenceMethod.OBSERVED
                    and rec.aggressor_side != AggressorClassification.UNKNOWN
                    else None
                ),
                is_synthetic=is_synthetic,
            )
        )
    return out, flags


_PLAIN_SCALARS = (int, str, bool, type(None))  # exact types only: StrEnum/IntEnum go below


def _canon(value: object) -> object:
    # Fast paths (slice 4.3 latency): exact plain types return unchanged, as in the last branch.
    kind = type(value)
    if kind in _PLAIN_SCALARS:
        return value
    if kind is dict:
        return {str(k): _canon(v) for k, v in value.items()}  # type: ignore[attr-defined]
    if kind is list:
        return [_canon(v) for v in value]  # type: ignore[attr-defined]
    if isinstance(value, datetime):
        return (_utc(value, "timestamp") - _EPOCH) // _ONE_MICROSECOND
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Mapping):
        return {str(k): _canon(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_canon(v) for v in value]
    if isinstance(value, bool | int | str) or value is None:
        return value
    return str(value)


def trade_canonical(t: OrderFlowTrade) -> dict[str, object]:
    return {
        "symbol": t.canonical_symbol,
        "ts_us": _canon(t.ts_utc),
        "raw_time": t.raw_time,
        "stream": t.stream_id,
        "offset": t.record_offset,
        "price_minor": t.price_minor,
        "qty_units": t.qty_units,
        "price_exact": t.price_exact,
        "indicator": t.record_indicator,
        "buy_order": t.buy_order_id,
        "sell_order": t.sell_order_id,
        "native_side": t.native_side.value if t.native_side else None,
    }


def input_hash(
    kind: str,
    parameters: Mapping[str, object],
    data: object,
    calculation_version: str = CALCULATION_VERSION,
) -> str:
    """SHA-256 of canonical UTF-8 JSON (sorted keys, no whitespace) of inputs and parameters."""
    payload = {
        "calculation_version": calculation_version,
        "kind": kind,
        "data": _canon(data),
        "parameters": _canon(dict(parameters)),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
