"""Sprint 4 slice 4.1: order-flow engines on synthetic fixtures (DEC-2026-12-17-S41).

Covers the price grid, aggressor classification (spec §3, ADR-008), footprint and imbalances
(spec §5), delta and CVD (spec §6), and the Sprint 4 domain additions. Synthetic data only.
"""

import itertools
import random
import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from pydantic import ValidationError

from backend.app.domain.enums import AggressorClassification as Side
from backend.app.domain.enums import AggressorInferenceMethod as Method
from backend.app.domain.market_data import BBOQuoteRecord, TickTradeRecord
from backend.app.services.orderflow import (
    CALCULATION_VERSION,
    ClassificationParams,
    ClassificationResult,
    ClassifiedTrade,
    FootprintParams,
    OFStatus,
    OrderActivity,
    OrderEvent,
    OrderFlowInputError,
    OrderFlowTrade,
    OrderFlowUnavailable,
    Quote,
    Reason,
    SessionSpec,
    build_footprint,
    classify_trades,
    compute_cvd,
    level_for,
    normalize_trades,
    to_minor_units,
)
from backend.app.services.orderflow.cvd import CVDResult
from backend.app.services.orderflow.footprint import (
    FootprintBar,
    FootprintResult,
    parse_rational,
)
from backend.app.services.orderflow.grid import ratio_6dp

ORDERFLOW_DIR = Path(__file__).resolve().parents[1] / "backend" / "app" / "services" / "orderflow"
SYMBOL = "NIFTY-FUT-SYN"
_ORDER_OFFSETS = itertools.count()
# Synthetic session: deliberately not 09:15 IST, so a hard-coded open would be caught.
S_START = datetime(2026, 1, 5, 4, 0, tzinfo=UTC)
S_END = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)


def session(
    d: date = date(2026, 1, 5),
    start: datetime = S_START,
    end: datetime = S_END,
    *,
    tick: int | None = 5,
    lot: int | None = 1,
    session_type: str = "REGULAR",
) -> SessionSpec:
    return SessionSpec(d, session_type, start, end, tick, lot)


SESSION = session()


def trade(
    seconds: float,
    price_minor: int,
    qty: int = 1,
    *,
    raw: int | None = None,
    offset: int = 0,
    symbol: str = SYMBOL,
    base: datetime = S_START,
    **kw: object,
) -> OrderFlowTrade:
    ts = base + timedelta(seconds=seconds)
    return OrderFlowTrade(
        canonical_symbol=symbol,
        ts_utc=ts,
        raw_time=raw if raw is not None else int(seconds * 1000),
        stream_id="trades",
        record_offset=offset,
        price_minor=price_minor,
        qty_units=qty,
        **kw,  # type: ignore[arg-type]
    )


def ct(
    tr: OrderFlowTrade, side: Side, method: Method = Method.INFERRED_TICK_RULE
) -> ClassifiedTrade:
    reason = Reason.NO_TRIGGER_EVENT if side == Side.UNKNOWN else None
    return ClassifiedTrade(tr, side, method, reason)


def order(
    oid: str,
    side: Side,
    activity: OrderActivity,
    raw: int,
    price: int | None,
    **kw: object,
) -> OrderEvent:
    kw.setdefault("record_offset", next(_ORDER_OFFSETS))
    return OrderEvent(oid, side, activity, raw, price, **kw)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- price grid


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        (4.35, (435, True)),
        (1.15, (115, True)),
        (np.float64(4.35), (435, True)),
        (np.float32(1.15), (115, False)),  # float32 is not exact: flagged, rounded
        (Decimal("22150.05"), (2215005, True)),
        (100, (10000, True)),
        (4.355, (436, False)),
        (4.345, (434, False)),
    ],
)
def test_to_minor_units_is_exact(price: object, expected: tuple[int, bool]) -> None:
    assert to_minor_units(price) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [True, float("nan"), float("inf"), Decimal("NaN")])
def test_to_minor_units_rejects_non_finite_and_bool(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        to_minor_units(bad)  # type: ignore[arg-type]


def test_level_for_and_off_tick() -> None:
    assert level_for(2215005, 5) == (443001, False)
    k, off = level_for(2215007, 5)
    assert off is True and k == 443001  # 443001.4 rounds half-even to 443001
    assert level_for(2215 * 10 + 25, 5)[1] is False


def test_ratio_6dp_half_even() -> None:
    assert ratio_6dp(85, 235) == Decimal("0.361702")
    assert ratio_6dp(1, 3) == Decimal("0.333333")
    assert ratio_6dp(-1, 3) == Decimal("-0.333333")
    assert ratio_6dp(1, 0) is None
    assert ratio_6dp(1, 8_000_000) == Decimal("0.000000")  # 0.000000125 -> 0.000000
    assert ratio_6dp(3, 8_000_000) == Decimal("0.000000")  # 0.000000375 -> 0.000000
    assert ratio_6dp(5, 8_000_000) == Decimal("0.000001")  # 0.000000625 -> 0.000001


def test_parse_rational_rejects_float() -> None:
    assert parse_rational("3.5", "R") == Fraction(7, 2)
    with pytest.raises(OrderFlowInputError):
        parse_rational(3.5, "R")  # type: ignore[arg-type]


# --------------------------------------------------------------------------- classification


def _om(
    trades: list[OrderFlowTrade], orders: list[OrderEvent], **params: object
) -> ClassificationResult:
    prm = ClassificationParams(**params)  # type: ignore[arg-type]
    return classify_trades(trades, sessions=[SESSION], params=prm, orders=orders)


def test_order_match_buy_entry_at_trade_time_is_aggressor() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    res = _om(
        [t],
        [
            order("S1", Side.SELL, OrderActivity.ENTRY, 5_000, 500),
            order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500),
        ],
    )
    c = res.trades[0]
    assert (c.side, c.method, c.unknown_reason) == (Side.BUY, Method.INFERRED_ORDER_MATCH, None)
    assert c.inferred is True
    assert Reason.STOP_ORDERS_UNDETECTABLE in res.flags


def test_order_match_sell_aggressor() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    res = _om(
        [t],
        [
            order("B1", Side.BUY, OrderActivity.ENTRY, 1_000, 500),
            order("S1", Side.SELL, OrderActivity.ENTRY, 10_000, None, is_market=True),
        ],
    )
    assert res.trades[0].side == Side.SELL


