"""Sprint 4 slice 4.2: volume profile (spec §7), EXACT_TICK and INFERRED_COARSE, synthetic only."""

import random
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from uuid import uuid4

import pytest

from backend.app.domain.market_data import OHLCVRecord
from backend.app.services.orderflow import (
    CoarseBar,
    Migration,
    OFStatus,
    OrderFlowInputError,
    OrderFlowTrade,
    OrderFlowUnavailable,
    ProfileFidelity,
    ProfileParams,
    Reason,
    SessionSpec,
    build_coarse_profile,
    build_exact_profile,
    coarse_bars_from_ohlcv,
    initial_balance,
    value_area_migration,
)
from backend.app.services.orderflow.profile import (
    GAUSS_V1,
    allocate_bar,
    point_of_control,
    smooth,
    value_area,
    volume_nodes,
)

SYMBOL = "NIFTY-FUT-SYN"
S_START = datetime(2026, 1, 5, 4, 0, tzinfo=UTC)
S_END = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
SESSION = SessionSpec(date(2026, 1, 5), "REGULAR", S_START, S_END, 5, 1)
DAY2 = SessionSpec(
    date(2026, 1, 6), "REGULAR", S_START + timedelta(days=1), S_END + timedelta(days=1), 5, 1
)


def trade(
    seconds: float, price: int, qty: int = 1, *, offset: int = 0, **kw: object
) -> OrderFlowTrade:
    base = kw.pop("base", S_START)
    assert isinstance(base, datetime)
    return OrderFlowTrade(
        canonical_symbol=str(kw.pop("symbol", SYMBOL)),
        ts_utc=base + timedelta(seconds=seconds),
        raw_time=int((base - S_START).total_seconds() * 1000 + seconds * 1000),
        stream_id="trades",
        record_offset=offset,
        price_minor=price,
        qty_units=qty,
        **kw,  # type: ignore[arg-type]
    )


def profile_trades(volumes: dict[int, int], tick: int = 5) -> list[OrderFlowTrade]:
    return [trade(10, k * tick, v, offset=i) for i, (k, v) in enumerate(volumes.items()) if v]


# --------------------------------------------------------------------------- GAUSS_V1


def test_gauss_v1_table_is_pinned() -> None:
    assert set(GAUSS_V1) == set(range(1, 11))
    with localcontext() as ctx:
        ctx.prec = 50
        for sigma, row in GAUSS_V1.items():
            assert len(row) == 3 * sigma + 1
            for j, w in enumerate(row):
                exact = Decimal(10**6) * (Decimal(-(j * j)) / Decimal(2 * sigma * sigma)).exp()
                assert w == int(exact.quantize(Decimal(1), rounding="ROUND_HALF_EVEN")), (sigma, j)


# --------------------------------------------------------------------------- POC and value area

VA_EXAMPLE = dict(zip(range(1, 11), (5, 10, 20, 40, 60, 55, 30, 15, 10, 5), strict=True))


def test_value_area_worked_example() -> None:
    poc, lo, hi, acc, target = value_area(VA_EXAMPLE, 1, 10, Fraction(7, 10))
    assert (poc, lo, hi, acc, target) == (5, 3, 7, 205, 175)
    res = build_exact_profile(profile_trades(VA_EXAMPLE), sessions=[SESSION])
    assert res.status == OFStatus.OK and res.profile_fidelity == ProfileFidelity.EXACT_TICK
    va = res.value_area
    assert va is not None
    assert (va.poc_minor, va.val_minor, va.vah_minor) == (25, 15, 35)
    assert res.total_volume == 250 and len(res.levels) == 10


def test_poc_ties() -> None:
    # two maxima, the one nearer the midpoint (4.5) wins
    assert point_of_control({0: 9, 4: 9, 9: 1}, 0, 9) == 4
    # equally near the midpoint: the lower level
    assert point_of_control({3: 9, 6: 9, 0: 1, 9: 1}, 0, 9) == 3


def test_value_area_pair_tie_extends_both_sides() -> None:
    v = {1: 5, 2: 5, 3: 50, 4: 5, 5: 5}
    assert value_area(v, 1, 5, Fraction(9, 10)) == (3, 1, 5, 70, 63)


