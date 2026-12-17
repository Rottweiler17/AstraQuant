"""Aggressor classification (spec §3, ADR-008).

Precedence per trade: OBSERVED (native exchange flag, only when the source's verified profile
says so) > INFERRED_ORDER_MATCH (order log) > quote rules > INFERRED_TICK_RULE > NONE. A rule that
applies but cannot decide yields UNKNOWN with a reason and never falls through (P2).
"""

import bisect
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from backend.app.domain.enums import AggressorClassification as Side
from backend.app.domain.enums import AggressorInferenceMethod as Method
from backend.app.services.orderflow.models import (
    OrderActivity,
    OrderEvent,
    OrderFlowInputError,
    OrderFlowTrade,
    Quote,
    Reason,
    SessionSpec,
)


@dataclass(frozen=True, slots=True)
class ClassificationParams:
    native_side_verified: bool = False
    tau_raw: int = 0  # order-match tolerance in raw exchange-time units (spec §3.2, OM-T)
    max_quote_age: timedelta = timedelta(seconds=1)
    layout_has_stop_flag: bool = False
    source_integrity_ok: bool = True

    def __post_init__(self) -> None:
        if self.tau_raw < 0:
            raise OrderFlowInputError("tau_raw must be >= 0")
        if self.max_quote_age <= timedelta(0):
            raise OrderFlowInputError("max_quote_age must be positive")

    def as_dict(self) -> dict[str, object]:
        return {
            "native_side_verified": self.native_side_verified,
            "tau_raw": self.tau_raw,
            "max_quote_age_us": self.max_quote_age // timedelta(microseconds=1),
            "layout_has_stop_flag": self.layout_has_stop_flag,
            "source_integrity_ok": self.source_integrity_ok,
        }


@dataclass(frozen=True, slots=True)
class ClassifiedTrade:
    trade: OrderFlowTrade
    side: Side
    method: Method
    unknown_reason: Reason | None = None
    flags: frozenset[Reason] = frozenset()

    @property
    def inferred(self) -> bool:
        return self.method not in (Method.OBSERVED, Method.NONE)


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    trades: tuple[ClassifiedTrade, ...]
    flags: frozenset[Reason] = field(default_factory=frozenset)
    # Recorded in every downstream result and its input hash (spec §1, §10).
    parameters: dict[str, object] = field(default_factory=dict)


def _continuous(ts_trade: OrderFlowTrade, sessions: Sequence[SessionSpec]) -> bool:
    if ts_trade.record_indicator == "PO":
        return False
    return any(s.contains(ts_trade.ts_utc) for s in sessions)


def _session_index(trade: OrderFlowTrade, sessions: Sequence[SessionSpec]) -> int | None:
    for i, s in enumerate(sessions):
        if s.contains(trade.ts_utc):
            return i
    return None


class _OrderBookLog:
    """Per-order event history, sorted by (raw_time, stream, offset)."""

    def __init__(self, events: Sequence[OrderEvent]) -> None:
        keys = [(e.raw_time, e.stream_id, e.record_offset) for e in events]
        if len(set(keys)) != len(keys):  # S41-18: the order log needs unique stable keys too
            raise OrderFlowInputError("duplicate order-event key (raw_time, stream, offset)")
        by_id: dict[str, list[OrderEvent]] = defaultdict(list)
        for ev in events:
            by_id[ev.order_id].append(ev)
        self._events = {
            k: sorted(v, key=lambda e: (e.raw_time, e.stream_id, e.record_offset))
            for k, v in by_id.items()
        }

    def events(self, order_id: str | None) -> list[OrderEvent]:
        if order_id is None:
            return []
        return self._events.get(order_id, [])


def _more_aggressive(side: Side, prev: OrderEvent, new: OrderEvent) -> bool:
    if new.is_market and not prev.is_market:
        return True
    if new.is_market or prev.is_market or new.price_minor is None or prev.price_minor is None:
        return False
    if side == Side.BUY:
        return new.price_minor > prev.price_minor
    return new.price_minor < prev.price_minor