@pytest.mark.parametrize(
    ("orders", "reason"),
    [
        (  # both entered at trade time
            [
                order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500),
                order("S1", Side.SELL, OrderActivity.ENTRY, 10_000, 500),
            ],
            Reason.TIE,
        ),
        (  # both rested earlier
            [
                order("B1", Side.BUY, OrderActivity.ENTRY, 1_000, 500),
                order("S1", Side.SELL, OrderActivity.ENTRY, 2_000, 500),
            ],
            Reason.NO_TRIGGER_EVENT,
        ),
        (  # stop-buy trigger vs quantity reduction: a same-price modify is not a trigger
            [
                order("B1", Side.BUY, OrderActivity.ENTRY, 1_000, 500),
                order("B1", Side.BUY, OrderActivity.MODIFY, 10_000, 500),
                order("S1", Side.SELL, OrderActivity.ENTRY, 2_000, 500),
            ],
            Reason.NO_TRIGGER_EVENT,
        ),
        (  # buy entry after the trade time
            [
                order("B1", Side.BUY, OrderActivity.ENTRY, 10_001, 500),
                order("S1", Side.SELL, OrderActivity.ENTRY, 2_000, 500),
            ],
            Reason.MISSING_ORDER,
        ),
        (  # sell order absent
            [order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500)],
            Reason.MISSING_ORDER,
        ),
        (
            [
                order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500, is_spread=True),
                order("S1", Side.SELL, OrderActivity.ENTRY, 2_000, 500),
            ],
            Reason.SPREAD_ORDER,
        ),
    ],
)
def test_order_match_unknown_reasons(orders: list[OrderEvent], reason: Reason) -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    c = _om([t], orders).trades[0]
    assert (c.side, c.method, c.unknown_reason) == (
        Side.UNKNOWN,
        Method.INFERRED_ORDER_MATCH,
        reason,
    )


def test_order_match_more_aggressive_modify_is_trigger() -> None:
    t = trade(10, 505, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 1_000, 495),
        order("B1", Side.BUY, OrderActivity.MODIFY, 10_000, 505),
        order("S1", Side.SELL, OrderActivity.ENTRY, 2_000, 505),
    ]
    assert _om([t], orders).trades[0].side == Side.BUY
    # a less aggressive modify is not a trigger
    orders[1] = order("B1", Side.BUY, OrderActivity.MODIFY, 10_000, 490)
    assert _om([t], orders).trades[0].unknown_reason == Reason.NO_TRIGGER_EVENT


def test_order_match_tolerance_window_in_raw_units() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 9_998, 500),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    assert _om([t], orders).trades[0].unknown_reason == Reason.NO_TRIGGER_EVENT
    assert _om([t], orders, tau_raw=2).trades[0].side == Side.BUY


def test_order_match_stop_order_and_reason_precedence() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    stop = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500, is_stop=True),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    res = _om([t], stop, layout_has_stop_flag=True)
    assert res.trades[0].unknown_reason == Reason.STOP_ORDER
    assert Reason.STOP_ORDERS_UNDETECTABLE not in res.flags
    spread_and_stop = [replace(stop[0], is_spread=True), stop[1]]
    assert (
        _om([t], spread_and_stop, layout_has_stop_flag=True).trades[0].unknown_reason
        == Reason.SPREAD_ORDER
    )
    # integrity failure outranks everything except AUCTION
    res = _om([t], stop, source_integrity_ok=False)
    assert res.trades[0].unknown_reason == Reason.SEQUENCE_UNCERTAIN
    assert Reason.SEQUENCE_UNCERTAIN in res.flags


def test_order_match_price_mismatch_is_informational() -> None:
    t = trade(10, 505, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 510),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    c = _om([t], orders).trades[0]
    assert c.side == Side.BUY and Reason.PRICE_MISMATCH in c.flags


def test_auction_and_outside_session_trades_are_unknown() -> None:
    po = trade(10, 500, record_indicator="PO", buy_order_id="B1", sell_order_id="S1")
    before = trade(-60, 500, offset=1)
    res = classify_trades([po, before], sessions=[SESSION], orders=[])
    assert all(c.unknown_reason == Reason.AUCTION for c in res.trades)
    assert all(c.side == Side.UNKNOWN for c in res.trades)


def test_observed_only_when_native_side_verified() -> None:
    t = trade(10, 500, native_side=Side.SELL)
    t2 = trade(11, 505, native_side=Side.SELL, offset=1)
    res = classify_trades([t, t2], sessions=[SESSION])
    assert all(c.method == Method.INFERRED_TICK_RULE for c in res.trades)
    verified = ClassificationParams(native_side_verified=True)
    res = classify_trades([t, t2], sessions=[SESSION], params=verified)
    assert all((c.method, c.side) == (Method.OBSERVED, Side.SELL) for c in res.trades)
    assert all(c.inferred is False for c in res.trades)


def _q(seconds: float, bid: int, ask: int, bq: int = 10, aq: int = 10) -> Quote:
    return Quote(S_START + timedelta(seconds=seconds), bid, ask, bq, aq)


@pytest.mark.parametrize(
    ("price", "quote", "side", "method", "reason"),
    [
        (510, _q(9.5, 500, 510), Side.BUY, Method.INFERRED_QUOTE_RULE, None),
        (515, _q(9.5, 500, 510), Side.BUY, Method.INFERRED_QUOTE_RULE, None),
        (500, _q(9.5, 500, 510), Side.SELL, Method.INFERRED_QUOTE_RULE, None),
        (515, _q(9.5, 500, 520), Side.BUY, Method.INFERRED_LEE_READY, None),
        (505, _q(9.5, 500, 520), Side.SELL, Method.INFERRED_LEE_READY, None),
        (
            510,
            _q(9.5, 500, 520, 10, 0),
            Side.UNKNOWN,
            Method.INFERRED_QUOTE_RULE,
            Reason.ONE_SIDED_QUOTE,
        ),
        (510, _q(9.5, 510, 510), Side.UNKNOWN, Method.INFERRED_QUOTE_RULE, Reason.CROSSED_BOOK),
        (510, _q(9.0, 500, 520), Side.UNKNOWN, Method.INFERRED_QUOTE_RULE, Reason.STALE_QUOTE),
        (510, _q(10.0, 500, 520), Side.UNKNOWN, Method.INFERRED_QUOTE_RULE, Reason.STALE_QUOTE),
    ],
)
def test_quote_rule_table(
    price: int, quote: Quote, side: Side, method: Method, reason: Reason | None
) -> None:
    t = trade(10, price)
    c = classify_trades([t], sessions=[SESSION], quotes=[quote]).trades[0]
    assert (c.side, c.method, c.unknown_reason) == (side, method, reason)


def test_quote_rule_midpoint_falls_back_to_tick_side() -> None:
    first = trade(9.0, 505)
    mid = trade(10, 510, offset=1)
    quotes = [_q(8.5, 490, 520), _q(9.5, 500, 520)]
    res = classify_trades([first, mid], sessions=[SESSION], quotes=quotes)
    assert res.trades[1].side == Side.BUY  # midpoint 510 -> tick rule (uptick)
    assert res.trades[1].method == Method.INFERRED_LEE_READY