@pytest.mark.parametrize(
    ("volumes", "expected"),
    [({7: 4}, (7, 7, 7, 4, 3)), ({7: 4, 8: 10}, (8, 8, 8, 10, 10))],
)
def test_value_area_one_and_two_levels(
    volumes: dict[int, int], expected: tuple[int, int, int, int, int]
) -> None:
    lo, hi = min(volumes), max(volumes)
    assert value_area(volumes, lo, hi, Fraction(7, 10)) == expected


def test_profile_includes_zero_volume_levels() -> None:
    res = build_exact_profile(profile_trades({100: 3, 104: 2}), sessions=[SESSION])
    assert [lv.volume for lv in res.levels] == [3, 0, 0, 0, 2]
    assert res.levels[0].price_minor == 500


# --------------------------------------------------------------------------- HVN / LVN

HVN_EXAMPLE = [0, 10, 40, 80, 40, 10, 0, 10, 60, 90, 30, 0]


def test_hvn_lvn_worked_example() -> None:
    sm = smooth(HVN_EXAMPLE, 1)
    assert sm[6] == Fraction(551053, 50119)
    hvn, lvn = volume_nodes(HVN_EXAMPLE, 1, Fraction(1, 10))
    assert [i for i, _, _ in hvn] == [3, 9]
    assert [i for i, _, _ in lvn] == [6]
    proms = {i: p for i, _, p in hvn + lvn}
    assert proms[3] == Fraction(10367653, 250595)  # 41.3721...
    assert proms[9] == Fraction(44995279692574, 874678780395)  # 51.4421...
    assert proms[6] == proms[3]
    # Through the profile: the traded range is levels 101..110 (zero-volume ends are not traded),
    # and the nodes are those of volume_nodes on exactly that range.
    trades = profile_trades(dict(zip(range(100, 112), HVN_EXAMPLE, strict=True)))
    res = build_exact_profile(trades, sessions=[SESSION], params=ProfileParams.parse(sigma=1))
    assert [lv.price_minor for lv in res.levels][0] == 505
    h2, l2 = volume_nodes([lv.volume for lv in res.levels], 1, Fraction(1, 10))
    assert [n.price_minor for n in res.hvn] == [505 + 5 * i for i, _, _ in h2]
    assert [n.price_minor for n in res.lvn] == [505 + 5 * i for i, _, _ in l2]
    assert res.hvn  # the example's peaks survive
    assert res.nodes_status == OFStatus.OK


def test_hvn_lvn_deterministic_and_permutation_invariant() -> None:
    rng = random.Random(7)
    vols = {k: rng.randint(0, 50) for k in range(200, 240)}
    trades = profile_trades(vols)
    a = build_exact_profile(trades, sessions=[SESSION])
    shuffled = trades[:]
    rng.shuffle(shuffled)
    b = build_exact_profile(shuffled, sessions=[SESSION])
    assert a == b and a.input_hash == b.input_hash


def test_thin_profile_nodes_unavailable() -> None:
    res = build_exact_profile(profile_trades({k: k for k in range(100, 109)}), sessions=[SESSION])
    assert res.status == OFStatus.OK and res.value_area is not None
    assert res.nodes_status == OFStatus.UNAVAILABLE
    assert res.nodes_reasons == {Reason.THIN_PROFILE} and res.hvn == () and res.lvn == ()


def test_plateau_peak_reports_lowest_level_and_edges() -> None:
    hvn, lvn = volume_nodes([50, 50, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], 1, Fraction(1, 10))
    assert [i for i, _, _ in hvn] == [0]  # an endpoint can be an HVN
    _, lvn2 = volume_nodes([0] + [50] * 10 + [0], 1, Fraction(1, 10))
    assert all(0 < i < 11 for i, _, _ in lvn2)  # endpoints are never LVNs


# --------------------------------------------------------------------------- grid and scope


def test_mixed_tick_scope_uses_lcm_floor_bins() -> None:
    day2 = replace(DAY2, tick_minor=10)
    trades = [
        trade(10, 505, 3),
        trade(10, 515, 2, offset=1, base=S_START + timedelta(days=1)),
    ]
    res = build_exact_profile(trades, sessions=[SESSION, day2])
    assert res.grid_minor == 10
    assert res.status == OFStatus.DEGRADED and Reason.TICK_SIZE_CHANGED in res.reasons
    assert Reason.OFF_TICK in res.reasons  # 515 is off the 10-paise tick of day 2
    assert [(lv.price_minor, lv.volume) for lv in res.levels] == [(500, 3), (510, 2)]
    assert res.nodes_status == OFStatus.UNAVAILABLE and res.nodes_reasons == {Reason.MIXED_TICK}