def _has_trigger(events: list[OrderEvent], t_raw: int, tau: int) -> bool:
    prev: OrderEvent | None = None
    for ev in events:
        if ev.raw_time > t_raw:
            break
        in_window = t_raw - tau <= ev.raw_time
        if ev.activity == OrderActivity.ENTRY and in_window:
            return True
        if (
            ev.activity == OrderActivity.MODIFY
            and in_window
            and prev is not None
            and _more_aggressive(ev.side, prev, ev)
        ):
            return True
        if ev.activity != OrderActivity.CANCEL:
            prev = ev
    return False


def _current_limit(events: list[OrderEvent], t_raw: int) -> int | None:
    price: int | None = None
    for ev in events:
        if ev.raw_time > t_raw:
            break
        if ev.activity != OrderActivity.CANCEL:
            price = None if ev.is_market else ev.price_minor
    return price


def _order_match(
    trade: OrderFlowTrade, log: _OrderBookLog, params: ClassificationParams
) -> ClassifiedTrade:
    m = Method.INFERRED_ORDER_MATCH
    if not params.source_integrity_ok:
        return ClassifiedTrade(trade, Side.UNKNOWN, m, Reason.SEQUENCE_UNCERTAIN)
    t = trade.raw_time
    b_ev, s_ev = log.events(trade.buy_order_id), log.events(trade.sell_order_id)
    for evs in (b_ev, s_ev):
        if not any(e.activity == OrderActivity.ENTRY and e.raw_time <= t for e in evs):
            return ClassifiedTrade(trade, Side.UNKNOWN, m, Reason.MISSING_ORDER)
    known = [e for e in b_ev + s_ev if e.raw_time <= t]  # point in time (spec §10a)
    if any(e.is_spread for e in known):
        return ClassifiedTrade(trade, Side.UNKNOWN, m, Reason.SPREAD_ORDER)
    if any(e.is_stop for e in known):
        return ClassifiedTrade(trade, Side.UNKNOWN, m, Reason.STOP_ORDER)
    b_trig = _has_trigger(b_ev, t, params.tau_raw)
    s_trig = _has_trigger(s_ev, t, params.tau_raw)
    if b_trig and s_trig:
        return ClassifiedTrade(trade, Side.UNKNOWN, m, Reason.TIE)
    if not b_trig and not s_trig:
        return ClassifiedTrade(trade, Side.UNKNOWN, m, Reason.NO_TRIGGER_EVENT)
    side = Side.BUY if b_trig else Side.SELL
    resting = s_ev if b_trig else b_ev
    flags: frozenset[Reason] = frozenset()
    limit = _current_limit(resting, t)
    if limit is not None and limit != trade.price_minor:
        flags = frozenset({Reason.PRICE_MISMATCH})
    return ClassifiedTrade(trade, side, m, None, flags)


def _tick_sides(
    trades: Sequence[OrderFlowTrade], sessions: Sequence[SessionSpec]
) -> list[tuple[Side, Reason | None]]:
    out: list[tuple[Side, Reason | None]] = []
    last_session: int | None = -1
    last_price: int | None = None
    last_side: Side | None = None
    for tr in trades:
        if not _continuous(tr, sessions):  # pre-open and auction prints never set the tick
            out.append((Side.UNKNOWN, Reason.AUCTION))
            continue
        sess = _session_index(tr, sessions)
        if sess != last_session:
            last_session, last_price, last_side = sess, None, None
        if last_price is None or (tr.price_minor == last_price and last_side is None):
            out.append((Side.UNKNOWN, Reason.ZERO_TICK_START))
        elif tr.price_minor > last_price:
            last_side = Side.BUY
            out.append((Side.BUY, None))
        elif tr.price_minor < last_price:
            last_side = Side.SELL
            out.append((Side.SELL, None))
        else:
            assert last_side is not None
            out.append((last_side, None))
        last_price = tr.price_minor
    return out