def test_tick_rule_sequence_and_session_reset() -> None:
    nxt = session(date(2026, 1, 6), S_START + timedelta(days=1), S_END + timedelta(days=1))
    prices = [500, 500, 505, 505, 500, 500]
    trades = [trade(i, p, offset=i) for i, p in enumerate(prices)]
    trades.append(trade(0, 500, offset=0, base=S_START + timedelta(days=1), raw=10**9))
    res = classify_trades(trades, sessions=[SESSION, nxt])
    got = [(c.side, c.unknown_reason) for c in res.trades]
    assert got == [
        (Side.UNKNOWN, Reason.ZERO_TICK_START),
        (Side.UNKNOWN, Reason.ZERO_TICK_START),
        (Side.BUY, None),
        (Side.BUY, None),
        (Side.SELL, None),
        (Side.SELL, None),
        (Side.UNKNOWN, Reason.ZERO_TICK_START),
    ]


def test_classification_params_validation() -> None:
    with pytest.raises(OrderFlowInputError):
        ClassificationParams(tau_raw=-1)
    with pytest.raises(OrderFlowInputError):
        ClassificationParams(max_quote_age=timedelta(0))


def test_inferred_order_match_is_never_observed() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000, native_side=Side.BUY)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    c = _om([t], orders).trades[0]
    assert c.method == Method.INFERRED_ORDER_MATCH
    assert c.inferred is True


# --------------------------------------------------------------------------- footprint

WORKED_B = {100: 12, 101: 8, 102: 10, 103: 15, 104: 30}
WORKED_A = {100: 5, 101: 40, 102: 45, 103: 60, 104: 10}


def worked_example_trades(seconds: float = 30.0) -> list[ClassifiedTrade]:
    out: list[ClassifiedTrade] = []
    i = 0
    for k in range(100, 105):
        for side, vol in ((Side.SELL, WORKED_B[k]), (Side.BUY, WORKED_A[k])):
            out.append(ct(trade(seconds, k * 5, vol, offset=i), side))
            i += 1
    return out


def fp_params(**kw: object) -> FootprintParams:
    base: dict[str, object] = {"v_min_lots": 20, "ratio": Fraction(3), "bar_minutes": 5}
    base.update(kw)
    return FootprintParams(**base)  # type: ignore[arg-type]


def test_footprint_worked_example() -> None:
    res = build_footprint(
        ClassificationResult(tuple(worked_example_trades())), session=SESSION, params=fp_params()
    )
    assert res.status == OFStatus.OK
    bar = res.bars[0]
    assert bar.start_utc == S_START and bar.end_utc == S_START + timedelta(minutes=5)
    by_k = {lv.k: lv for lv in bar.levels}
    assert [k for k, lv in by_k.items() if lv.buy_imbalance] == [101, 102, 103]
    assert [k for k, lv in by_k.items() if lv.sell_imbalance] == [104]
    assert len(bar.stacks) == 1
    st = bar.stacks[0]
    assert (st.direction, st.k_low, st.k_high, st.length) == (Side.BUY, 101, 103, 3)
    assert (bar.buy_volume, bar.sell_volume, bar.delta) == (160, 75, 85)
    assert bar.delta_ratio == Decimal("0.361702")
    assert by_k[102].price_minor == 510
    assert res.calculation_version == CALCULATION_VERSION == "orderflow-4.1.0"
    assert res.is_synthetic is True and res.capability_tier == "L1"
    assert len(res.input_hash) == 64


def test_imbalance_against_zero_opposite_volume_and_vmin_in_lots() -> None:
    trades = [ct(trade(1, 500, 20), Side.BUY), ct(trade(1, 600, 20, offset=1), Side.SELL)]
    res = build_footprint(ClassificationResult(tuple(trades)), session=SESSION, params=fp_params())
    lv = {x.k: x for x in res.bars[0].levels}
    assert lv[100].buy_imbalance and lv[120].sell_imbalance
    # V_min is in lots: lot size 2 doubles the unit threshold, so 20 units no longer qualify
    res2 = build_footprint(
        ClassificationResult(tuple(trades)),
        session=replace(SESSION, lot_size=2),
        params=fp_params(),
    )
    assert not any(x.buy_imbalance or x.sell_imbalance for x in res2.bars[0].levels)


def test_stack_needs_consecutive_levels() -> None:
    trades = [ct(trade(1, k * 5, 30, offset=k), Side.BUY) for k in (100, 101, 103, 104, 105, 106)]
    res = build_footprint(ClassificationResult(tuple(trades)), session=SESSION, params=fp_params())
    stacks = res.bars[0].stacks
    assert [(s.k_low, s.k_high) for s in stacks] == [(103, 106)]
    res = build_footprint(
        ClassificationResult(tuple(trades)), session=SESSION, params=fp_params(n_stack=2)
    )
    assert [(s.k_low, s.k_high) for s in res.bars[0].stacks] == [(100, 101), (103, 106)]


def test_bars_aligned_to_session_start_with_empty_and_partial_bars() -> None:
    # session of 6 h 10 min with 60-minute bars: the last bar is partial
    sess = replace(SESSION, regular_end_utc=S_START + timedelta(hours=6, minutes=10))
    trades = [ct(trade(10, 500), Side.BUY), ct(trade(3 * 3600 + 5, 505, offset=1), Side.SELL)]
    res = build_footprint(
        ClassificationResult(tuple(trades)), session=sess, params=fp_params(bar_minutes=60)
    )
    assert len(res.bars) == 7
    assert res.bars[0].start_utc == S_START
    assert [b.is_empty for b in res.bars] == [False, True, True, False, True, True, True]
    assert Reason.PARTIAL_BAR in res.bars[-1].flags
    assert res.bars[-1].end_utc - res.bars[-1].start_utc == timedelta(minutes=10)
    assert Reason.PARTIAL_BAR not in res.bars[0].flags


def test_window_clips_to_whole_bars() -> None:
    trades = [ct(trade(s, 500, offset=i), Side.BUY) for i, s in enumerate((10, 400, 700))]
    res = build_footprint(
        ClassificationResult(tuple(trades)),
        session=SESSION,
        params=fp_params(),
        window_start=S_START + timedelta(minutes=3),
        window_end=S_START + timedelta(minutes=15),
    )
    assert [b.start_utc for b in res.bars] == [
        S_START + timedelta(minutes=5),
        S_START + timedelta(minutes=10),
    ]
    assert res.source_coverage["trades_used"] == 2


def test_auction_trades_excluded_from_footprint() -> None:
    po = ClassifiedTrade(
        trade(10, 500, 99), Side.UNKNOWN, Method.INFERRED_TICK_RULE, Reason.AUCTION
    )
    trades = (po, ct(trade(11, 500, 1, offset=1), Side.BUY))
    res = build_footprint(ClassificationResult(trades), session=SESSION, params=fp_params())
    assert res.bars[0].total_volume == 1
    assert res.source_coverage["trades_excluded_auction"] == 1