def test_off_tick_single_tick_rounds_half_even() -> None:
    res = build_exact_profile([trade(10, 502, 1), trade(11, 500, 1, offset=1)], sessions=[SESSION])
    assert Reason.OFF_TICK in res.reasons and res.status == OFStatus.DEGRADED
    assert [(lv.price_minor, lv.volume) for lv in res.levels] == [(500, 2)]


def test_scope_excludes_auction_outside_session_and_range() -> None:
    trades = [
        trade(10, 500, 1),
        trade(11, 505, 7, offset=1, record_indicator="PO"),
        trade(-60, 510, 9, offset=2),
        trade(4000, 515, 2, offset=3),
    ]
    res = build_exact_profile(trades, sessions=[SESSION])
    assert res.total_volume == 3 and res.source_coverage["trades_excluded"] == 2
    res = build_exact_profile(trades, sessions=[SESSION], range_end=S_START + timedelta(hours=1))
    assert res.total_volume == 1


@pytest.mark.parametrize(
    ("sessions", "reason"),
    [
        ([], Reason.NO_SESSION),
        ([replace(SESSION, session_type="HOLIDAY")], Reason.NO_SESSION),
        ([replace(SESSION, tick_minor=None)], Reason.NO_TICK_RULE),
    ],
)
def test_profile_unavailable(sessions: list[SessionSpec], reason: Reason) -> None:
    res = build_exact_profile([trade(10, 500)], sessions=sessions)
    assert res.status == OFStatus.UNAVAILABLE and res.reasons == {reason} and res.levels == ()


def test_profile_no_trades_and_input_errors() -> None:
    assert build_exact_profile([], sessions=[SESSION]).reasons == {Reason.NO_TRADES}
    with pytest.raises(OrderFlowInputError):
        build_exact_profile(
            [trade(1, 500), trade(2, 500, offset=1, symbol="OTHER-SYN")], sessions=[SESSION]
        )
    with pytest.raises(OrderFlowInputError):
        build_exact_profile([trade(1, 500)], sessions=[SESSION], as_of=datetime(2026, 1, 5, 5, 0))  # noqa: DTZ001
    with pytest.raises(OrderFlowInputError):
        build_exact_profile([trade(1, 500), trade(1, 505)], sessions=[SESSION])  # duplicate key


@pytest.mark.parametrize(
    "kw", [{"alpha": "0.4"}, {"alpha": "0.96"}, {"sigma": 0}, {"sigma": 11}, {"rho": "0"}]
)
def test_profile_params_validation(kw: dict[str, object]) -> None:
    with pytest.raises(OrderFlowInputError):
        ProfileParams.parse(**kw)  # type: ignore[arg-type]
    with pytest.raises(OrderFlowInputError):
        ProfileParams(alpha=0.7)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- properties


@pytest.mark.parametrize("seed", range(6))
def test_developing_profile_has_no_lookahead(seed: int) -> None:
    rng = random.Random(seed)
    trades = [
        trade(
            rng.uniform(0, 6 * 3600 - 1), 5 * rng.randint(4400, 4430), rng.randint(1, 20), offset=i
        )
        for i in range(300)
    ]
    for _ in range(5):
        as_of = S_START + timedelta(seconds=rng.uniform(60, 6 * 3600))
        dev = build_exact_profile(trades, sessions=[SESSION], as_of=as_of)
        past = [t for t in trades if t.ts_utc < as_of]
        # future trades changed arbitrarily must not change the developing result
        future = [replace(t, qty_units=t.qty_units + 7) for t in trades if t.ts_utc >= as_of]
        dev2 = build_exact_profile(past + future, sessions=[SESSION], as_of=as_of)
        assert dev.developing and dev.levels == dev2.levels and dev.value_area == dev2.value_area
        assert dev.input_hash == dev2.input_hash
        assert dev.total_volume == sum(t.qty_units for t in past)


