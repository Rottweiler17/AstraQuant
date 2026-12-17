"""Bar delta, session and anchored CVD, and the divergence flag (spec §6).

The engine works on footprint results that were already built per session, so
the delta of every bar is exactly the footprint delta (reconciliation identity).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from backend.app.services.orderflow.footprint import FootprintBar, FootprintResult
from backend.app.services.orderflow.models import (
    CALCULATION_VERSION,
    OFStatus,
    OrderFlowInputError,
    Reason,
    input_hash,
    status_for,
)

LOOKBACK_MIN = 5
LOOKBACK_MAX = 200


@dataclass(frozen=True, slots=True)
class CVDPoint:
    session_date: date
    start_utc: datetime
    end_utc: datetime
    buy_volume: int
    sell_volume: int
    unknown_volume: int
    delta: int
    delta_ratio: Decimal | None
    cvd: int
    cumulative_unknown: int
    high_minor: int | None
    low_minor: int | None
    # Statistical flags, not trading signals. None when the look-back is not usable.
    bearish_divergence: bool | None
    bullish_divergence: bool | None
    flags: frozenset[Reason] = frozenset()


@dataclass(frozen=True, slots=True)
class CVDResult:
    status: OFStatus
    reasons: frozenset[Reason]
    canonical_symbol: str | None
    anchor_utc: datetime | None
    span_sessions: bool
    lookback: int
    points: tuple[CVDPoint, ...]
    parameters: dict[str, object] = field(default_factory=dict)
    input_hash: str = ""
    is_synthetic: bool = True
    calculation_version: str = CALCULATION_VERSION


def _divergence(
    history: list[tuple[FootprintBar, int]], bar: FootprintBar, cvd: int, lookback: int
) -> tuple[bool | None, bool | None]:
    """Spec §6.5. `history` holds the earlier (bar, cvd) pairs of this series only."""
    if len(history) < lookback:
        return None, None
    window = history[-lookback:]
    unusable = (Reason.GAP, Reason.HIGH_UNKNOWN_SHARE)
    for b, _ in [*window, (bar, cvd)]:
        if b.is_empty or any(r in b.flags for r in unusable):
            return None, None
    assert bar.high_minor is not None and bar.low_minor is not None
    highs = [b.high_minor for b, _ in window if b.high_minor is not None]
    lows = [b.low_minor for b, _ in window if b.low_minor is not None]
    cvds = [c for _, c in window]
    bearish = bar.high_minor > max(highs) and cvd < max(cvds)
    bullish = bar.low_minor < min(lows) and cvd > min(cvds)
    return bearish, bullish


def compute_cvd(
    footprints: Sequence[FootprintResult],
    *,
    anchor: datetime | None = None,
    span_sessions: bool = False,
    lookback: int = 20,
) -> CVDResult:
    """Session CVD (default) or anchored CVD over one instrument's footprints (spec §6).

    `footprints` are ordered by session; the last one is the requested session.
    With `span_sessions=False` exactly one footprint is accepted and the anchor,
    if given, must lie inside that session. Input errors raise
    `OrderFlowInputError`, which the API layer maps to HTTP 422.
    """
    if isinstance(lookback, bool) or not isinstance(lookback, int):
        raise OrderFlowInputError("lookback must be an integer")
    if not LOOKBACK_MIN <= lookback <= LOOKBACK_MAX:
        raise OrderFlowInputError("lookback must be between 5 and 200 bars")
    if anchor is not None and anchor.tzinfo is None:
        raise OrderFlowInputError("anchor must be timezone-aware")
    if not footprints:
        raise OrderFlowInputError("at least one footprint is required")
    if not span_sessions and len(footprints) != 1:
        raise OrderFlowInputError("several sessions need span_sessions=true")
    if span_sessions and anchor is None:
        raise OrderFlowInputError("span_sessions=true needs an anchor (spec §6.3)")
    params: dict[str, object] = {
        "anchor": anchor,
        "span_sessions": span_sessions,
        "lookback": lookback,
    }

    unavailable = [fp for fp in footprints if fp.status == OFStatus.UNAVAILABLE]
    if unavailable:
        return CVDResult(
            status=OFStatus.UNAVAILABLE,
            reasons=frozenset(r for fp in unavailable for r in fp.reasons),
            canonical_symbol=None,
            anchor_utc=anchor,
            span_sessions=span_sessions,
            lookback=lookback,
            points=(),
            parameters=params,
        )

    symbols = {fp.canonical_symbol for fp in footprints}
    if len(symbols) != 1:
        raise OrderFlowInputError("one series must use one instrument (no contract mixing)")
    sessions = [fp.session for fp in footprints]
    dates = [s.session_date for s in sessions if s is not None]
    if len(dates) != len(sessions) or any(a >= b for a, b in zip(dates, dates[1:], strict=False)):
        raise OrderFlowInputError("footprints must be in strictly increasing session order")
    bar_lengths = {fp.parameters.get("bar_minutes") for fp in footprints}
    if len(bar_lengths) != 1:
        raise OrderFlowInputError("all footprints must use the same bar length")

    requested = footprints[-1].session
    first = footprints[0].session
    assert requested is not None and first is not None
    assert requested.regular_start_utc is not None and requested.regular_end_utc is not None
    assert first.regular_start_utc is not None
    if anchor is not None:
        if anchor >= requested.regular_end_utc:
            raise OrderFlowInputError("anchor lies after the requested session")
        if not span_sessions and anchor < requested.regular_start_utc:
            raise OrderFlowInputError(
                "anchor lies in an earlier session; set span_sessions=true to continue across"
            )
        if anchor < first.regular_start_utc:
            raise OrderFlowInputError("anchor lies before the first footprint supplied")
    # CVD needs every bar from its start: session CVD starts at regular_start_utc (spec §6.2),
    # anchored CVD at the anchor, and later sessions of a span from their own start.
    bar_step = timedelta(minutes=int(str(next(iter(bar_lengths)))))
    for fp in footprints:
        s = fp.session
        assert s is not None and s.regular_start_utc is not None
        assert s.regular_end_utc is not None
        need = s.regular_start_utc
        if anchor is not None:
            if s.regular_end_utc <= anchor:
                continue  # every bar of this session lies before the anchor
            if anchor > need:  # the anchor rounded up to this session's bar grid (spec §6.3)
                steps = -((need - anchor) // bar_step)
                need = need + steps * bar_step
                if need >= s.regular_end_utc:
                    continue
        if not fp.bars or fp.bars[0].start_utc > need:
            raise OrderFlowInputError(
                "CVD needs a footprint that covers its window from the start; build the "
                "footprint without window_start"
            )

    reasons: set[Reason] = set()
    for fp in footprints:
        reasons |= fp.reasons
    points: list[CVDPoint] = []
    history: list[tuple[FootprintBar, int]] = []
    cvd = 0
    cum_unknown = 0
    gap_seen = False
    for i, fp in enumerate(footprints):
        session = fp.session
        assert session is not None
        if not span_sessions:
            history = []
        first_in_session = True
        for bar in fp.bars:
            # Anchor rounded up to the next bar start: keep bars starting at or after it.
            if anchor is not None and bar.start_utc < anchor:
                continue
            flags: set[Reason] = set(bar.flags)
            if first_in_session and i > 0 and points:
                flags.add(Reason.SESSION_BOUNDARY)
                reasons.add(Reason.SESSION_BOUNDARY)
            first_in_session = False
            if gap_seen:
                flags.add(Reason.CVD_AFTER_GAP)
                reasons.add(Reason.CVD_AFTER_GAP)
            if Reason.GAP in bar.flags:
                gap_seen = True
            cvd += bar.delta
            cum_unknown += bar.unknown_volume
            bearish, bullish = _divergence(history, bar, cvd, lookback)
            points.append(
                CVDPoint(
                    session_date=session.session_date,
                    start_utc=bar.start_utc,
                    end_utc=bar.end_utc,
                    buy_volume=bar.buy_volume,
                    sell_volume=bar.sell_volume,
                    unknown_volume=bar.unknown_volume,
                    delta=bar.delta,
                    delta_ratio=bar.delta_ratio,
                    cvd=cvd,
                    cumulative_unknown=cum_unknown,
                    high_minor=bar.high_minor,
                    low_minor=bar.low_minor,
                    bearish_divergence=bearish,
                    bullish_divergence=bullish,
                    flags=frozenset(flags),
                )
            )
            history.append((bar, cvd))

    return CVDResult(
        status=status_for(reasons),
        reasons=frozenset(reasons),
        canonical_symbol=next(iter(symbols)),
        anchor_utc=anchor,
        span_sessions=span_sessions,
        lookback=lookback,
        points=tuple(points),
        parameters=params,
        input_hash=input_hash("cvd", params, [fp.input_hash for fp in footprints]),
        is_synthetic=all(fp.is_synthetic for fp in footprints),
    )