def test_off_tick_high_unknown_and_gap_flags() -> None:
    trades = [
        ct(trade(10, 502, 10), Side.BUY),
        ct(trade(11, 500, 3, offset=1), Side.UNKNOWN),
    ]
    gap = [(S_START + timedelta(minutes=1), None)]
    res = build_footprint(
        ClassificationResult(tuple(trades)), session=SESSION, params=fp_params(), gaps=gap
    )
    assert res.status == OFStatus.DEGRADED
    assert {Reason.OFF_TICK, Reason.HIGH_UNKNOWN_SHARE, Reason.GAP} <= res.reasons
    assert {Reason.HIGH_UNKNOWN_SHARE, Reason.GAP} <= res.bars[0].flags
    assert res.unknown_share == Decimal("0.230769")
    # exactly at U_max is not flagged
    trades2 = [ct(trade(10, 500, 4), Side.BUY), ct(trade(11, 500, 1, offset=1), Side.UNKNOWN)]
    res2 = build_footprint(
        ClassificationResult(tuple(trades2)), session=SESSION, params=fp_params()
    )
    assert Reason.HIGH_UNKNOWN_SHARE not in res2.reasons and res2.status == OFStatus.OK


@pytest.mark.parametrize(
    ("sess", "reason"),
    [
        (None, Reason.NO_SESSION),
        (session(session_type="HOLIDAY"), Reason.NO_SESSION),
        (replace(SESSION, regular_start_utc=None), Reason.NO_SESSION),
        (session(tick=None), Reason.NO_TICK_RULE),
        (session(lot=None), Reason.NO_LOT_SIZE),
    ],
)
def test_footprint_unavailable(sess: SessionSpec | None, reason: Reason) -> None:
    res = build_footprint(
        ClassificationResult((ct(trade(1, 500), Side.BUY),)), session=sess, params=fp_params()
    )
    assert res.status == OFStatus.UNAVAILABLE and res.reasons == {reason} and res.bars == ()


def test_footprint_no_trades_and_input_errors() -> None:
    res = build_footprint(ClassificationResult(()), session=SESSION, params=fp_params())
    assert res.reasons == {Reason.NO_TRADES}
    with pytest.raises(OrderFlowInputError):
        build_footprint(
            ClassificationResult(()),
            session=SESSION,
            params=fp_params(),
            window_start=datetime(2026, 1, 5, 4, 0),  # noqa: DTZ001 - naive on purpose
        )
    mixed = (ct(trade(1, 500), Side.BUY), ct(trade(2, 500, symbol="OTHER-SYN", offset=1), Side.BUY))
    with pytest.raises(OrderFlowInputError):
        build_footprint(ClassificationResult(mixed), session=SESSION, params=fp_params())


@pytest.mark.parametrize(
    "kw",
    [
        {"bar_minutes": 2},
        {"v_min_lots": 0},
        {"ratio": Fraction(1, 2)},
        {"ratio": 3.0},
        {"n_stack": 1},
        {"u_max": Fraction(3, 2)},
    ],
)
def test_footprint_params_validation(kw: dict[str, object]) -> None:
    with pytest.raises(OrderFlowInputError):
        fp_params(**kw)


def test_unverified_reference_data_is_informational() -> None:
    sess = replace(SESSION, tick_verified=False, lot_size_verified=False)
    res = build_footprint(
        ClassificationResult((ct(trade(1, 500), Side.BUY),)), session=sess, params=fp_params()
    )
    assert {Reason.TICK_UNVERIFIED, Reason.LOT_SIZE_UNVERIFIED} <= res.reasons
    assert res.status == OFStatus.OK


# --------------------------------------------------------------------------- properties


def _random_trades(rng: random.Random, n: int) -> list[OrderFlowTrade]:
    out = []
    for i in range(n):
        s = rng.uniform(0, 6 * 3600 - 1)
        out.append(
            trade(s, 5 * rng.randint(4400, 4420), rng.randint(1, 50), offset=i, raw=int(s * 1000))
        )
    return out


@pytest.mark.parametrize("seed", range(8))
def test_reconciliation_identity_and_permutation_invariance(seed: int) -> None:
    rng = random.Random(seed)
    trades = _random_trades(rng, 400)
    quotes = sorted(
        (_q(rng.uniform(0, 6 * 3600), 22000, 22000 + 5 * rng.randint(1, 4)) for _ in range(300)),
        key=lambda q: q.ts_utc,
    )
    params = fp_params(bar_minutes=15)

    def run(ts: list[OrderFlowTrade]) -> tuple[FootprintResult, CVDResult]:
        cl = classify_trades(ts, sessions=[SESSION], quotes=quotes)
        fp = build_footprint(cl, session=SESSION, params=params)
        return fp, compute_cvd([fp])

    fp, cvd = run(trades)
    used = trades
    assert sum(b.total_volume for b in fp.bars) == sum(t.qty_units for t in used)
    for b in fp.bars:
        assert b.total_volume == b.buy_volume + b.sell_volume + b.unknown_volume
        assert b.delta == sum(lv.delta for lv in b.levels)
    assert cvd.points[-1].cvd == sum(b.delta for b in fp.bars)
    assert cvd.points[-1].cumulative_unknown == sum(b.unknown_volume for b in fp.bars)
    assert [p.delta for p in cvd.points] == [b.delta for b in fp.bars]

    shuffled = trades[:]
    rng.shuffle(shuffled)
    fp2, cvd2 = run(shuffled)
    assert fp2.input_hash == fp.input_hash and cvd2.input_hash == cvd.input_hash
    assert fp2.bars == fp.bars and cvd2.points == cvd.points


def test_input_hash_changes_with_parameters_and_data() -> None:
    cl = ClassificationResult(tuple(worked_example_trades()))
    h1 = build_footprint(cl, session=SESSION, params=fp_params()).input_hash
    h2 = build_footprint(cl, session=SESSION, params=fp_params(ratio=Fraction(4))).input_hash
    cl2 = ClassificationResult(tuple(worked_example_trades(31.0)))
    h3 = build_footprint(cl2, session=SESSION, params=fp_params()).input_hash
    assert len({h1, h2, h3}) == 3


# --------------------------------------------------------------------------- CVD


def _fp(
    trades: list[ClassifiedTrade], sess: SessionSpec = SESSION, **kw: object
) -> FootprintResult:
    return build_footprint(
        ClassificationResult(tuple(trades)), session=sess, params=fp_params(**kw)
    )


def test_session_cvd_and_anchor_rounding() -> None:
    trades = [
        ct(trade(10, 500, 5), Side.BUY),
        ct(trade(310, 500, 2, offset=1), Side.SELL),
        ct(trade(620, 500, 4, offset=2), Side.BUY),
        ct(trade(630, 500, 1, offset=3), Side.UNKNOWN),
    ]
    fp = _fp(trades)
    res = compute_cvd([fp])
    assert [p.cvd for p in res.points[:4]] == [5, 3, 7, 7]
    assert [p.cumulative_unknown for p in res.points[:4]] == [0, 0, 1, 1]
    assert res.points[0].start_utc == S_START
    anchored = compute_cvd([fp], anchor=S_START + timedelta(minutes=2))
    assert anchored.points[0].start_utc == S_START + timedelta(minutes=5)
    assert [p.cvd for p in anchored.points[:3]] == [-2, 2, 2]
    on_boundary = compute_cvd([fp], anchor=S_START + timedelta(minutes=5))
    assert on_boundary.points[0].start_utc == S_START + timedelta(minutes=5)