@pytest.mark.parametrize("seed", range(4))
def test_profile_volume_equals_trade_volume(seed: int) -> None:
    rng = random.Random(100 + seed)
    trades = [
        trade(
            rng.uniform(0, 6 * 3600 - 1), 5 * rng.randint(4400, 4500), rng.randint(1, 9), offset=i
        )
        for i in range(500)
    ]
    res = build_exact_profile(trades, sessions=[SESSION])
    assert (
        sum(lv.volume for lv in res.levels) == res.total_volume == sum(t.qty_units for t in trades)
    )
    va = res.value_area
    assert (
        va is not None and va.volume >= va.target and va.val_minor <= va.poc_minor <= (va.vah_minor)
    )


# --------------------------------------------------------------------------- coarse profile


def bar(minute: int, o: int, h: int, low: int, c: int, v: int, **kw: object) -> CoarseBar:
    return CoarseBar(
        SYMBOL,
        S_START + timedelta(minutes=minute),
        timedelta(minutes=5),
        o,
        h,
        low,
        c,
        v,
        **kw,  # type: ignore[arg-type]
    )


def test_coarse_allocation_exact_with_remainder_nearest_mid() -> None:
    alloc, snapped = allocate_bar(bar(0, 505, 520, 500, 515, 12), 5)
    assert snapped is False
    # 5 levels (500..520): 2 each, remainder 2 to the levels nearest (505+515)/2 = 510:
    # level 102, then 101 and 103 tie and the lower wins
    assert alloc == {100: 2, 101: 3, 102: 3, 103: 2, 104: 2}
    alloc, _ = allocate_bar(bar(0, 505, 520, 500, 515, 14), 5)
    # remainder 4: levels 102, 101, 103, then 100 (ties with 104, lower wins)
    assert alloc == {100: 3, 101: 3, 102: 3, 103: 3, 104: 2} and sum(alloc.values()) == 14


def test_coarse_snapping_and_profile() -> None:
    alloc, snapped = allocate_bar(bar(0, 503, 512, 501, 507, 9), 5)
    assert snapped is True and set(alloc) == {100, 101, 102} and sum(alloc.values()) == 9
    bars = [
        bar(0, 505, 520, 500, 515, 12),
        bar(5, 505, 510, 505, 510, 0),
        bar(10, 503, 512, 501, 507, 9),
    ]
    res = build_coarse_profile(bars, sessions=[SESSION])
    assert res.profile_fidelity == ProfileFidelity.INFERRED_COARSE
    assert res.total_volume == 21 and Reason.BAR_SNAPPED in res.reasons
    assert res.status == OFStatus.OK


def test_coarse_zero_volume_bar_does_not_extend_range() -> None:
    res = build_coarse_profile(
        [bar(0, 500, 505, 500, 505, 4), bar(5, 600, 700, 600, 700, 0)], sessions=[SESSION]
    )
    assert [lv.price_minor for lv in res.levels] == [500, 505]


def test_coarse_straddling_bars_excluded_and_developing() -> None:
    bars = [
        bar(-3, 500, 505, 500, 505, 4),
        bar(0, 500, 505, 500, 505, 6),
        bar(5, 500, 505, 500, 505, 8),
    ]
    res = build_coarse_profile(bars, sessions=[SESSION])
    assert res.total_volume == 14 and Reason.STRADDLING_BAR_EXCLUDED in res.reasons
    assert res.source_coverage["bars_straddling_excluded"] == 1
    dev = build_coarse_profile(bars, sessions=[SESSION], as_of=S_START + timedelta(minutes=7))
    assert dev.developing and dev.total_volume == 6  # the 05:00 bar ends after as_of


def test_coarse_nodes_flagged_coarse() -> None:
    bars = [
        bar(5 * i, 500 + 5 * i, 500 + 5 * i, 500 + 5 * i, 500 + 5 * i, v)
        for i, v in enumerate(HVN_EXAMPLE)
        if v
    ]
    res = build_coarse_profile(bars, sessions=[SESSION], params=ProfileParams.parse(sigma=1))
    assert Reason.COARSE in res.nodes_reasons and res.nodes_status == OFStatus.OK
    assert [n.price_minor for n in res.hvn] == [515, 545]


