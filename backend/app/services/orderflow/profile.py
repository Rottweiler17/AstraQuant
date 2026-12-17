"""Volume profile (spec §7): EXACT_TICK from trade prints and INFERRED_COARSE from OHLCV bars.

Pure functions on exact integers and rationals. Point of control, value area (two-level
expansion), HVN/LVN on the integer GAUSS_V1 kernel, initial balance and value-area migration.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from backend.app.domain.market_data import OHLCVRecord
from backend.app.services.orderflow.footprint import parse_rational
from backend.app.services.orderflow.grid import level_for, ratio_6dp, to_minor_units
from backend.app.services.orderflow.models import (
    OFStatus,
    OrderFlowInputError,
    OrderFlowTrade,
    OrderFlowUnavailable,
    Reason,
    SessionSpec,
    input_hash,
    status_for,
    trade_canonical,
)

# GAUSS_V1 (spec §7.4): w_j = round_half_even(1e6 * exp(-j^2 / (2 sigma^2))) for |j| <= 3 sigma,
# computed once with 50-digit decimal arithmetic. Runtime never calls exp(). Pinned by a test.
GAUSS_V1: dict[int, tuple[int, ...]] = {
    1: (1000000, 606531, 135335, 11109),
    2: (1000000, 882497, 606531, 324652, 135335, 43937, 11109),
    3: (1000000, 945959, 800737, 606531, 411112, 249352, 135335, 65729, 28566, 11109),
    4: (
        1000000, 969233, 882497, 754840, 606531, 457833, 324652, 216265, 135335, 79560,
        43937, 22794, 11109,
    ),
    5: (
        1000000, 980199, 923116, 835270, 726149, 606531, 486752, 375311, 278037, 197899,
        135335, 88922, 56135, 34047, 19841, 11109,
    ),
    6: (
        1000000, 986207, 945959, 882497, 800737, 706648, 606531, 506336, 411112, 324652,
        249352, 186270, 135335, 95634, 65729, 43937, 28566, 18063, 11109,
    ),
    7: (
        1000000, 989848, 960005, 912254, 849366, 774837, 692569, 606531, 520450, 437565,
        360448, 290924, 230066, 178264, 135335, 100669, 73370, 52393, 36658, 25130, 16880,
        11109,
    ),
    8: (
        1000000, 992218, 969233, 932102, 882497, 822578, 754840, 681941, 606531, 531096,
        457833, 388558, 324652, 267052, 216265, 172422, 135335, 104579, 79560, 59587, 43937,
        31895, 22794, 16038, 11109,
    ),
    9: (
        1000000, 993846, 975611, 945959, 905955, 856997, 800737, 738991, 673638, 606531,
        539408, 473827, 411112, 352322, 298234, 249352, 205924, 167973, 135335, 107701, 84658,
        65729, 50406, 38180, 28566, 21110, 15408, 11109,
    ),
    10: (
        1000000, 995012, 980199, 955997, 923116, 882497, 835270, 782705, 726149, 666977,
        606531, 546074, 486752, 429557, 375311, 324652, 278037, 235746, 197899, 164474,
        135335, 110251, 88922, 71005, 56135, 43937, 34047, 26121, 19841, 14921, 11109,
    ),
}  # fmt: skip

PROFILE_CALCULATION_VERSION = "orderflow-profile-4.2.0"
MIN_HVN_LEVELS = 10
_P70 = Fraction(7, 10)
_P30 = Fraction(3, 10)
_TIMEFRAMES = {
    "1s": timedelta(seconds=1),
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
}


class ProfileFidelity(StrEnum):
    EXACT_TICK = "EXACT_TICK"
    INFERRED_COARSE = "INFERRED_COARSE"


class Migration(StrEnum):
    HIGHER = "HIGHER"
    LOWER = "LOWER"
    OVERLAPPING = "OVERLAPPING"


@dataclass(frozen=True, slots=True)
class ProfileParams:
    alpha: Fraction = Fraction(7, 10)
    sigma: int = 2
    rho: Fraction = Fraction(1, 10)

    def __post_init__(self) -> None:
        if not isinstance(self.alpha, Fraction) or not Fraction(1, 2) <= self.alpha <= Fraction(
            19, 20
        ):
            raise OrderFlowInputError("alpha must be an exact rational in [0.5, 0.95]")
        if type(self.sigma) is not int or self.sigma not in GAUSS_V1:
            raise OrderFlowInputError("sigma must be a whole number of ticks from 1 to 10")
        if not isinstance(self.rho, Fraction) or not 0 < self.rho <= 1:
            raise OrderFlowInputError("rho must be an exact rational in (0, 1]")

    @classmethod
    def parse(cls, alpha: str = "0.70", sigma: int = 2, rho: str = "0.10") -> "ProfileParams":
        return cls(parse_rational(alpha, "alpha"), sigma, parse_rational(rho, "rho"))

    def as_dict(self) -> dict[str, object]:
        return {"alpha": str(self.alpha), "sigma": self.sigma, "rho": str(self.rho)}


@dataclass(frozen=True, slots=True)
class ProfileLevel:
    k: int
    price_minor: int  # lower bin edge on the grid
    volume: int


@dataclass(frozen=True, slots=True)
class ValueArea:
    poc_minor: int
    vah_minor: int
    val_minor: int
    volume: int
    target: int


@dataclass(frozen=True, slots=True)
class VolumeNode:
    price_minor: int
    smoothed_volume: Decimal  # 6 dp, half-even
    prominence: Decimal  # 6 dp, half-even


@dataclass(frozen=True, slots=True)
class ProfileResult:
    status: OFStatus
    reasons: frozenset[Reason]
    profile_fidelity: ProfileFidelity
    canonical_symbol: str | None
    grid_minor: int | None
    levels: tuple[ProfileLevel, ...]
    total_volume: int
    value_area: ValueArea | None
    hvn: tuple[VolumeNode, ...]
    lvn: tuple[VolumeNode, ...]
    nodes_status: OFStatus
    nodes_reasons: frozenset[Reason]
    developing: bool = False
    capability_tier: str = "L1"  # "OHLCV" for INFERRED_COARSE (spec §2)
    # The profile ignores trade side, so no aggressor method contributes to it.
    inference_methods: dict[str, Decimal] = field(default_factory=dict)
    unknown_share: Decimal | None = None
    source_coverage: dict[str, int] = field(default_factory=dict)
    parameters: dict[str, object] = field(default_factory=dict)
    input_hash: str = ""
    is_synthetic: bool = True
    calculation_version: str = PROFILE_CALCULATION_VERSION


@dataclass(frozen=True, slots=True)
class InitialBalance:
    status: OFStatus
    reasons: frozenset[Reason]
    high_minor: int | None
    low_minor: int | None
    start_utc: datetime | None
    end_utc: datetime | None
    developing: bool
    canonical_symbol: str | None = None
    capability_tier: str = "L1"
    source_coverage: dict[str, int] = field(default_factory=dict)
    parameters: dict[str, object] = field(default_factory=dict)
    input_hash: str = ""
    is_synthetic: bool = True
    calculation_version: str = PROFILE_CALCULATION_VERSION


@dataclass(frozen=True, slots=True)
class CoarseBar:
    """One OHLCV bar in engine units; ``start_utc`` is the bar start (spec §7.6)."""

    canonical_symbol: str
    start_utc: datetime
    interval: timedelta
    open_minor: int
    high_minor: int
    low_minor: int
    close_minor: int
    volume_units: int
    is_synthetic: bool = True
    price_exact: bool = True  # False when a source price was not a whole number of paise

    def __post_init__(self) -> None:
        if self.start_utc.tzinfo is None:
            raise OrderFlowInputError("bar timestamps must be timezone-aware")
        if self.interval <= timedelta(0) or self.volume_units < 0:
            raise OrderFlowInputError("bar interval must be positive and volume non-negative")
        if not 0 < self.low_minor <= min(self.open_minor, self.close_minor):
            raise OrderFlowInputError("bar low must be positive and at most open and close")
        if self.high_minor < max(self.open_minor, self.close_minor):
            raise OrderFlowInputError("bar high must be at least open and close")

    @property
    def end_utc(self) -> datetime:
        return self.start_utc + self.interval


# --------------------------------------------------------------------------- helpers


def _dec6(value: Fraction) -> Decimal:
    out = ratio_6dp(value.numerator, value.denominator)
    assert out is not None
    return out


def _check_aware(**values: datetime | None) -> None:
    for name, ts in values.items():
        if ts is not None and ts.tzinfo is None:
            raise OrderFlowInputError(f"{name} must be timezone-aware")


def _scope_grid(
    sessions: Sequence[SessionSpec], lo: datetime | None, hi: datetime | None
) -> tuple[int | None, set[Reason], list[SessionSpec], Reason | None]:
    """Trading sessions in the effective scope, the profile grid (lcm of ticks) and flags.

    Only sessions overlapping ``[lo, hi)`` count (spec §4.3 "in the scope"; §10a: a later
    session never affects a developing result, S42-01).
    """
    trading = [
        s
        for s in sessions
        if s.is_trading
        and (hi is None or s.regular_start_utc is None or s.regular_start_utc < hi)
        and (lo is None or s.regular_end_utc is None or s.regular_end_utc > lo)
    ]
    if not trading:
        return None, set(), [], Reason.NO_SESSION
    ticks = {s.tick_minor for s in trading}
    if None in ticks or any(t is not None and t <= 0 for t in ticks):
        return None, set(), trading, Reason.NO_TICK_RULE
    int_ticks = sorted(t for t in ticks if t is not None)
    grid = math.lcm(*int_ticks)
    flags: set[Reason] = set()
    if len(int_ticks) > 1:
        flags.add(Reason.TICK_SIZE_CHANGED)
    if any(not s.tick_verified for s in trading):
        flags.add(Reason.TICK_UNVERIFIED)
    if any(not s.lot_size_verified for s in trading):
        flags.add(Reason.LOT_SIZE_UNVERIFIED)
    if len({s.lot_size for s in trading}) > 1:
        flags.add(Reason.LOT_SIZE_CHANGED)
    return grid, flags, trading, None


def _effective_end(range_end: datetime | None, as_of: datetime | None) -> datetime | None:
    if as_of is None:
        return range_end
    return as_of if range_end is None else min(range_end, as_of)


def _session_refs(sessions: Sequence[SessionSpec]) -> list[list[object]]:
    """Reference data of the sessions in scope, for parameters and the hash (S42-03)."""
    return [
        [s.session_date, s.session_type, s.regular_start_utc, s.regular_end_utc, s.tick_minor,
         s.lot_size, s.tick_verified, s.lot_size_verified]
        for s in sessions
    ]  # fmt: skip


def point_of_control(volumes: dict[int, int], k_min: int, k_max: int) -> int:
    """Spec §7.2: highest volume; ties to the level nearest the midpoint, then the lower."""
    best = max(volumes.get(k, 0) for k in range(k_min, k_max + 1))
    tied = [k for k in range(k_min, k_max + 1) if volumes.get(k, 0) == best]
    return min(tied, key=lambda k: (abs(2 * k - (k_min + k_max)), k))


def value_area(
    volumes: dict[int, int], k_min: int, k_max: int, alpha: Fraction
) -> tuple[int, int, int, int, int]:
    """Spec §7.3 two-level expansion. Returns ``(poc, k_lo, k_hi, volume, target)``."""
    total = sum(volumes.get(k, 0) for k in range(k_min, k_max + 1))
    target = math.ceil(alpha * total)
    poc = point_of_control(volumes, k_min, k_max)
    lo = hi = poc
    acc = volumes.get(poc, 0)
    while acc < target and (lo > k_min or hi < k_max):
        up_levels = [k for k in (hi + 1, hi + 2) if k <= k_max]
        dn_levels = [k for k in (lo - 1, lo - 2) if k >= k_min]
        up = sum(volumes.get(k, 0) for k in up_levels)
        dn = sum(volumes.get(k, 0) for k in dn_levels)
        take_up = bool(up_levels) and (not dn_levels or up >= dn)
        take_dn = bool(dn_levels) and (not up_levels or dn >= up)
        if take_up:
            hi = up_levels[-1]
            acc += up
        if take_dn:
            lo = dn_levels[-1]
            acc += dn
    return poc, lo, hi, acc, target


def smooth(volumes: Sequence[int], sigma: int) -> list[Fraction]:
    """Spec §7.4: GAUSS_V1 smoothing with edge renormalization, exact rationals."""
    w = GAUSS_V1[sigma]
    n = len(volumes)
    out: list[Fraction] = []
    for i in range(n):
        num = den = 0
        for j in range(-3 * sigma, 3 * sigma + 1):
            if 0 <= i + j < n:
                wj = w[abs(j)]
                num += wj * volumes[i + j]
                den += wj
        out.append(Fraction(num, den))
    return out


def _plateaus(values: Sequence[Fraction]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    start = 0
    for i in range(1, len(values) + 1):
        if i == len(values) or values[i] != values[start]:
            out.append((start, i - 1))
            start = i
    return out


def _prominence(values: Sequence[Fraction], a: int, b: int) -> Fraction:
    """Prominence of the peak plateau [a, b] (spec §7.4, MS-18)."""
    h = values[a]
    ms: list[Fraction] = []
    met_higher = False
    for direction, start in ((-1, a - 1), (1, b + 1)):
        passed: list[Fraction] = []
        i = start
        while 0 <= i < len(values):
            if values[i] > h:
                met_higher = True
                break
            passed.append(values[i])
            i += direction
        if passed:  # a walk that passes no level is ignored
            ms.append(min(passed))
    if not met_higher:
        return h - min(values)
    return h - max(ms)


def nearest_rank(values: Sequence[Fraction], p: Fraction) -> Fraction:
    ordered = sorted(values)
    return ordered[max(1, math.ceil(p * len(ordered))) - 1]


def volume_nodes(
    volumes: Sequence[int], sigma: int, rho: Fraction
) -> tuple[list[tuple[int, Fraction, Fraction]], list[tuple[int, Fraction, Fraction]]]:
    """HVN and LVN as ``(index, smoothed, prominence)`` over a contiguous range (spec §7.4)."""
    sm = smooth(volumes, sigma)
    n = len(sm)
    threshold = rho * max(sm)
    p70, p30 = nearest_rank(sm, _P70), nearest_rank(sm, _P30)
    neg = [-v for v in sm]
    hvn: list[tuple[int, Fraction, Fraction]] = []
    lvn: list[tuple[int, Fraction, Fraction]] = []
    for a, b in _plateaus(sm):
        left = sm[a - 1] if a > 0 else None
        right = sm[b + 1] if b < n - 1 else None
        h = sm[a]
        if (left is None or left < h) and (right is None or right < h) and n > 1:
            prom = _prominence(sm, a, b)
            if prom >= threshold and h >= p70:
                hvn.append((a, h, prom))
        is_edge = a == 0 or b == n - 1
        if not is_edge and left is not None and right is not None and left > h and right > h:
            prom = _prominence(neg, a, b)
            if prom >= threshold and h <= p30:
                lvn.append((a, h, prom))
    return hvn, lvn


# --------------------------------------------------------------------------- profiles


def _finish(
    *,
    fidelity: ProfileFidelity,
    symbol: str | None,
    grid: int,
    volumes: dict[int, int],
    reasons: set[Reason],
    params: ProfileParams,
    developing: bool,
    coverage: dict[str, int],
    prm: dict[str, object],
    data: object,
    is_synthetic: bool,
) -> ProfileResult:
    tier = "OHLCV" if fidelity == ProfileFidelity.INFERRED_COARSE else "L1"
    k_min, k_max = min(volumes), max(volumes)
    levels = tuple(ProfileLevel(k, k * grid, volumes.get(k, 0)) for k in range(k_min, k_max + 1))
    total = sum(lv.volume for lv in levels)
    poc, lo, hi, acc, target = value_area(volumes, k_min, k_max, params.alpha)
    va = ValueArea(poc * grid, hi * grid, lo * grid, acc, target)
    nodes_reasons: set[Reason] = set()
    hvn: tuple[VolumeNode, ...] = ()
    lvn: tuple[VolumeNode, ...] = ()
    if Reason.TICK_SIZE_CHANGED in reasons:
        nodes_reasons.add(Reason.MIXED_TICK)
    elif len(levels) < MIN_HVN_LEVELS:
        nodes_reasons.add(Reason.THIN_PROFILE)
    else:
        h, low = volume_nodes([lv.volume for lv in levels], params.sigma, params.rho)
        hvn = tuple(VolumeNode((k_min + i) * grid, _dec6(v), _dec6(p)) for i, v, p in h)
        lvn = tuple(VolumeNode((k_min + i) * grid, _dec6(v), _dec6(p)) for i, v, p in low)
        if fidelity == ProfileFidelity.INFERRED_COARSE:
            nodes_reasons.add(Reason.COARSE)
    nodes_status = (
        OFStatus.UNAVAILABLE
        if nodes_reasons & {Reason.MIXED_TICK, Reason.THIN_PROFILE}
        else status_for(reasons)
    )
    return ProfileResult(
        status=status_for(reasons),
        reasons=frozenset(reasons),
        profile_fidelity=fidelity,
        canonical_symbol=symbol,
        grid_minor=grid,
        levels=levels,
        total_volume=total,
        value_area=va,
        hvn=hvn,
        lvn=lvn,
        nodes_status=nodes_status,
        nodes_reasons=frozenset(nodes_reasons),
        developing=developing,
        capability_tier=tier,
        source_coverage=coverage,
        parameters=prm,
        input_hash=input_hash(f"profile:{fidelity.value}", prm, data, PROFILE_CALCULATION_VERSION),
        is_synthetic=is_synthetic,
    )


def _unavailable(
    reasons: set[Reason],
    fidelity: ProfileFidelity,
    params: ProfileParams,
    developing: bool,
    *,
    symbol: str | None = None,
    coverage: dict[str, int] | None = None,
    prm: dict[str, object] | None = None,
    data: object = (),
    is_synthetic: bool = True,
) -> ProfileResult:
    prm = prm if prm is not None else params.as_dict()
    return ProfileResult(
        status=OFStatus.UNAVAILABLE,
        reasons=frozenset(reasons),
        profile_fidelity=fidelity,
        canonical_symbol=symbol,
        grid_minor=None,
        levels=(),
        total_volume=0,
        value_area=None,
        hvn=(),
        lvn=(),
        nodes_status=OFStatus.UNAVAILABLE,
        nodes_reasons=frozenset(reasons),
        developing=developing,
        capability_tier="OHLCV" if fidelity == ProfileFidelity.INFERRED_COARSE else "L1",
        source_coverage=coverage or {},
        parameters=prm,
        input_hash=input_hash(f"profile:{fidelity.value}", prm, data, PROFILE_CALCULATION_VERSION),
        is_synthetic=is_synthetic,
    )


def build_exact_profile(
    trades: Sequence[OrderFlowTrade],
    *,
    sessions: Sequence[SessionSpec],
    params: ProfileParams | None = None,
    range_start: datetime | None = None,
    range_end: datetime | None = None,
    as_of: datetime | None = None,
) -> ProfileResult:
    """EXACT_TICK profile over the sessions in scope (spec §7.1).

    Scope = continuous-trading trades inside the given sessions, optionally clipped to
    ``[range_start, range_end)``. With ``as_of`` the profile is developing and uses only trades
    with ``t < as_of``. Quantities are units (see ``normalize_trades``).
    """
    prm_obj = params or ProfileParams()
    developing = as_of is not None
    _check_aware(range_start=range_start, range_end=range_end, as_of=as_of)
    if len({t.canonical_symbol for t in trades}) > 1:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    fid = ProfileFidelity.EXACT_TICK
    hi_lim = _effective_end(range_end, as_of)
    grid, flags, trading, fail = _scope_grid(sessions, range_start, hi_lim)
    base_prm = prm_obj.as_dict() | {
        "sessions": _session_refs(trading),
        "range": [range_start, range_end],
        "as_of": as_of,
    }
    if fail is not None or grid is None:
        return _unavailable(
            {fail or Reason.NO_TICK_RULE},
            fid,
            prm_obj,
            developing,
            prm=base_prm,
            coverage={"trades_input": len(trades)},
            is_synthetic=all(t.is_synthetic for t in trades),
        )
    single_tick = Reason.TICK_SIZE_CHANGED not in flags

    def in_scope(t: OrderFlowTrade) -> bool:
        if t.record_indicator == "PO" or not any(s.contains(t.ts_utc) for s in trading):
            return False
        if range_start is not None and t.ts_utc < range_start:
            return False
        if range_end is not None and t.ts_utc >= range_end:
            return False
        return as_of is None or t.ts_utc < as_of

    used = sorted((t for t in trades if in_scope(t)), key=lambda t: t.sort_key)
    keys = [t.sort_key for t in used]
    if len(set(keys)) != len(keys):
        raise OrderFlowInputError("duplicate stable ordering key (raw_time, stream, offset)")
    coverage = {
        "trades_input": len(trades),
        "trades_used": len(used),
        "trades_excluded": len(trades) - len(used),
    }
    prm = base_prm | {"grid_minor": grid}
    if not used:
        return _unavailable(
            {Reason.NO_TRADES},
            fid,
            prm_obj,
            developing,
            prm=prm,
            coverage=coverage,
            is_synthetic=all(t.is_synthetic for t in trades),
        )
    volumes: dict[int, int] = defaultdict(int)
    reasons = set(flags)
    for t in used:
        tick = next(s.tick_minor for s in trading if s.contains(t.ts_utc))
        assert tick is not None
        if t.price_minor % tick != 0:  # off the tick in force for the trade's session
            reasons.add(Reason.OFF_TICK)
        if single_tick:
            k, _ = level_for(t.price_minor, grid)
        else:
            k = t.price_minor // grid  # floor bins on the lcm grid (spec §4.3 step 2)
        volumes[k] += t.qty_units
        if not t.price_exact:
            reasons.add(Reason.PRICE_NOT_EXACT)
    return _finish(
        fidelity=fid,
        symbol=used[0].canonical_symbol,
        grid=grid,
        volumes=dict(volumes),
        reasons=reasons,
        params=prm_obj,
        developing=developing,
        coverage=coverage,
        prm=prm,
        data=[trade_canonical(t) for t in used],
        is_synthetic=all(t.is_synthetic for t in used),
    )


def coarse_bars_from_ohlcv(
    records: Sequence[OHLCVRecord],
    *,
    label_is_start: bool | None,
    quantity_unit: str | None,
    lot_size_for: Callable[[OHLCVRecord], int | None],
    is_synthetic: bool,
) -> list[CoarseBar]:
    """Convert canonical OHLCV records to engine bars (spec §7.6).

    The bar-label convention and quantity unit are properties of the source's verified
    profile. Unknown label, unknown unit or missing lot size raise ``OrderFlowUnavailable``
    (``BAR_LABEL_UNKNOWN`` / ``QTY_UNIT_UNKNOWN`` / ``NO_LOT_SIZE``). Only start-labelled bars
    are accepted. A price that is not a whole number of paise is rounded half-even and the bar
    is marked ``price_exact=False`` (the profile is then DEGRADED, spec §1 rule 2).
    """
    if label_is_start is not True:
        raise OrderFlowUnavailable(Reason.BAR_LABEL_UNKNOWN)
    if quantity_unit not in ("LOTS", "UNITS"):
        raise OrderFlowUnavailable(Reason.QTY_UNIT_UNKNOWN)
    out: list[CoarseBar] = []
    for rec in records:
        qty = rec.volume
        if quantity_unit == "LOTS":
            lot = lot_size_for(rec)
            if lot is None or lot <= 0:
                raise OrderFlowUnavailable(Reason.NO_LOT_SIZE)
            qty *= lot
        prices = [to_minor_units(x) for x in (rec.open, rec.high, rec.low, rec.close)]
        o, h, low, c = (p for p, _ in prices)
        out.append(
            CoarseBar(
                rec.canonical_symbol,
                rec.ts_exchange_utc,
                _TIMEFRAMES[rec.timeframe],
                o,
                h,
                low,
                c,
                qty,
                is_synthetic,
                all(exact for _, exact in prices),
            )
        )
    return out


def allocate_bar(bar: CoarseBar, grid: int) -> tuple[dict[int, int], bool]:
    """Spec §7.6 allocation: floor-snapped range, equal shares, remainder nearest (O+C)/2."""
    k_lo, k_hi = bar.low_minor // grid, bar.high_minor // grid
    snapped = bar.low_minor % grid != 0 or bar.high_minor % grid != 0
    n = k_hi - k_lo + 1
    base, rem = divmod(bar.volume_units, n)
    alloc = {k: base for k in range(k_lo, k_hi + 1)}
    mid2 = bar.open_minor + bar.close_minor  # twice the midpoint, exact
    nearest = sorted(range(k_lo, k_hi + 1), key=lambda k: (abs(2 * k * grid - mid2), k))
    for k in nearest[:rem]:
        alloc[k] += 1
    return alloc, snapped


def build_coarse_profile(
    bars: Sequence[CoarseBar],
    *,
    sessions: Sequence[SessionSpec],
    params: ProfileParams | None = None,
    range_start: datetime | None = None,
    range_end: datetime | None = None,
    as_of: datetime | None = None,
) -> ProfileResult:
    """INFERRED_COARSE profile from OHLCV bars (spec §7.6)."""
    prm_obj = params or ProfileParams()
    developing = as_of is not None
    _check_aware(range_start=range_start, range_end=range_end, as_of=as_of)
    if len({b.canonical_symbol for b in bars}) > 1:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    fid = ProfileFidelity.INFERRED_COARSE
    lo_lim, hi_lim = range_start, _effective_end(range_end, as_of)
    grid, flags, trading, fail = _scope_grid(sessions, lo_lim, hi_lim)
    base_prm = prm_obj.as_dict() | {
        "sessions": _session_refs(trading),
        "range": [range_start, range_end],
        "as_of": as_of,
    }
    if fail is not None or grid is None:
        return _unavailable(
            {fail or Reason.NO_TICK_RULE},
            fid,
            prm_obj,
            developing,
            prm=base_prm,
            coverage={"bars_input": len(bars)},
            is_synthetic=all(b.is_synthetic for b in bars),
        )
    windows = [(s.regular_start_utc, s.regular_end_utc) for s in trading]

    def inside(b: CoarseBar) -> bool:
        if lo_lim is not None and b.start_utc < lo_lim:
            return False
        if hi_lim is not None and b.end_utc > hi_lim:
            return False
        return any(
            s is not None and e is not None and s <= b.start_utc and b.end_utc <= e
            for s, e in windows
        )

    def touches(b: CoarseBar) -> bool:
        lo = lo_lim if lo_lim is not None else datetime.min.replace(tzinfo=b.start_utc.tzinfo)
        hi = hi_lim if hi_lim is not None else datetime.max.replace(tzinfo=b.start_utc.tzinfo)
        in_any = any(
            s is not None and e is not None and b.start_utc < e and b.end_utc > s
            for s, e in windows
        )
        return in_any and b.start_utc < hi and b.end_utc > lo

    ordered = sorted(bars, key=lambda b: (b.start_utc, b.interval))
    starts = [(b.start_utc, b.interval) for b in ordered]
    if len(set(starts)) != len(starts):
        raise OrderFlowInputError("duplicate OHLCV bar (start, interval)")
    used = [b for b in ordered if inside(b)]
    straddling = [b for b in ordered if not inside(b) and touches(b)]
    reasons = set(flags)
    if straddling:
        reasons.add(Reason.STRADDLING_BAR_EXCLUDED)
    volumes: dict[int, int] = defaultdict(int)
    for b in used:
        if not b.price_exact:
            reasons.add(Reason.PRICE_NOT_EXACT)
        if b.volume_units == 0:
            continue  # adds nothing and does not extend the range
        alloc, snapped = allocate_bar(b, grid)
        if snapped:
            reasons.add(Reason.BAR_SNAPPED)
        for k, v in alloc.items():
            volumes[k] += v
    coverage = {
        "bars_input": len(bars),
        "bars_used": len(used),
        "bars_straddling_excluded": len(straddling),
        "bars_outside_scope": len(bars) - len(used) - len(straddling),
    }
    prm = base_prm | {"grid_minor": grid}
    data = [
        [b.canonical_symbol, b.start_utc, b.interval // timedelta(microseconds=1),
         b.open_minor, b.high_minor, b.low_minor, b.close_minor, b.volume_units, b.price_exact]
        for b in used
    ]  # fmt: skip
    if not volumes:
        return _unavailable(
            reasons | {Reason.NO_TRADES},
            fid,
            prm_obj,
            developing,
            prm=prm,
            coverage=coverage,
            data=data,
            symbol=used[0].canonical_symbol if used else None,
            is_synthetic=all(b.is_synthetic for b in bars),
        )
    return _finish(
        fidelity=fid,
        symbol=used[0].canonical_symbol,
        grid=grid,
        volumes=dict(volumes),
        reasons=reasons,
        params=prm_obj,
        developing=developing,
        coverage=coverage,
        prm=prm,
        data=data,
        is_synthetic=all(b.is_synthetic for b in used),
    )


# --------------------------------------------------------------------------- IB and migration


def initial_balance(
    trades: Sequence[OrderFlowTrade],
    *,
    session: SessionSpec | None,
    ib_minutes: int = 60,
    as_of: datetime | None = None,
) -> InitialBalance:
    """Spec §7.5: high and low of continuous trading in [regular_start, regular_start + IB)."""
    if type(ib_minutes) is not int or not 15 <= ib_minutes <= 120:
        raise OrderFlowInputError("ib_minutes must be an integer between 15 and 120")
    _check_aware(as_of=as_of)
    if len({t.canonical_symbol for t in trades}) > 1:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    prm: dict[str, object] = {
        "ib_minutes": ib_minutes,
        "as_of": as_of,
        "session": _session_refs([session]) if session is not None else None,
    }
    synthetic = all(t.is_synthetic for t in trades)
    if session is None or not session.is_trading:
        return InitialBalance(
            OFStatus.UNAVAILABLE,
            frozenset({Reason.NO_SESSION}),
            None,
            None,
            None,
            None,
            as_of is not None,
            parameters=prm,
            input_hash=input_hash("ib", prm, [], PROFILE_CALCULATION_VERSION),
            is_synthetic=synthetic,
        )
    assert session.regular_start_utc is not None and session.regular_end_utc is not None
    start = session.regular_start_utc
    end = start + timedelta(minutes=ib_minutes)
    reasons: set[Reason] = set()
    if end > session.regular_end_utc:
        end = session.regular_end_utc
        reasons.add(Reason.SHORT_SESSION)
    cut = end if as_of is None else min(end, as_of)
    developing = as_of is not None and as_of < end
    used = sorted(
        (t for t in trades if t.record_indicator != "PO" and start <= t.ts_utc < cut),
        key=lambda t: t.sort_key,
    )
    common = {
        "canonical_symbol": used[0].canonical_symbol if used else None,
        "source_coverage": {"trades_input": len(trades), "trades_used": len(used)},
        "parameters": prm,
        "input_hash": input_hash(
            "ib", prm, [trade_canonical(t) for t in used], PROFILE_CALCULATION_VERSION
        ),
        "is_synthetic": synthetic,
    }
    if not used:
        return InitialBalance(
            OFStatus.UNAVAILABLE,
            frozenset({Reason.NO_TRADES}),
            None,
            None,
            start,
            end,
            developing,
            **common,  # type: ignore[arg-type]
        )
    if any(not t.price_exact for t in used):
        reasons.add(Reason.PRICE_NOT_EXACT)
    prices = [t.price_minor for t in used]
    return InitialBalance(
        status_for(reasons),
        frozenset(reasons),
        max(prices),
        min(prices),
        start,
        end,
        developing,
        **common,  # type: ignore[arg-type]
    )


def value_area_migration(previous: ProfileResult, current: ProfileResult) -> tuple[Migration, int]:
    """Spec §7.5: migration between consecutive sessions and POC shift in paise."""
    if previous.value_area is None or current.value_area is None:
        raise OrderFlowInputError("both profiles need a value area")
    if previous.canonical_symbol != current.canonical_symbol:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    if previous.profile_fidelity != current.profile_fidelity:
        raise OrderFlowInputError("both profiles must have the same fidelity")
    p, c = previous.value_area, current.value_area
    if c.val_minor > p.vah_minor:
        mig = Migration.HIGHER
    elif c.vah_minor < p.val_minor:
        mig = Migration.LOWER
    else:
        mig = Migration.OVERLAPPING
    return mig, c.poc_minor - p.poc_minor