def test_anchor_rules() -> None:
    fp = _fp([ct(trade(10, 500), Side.BUY)])
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp], anchor=S_START - timedelta(days=1))
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp], anchor=S_END)
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp], anchor=datetime(2026, 1, 5, 5, 0))  # noqa: DTZ001
    for lb in (4, 201, True):
        with pytest.raises(OrderFlowInputError):
            compute_cvd([fp], lookback=lb)
    with pytest.raises(OrderFlowInputError):
        compute_cvd([])


def test_span_sessions_continues_and_flags_boundary() -> None:
    d2 = session(date(2026, 1, 6), S_START + timedelta(days=1), S_END + timedelta(days=1))
    fp1 = _fp([ct(trade(10, 500, 5), Side.BUY)])
    fp2 = _fp([ct(trade(10, 500, 2, base=S_START + timedelta(days=1)), Side.SELL)], d2)
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp1, fp2])
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp2, fp1], span_sessions=True)
    res = compute_cvd([fp1, fp2], span_sessions=True, anchor=S_START + timedelta(hours=5))
    first_d2 = next(p for p in res.points if p.session_date == date(2026, 1, 6))
    assert Reason.SESSION_BOUNDARY in first_d2.flags
    assert first_d2.cvd == -2  # day-1 bars before the anchor are not counted
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp1, fp2], span_sessions=True)  # span needs an anchor
    res = compute_cvd([fp1, fp2], span_sessions=True, anchor=S_START)
    first_d2 = next(p for p in res.points if p.session_date == date(2026, 1, 6))
    assert first_d2.cvd == 3 and res.status == OFStatus.OK
    with pytest.raises(OrderFlowInputError):
        compute_cvd(
            [
                fp1,
                _fp(
                    [
                        ct(
                            trade(10, 500, symbol="OTHER-SYN", base=S_START + timedelta(days=1)),
                            Side.BUY,
                        )
                    ],
                    d2,
                ),
            ],
            span_sessions=True,
        )


def test_gap_sets_cvd_after_gap_on_later_points() -> None:
    trades = [ct(trade(s, 500, offset=i), Side.BUY) for i, s in enumerate((10, 310, 610))]
    gap = [(S_START + timedelta(minutes=6), S_START + timedelta(minutes=7))]
    fp = build_footprint(
        ClassificationResult(tuple(trades)), session=SESSION, params=fp_params(), gaps=gap
    )
    res = compute_cvd([fp])
    assert Reason.GAP in res.points[1].flags
    assert Reason.CVD_AFTER_GAP not in res.points[0].flags
    assert Reason.CVD_AFTER_GAP not in res.points[1].flags
    assert all(Reason.CVD_AFTER_GAP in p.flags for p in res.points[2:])
    assert res.status == OFStatus.DEGRADED


def test_cvd_unavailable_propagates() -> None:
    fp = _fp([])
    res = compute_cvd([fp])
    assert res.status == OFStatus.UNAVAILABLE and res.points == ()


def _bar(
    i: int,
    high: int,
    low: int,
    delta: int,
    *,
    empty: bool = False,
    flags: frozenset[Reason] = frozenset(),
) -> FootprintBar:
    start = S_START + timedelta(minutes=5 * i)
    buy = 0 if empty else max(delta, 0) + 10
    sell = 0 if empty else buy - delta
    return FootprintBar(
        start_utc=start,
        end_utc=start + timedelta(minutes=5),
        levels=(),
        buy_volume=buy,
        sell_volume=sell,
        unknown_volume=0,
        total_volume=buy + sell,
        delta=0 if empty else delta,
        delta_ratio=None,
        high_minor=None if empty else high,
        low_minor=None if empty else low,
        stacks=(),
        flags=flags,
    )


def _manual_fp(bars: list[FootprintBar]) -> FootprintResult:
    return FootprintResult(
        status=OFStatus.OK,
        reasons=frozenset(),
        canonical_symbol=SYMBOL,
        session=SESSION,
        tick_minor=5,
        bars=tuple(bars),
        parameters={"bar_minutes": 5},
        input_hash="x" * 64,
    )


def test_divergence_flags() -> None:
    # five rising-CVD bars, then a new high with CVD below the look-back maximum: bearish
    bars = [_bar(i, 500 + i, 490, 10) for i in range(5)]
    bars.append(_bar(5, 520, 495, -30))
    res = compute_cvd([_manual_fp(bars)], lookback=5)
    assert all(p.bearish_divergence is None for p in res.points[:5])
    assert res.points[5].bearish_divergence is True
    assert res.points[5].bullish_divergence is False
    # bullish: a new low with CVD above the look-back minimum
    bars = [_bar(i, 520, 500 - i, -10) for i in range(5)]
    bars.append(_bar(5, 510, 480, 30))
    res = compute_cvd([_manual_fp(bars)], lookback=5)
    assert (res.points[5].bullish_divergence, res.points[5].bearish_divergence) == (True, False)


@pytest.mark.parametrize(
    "bad",
    [
        {"empty": True},
        {"flags": frozenset({Reason.GAP})},
        {"flags": frozenset({Reason.HIGH_UNKNOWN_SHARE})},
    ],
)
def test_divergence_null_with_unusable_bar(bad: dict[str, object]) -> None:
    bars = [_bar(i, 500 + i, 490, 10) for i in range(5)]
    bars[2] = _bar(2, 502, 490, 10, **bad)  # type: ignore[arg-type]
    bars.append(_bar(5, 520, 495, -30))
    res = compute_cvd([_manual_fp(bars)], lookback=5)
    assert res.points[5].bearish_divergence is None
    assert res.points[5].bullish_divergence is None


# --------------------------------------------------------------------------- normalization


def _rec(**kw: object) -> TickTradeRecord:
    base: dict[str, object] = {
        "ts_exchange_utc": S_START + timedelta(seconds=1),
        "canonical_symbol": SYMBOL,
        "price": 22150.05,
        "qty": 2,
        "source_id": uuid4(),
        "record_offset": 0,
    }
    base.update(kw)
    return TickTradeRecord(**base)


def test_normalize_trades_lots_and_exact_price() -> None:
    recs = [_rec(price_exact=Decimal("22150.05"), raw_exchange_time=7, record_offset=3)]
    out, flags = normalize_trades(
        recs, quantity_unit="LOTS", lot_size_for=lambda r: 75, is_synthetic=True
    )
    assert out[0].qty_units == 150 and out[0].price_minor == 2215005
    assert out[0].raw_time == 7 and out[0].record_offset == 3 and flags == set()
    out, _ = normalize_trades(
        [_rec()], quantity_unit="UNITS", lot_size_for=lambda r: None, is_synthetic=True
    )
    assert out[0].qty_units == 2
    assert out[0].raw_time == (S_START + timedelta(seconds=1)).timestamp() * 1_000_000