def _ohlcv(**kw: object) -> OHLCVRecord:
    base: dict[str, object] = {
        "instrument_id": uuid4(),
        "canonical_symbol": SYMBOL,
        "timeframe": "5m",
        "ts_exchange_utc": S_START,
        "open": Decimal("22100.05"),
        "high": Decimal("22101.00"),
        "low": Decimal("22099.95"),
        "close": Decimal("22100.50"),
        "volume": 3,
        "source_id": uuid4(),
    }
    base.update(kw)
    return OHLCVRecord(**base)  # type: ignore[arg-type]


def test_coarse_bars_from_ohlcv() -> None:
    bars = coarse_bars_from_ohlcv(
        [_ohlcv()],
        label_is_start=True,
        quantity_unit="LOTS",
        lot_size_for=lambda r: 75,
        is_synthetic=True,
    )
    b = bars[0]
    assert (b.open_minor, b.high_minor, b.low_minor, b.close_minor) == (
        2210005,
        2210100,
        2209995,
        2210050,
    )
    assert b.volume_units == 225 and b.interval == timedelta(minutes=5)
    for kw, code in (
        ({"label_is_start": None}, "BAR_LABEL_UNKNOWN"),
        ({"quantity_unit": None}, "QTY_UNIT_UNKNOWN"),
        ({"quantity_unit": "LOTS", "lot_size_for": lambda r: None}, "NO_LOT_SIZE"),
    ):
        args: dict[str, object] = {
            "label_is_start": True,
            "quantity_unit": "UNITS",
            "lot_size_for": lambda r: 1,
            "is_synthetic": True,
        }
        args.update(kw)
        with pytest.raises(OrderFlowUnavailable, match=code):
            coarse_bars_from_ohlcv([_ohlcv()], **args)  # type: ignore[arg-type]
    inexact = coarse_bars_from_ohlcv(
        [_ohlcv(open=Decimal("22100.055"), high=Decimal("22101"))],
        label_is_start=True,
        quantity_unit="UNITS",
        lot_size_for=lambda r: 1,
        is_synthetic=True,
    )
    assert inexact[0].price_exact is False and inexact[0].open_minor == 2210006
    res = build_coarse_profile(inexact, sessions=[SESSION])
    assert Reason.PRICE_NOT_EXACT in res.reasons and res.status == OFStatus.DEGRADED


def test_coarse_bar_validation() -> None:
    with pytest.raises(OrderFlowInputError):
        bar(0, 505, 504, 500, 503, 1)  # high below open
    with pytest.raises(OrderFlowInputError):
        bar(0, 505, 510, 506, 507, 1)  # low above open
    with pytest.raises(OrderFlowInputError):
        build_coarse_profile(
            [bar(0, 500, 505, 500, 505, 1), bar(0, 500, 505, 500, 505, 2)], sessions=[SESSION]
        )


# --------------------------------------------------------------------------- IB and migration


def test_initial_balance() -> None:
    trades = [
        trade(10, 500),
        trade(1800, 530, offset=1),
        trade(3599, 490, offset=2),
        trade(3600, 600, offset=3),
        trade(5, 999, offset=4, record_indicator="PO"),
    ]
    ib = initial_balance(trades, session=SESSION)
    assert (ib.high_minor, ib.low_minor, ib.developing) == (530, 490, False)
    dev = initial_balance(trades, session=SESSION, as_of=S_START + timedelta(minutes=40))
    assert (dev.high_minor, dev.low_minor, dev.developing) == (530, 500, True)
    short = replace(SESSION, regular_end_utc=S_START + timedelta(minutes=45))
    ib = initial_balance(trades, session=short)
    assert Reason.SHORT_SESSION in ib.reasons and ib.end_utc == short.regular_end_utc
    assert initial_balance(trades, session=None).status == OFStatus.UNAVAILABLE
    with pytest.raises(OrderFlowInputError):
        initial_balance(trades, session=SESSION, ib_minutes=10)


def test_value_area_migration() -> None:
    def prof(center: int) -> object:
        vols = {center - 1: 10, center: 30, center + 1: 10}
        return build_exact_profile(profile_trades(vols), sessions=[SESSION])

    p100, p101, p110, p90 = prof(100), prof(101), prof(110), prof(90)
    assert value_area_migration(p100, p110) == (Migration.HIGHER, 50)  # type: ignore[arg-type]
    assert value_area_migration(p100, p90) == (Migration.LOWER, -50)  # type: ignore[arg-type]
    assert value_area_migration(p100, p101) == (Migration.OVERLAPPING, 5)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- review R1 (S42-xx)