def _quote_rule(
    trade: OrderFlowTrade,
    quotes: Sequence[Quote],
    quote_times: list[datetime],
    tick: tuple[Side, Reason | None],
    params: ClassificationParams,
) -> ClassifiedTrade:
    qr, lr = Method.INFERRED_QUOTE_RULE, Method.INFERRED_LEE_READY
    i = bisect.bisect_left(quote_times, trade.ts_utc) - 1  # last quote strictly before
    if i < 0 or trade.ts_utc - quotes[i].ts_utc >= params.max_quote_age:
        return ClassifiedTrade(trade, Side.UNKNOWN, qr, Reason.STALE_QUOTE)
    q = quotes[i]
    if q.bid_qty <= 0 or q.ask_qty <= 0 or q.bid_minor <= 0 or q.ask_minor <= 0:
        return ClassifiedTrade(trade, Side.UNKNOWN, qr, Reason.ONE_SIDED_QUOTE)
    if q.bid_minor >= q.ask_minor:
        return ClassifiedTrade(trade, Side.UNKNOWN, qr, Reason.CROSSED_BOOK)
    p = trade.price_minor
    if p >= q.ask_minor:
        return ClassifiedTrade(trade, Side.BUY, qr)
    if p <= q.bid_minor:
        return ClassifiedTrade(trade, Side.SELL, qr)
    two_p, mid2 = 2 * p, q.bid_minor + q.ask_minor
    if two_p > mid2:
        return ClassifiedTrade(trade, Side.BUY, lr)
    if two_p < mid2:
        return ClassifiedTrade(trade, Side.SELL, lr)
    side, reason = tick
    return ClassifiedTrade(trade, side, lr, reason)


def classify_trades(
    trades: Sequence[OrderFlowTrade],
    *,
    sessions: Sequence[SessionSpec],
    params: ClassificationParams | None = None,
    orders: Sequence[OrderEvent] | None = None,
    quotes: Sequence[Quote] | None = None,
) -> ClassificationResult:
    """Classify every trade; output is sorted by the stable key (spec §1 rule 4).

    One instrument per call, with unique stable keys. With an order log, one session per call:
    exchange orders are day orders, so events carrying another ``session_date`` are dropped.
    Events without a ``session_date`` are trusted to belong to the trades' session (caller duty).
    """
    prm = params or ClassificationParams()
    if len({t.canonical_symbol for t in trades}) > 1:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    if orders is not None:
        trade_sessions = {i for t in trades if (i := _session_index(t, sessions)) is not None}
        if len(trade_sessions) > 1:
            raise OrderFlowInputError("order-match classification takes one session per call")
        if trade_sessions:
            day = sessions[next(iter(trade_sessions))].session_date
            orders = [o for o in orders if o.session_date is None or o.session_date == day]
    ordered = sorted(trades, key=lambda t: t.sort_key)
    keys = [t.sort_key for t in ordered]
    if len(set(keys)) != len(keys):
        raise OrderFlowInputError("duplicate stable ordering key (raw_time, stream, offset)")
    flags: set[Reason] = set()
    log = _OrderBookLog(orders) if orders is not None else None
    if log is not None and not prm.layout_has_stop_flag:
        flags.add(Reason.STOP_ORDERS_UNDETECTABLE)
    if log is not None and not prm.source_integrity_ok:
        flags.add(Reason.SEQUENCE_UNCERTAIN)
    sorted_quotes = sorted(quotes, key=lambda q: q.ts_utc) if quotes is not None else []
    quote_times = [q.ts_utc for q in sorted_quotes]
    ticks = _tick_sides(ordered, sessions)
    out: list[ClassifiedTrade] = []
    for tr, tick in zip(ordered, ticks, strict=True):
        if not _continuous(tr, sessions):
            method = (
                Method.INFERRED_ORDER_MATCH
                if log is not None
                else Method.INFERRED_QUOTE_RULE
                if quotes is not None
                else Method.INFERRED_TICK_RULE
            )
            out.append(ClassifiedTrade(tr, Side.UNKNOWN, method, Reason.AUCTION))
        elif prm.native_side_verified and tr.native_side in (Side.BUY, Side.SELL):
            out.append(ClassifiedTrade(tr, tr.native_side, Method.OBSERVED))
        elif log is not None:
            out.append(_order_match(tr, log, prm))
        elif quotes is not None:
            out.append(_quote_rule(tr, sorted_quotes, quote_times, tick, prm))
        else:
            side, reason = tick
            out.append(ClassifiedTrade(tr, side, Method.INFERRED_TICK_RULE, reason))
    method_source = (
        "ORDER_LOG" if log is not None else "QUOTES" if quotes is not None else "TICKS_ONLY"
    )
    prm_dict = prm.as_dict() | {"aggressor_source": method_source}
    return ClassificationResult(tuple(out), frozenset(flags), prm_dict)