def test_normalize_trades_errors() -> None:
    with pytest.raises(OrderFlowUnavailable, match="QTY_UNIT_UNKNOWN"):
        normalize_trades([_rec()], quantity_unit=None, lot_size_for=lambda r: 1, is_synthetic=True)
    with pytest.raises(OrderFlowUnavailable, match="NO_LOT_SIZE"):
        normalize_trades(
            [_rec()], quantity_unit="LOTS", lot_size_for=lambda r: None, is_synthetic=True
        )


def test_engine_trade_validation() -> None:
    with pytest.raises(OrderFlowInputError):
        OrderFlowTrade(SYMBOL, datetime(2026, 1, 5), 0, "s", 0, 500, 1)  # noqa: DTZ001
    with pytest.raises(OrderFlowInputError):
        trade(1, 500, 0)
    with pytest.raises(OrderFlowInputError):
        order("X", Side.UNKNOWN, OrderActivity.ENTRY, 1, 500)


# --------------------------------------------------------------------------- domain additions


def test_domain_enum_additions() -> None:
    assert Method.INFERRED_ORDER_MATCH.value == "INFERRED_ORDER_MATCH"
    assert Method.NONE.value == "NONE"


def test_domain_order_match_must_be_inferred() -> None:
    with pytest.raises(ValidationError):
        _rec(
            aggressor_side=Side.BUY,
            aggressor_is_inferred=False,
            classification_method=Method.INFERRED_ORDER_MATCH,
        )
    ok = _rec(
        aggressor_side=Side.BUY,
        aggressor_is_inferred=True,
        classification_method=Method.INFERRED_ORDER_MATCH,
        buy_order_id="B1",
        sell_order_id="S1",
    )
    assert ok.classification_method == Method.INFERRED_ORDER_MATCH


def test_domain_none_method_and_unknown_reason() -> None:
    with pytest.raises(ValidationError):
        _rec(aggressor_side=Side.BUY, classification_method=Method.NONE)
    with pytest.raises(ValidationError):
        _rec(aggressor_is_inferred=True, classification_method=Method.NONE)
    assert _rec(classification_method=Method.NONE, unknown_reason="NO_AGGRESSOR_SOURCE")
    with pytest.raises(ValidationError):
        _rec(
            aggressor_side=Side.SELL,
            aggressor_is_inferred=True,
            classification_method=Method.INFERRED_TICK_RULE,
            unknown_reason="TIE",
        )


def test_domain_exact_price_must_agree() -> None:
    with pytest.raises(ValidationError):
        _rec(price_exact=Decimal("22150.10"))
    with pytest.raises(ValidationError):
        _rec(raw_exchange_time=-1)
    base = {
        "ts_exchange_utc": S_START,
        "canonical_symbol": SYMBOL,
        "bid_px": 100.05,
        "bid_qty": 1,
        "ask_px": 100.10,
        "ask_qty": 1,
        "source_id": uuid4(),
    }
    assert BBOQuoteRecord(**base, bid_px_exact=Decimal("100.05"))
    with pytest.raises(ValidationError):
        BBOQuoteRecord(**base, ask_px_exact=Decimal("100.15"))


# --------------------------------------------------------------------------- static guards


def _orderflow_sources() -> list[tuple[Path, str]]:
    # Engine modules only: facade.py (slice 4.3) is the I/O and gate layer by design
    # (SPRINT4_ARCHITECTURE §2) and has its own checks in test_sprint4_3_orderflow_api.py.
    return [
        (p, p.read_text(encoding="utf-8"))
        for p in sorted(ORDERFLOW_DIR.glob("*.py"))
        if p.name != "facade.py"
    ]


def test_no_hard_coded_session_open() -> None:
    pattern = re.compile(r"09:15|9:15|time\(\s*9\s*,\s*15|hour\s*=\s*9\b|minute\s*=\s*15\b")
    for path, text in _orderflow_sources():
        assert not pattern.search(text), path.name


def test_engines_are_pure_and_have_no_broker_or_io_imports() -> None:
    banned = re.compile(
        r"^\s*(from|import)\s+(sqlalchemy|fastapi|httpx|requests|urllib|socket|duckdb|"
        r"pyarrow|backend\.app\.(db|api|ingestion|storage|services\.(?!orderflow)))",
        re.MULTILINE,
    )
    for path, text in _orderflow_sources():
        assert not banned.search(text), path.name
        assert "broker" not in text.lower(), path.name


def test_no_float_price_arithmetic_in_engines() -> None:
    for path, text in _orderflow_sources():
        if path.name == "grid.py":
            continue
        assert "float(" not in text, path.name


# --------------------------------------------------------------------------- review R1 (S41-xx)


def test_s41_01_session_cvd_rejects_windowed_footprint() -> None:
    trades = [ct(trade(10, 500, 10), Side.BUY), ct(trade(400, 500, 3, offset=1), Side.SELL)]
    full = _fp(trades)
    assert [p.cvd for p in compute_cvd([full]).points[:2]] == [10, 7]
    windowed = build_footprint(
        ClassificationResult(tuple(trades)),
        session=SESSION,
        params=fp_params(),
        window_start=S_START + timedelta(minutes=5),
    )
    with pytest.raises(OrderFlowInputError):
        compute_cvd([windowed])
    # anchored at the window start it is valid and starts from 0 at the anchor
    res = compute_cvd([windowed], anchor=S_START + timedelta(minutes=5))
    assert res.points[0].cvd == -3
    # an anchor rounding up to the footprint's first bar is fine (S41-12) ...
    assert compute_cvd([windowed], anchor=S_START + timedelta(minutes=1)).points[0].cvd == -3
    # ... but an anchor at a bar the footprint lacks is rejected
    with pytest.raises(OrderFlowInputError):
        compute_cvd([windowed], anchor=S_START)


def test_s41_03_spread_and_stop_checks_are_point_in_time() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
        order("B1", Side.BUY, OrderActivity.MODIFY, 20_000, 505, is_spread=True, is_stop=True),
    ]
    assert _om([t], orders, layout_has_stop_flag=True).trades[0].side == Side.BUY


def test_s41_04_order_match_one_session_per_call() -> None:
    nxt = session(date(2026, 1, 6), S_START + timedelta(days=1), S_END + timedelta(days=1))
    t1 = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    t2 = trade(
        10,
        500,
        buy_order_id="B1",
        sell_order_id="S2",
        raw=10**9,
        base=S_START + timedelta(days=1),
        offset=1,
    )
    with pytest.raises(OrderFlowInputError):
        classify_trades([t1, t2], sessions=[SESSION, nxt], orders=[])
    # without an order log several sessions are fine
    assert len(classify_trades([t1, t2], sessions=[SESSION, nxt]).trades) == 2


def test_s41_05_normalize_fails_closed_on_incomplete_stable_key() -> None:
    def norm(recs: list[TickTradeRecord]) -> object:
        return normalize_trades(
            recs, quantity_unit="UNITS", lot_size_for=lambda r: 1, is_synthetic=True
        )

    with pytest.raises(OrderFlowInputError):
        norm([_rec(raw_exchange_time=5), _rec(record_offset=1)])
    with pytest.raises(OrderFlowInputError):
        norm([_rec(record_offset=None)])
    out, _ = norm([_rec(record_offset=None, exchange_seq_id=42)])
    assert out[0].record_offset == 42  # type: ignore[index]