def test_s42_01_future_sessions_do_not_affect_scope() -> None:
    day2 = replace(DAY2, tick_minor=10, tick_verified=False, lot_size=2)
    trades = [trade(10, 500, 5), trade(20, 505, 1, offset=1)]
    alone = build_exact_profile(trades, sessions=[SESSION], as_of=S_START + timedelta(minutes=5))
    both = build_exact_profile(
        trades, sessions=[SESSION, day2], as_of=S_START + timedelta(minutes=5)
    )
    assert both.grid_minor == 5 and both.status == OFStatus.OK and both.reasons == frozenset()
    assert both.levels == alone.levels and both.input_hash == alone.input_hash
    clipped = build_exact_profile(trades, sessions=[SESSION, day2], range_end=S_END)
    assert clipped.grid_minor == 5 and clipped.reasons == frozenset()
    coarse = build_coarse_profile(
        [CoarseBar(SYMBOL, S_START, timedelta(minutes=5), 500, 505, 500, 505, 4)],
        sessions=[SESSION, day2],
        as_of=S_START + timedelta(minutes=10),
    )
    assert coarse.grid_minor == 5 and coarse.reasons == frozenset()


def test_s42_02_coarse_capability_tier_is_ohlcv() -> None:
    res = build_coarse_profile(
        [CoarseBar(SYMBOL, S_START, timedelta(minutes=5), 500, 505, 500, 505, 4)],
        sessions=[SESSION],
    )
    assert res.capability_tier == "OHLCV"
    assert build_coarse_profile([], sessions=[SESSION]).capability_tier == "OHLCV"
    assert build_exact_profile([trade(10, 500)], sessions=[SESSION]).capability_tier == "L1"
    assert res.calculation_version == "orderflow-profile-4.2.0"


def test_s42_03_hash_covers_session_reference_data() -> None:
    t = [trade(10, 515, 1)]
    a = build_exact_profile(t, sessions=[replace(SESSION, tick_minor=10)])
    b = build_exact_profile(t, sessions=[replace(SESSION, tick_minor=5)])
    assert a.input_hash != b.input_hash
    assert "sessions" in a.parameters and a.parameters["grid_minor"] == 10


def test_s42_04_float_sigma_rejected() -> None:
    with pytest.raises(OrderFlowInputError):
        ProfileParams(sigma=2.0)  # type: ignore[arg-type]
    for alpha, sigma in (("0.5", 1), ("0.95", 10)):
        assert ProfileParams.parse(alpha=alpha, sigma=sigma).sigma == sigma


def test_s42_06_initial_balance_excludes_po_and_has_provenance() -> None:
    trades = [
        trade(10, 500),
        trade(20, 505, offset=1, record_indicator="PO", price_exact=False),
    ]
    ib = initial_balance(trades, session=SESSION)
    assert ib.status == OFStatus.OK and ib.reasons == frozenset()
    assert ib.canonical_symbol == SYMBOL and len(ib.input_hash) == 64
    assert ib.parameters["ib_minutes"] == 60 and ib.source_coverage["trades_used"] == 1
    for minutes in (15, 120):
        assert initial_balance(trades, session=SESSION, ib_minutes=minutes).high_minor == 500


def test_s42_07_unavailable_keeps_provenance() -> None:
    day = CoarseBar(SYMBOL, S_START, timedelta(days=1), 500, 505, 500, 505, 4, is_synthetic=False)
    res = build_coarse_profile([day], sessions=[SESSION])
    assert res.status == OFStatus.UNAVAILABLE
    assert {Reason.NO_TRADES, Reason.STRADDLING_BAR_EXCLUDED} <= res.reasons
    assert res.source_coverage["bars_straddling_excluded"] == 1
    assert len(res.input_hash) == 64 and res.is_synthetic is False
    ex = build_exact_profile([trade(-60, 500)], sessions=[SESSION])
    assert ex.reasons == {Reason.NO_TRADES} and ex.source_coverage["trades_excluded"] == 1


