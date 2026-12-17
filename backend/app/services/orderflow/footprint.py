"""Footprint bars, diagonal and stacked imbalances (spec §5)."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from backend.app.domain.enums import AggressorClassification as Side
from backend.app.services.orderflow.classification import ClassificationResult, ClassifiedTrade
from backend.app.services.orderflow.grid import level_for, ratio_6dp
from backend.app.services.orderflow.models import (
    CALCULATION_VERSION,
    OFStatus,
    OrderFlowInputError,
    Reason,
    SessionSpec,
    input_hash,
    status_for,
    trade_canonical,
)

ALLOWED_BAR_MINUTES = (1, 3, 5, 15, 30, 60)


def parse_rational(value: str | int | Decimal | Fraction, name: str) -> Fraction:
    """Exact rational from a decimal string, int, Decimal or Fraction; floats are rejected."""
    if isinstance(value, (bool, float)):
        raise OrderFlowInputError(f"{name} must be given as a decimal string, not a float")
    try:
        return Fraction(Decimal(value)) if isinstance(value, str) else Fraction(value)
    except (ArithmeticError, ValueError) as exc:
        raise OrderFlowInputError(f"{name} is not a valid number") from exc


@dataclass(frozen=True, slots=True)
class FootprintParams:
    v_min_lots: int
    bar_minutes: int = 5
    ratio: Fraction = Fraction(3)
    n_stack: int = 3
    u_max: Fraction = Fraction(1, 5)

    def __post_init__(self) -> None:
        if self.bar_minutes not in ALLOWED_BAR_MINUTES:
            raise OrderFlowInputError("bar_minutes must be one of 1, 3, 5, 15, 30, 60")
        if not isinstance(self.v_min_lots, int) or self.v_min_lots < 1:
            raise OrderFlowInputError("v_min_lots must be an integer >= 1")
        if not isinstance(self.ratio, Fraction) or self.ratio < 1:
            raise OrderFlowInputError("ratio must be an exact rational >= 1")
        if self.n_stack < 2:
            raise OrderFlowInputError("n_stack must be >= 2")
        if not isinstance(self.u_max, Fraction) or not 0 <= self.u_max <= 1:
            raise OrderFlowInputError("u_max must be an exact rational in [0, 1]")

    def as_dict(self) -> dict[str, object]:
        return {
            "bar_minutes": self.bar_minutes,
            "ratio": str(self.ratio),
            "v_min_lots": self.v_min_lots,
            "n_stack": self.n_stack,
            "u_max": str(self.u_max),
        }


@dataclass(frozen=True, slots=True)
class FootprintLevel:
    k: int
    price_minor: int
    buy_volume: int
    sell_volume: int
    unknown_volume: int
    delta: int
    buy_imbalance: bool
    sell_imbalance: bool
    unknown_at_buy_test_level: int  # U(k-1), the level the buy test compares against
    unknown_at_sell_test_level: int  # U(k+1)


@dataclass(frozen=True, slots=True)
class StackedImbalance:
    direction: Side
    k_low: int
    k_high: int
    length: int


@dataclass(frozen=True, slots=True)
class FootprintBar:
    start_utc: datetime
    end_utc: datetime
    levels: tuple[FootprintLevel, ...]
    buy_volume: int
    sell_volume: int
    unknown_volume: int
    total_volume: int
    delta: int
    delta_ratio: Decimal | None
    high_minor: int | None
    low_minor: int | None
    stacks: tuple[StackedImbalance, ...]
    flags: frozenset[Reason] = frozenset()

    @property
    def is_empty(self) -> bool:
        return self.total_volume == 0


@dataclass(frozen=True, slots=True)
class FootprintResult:
    status: OFStatus
    reasons: frozenset[Reason]
    canonical_symbol: str | None
    session: SessionSpec | None
    tick_minor: int | None
    bars: tuple[FootprintBar, ...]
    capability_tier: str = "L1"
    inference_methods: dict[str, Decimal] = field(default_factory=dict)
    method_volumes: dict[str, int] = field(default_factory=dict)
    unknown_share: Decimal | None = None
    source_coverage: dict[str, int] = field(default_factory=dict)
    parameters: dict[str, object] = field(default_factory=dict)
    input_hash: str = ""
    is_synthetic: bool = True
    calculation_version: str = CALCULATION_VERSION


def _unavailable(
    reason: Reason, session: SessionSpec | None, params: FootprintParams
) -> FootprintResult:
    return FootprintResult(
        status=OFStatus.UNAVAILABLE,
        reasons=frozenset({reason}),
        canonical_symbol=None,
        session=session,
        tick_minor=None,
        bars=(),
        parameters=params.as_dict(),
    )


def _bar_windows(
    session: SessionSpec, minutes: int, start: datetime | None, end: datetime | None
) -> list[tuple[datetime, datetime]]:
    assert session.regular_start_utc is not None and session.regular_end_utc is not None
    s0, s1 = session.regular_start_utc, session.regular_end_utc
    lo = max(start, s0) if start is not None else s0
    hi = min(end, s1) if end is not None else s1
    step = timedelta(minutes=minutes)
    out: list[tuple[datetime, datetime]] = []
    b = s0
    while b < s1:
        e = min(b + step, s1)
        if b >= lo and e <= hi:
            out.append((b, e))
        b += step
    return out


def _overlaps(
    bar: tuple[datetime, datetime], gaps: Sequence[tuple[datetime, datetime | None]]
) -> bool:
    bs, be = bar
    for gs, ge in gaps:
        if ge is None:
            if bs <= gs < be:
                return True
        elif gs < be and ge > bs:
            return True
    return False


def _build_bar(
    window: tuple[datetime, datetime],
    trades: list[ClassifiedTrade],
    tick: int,
    params: FootprintParams,
    v_min_units: int,
    full_length: timedelta,
    gap: bool,
) -> tuple[FootprintBar, bool]:
    vols: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])
    off_tick = False
    high: int | None = None
    low: int | None = None
    for ct in trades:
        k, off = level_for(ct.trade.price_minor, tick)
        off_tick = off_tick or off
        idx = 0 if ct.side == Side.BUY else 1 if ct.side == Side.SELL else 2
        vols[k][idx] += ct.trade.qty_units
        p = ct.trade.price_minor
        high = p if high is None or p > high else high
        low = p if low is None or p < low else low
    rn, rd = params.ratio.numerator, params.ratio.denominator

    def a(k: int) -> int:
        return vols[k][0] if k in vols else 0

    def b(k: int) -> int:
        return vols[k][1] if k in vols else 0

    def u(k: int) -> int:
        return vols[k][2] if k in vols else 0

    levels: list[FootprintLevel] = []
    for k in sorted(vols):
        buy_imb = a(k) >= v_min_units and rd * a(k) >= rn * b(k - 1)
        sell_imb = b(k) >= v_min_units and rd * b(k) >= rn * a(k + 1)
        levels.append(
            FootprintLevel(
                k=k,
                price_minor=k * tick,
                buy_volume=a(k),
                sell_volume=b(k),
                unknown_volume=u(k),
                delta=a(k) - b(k),
                buy_imbalance=buy_imb,
                sell_imbalance=sell_imb,
                unknown_at_buy_test_level=u(k - 1),
                unknown_at_sell_test_level=u(k + 1),
            )
        )
    stacks: list[StackedImbalance] = []
    for direction in (Side.BUY, Side.SELL):
        hits = [
            lv.k
            for lv in levels
            if (lv.buy_imbalance if direction == Side.BUY else lv.sell_imbalance)
        ]
        run: list[int] = []
        candidates: list[int | None] = [*hits, None]
        for kk in candidates:
            if kk is not None and (not run or kk == run[-1] + 1):
                run.append(kk)
                continue
            if len(run) >= params.n_stack:
                stacks.append(StackedImbalance(direction, run[0], run[-1], len(run)))
            run = [kk] if kk is not None else []
    buy = sum(lv.buy_volume for lv in levels)
    sell = sum(lv.sell_volume for lv in levels)
    unk = sum(lv.unknown_volume for lv in levels)
    total = buy + sell + unk
    flags: set[Reason] = set()
    if window[1] - window[0] < full_length:
        flags.add(Reason.PARTIAL_BAR)
    if gap:
        flags.add(Reason.GAP)
    if total > 0 and unk * params.u_max.denominator > params.u_max.numerator * total:
        flags.add(Reason.HIGH_UNKNOWN_SHARE)
    bar = FootprintBar(
        start_utc=window[0],
        end_utc=window[1],
        levels=tuple(levels),
        buy_volume=buy,
        sell_volume=sell,
        unknown_volume=unk,
        total_volume=total,
        delta=buy - sell,
        delta_ratio=ratio_6dp(buy - sell, buy + sell),
        high_minor=high,
        low_minor=low,
        stacks=tuple(sorted(stacks, key=lambda s: (s.k_low, s.direction.value))),
        flags=frozenset(flags),
    )
    return bar, off_tick


def build_footprint(
    classified: ClassificationResult,
    *,
    session: SessionSpec | None,
    params: FootprintParams,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    gaps: Sequence[tuple[datetime, datetime | None]] = (),
) -> FootprintResult:
    """Footprint bars for one instrument and one session (spec §5)."""
    for name, ts in (("window_start", window_start), ("window_end", window_end)):
        if ts is not None and ts.tzinfo is None:
            raise OrderFlowInputError(f"{name} must be timezone-aware")
    symbols = {ct.trade.canonical_symbol for ct in classified.trades}
    if len(symbols) > 1:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    if session is None or not session.is_trading:
        return _unavailable(Reason.NO_SESSION, session, params)
    if session.tick_minor is None or session.tick_minor <= 0:
        return _unavailable(Reason.NO_TICK_RULE, session, params)
    if session.lot_size is None or session.lot_size <= 0:
        return _unavailable(Reason.NO_LOT_SIZE, session, params)
    tick = session.tick_minor
    windows = _bar_windows(session, params.bar_minutes, window_start, window_end)
    full = timedelta(minutes=params.bar_minutes)
    in_scope = [
        ct
        for ct in classified.trades
        if windows
        and windows[0][0] <= ct.trade.ts_utc < windows[-1][1]
        and ct.unknown_reason != Reason.AUCTION
    ]
    if not in_scope:
        return _unavailable(Reason.NO_TRADES, session, params)
    v_min_units = params.v_min_lots * session.lot_size
    bars: list[FootprintBar] = []
    reasons: set[Reason] = set(classified.flags)
    pos = 0
    ordered = sorted(in_scope, key=lambda ct: ct.trade.sort_key)
    by_time = sorted(ordered, key=lambda ct: ct.trade.ts_utc)
    for w in windows:
        bucket: list[ClassifiedTrade] = []
        while pos < len(by_time) and by_time[pos].trade.ts_utc < w[1]:
            bucket.append(by_time[pos])
            pos += 1
        bucket.sort(key=lambda ct: ct.trade.sort_key)
        bar, off = _build_bar(w, bucket, tick, params, v_min_units, full, _overlaps(w, gaps))
        if off:
            reasons.add(Reason.OFF_TICK)
        if Reason.GAP in bar.flags:
            reasons.add(Reason.GAP)
        bars.append(bar)
    total = sum(ct.trade.qty_units for ct in ordered)
    unknown = sum(ct.trade.qty_units for ct in ordered if ct.side == Side.UNKNOWN)
    if any(not ct.trade.price_exact for ct in ordered):
        reasons.add(Reason.PRICE_NOT_EXACT)
    if unknown * params.u_max.denominator > params.u_max.numerator * total:
        reasons.add(Reason.HIGH_UNKNOWN_SHARE)
    if not session.tick_verified:
        reasons.add(Reason.TICK_UNVERIFIED)
    if not session.lot_size_verified:
        reasons.add(Reason.LOT_SIZE_UNVERIFIED)
    by_method: dict[str, int] = defaultdict(int)
    for ct in ordered:
        by_method[ct.method.value] += ct.trade.qty_units
    shares = {m: ratio_6dp(v, total) or Decimal(0) for m, v in sorted(by_method.items())}
    excluded_auction = sum(1 for ct in classified.trades if ct.unknown_reason == Reason.AUCTION)
    data = [
        [
            trade_canonical(ct.trade),
            ct.side.value,
            ct.method.value,
            ct.unknown_reason.value if ct.unknown_reason else None,
        ]
        for ct in ordered
    ]
    prm = (
        params.as_dict()
        | {"classification": classified.parameters}
        | {
            "session_date": session.session_date.isoformat(),
            "tick_minor": tick,
            "lot_size": session.lot_size,
            "gaps": [[g[0], g[1]] for g in gaps],
            "window": [windows[0][0], windows[-1][1]],
        }
    )
    return FootprintResult(
        status=status_for(reasons),
        reasons=frozenset(reasons),
        canonical_symbol=next(iter(symbols)),
        session=session,
        tick_minor=tick,
        bars=tuple(bars),
        inference_methods=shares,
        method_volumes=dict(sorted(by_method.items())),
        unknown_share=ratio_6dp(unknown, total),
        source_coverage={
            "trades_input": len(classified.trades),
            "trades_used": len(ordered),
            "trades_excluded_auction": excluded_auction,
        },
        parameters=prm,  # everything the hash covers except the trade data (S41-19)
        input_hash=input_hash("footprint", prm, data),
        is_synthetic=all(ct.trade.is_synthetic for ct in ordered),
    )