def test_s41_06_native_unknown_and_mixed_symbols() -> None:
    t = trade(10, 500, native_side=Side.UNKNOWN)
    res = classify_trades([t], sessions=[SESSION], params=ClassificationParams(True))
    c = res.trades[0]
    assert c.method == Method.INFERRED_TICK_RULE and c.unknown_reason == Reason.ZERO_TICK_START
    mixed = [trade(10, 500), trade(11, 505, symbol="BANKNIFTY-FUT-SYN", offset=1)]
    with pytest.raises(OrderFlowInputError):
        classify_trades(mixed, sessions=[SESSION])


def test_s41_08_classification_parameters_recorded_and_hashed() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    fp0 = build_footprint(_om([t], orders), session=SESSION, params=fp_params())
    fp1 = build_footprint(_om([t], orders, tau_raw=5), session=SESSION, params=fp_params())
    cls = fp1.parameters["classification"]
    assert isinstance(cls, dict) and cls["tau_raw"] == 5 and cls["aggressor_source"] == "ORDER_LOG"
    assert fp0.input_hash != fp1.input_hash


def test_s41_09_unknown_reason_limited_to_spec_codes() -> None:
    with pytest.raises(ValidationError):
        _rec(unknown_reason="SOMETHING_ELSE")
    assert _rec(unknown_reason="TIE").unknown_reason == "TIE"


def test_s41_10_reason_precedence_auction_and_missing_order() -> None:
    po = trade(10, 500, record_indicator="PO", buy_order_id="B1", sell_order_id="S1", raw=10_000)
    stop_spread = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_001, 500, is_spread=True, is_stop=True),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    res = _om([po], stop_spread, source_integrity_ok=False)
    assert res.trades[0].unknown_reason == Reason.AUCTION  # AUCTION > SEQUENCE_UNCERTAIN
    rm = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    res = _om([rm], stop_spread, layout_has_stop_flag=True)
    assert res.trades[0].unknown_reason == Reason.MISSING_ORDER  # > SPREAD and STOP


def test_s41_10_degrading_flags_reach_footprint() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000, price_exact=False)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500),
    ]
    fp = build_footprint(_om([t], orders), session=SESSION, params=fp_params())
    assert fp.status == OFStatus.DEGRADED
    assert {Reason.PRICE_NOT_EXACT, Reason.STOP_ORDERS_UNDETECTABLE} <= fp.reasons
    cvd = compute_cvd([fp])
    assert cvd.status == OFStatus.DEGRADED


def test_s41_10_cvd_after_gap_crosses_session_boundary() -> None:
    d2 = session(date(2026, 1, 6), S_START + timedelta(days=1), S_END + timedelta(days=1))
    gap = [(S_START + timedelta(minutes=1), None)]
    fp1 = build_footprint(
        ClassificationResult((ct(trade(10, 500), Side.BUY),)),
        session=SESSION,
        params=fp_params(),
        gaps=gap,
    )
    fp2 = _fp([ct(trade(10, 500, base=S_START + timedelta(days=1)), Side.SELL)], d2)
    res = compute_cvd([fp1, fp2], span_sessions=True, anchor=S_START)
    assert all(Reason.CVD_AFTER_GAP in p.flags for p in res.points[1:])


@pytest.mark.parametrize("seed", range(4))
def test_s41_10_permutation_invariance_tick_rule_and_order_match(seed: int) -> None:
    rng = random.Random(100 + seed)
    trades = []
    orders = []
    for i in range(200):
        raw = 1_000 * (i + 1)
        trades.append(
            trade(
                raw / 1000,
                5 * rng.randint(4400, 4410),
                rng.randint(1, 9),
                raw=raw,
                offset=i,
                buy_order_id=f"B{i}",
                sell_order_id=f"S{i}",
            )
        )
        b_t = raw if rng.random() < 0.5 else raw - 500
        s_t = raw if rng.random() < 0.5 else raw - 700
        orders.append(order(f"B{i}", Side.BUY, OrderActivity.ENTRY, b_t, 22050))
        orders.append(order(f"S{i}", Side.SELL, OrderActivity.ENTRY, s_t, 22000))

    def run(ts: list[OrderFlowTrade], os_: list[OrderEvent] | None) -> FootprintResult:
        cl = classify_trades(ts, sessions=[SESSION], orders=os_)
        return build_footprint(cl, session=SESSION, params=fp_params())

    for os_ in (None, orders):
        a = run(trades, os_)
        ts2, os2 = trades[:], (os_[:] if os_ is not None else None)
        rng.shuffle(ts2)
        if os2 is not None:
            rng.shuffle(os2)
        b = run(ts2, os2)
        assert a.bars == b.bars and a.input_hash == b.input_hash


@pytest.mark.parametrize("shift_ticks", [1, 7, -3])
def test_s41_10_price_shift_by_whole_ticks_preserves_structure(shift_ticks: int) -> None:
    base = worked_example_trades()
    shifted = [
        replace(c, trade=replace(c.trade, price_minor=c.trade.price_minor + 5 * shift_ticks))
        for c in base
    ]
    a = build_footprint(ClassificationResult(tuple(base)), session=SESSION, params=fp_params())
    b = build_footprint(ClassificationResult(tuple(shifted)), session=SESSION, params=fp_params())
    ba, bb = a.bars[0], b.bars[0]
    assert (ba.delta, ba.total_volume) == (bb.delta, bb.total_volume)
    assert [(lv.k + shift_ticks, lv.buy_imbalance, lv.sell_imbalance) for lv in ba.levels] == [
        (lv.k, lv.buy_imbalance, lv.sell_imbalance) for lv in bb.levels
    ]
    assert [(s.k_low + shift_ticks, s.length) for s in ba.stacks] == [
        (s.k_low, s.length) for s in bb.stacks
    ]


# --------------------------------------------------------------------------- review R2 (S41-12..14)


def test_s41_12_anchor_rounding_accepts_windowed_footprints() -> None:
    trades = [ct(trade(s, 500, offset=i), Side.BUY) for i, s in enumerate((10, 450, 650))]
    anchor = S_START + timedelta(minutes=7)
    windowed = build_footprint(
        ClassificationResult(tuple(trades)),
        session=SESSION,
        params=fp_params(),
        window_start=anchor,
    )
    res = compute_cvd([windowed], anchor=anchor)
    assert res.points[0].start_utc == S_START + timedelta(minutes=10)
    assert res.points[0].cvd == 1
    d2 = session(date(2026, 1, 6), S_START + timedelta(days=1), S_END + timedelta(days=1))
    a2 = S_START + timedelta(days=1, minutes=7)
    fp1 = _fp([ct(trade(10, 500), Side.BUY)])
    fp2 = build_footprint(
        ClassificationResult((ct(trade(650, 500, base=S_START + timedelta(days=1)), Side.SELL),)),
        session=d2,
        params=fp_params(),
        window_start=a2,
    )
    res = compute_cvd([fp1, fp2], span_sessions=True, anchor=a2)
    assert res.points[0].session_date == date(2026, 1, 6) and res.points[0].cvd == -1