def test_s42_10_value_area_exhausted_side_and_partial_pair() -> None:
    assert value_area({1: 1, 2: 50, 3: 1, 4: 1, 5: 30}, 1, 5, Fraction(19, 20)) == (2, 2, 5, 82, 79)
    assert value_area({1: 10, 2: 100, 3: 1}, 1, 3, Fraction(19, 20))[1] == 1


def test_s42_10_reference_data_flags() -> None:
    day2 = replace(DAY2, lot_size=2, lot_size_verified=False, tick_verified=False)
    trades = [trade(10, 500), trade(10, 500, offset=1, base=S_START + timedelta(days=1))]
    res = build_exact_profile(trades, sessions=[SESSION, day2])
    assert {Reason.LOT_SIZE_CHANGED, Reason.LOT_SIZE_UNVERIFIED, Reason.TICK_UNVERIFIED} <= (
        res.reasons
    )
    assert res.status == OFStatus.OK
    inexact = build_exact_profile([trade(10, 500, price_exact=False)], sessions=[SESSION])
    assert inexact.status == OFStatus.DEGRADED and Reason.PRICE_NOT_EXACT in inexact.reasons


@pytest.mark.parametrize("shift", [1, 13, -7])
def test_s42_10_shift_by_whole_ticks_shifts_profile(shift: int) -> None:
    rng = random.Random(shift)
    vols = {k: rng.randint(0, 40) for k in range(300, 330)}
    a = build_exact_profile(profile_trades(vols), sessions=[SESSION])
    b = build_exact_profile(
        profile_trades({k + shift: v for k, v in vols.items()}), sessions=[SESSION]
    )
    d = 5 * shift
    assert [lv.volume for lv in a.levels] == [lv.volume for lv in b.levels]
    assert a.value_area is not None and b.value_area is not None
    assert b.value_area.poc_minor - a.value_area.poc_minor == d
    assert [n.price_minor + d for n in a.hvn] == [n.price_minor for n in b.hvn]
    assert [n.price_minor + d for n in a.lvn] == [n.price_minor for n in b.lvn]


@pytest.mark.parametrize("seed", range(4))
def test_s42_10_coarse_sum_and_permutation_properties(seed: int) -> None:
    rng = random.Random(seed)
    bars = []
    for i in range(60):
        low = 5 * rng.randint(100, 120) + rng.choice([0, 0, 2])
        high = low + rng.randint(0, 40)
        o, c = rng.randint(low, high), rng.randint(low, high)
        bars.append(
            CoarseBar(
                SYMBOL,
                S_START + timedelta(minutes=5 * i),
                timedelta(minutes=5),
                o,
                high,
                low,
                c,
                rng.randint(0, 99),
            )
        )
    a = build_coarse_profile(bars, sessions=[SESSION])
    assert a.total_volume == sum(b.volume_units for b in bars)
    shuffled = bars[:]
    rng.shuffle(shuffled)
    assert build_coarse_profile(shuffled, sessions=[SESSION]) == a
    as_of = S_START + timedelta(minutes=5 * rng.randint(1, 59) + 2)
    dev = build_coarse_profile(bars, sessions=[SESSION], as_of=as_of)
    assert dev.total_volume == sum(b.volume_units for b in bars if b.end_utc <= as_of)


def test_s42_value_area_on_mixed_tick_grid_and_hash_version() -> None:
    day2 = replace(DAY2, tick_minor=10)
    trades = [trade(10, 500, 10), trade(11, 505, 40, offset=1), trade(12, 515, 5, offset=2)]
    trades.append(trade(10, 520, 30, offset=3, base=S_START + timedelta(days=1)))
    res = build_exact_profile(trades, sessions=[SESSION, day2])
    # lcm grid 10, floor bins: 500 and 505 → 500 (50); 515 → 510 (5); 520 → 520 (30)
    assert [(lv.price_minor, lv.volume) for lv in res.levels] == [(500, 50), (510, 5), (520, 30)]
    va = res.value_area
    assert va is not None and (va.poc_minor, va.val_minor, va.vah_minor) == (500, 500, 520)
    from backend.app.services.orderflow.models import input_hash

    assert res.input_hash != input_hash("profile:EXACT_TICK", res.parameters, [])