def test_s41_13_duplicate_stable_keys_rejected() -> None:
    dup = [trade(10, 500, raw=1), trade(10, 510, raw=1)]
    with pytest.raises(OrderFlowInputError):
        classify_trades(dup, sessions=[SESSION])
    with pytest.raises(OrderFlowInputError):
        normalize_trades(
            [_rec(), _rec(record_offset=None, exchange_seq_id=1)],
            quantity_unit="UNITS",
            lot_size_for=lambda r: 1,
            is_synthetic=True,
        )


def test_s41_14_orders_from_another_session_date_are_ignored() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500, session_date=date(2026, 1, 5)),
        order("S1", Side.SELL, OrderActivity.ENTRY, 1_000, 500, session_date=date(2026, 1, 4)),
    ]
    assert _om([t], orders).trades[0].unknown_reason == Reason.MISSING_ORDER
    orders[1] = replace(orders[1], session_date=date(2026, 1, 5))
    assert _om([t], orders).trades[0].side == Side.BUY


# --------------------------------------------------------------------------- review R3 (S41-15..19)

DAY2 = session(date(2026, 1, 6), S_START + timedelta(days=1), S_END + timedelta(days=1))


def test_s41_15_span_rejects_cut_short_earlier_session() -> None:
    day1 = [ct(trade(10, 500, 3), Side.BUY), ct(trade(5 * 3600, 500, 4, offset=1), Side.BUY)]
    cut = build_footprint(
        ClassificationResult(tuple(day1)),
        session=SESSION,
        params=fp_params(),
        window_end=S_START + timedelta(hours=1),
    )
    fp2 = _fp([ct(trade(10, 500, 1, base=S_START + timedelta(days=1)), Side.SELL)], DAY2)
    with pytest.raises(OrderFlowInputError):
        compute_cvd([cut, fp2], span_sessions=True, anchor=S_START)
    full = _fp(day1)
    res = compute_cvd([full, fp2], span_sessions=True, anchor=S_START)
    first_d2 = next(p for p in res.points if p.session_date == date(2026, 1, 6))
    assert first_d2.cvd == 7 - 1
    # the requested (last) session may be cut short: an as-of series
    cut2 = build_footprint(
        ClassificationResult(tuple(day1)),
        session=SESSION,
        params=fp_params(),
        window_end=S_START + timedelta(hours=1),
    )
    assert compute_cvd([cut2]).points[-1].cvd == 3


def test_s41_16_anchor_rounding_past_session_end_is_rejected() -> None:
    sess = replace(SESSION, regular_end_utc=S_START + timedelta(hours=6, minutes=3))
    fp = _fp([ct(trade(10, 500), Side.BUY)], sess)
    with pytest.raises(OrderFlowInputError):
        compute_cvd([fp], anchor=S_START + timedelta(hours=6, minutes=1))


def test_s41_17_sessions_before_the_anchor_do_not_affect_status() -> None:
    gap = [(S_START + timedelta(minutes=1), None)]
    day1_gap = build_footprint(
        ClassificationResult((ct(trade(10, 500), Side.BUY),)),
        session=SESSION,
        params=fp_params(),
        gaps=gap,
    )
    day1_empty = _fp([])
    fp2 = _fp([ct(trade(10, 500, base=S_START + timedelta(days=1)), Side.SELL)], DAY2)
    anchor = S_START + timedelta(days=1)
    for day1 in (day1_gap, day1_empty):
        res = compute_cvd([day1, fp2], span_sessions=True, anchor=anchor)
        assert res.status == OFStatus.OK and res.points[0].cvd == -1
        assert Reason.GAP not in res.reasons


def test_s41_18_duplicate_order_event_keys_rejected() -> None:
    t = trade(10, 500, buy_order_id="B1", sell_order_id="S1", raw=10_000)
    orders = [
        order("B1", Side.BUY, OrderActivity.ENTRY, 10_000, 500, record_offset=7),
        order("S1", Side.SELL, OrderActivity.ENTRY, 10_000, 500, record_offset=7),
    ]
    with pytest.raises(OrderFlowInputError):
        _om([t], orders)


def test_s41_19_provenance_on_cvd_and_reproducible_footprint_parameters() -> None:
    trades = [
        ct(trade(10, 500, 6), Side.BUY, Method.INFERRED_QUOTE_RULE),
        ct(trade(11, 500, 2, offset=1), Side.UNKNOWN),
    ]
    fp = _fp(trades)
    assert fp.method_volumes == {"INFERRED_QUOTE_RULE": 6, "INFERRED_TICK_RULE": 2}
    for key in ("session_date", "tick_minor", "lot_size", "gaps", "window", "classification"):
        assert key in fp.parameters
    res = compute_cvd([fp])
    assert res.capability_tier == "L1"
    assert res.inference_methods == {
        "INFERRED_QUOTE_RULE": Decimal("0.750000"),
        "INFERRED_TICK_RULE": Decimal("0.250000"),
    }
    assert res.unknown_share == Decimal("0.250000")
    assert res.source_coverage["footprints_used"] == 1
    assert res.source_coverage["trades_used"] == 2


def test_s41_22_cvd_shares_use_one_scope_under_an_anchor() -> None:
    trades = [
        ct(trade(10, 500, 6), Side.BUY, Method.INFERRED_QUOTE_RULE),
        ct(trade(11, 500, 2, offset=1), Side.UNKNOWN),
        ct(trade(40 * 60, 500, 2, offset=2), Side.SELL, Method.INFERRED_QUOTE_RULE),
    ]
    res = compute_cvd([_fp(trades)], anchor=S_START + timedelta(minutes=30))
    assert res.inference_methods == {
        "INFERRED_QUOTE_RULE": Decimal("0.800000"),
        "INFERRED_TICK_RULE": Decimal("0.200000"),
    }
    assert sum(res.inference_methods.values()) == 1
    assert res.unknown_share == Decimal("0.200000")
    assert res.points[0].cvd == 0 and res.points[-1].cvd == -2


def test_s41_24_span_anchor_in_last_bar_of_earlier_session_rolls_to_next() -> None:
    day1 = replace(SESSION, regular_end_utc=S_START + timedelta(hours=6, minutes=3))
    fp1 = _fp([ct(trade(10, 500, 5), Side.BUY)], day1)
    fp2 = _fp([ct(trade(10, 500, 2, base=S_START + timedelta(days=1)), Side.SELL)], DAY2)
    res = compute_cvd(
        [fp1, fp2], span_sessions=True, anchor=S_START + timedelta(hours=6, minutes=1)
    )
    assert res.points[0].session_date == date(2026, 1, 6) and res.points[0].cvd == -2
    assert res.source_coverage["footprints_used"] == 1
