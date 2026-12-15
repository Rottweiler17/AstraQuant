"""Sprint 3B.3 volatility analytics (pure math; no FastAPI / SQLAlchemy imports).

Estimators (SPRINT3B_MATHEMATICAL_SPECIFICATION.md §5):
- Close-to-close: ``s_r`` = sample std (``ddof=1``) of log returns ``ln(C_t / C_{t-1})``;
  ``sigma_annualized = sqrt(A) * s_r``. ``A`` = ``periods_per_year`` (252 for daily sessions,
  bars-per-year for intraday) and is recorded with the ``time_basis`` label.
- Parkinson: ``sqrt(A / (4 N ln 2) * sum(ln(H/L)^2))``; always disclosed as downward-biased.
- Intraday realized volatility: ``RV_d = sum r_{d,j}^2`` over regular-session (09:15-15:30 IST)
  bars only; the overnight return is reported separately and never enters ``RV_d``;
  ``sigma = sqrt(A * RV_d)``.
- IV surface: observed (expiry, strike) grid with log-moneyness ``ln(K/F)``; optional linear
  interpolation in log-moneyness strictly inside the observed support of one slice; no wing
  extrapolation and no cross-maturity interpolation.

Fail-closed rules: non-finite, non-positive or unordered inputs -> INVALID_INPUT; fewer than the
minimum observations -> INSUFFICIENT_SAMPLE; gaps, staleness, partial sessions or degraded source
IVs -> DEGRADED with explicit warnings. Nothing is dropped silently.

Public configuration parameters (R8) are validated BEFORE any numerical work: a non-finite or
out-of-range ``periods_per_year``, ``min_returns``/``min_bars``/``min_strikes``/``window``/``step``/
``bar_interval_minutes``, a negative ``max_gap``/``max_staleness``/``max_quote_age`` or a naive
``as_of_utc`` returns INVALID_INPUT with a reason; it never raises, never yields NaN/Inf and is
never VALID. When ``as_of_utc`` is supplied, close-to-close and Parkinson reject (INVALID_INPUT,
never filter) any observation with ``ts_utc > as_of_utc`` (R11 point-in-time cutoff; equality is
allowed). IV quotes timestamped after ``as_of_utc`` (R9) are excluded and counted
(FUTURE_DATED_QUOTES_EXCLUDED); they never reach a surface point, an interpolation or a spread.
"""

import math
from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta

import numpy as np

from backend.app.domain.analytics import (
    AnalyticsDisclosure,
    AnalyticsProvenance,
    AnalyticsStatus,
    AnalyticsWarning,
    IVQuote,
    IVSmileSlice,
    IVSurface,
    IVSurfacePoint,
    OHLCBar,
    ParamValue,
    PriceObservation,
    PutCallIVSpread,
    RealizedVolatilityDay,
    RollingVolatility,
    SurfacePointSource,
    VolatilityEstimate,
    inputs_sha256,
)
from backend.app.domain.enums import ContractType

MIN_RETURNS = 20
TRADING_DAYS_PER_YEAR = 252.0
SECONDS_PER_YEAR_ACT365F = 365.0 * 86400.0
_IST = timedelta(hours=5, minutes=30)
SESSION_OPEN_IST = time(9, 15)
SESSION_CLOSE_IST = time(15, 30)
SESSION_MINUTES = 375
RV_FULL_COVERAGE = 0.90
RV_MIN_COVERAGE = 0.50
MIN_SURFACE_STRIKES = 3
_USABLE_IV_STATUSES = frozenset({"VALID", "DEGRADED"})
INTERPOLATION_METHOD = "INTERIOR_LINEAR_LOG_M"


def _provenance(
    estimator: str,
    params: dict[str, ParamValue],
    data: object,
    n_input: int,
    n_used: int,
) -> AnalyticsProvenance:
    return AnalyticsProvenance(
        estimator=estimator,
        parameters=params,
        inputs_sha256=inputs_sha256(estimator, params, data),
        n_input=n_input,
        n_used=n_used,
    )


def _is_aware(ts: object) -> bool:
    return isinstance(ts, datetime) and ts.tzinfo is not None and ts.utcoffset() is not None


# ------------------------------------------------------- public parameter validation (R8)


def _is_real(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _float_param(value: object) -> float:
    """Echo a numeric parameter into a result field; non-numeric types become NaN (INVALID)."""
    return float(value) if _is_real(value) else math.nan  # type: ignore[arg-type]


def _duration_param(value: object) -> ParamValue:
    if value is None:
        return None
    if isinstance(value, timedelta):
        return value.total_seconds()
    return f"INVALID:{value!r}"


def _datetime_param(value: object) -> ParamValue:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return f"INVALID:{value!r}"


def _int_param(value: object) -> ParamValue:
    return value if _is_real(value) else f"INVALID:{value!r}"  # type: ignore[return-value]


def _check_periods_per_year(value: object) -> str | None:
    if not (_is_real(value) and math.isfinite(value) and value > 0):  # type: ignore[arg-type,operator]
        return f"periods_per_year must be finite and > 0 (got {value!r})"
    return None


def _check_min_int(name: str, value: object, minimum: int) -> str | None:
    if not (isinstance(value, int) and not isinstance(value, bool) and value >= minimum):
        return f"{name} must be an integer >= {minimum} (got {value!r})"
    return None


def _check_duration(name: str, value: object, *, optional: bool) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, timedelta):
        return f"{name} must be a datetime.timedelta (got {value!r})"
    if value < timedelta(0):
        return f"{name} must be non-negative (got {value!r})"
    return None


def _check_as_of(value: object, *, optional: bool) -> str | None:
    if value is None and optional:
        return None
    if not _is_aware(value):
        return f"as_of_utc must be a timezone-aware datetime (got {value!r})"
    return None


def _check_time_basis(value: object) -> str | None:
    if not (isinstance(value, str) and value.strip()):
        return f"time_basis must be a non-empty string (got {value!r})"
    return None


def _first_problem(*problems: str | None) -> str | None:
    return next((p for p in problems if p is not None), None)


def _validate_timestamps(stamps: Sequence[datetime]) -> str | None:
    if any(not _is_aware(ts) for ts in stamps):
        return "timestamps must be timezone-aware UTC"
    if any(b <= a for a, b in zip(stamps, stamps[1:], strict=False)):
        return "timestamps must be strictly increasing (no duplicates)"
    return None


def _future_dated_problem(
    stamps: Sequence[datetime], as_of_utc: datetime | None, label: str
) -> str | None:
    """R11 point-in-time cutoff: reject (never filter) observations after ``as_of_utc``.

    ``ts_utc == as_of_utc`` is permitted. Requires already-validated aware timestamps.
    """
    if as_of_utc is None:
        return None
    future = [(i, ts) for i, ts in enumerate(stamps) if ts > as_of_utc]
    if not future:
        return None
    shown = ", ".join(f"{label}[{i}] ts_utc={ts.isoformat()}" for i, ts in future[:5])
    more = f" (+{len(future) - 5} more)" if len(future) > 5 else ""
    return (
        f"FUTURE_DATED_OBSERVATION: {len(future)} {label}(s) after as_of_utc="
        f"{as_of_utc.isoformat()} (look-ahead; not filtered): {shown}{more}"
    )


def _quality_warnings(
    stamps: Sequence[datetime],
    max_gap: timedelta | None,
    as_of_utc: datetime | None,
    max_staleness: timedelta | None,
) -> list[AnalyticsWarning]:
    warnings: list[AnalyticsWarning] = []
    if max_gap is not None and any(
        b - a > max_gap for a, b in zip(stamps, stamps[1:], strict=False)
    ):
        warnings.append(AnalyticsWarning.DATA_GAP)
    if (
        as_of_utc is not None
        and max_staleness is not None
        and stamps
        and as_of_utc - stamps[-1] > max_staleness
    ):
        warnings.append(AnalyticsWarning.STALE_DATA)
    return warnings


def close_to_close_volatility(
    observations: Sequence[PriceObservation],
    *,
    periods_per_year: float = TRADING_DAYS_PER_YEAR,
    time_basis: str = "TRADING_252",
    max_gap: timedelta | None = timedelta(days=5),
    as_of_utc: datetime | None = None,
    max_staleness: timedelta | None = None,
    min_returns: int = MIN_RETURNS,
) -> VolatilityEstimate:
    """Annualized close-to-close log-return volatility (``ddof=1``)."""
    params: dict[str, ParamValue] = {
        "periods_per_year": _int_param(periods_per_year),
        "time_basis": time_basis if isinstance(time_basis, str) else f"INVALID:{time_basis!r}",
        "ddof": 1,
        "return_type": "LOG",
        "max_gap_seconds": _duration_param(max_gap),
        "max_staleness_seconds": _duration_param(max_staleness),
        "as_of_utc": _datetime_param(as_of_utc),
        "min_returns": _int_param(min_returns),
    }
    n_in = len(observations)
    prov = _provenance("CLOSE_TO_CLOSE", params, list(observations), n_in, 0)
    base = {
        "estimator": "CLOSE_TO_CLOSE",
        "periods_per_year": _float_param(periods_per_year),
        "time_basis": str(time_basis),
        "provenance": prov,
    }
    # R8: configuration first, before any timestamp comparison or numerical work.
    problem = _first_problem(
        _check_periods_per_year(periods_per_year),
        _check_time_basis(time_basis),
        _check_min_int("min_returns", min_returns, 2),
        _check_duration("max_gap", max_gap, optional=True),
        _check_duration("max_staleness", max_staleness, optional=True),
        _check_as_of(as_of_utc, optional=True),
    )
    if problem is not None:
        return VolatilityEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    stamps = [o.ts_utc for o in observations]
    closes = np.array([o.close for o in observations], dtype=float)
    problem = _validate_timestamps(stamps)
    if problem is None:
        problem = _future_dated_problem(stamps, as_of_utc, "observation")
    if problem is None and (not np.all(np.isfinite(closes)) or np.any(closes <= 0.0)):
        problem = "closes must be finite and > 0"
    if problem is not None:
        return VolatilityEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    n_ret = max(n_in - 1, 0)
    if n_ret < min_returns:
        return VolatilityEstimate(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"{n_ret} returns < minimum {min_returns}",
            n_returns=n_ret,
            **base,
        )
    returns = np.diff(np.log(closes))
    s_r = float(np.std(returns, ddof=1))
    warnings = _quality_warnings(stamps, max_gap, as_of_utc, max_staleness)
    return VolatilityEstimate(
        status=AnalyticsStatus.DEGRADED if warnings else AnalyticsStatus.VALID,
        warnings=tuple(warnings),
        sigma_per_period=s_r,
        sigma_annualized=math.sqrt(periods_per_year) * s_r,
        n_returns=n_ret,
        window_start_utc=stamps[0],
        window_end_utc=stamps[-1],
        **{**base, "provenance": prov.model_copy(update={"n_used": n_in})},
    )


def parkinson_volatility(
    bars: Sequence[OHLCBar],
    *,
    periods_per_year: float = TRADING_DAYS_PER_YEAR,
    time_basis: str = "TRADING_252",
    max_gap: timedelta | None = timedelta(days=5),
    as_of_utc: datetime | None = None,
    max_staleness: timedelta | None = None,
    min_bars: int = MIN_RETURNS,
) -> VolatilityEstimate:
    """Parkinson high-low range volatility; requires consistent OHLC (H >= max(O,C), L <= min)."""
    params: dict[str, ParamValue] = {
        "periods_per_year": _int_param(periods_per_year),
        "time_basis": time_basis if isinstance(time_basis, str) else f"INVALID:{time_basis!r}",
        "max_gap_seconds": _duration_param(max_gap),
        "max_staleness_seconds": _duration_param(max_staleness),
        "as_of_utc": _datetime_param(as_of_utc),
        "min_bars": _int_param(min_bars),
    }
    n_in = len(bars)
    prov = _provenance("PARKINSON", params, list(bars), n_in, 0)
    base = {
        "estimator": "PARKINSON",
        "periods_per_year": _float_param(periods_per_year),
        "time_basis": str(time_basis),
        "provenance": prov,
        "disclosures": (AnalyticsDisclosure.PARKINSON_DOWNWARD_BIAS,),
    }
    # R8: configuration first, before any timestamp comparison or numerical work.
    problem = _first_problem(
        _check_periods_per_year(periods_per_year),
        _check_time_basis(time_basis),
        _check_min_int("min_bars", min_bars, 1),
        _check_duration("max_gap", max_gap, optional=True),
        _check_duration("max_staleness", max_staleness, optional=True),
        _check_as_of(as_of_utc, optional=True),
    )
    if problem is not None:
        return VolatilityEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    stamps = [b.ts_utc for b in bars]
    problem = _validate_timestamps(stamps)
    if problem is None:
        problem = _future_dated_problem(stamps, as_of_utc, "bar")
    if problem is None:
        for b in bars:
            vals = (b.open, b.high, b.low, b.close)
            if not all(math.isfinite(v) and v > 0.0 for v in vals):
                problem = f"bar {b.ts_utc.isoformat()}: OHLC must be finite and > 0"
                break
            if not (b.high >= max(b.open, b.close) and min(b.open, b.close) >= b.low):
                problem = (
                    f"bar {b.ts_utc.isoformat()}: inconsistent OHLC "
                    "(needs H>=max(O,C)>=min(O,C)>=L)"
                )
                break
    if problem is not None:
        return VolatilityEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    if n_in < min_bars:
        return VolatilityEstimate(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"{n_in} bars < minimum {min_bars}",
            n_returns=n_in,
            **base,
        )
    log_hl = np.log(np.array([b.high for b in bars]) / np.array([b.low for b in bars]))
    per_period_var = float(np.sum(log_hl**2) / (4.0 * n_in * math.log(2.0)))
    warnings = _quality_warnings(stamps, max_gap, as_of_utc, max_staleness)
    if np.any(log_hl == 0.0):
        warnings.append(AnalyticsWarning.ZERO_RANGE_BARS)
    sigma = math.sqrt(per_period_var)
    return VolatilityEstimate(
        status=AnalyticsStatus.DEGRADED if warnings else AnalyticsStatus.VALID,
        warnings=tuple(warnings),
        sigma_per_period=sigma,
        sigma_annualized=math.sqrt(periods_per_year) * sigma,
        n_returns=n_in,
        window_start_utc=stamps[0],
        window_end_utc=stamps[-1],
        **{**base, "provenance": prov.model_copy(update={"n_used": n_in})},
    )


def rolling_close_to_close_volatility(
    observations: Sequence[PriceObservation],
    *,
    window: int = MIN_RETURNS,
    step: int = 1,
    periods_per_year: float = TRADING_DAYS_PER_YEAR,
    time_basis: str = "TRADING_252",
    max_gap: timedelta | None = timedelta(days=5),
) -> RollingVolatility:
    """Rolling close-to-close volatility; ``window`` counts returns (``window + 1`` closes)."""
    params: dict[str, ParamValue] = {
        "window_returns": _int_param(window),
        "step": _int_param(step),
        "periods_per_year": _int_param(periods_per_year),
        "time_basis": time_basis if isinstance(time_basis, str) else f"INVALID:{time_basis!r}",
        "max_gap_seconds": _duration_param(max_gap),
    }
    n_in = len(observations)
    prov = _provenance("ROLLING_CLOSE_TO_CLOSE", params, list(observations), n_in, n_in)
    problem = _first_problem(
        _check_min_int("window", window, MIN_RETURNS),
        _check_min_int("step", step, 1),
        _check_periods_per_year(periods_per_year),
        _check_time_basis(time_basis),
        _check_duration("max_gap", max_gap, optional=True),
    )
    if problem is not None:
        return RollingVolatility(
            status=AnalyticsStatus.INVALID_INPUT,
            reason=problem,
            window=window if isinstance(window, int) else -1,
            step=step if isinstance(step, int) else -1,
            provenance=prov,
        )
    if n_in < window + 1:
        return RollingVolatility(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"{n_in} closes < window + 1 = {window + 1}",
            window=window,
            step=step,
            provenance=prov,
        )
    windows = tuple(
        close_to_close_volatility(
            observations[end - window : end + 1],
            periods_per_year=periods_per_year,
            time_basis=time_basis,
            max_gap=max_gap,
            min_returns=window,
        )
        for end in range(window, n_in, step)
    )
    statuses = {w.status for w in windows}
    if AnalyticsStatus.INVALID_INPUT in statuses:
        status = AnalyticsStatus.INVALID_INPUT
    elif statuses == {AnalyticsStatus.VALID}:
        status = AnalyticsStatus.VALID
    else:
        status = AnalyticsStatus.DEGRADED
    warnings = tuple(sorted({w for est in windows for w in est.warnings}))
    return RollingVolatility(
        status=status,
        warnings=warnings,
        window=window,
        step=step,
        windows=windows,
        provenance=prov,
    )


def _ist_session_bounds(session_date_ist: datetime) -> tuple[datetime, datetime]:
    d = session_date_ist.date()
    open_utc = datetime.combine(d, SESSION_OPEN_IST, tzinfo=UTC) - _IST
    close_utc = datetime.combine(d, SESSION_CLOSE_IST, tzinfo=UTC) - _IST
    return open_utc, close_utc


def intraday_realized_volatility(
    bars: Sequence[PriceObservation],
    *,
    bar_interval_minutes: int,
    previous_session_close: float | None = None,
    periods_per_year: float = TRADING_DAYS_PER_YEAR,
) -> RealizedVolatilityDay:
    """Realized volatility for one regular NSE session from uniform intraday bar closes.

    Each bar is keyed by its UTC start time, must lie on the ``bar_interval_minutes`` grid
    anchored at 09:15 IST and inside [09:15, 15:30) IST of a single session date. The first
    in-session return is the second bar close vs the first bar close; the overnight return
    ``ln(first_close / previous_session_close)`` is reported separately and excluded from RV.
    """
    params: dict[str, ParamValue] = {
        "bar_interval_minutes": _int_param(bar_interval_minutes),
        "periods_per_year": _int_param(periods_per_year),
        "session_ist": "09:15-15:30",
        "full_coverage_ratio": RV_FULL_COVERAGE,
        "min_coverage_ratio": RV_MIN_COVERAGE,
        "previous_session_close": _int_param(previous_session_close)
        if previous_session_close is not None
        else None,
    }
    n_in = len(bars)
    prov = _provenance("INTRADAY_REALIZED", params, list(bars), n_in, n_in)
    interval_ok = (
        isinstance(bar_interval_minutes, int)
        and not isinstance(bar_interval_minutes, bool)
        and bar_interval_minutes > 0
        and SESSION_MINUTES % bar_interval_minutes == 0
    )
    expected = SESSION_MINUTES // bar_interval_minutes if interval_ok else 0
    disclosures = (AnalyticsDisclosure.OVERNIGHT_EXCLUDED_FROM_RV,)

    def fail(
        status: AnalyticsStatus, reason: str, session: datetime | None
    ) -> RealizedVolatilityDay:
        return RealizedVolatilityDay(
            status=status,
            reason=reason,
            session_date=(session or datetime(1970, 1, 1, tzinfo=UTC)).date(),
            periods_per_year=_float_param(periods_per_year),
            bar_interval_minutes=bar_interval_minutes if interval_ok else 0,
            bars_observed=n_in,
            bars_expected=expected,
            coverage_ratio=(n_in / expected) if expected else 0.0,
            disclosures=disclosures,
            provenance=prov,
        )

    if not interval_ok:
        return fail(
            AnalyticsStatus.INVALID_INPUT,
            f"bar_interval_minutes must be a positive integer dividing 375 "
            f"(got {bar_interval_minutes!r})",
            None,
        )
    periods_problem = _check_periods_per_year(periods_per_year)
    if periods_problem is not None:
        return fail(AnalyticsStatus.INVALID_INPUT, periods_problem, None)
    if not bars:
        return fail(AnalyticsStatus.INSUFFICIENT_SAMPLE, "no bars", None)
    stamps = [b.ts_utc for b in bars]
    problem = _validate_timestamps(stamps)
    session_ist = bars[0].ts_utc + _IST
    if problem is None:
        open_utc, close_utc = _ist_session_bounds(session_ist)
        for b in bars:
            offset_min = (b.ts_utc - open_utc).total_seconds() / 60.0
            if not (open_utc <= b.ts_utc < close_utc):
                problem = f"bar {b.ts_utc.isoformat()} outside the 09:15-15:30 IST session"
                break
            if offset_min % bar_interval_minutes != 0:
                problem = f"bar {b.ts_utc.isoformat()} not on the {bar_interval_minutes}m grid"
                break
    closes = np.array([b.close for b in bars], dtype=float)
    if problem is None and (not np.all(np.isfinite(closes)) or np.any(closes <= 0.0)):
        problem = "closes must be finite and > 0"
    if (
        problem is None
        and previous_session_close is not None
        and not (
            _is_real(previous_session_close)
            and math.isfinite(previous_session_close)
            and previous_session_close > 0.0
        )
    ):
        problem = "previous_session_close must be finite and > 0"
    if problem is not None:
        return fail(AnalyticsStatus.INVALID_INPUT, problem, session_ist)

    coverage = n_in / expected
    if coverage < RV_MIN_COVERAGE or n_in < 2:
        return fail(
            AnalyticsStatus.INSUFFICIENT_SAMPLE,
            f"session coverage {coverage:.3f} < {RV_MIN_COVERAGE}",
            session_ist,
        )
    returns = np.diff(np.log(closes))
    rv = float(np.sum(returns**2))
    warnings: tuple[AnalyticsWarning, ...] = ()
    if coverage < RV_FULL_COVERAGE:
        warnings = (AnalyticsWarning.INCOMPLETE_SESSION_COVERAGE,)
    overnight = (
        math.log(closes[0] / previous_session_close) if previous_session_close is not None else None
    )
    return RealizedVolatilityDay(
        status=AnalyticsStatus.DEGRADED if warnings else AnalyticsStatus.VALID,
        warnings=warnings,
        session_date=session_ist.date(),
        rv_daily_variance=rv,
        sigma_annualized=math.sqrt(periods_per_year * rv),
        periods_per_year=periods_per_year,
        bar_interval_minutes=bar_interval_minutes,
        bars_observed=n_in,
        bars_expected=expected,
        coverage_ratio=coverage,
        overnight_log_return=overnight,
        disclosures=disclosures,
        provenance=prov,
    )


# --------------------------------------------------------------------------- IV surface


def build_iv_surface(
    quotes: Sequence[IVQuote],
    *,
    as_of_utc: datetime,
    max_quote_age: timedelta = timedelta(minutes=5),
    min_strikes: int = MIN_SURFACE_STRIKES,
) -> IVSurface:
    """Assemble observed IV smiles per (expiry, contract_type). No interpolation happens here.

    Excluded (and counted in ``n_excluded``, never silently dropped): quotes timestamped AFTER
    ``as_of_utc`` (point-in-time look-ahead; FUTURE_DATED_QUOTES_EXCLUDED), quotes older than
    ``max_quote_age`` (STALE_QUOTES_EXCLUDED), quotes whose solver status is not VALID/DEGRADED
    or whose IV/forward/strike is unusable (UNUSABLE_IV_EXCLUDED), and expired contracts.
    Slices with fewer than ``min_strikes`` usable strikes are UNAVAILABLE (sparse chain).

    ``as_of_utc``, every ``expiry_ts_utc`` and every ``quote_ts_utc`` must be timezone-aware;
    a naive timestamp anywhere makes the whole surface INVALID_INPUT (no partial surface).
    """
    params: dict[str, ParamValue] = {
        "as_of_utc": _datetime_param(as_of_utc),
        "max_quote_age_seconds": _duration_param(max_quote_age),
        "min_strikes": _int_param(min_strikes),
        "time_basis": "ACT/365F",
    }
    data = [q.model_dump(mode="json") for q in quotes]
    prov = _provenance("IV_SURFACE_OBSERVED", params, data, len(quotes), 0)
    disclosures = (
        AnalyticsDisclosure.NO_WING_EXTRAPOLATION,
        AnalyticsDisclosure.NO_CROSS_MATURITY_INTERPOLATION,
    )
    problem = _first_problem(
        _check_as_of(as_of_utc, optional=False),
        _check_duration("max_quote_age", max_quote_age, optional=False),
        _check_min_int("min_strikes", min_strikes, 1),
    )
    if problem is None:
        for i, q in enumerate(quotes):
            if not _is_aware(q.expiry_ts_utc):
                problem = f"quote[{i}] expiry_ts_utc must be timezone-aware UTC"
                break
            if not _is_aware(q.quote_ts_utc):
                problem = f"quote[{i}] quote_ts_utc must be timezone-aware UTC"
                break
    if problem is not None:
        return IVSurface(
            status=AnalyticsStatus.INVALID_INPUT,
            reason=problem,
            as_of_utc=as_of_utc if isinstance(as_of_utc, datetime) else datetime(1970, 1, 1),
            disclosures=disclosures,
            provenance=prov,
        )

    groups: dict[tuple[datetime, ContractType], list[IVQuote]] = {}
    for q in quotes:
        groups.setdefault((q.expiry_ts_utc, q.contract_type), []).append(q)

    slices: list[IVSmileSlice] = []
    used_total = 0
    for (expiry, ctype), group in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1].value)):
        t_cal = (expiry - as_of_utc).total_seconds() / SECONDS_PER_YEAR_ACT365F
        # R9: a quote observed after as_of_utc is look-ahead and is removed FIRST, before the
        # staleness, usability, strike de-duplication, smile and put-call spread steps.
        future = [q for q in group if q.quote_ts_utc > as_of_utc]
        stale = [q for q in group if q not in future and as_of_utc - q.quote_ts_utc > max_quote_age]
        unusable = [
            q
            for q in group
            if q not in future
            and q not in stale
            and (
                q.iv_status not in _USABLE_IV_STATUSES
                or q.implied_vol is None
                or not math.isfinite(q.implied_vol)
                or q.implied_vol <= 0.0
                or not (math.isfinite(q.forward) and q.forward > 0.0)
                or not (math.isfinite(q.strike) and q.strike > 0.0)
            )
        ]
        usable = [q for q in group if q not in future and q not in stale and q not in unusable]
        warnings: list[AnalyticsWarning] = []
        if future:
            warnings.append(AnalyticsWarning.FUTURE_DATED_QUOTES_EXCLUDED)
        if stale:
            warnings.append(AnalyticsWarning.STALE_QUOTES_EXCLUDED)
        if unusable:
            warnings.append(AnalyticsWarning.UNUSABLE_IV_EXCLUDED)
        by_strike: dict[float, IVQuote] = {}
        duplicate = False
        for q in sorted(usable, key=lambda x: x.strike):
            if q.strike in by_strike:
                duplicate = True
            by_strike[q.strike] = q
        slice_prov = _provenance(
            "IV_SMILE_SLICE",
            {**params, "expiry_ts_utc": expiry.isoformat(), "contract_type": ctype.value},
            [q.model_dump(mode="json") for q in group],
            len(group),
            len(by_strike),
        )
        common = {
            "expiry_ts_utc": expiry,
            "contract_type": ctype,
            "t_cal_years": t_cal,
            "n_excluded": len(future) + len(stale) + len(unusable),
            "disclosures": disclosures,
            "provenance": slice_prov,
        }
        if t_cal <= 0.0:
            slices.append(
                IVSmileSlice(status=AnalyticsStatus.UNAVAILABLE, reason="EXPIRED", **common)
            )
            continue
        if duplicate:
            slices.append(
                IVSmileSlice(
                    status=AnalyticsStatus.INVALID_INPUT,
                    reason="duplicate strike in one (expiry, contract_type) slice",
                    **common,
                )
            )
            continue
        points = []
        for strike, q in by_strike.items():
            degraded = q.iv_status != "VALID"
            points.append(
                IVSurfacePoint(
                    expiry_ts_utc=expiry,
                    t_cal_years=t_cal,
                    strike=strike,
                    forward=q.forward,
                    log_moneyness=math.log(strike / q.forward),
                    contract_type=ctype,
                    implied_vol=q.implied_vol,
                    source=SurfacePointSource.OBSERVED,
                    is_inferred=False,
                    status=AnalyticsStatus.DEGRADED if degraded else AnalyticsStatus.VALID,
                    warnings=(AnalyticsWarning.DEGRADED_SOURCE_IV,) if degraded else (),
                )
            )
        if any(p.status == AnalyticsStatus.DEGRADED for p in points):
            warnings.append(AnalyticsWarning.DEGRADED_SOURCE_IV)
        if len(points) < min_strikes:
            slices.append(
                IVSmileSlice(
                    status=AnalyticsStatus.UNAVAILABLE,
                    reason=f"SPARSE_CHAIN: {len(points)} usable strikes < {min_strikes}",
                    warnings=tuple(warnings),
                    points=tuple(points),
                    n_valid_strikes=len(points),
                    **common,
                )
            )
            continue
        used_total += len(points)
        slices.append(
            IVSmileSlice(
                status=AnalyticsStatus.DEGRADED if warnings else AnalyticsStatus.VALID,
                warnings=tuple(warnings),
                points=tuple(points),
                k_min=points[0].strike,
                k_max=points[-1].strike,
                n_valid_strikes=len(points),
                **common,
            )
        )

    spreads = []
    for expiry in sorted({s.expiry_ts_utc for s in slices}):
        ce = next(
            (s for s in slices if s.expiry_ts_utc == expiry and s.contract_type == ContractType.CE),
            None,
        )
        pe = next(
            (s for s in slices if s.expiry_ts_utc == expiry and s.contract_type == ContractType.PE),
            None,
        )
        if ce is None or pe is None:
            continue
        pe_iv = {p.strike: p.implied_vol for p in pe.points}
        for p in ce.points:
            other = pe_iv.get(p.strike)
            if p.implied_vol is not None and other is not None:
                spreads.append(
                    PutCallIVSpread(
                        expiry_ts_utc=expiry,
                        strike=p.strike,
                        iv_ce=p.implied_vol,
                        iv_pe=other,
                        abs_spread=abs(p.implied_vol - other),
                    )
                )

    statuses = {s.status for s in slices}
    if not slices or statuses <= {AnalyticsStatus.UNAVAILABLE, AnalyticsStatus.INVALID_INPUT}:
        status = AnalyticsStatus.UNAVAILABLE
    elif statuses == {AnalyticsStatus.VALID}:
        status = AnalyticsStatus.VALID
    else:
        status = AnalyticsStatus.DEGRADED
    surface_warnings = tuple(sorted({w for s in slices for w in s.warnings}))
    return IVSurface(
        status=status,
        warnings=surface_warnings,
        reason=None if slices else "no quotes",
        as_of_utc=as_of_utc,
        slices=tuple(slices),
        put_call_spreads=tuple(spreads),
        disclosures=disclosures,
        provenance=prov.model_copy(update={"n_used": used_total}),
    )


def interpolate_smile(
    smile: IVSmileSlice, strike: float, forward: float | None = None
) -> IVSurfacePoint:
    """IV at ``strike`` inside one smile slice: observed if quoted, else linear in log-moneyness.

    Returns ``UNAVAILABLE`` with reason ``UNAVAILABLE_OUTSIDE_SUPPORT`` outside ``[k_min, k_max]``
    (no wing extrapolation) and ``UNAVAILABLE`` for sparse/invalid slices. Interpolated points are
    tagged ``source=INTERPOLATED``, ``is_inferred=True``, ``method=INTERIOR_LINEAR_LOG_M``.
    """
    fallback = smile.points[0].forward if smile.points else None
    fwd: float = forward if forward is not None else (fallback if fallback is not None else 1.0)

    def unavailable(reason: str) -> IVSurfacePoint:
        ok = math.isfinite(strike) and strike > 0 and math.isfinite(fwd) and fwd > 0
        lm = math.log(strike / fwd) if ok else None
        return IVSurfacePoint(
            expiry_ts_utc=smile.expiry_ts_utc,
            t_cal_years=smile.t_cal_years,
            strike=strike,
            forward=fwd if math.isfinite(fwd) else None,
            log_moneyness=lm,
            contract_type=smile.contract_type,
            implied_vol=None,
            source=SurfacePointSource.INTERPOLATED,
            is_inferred=True,
            method=None,
            status=AnalyticsStatus.UNAVAILABLE,
            reason=reason,
        )

    if smile.status not in (AnalyticsStatus.VALID, AnalyticsStatus.DEGRADED):
        return unavailable(f"SLICE_{smile.status.value}")
    if not (math.isfinite(strike) and strike > 0 and math.isfinite(fwd) and fwd > 0):
        return unavailable("INVALID_STRIKE_OR_FORWARD")
    assert smile.k_min is not None and smile.k_max is not None
    if strike < smile.k_min or strike > smile.k_max:
        return unavailable("UNAVAILABLE_OUTSIDE_SUPPORT")
    for p in smile.points:
        if p.strike == strike:
            return p
    lower = max((p for p in smile.points if p.strike < strike), key=lambda p: p.strike)
    upper = min((p for p in smile.points if p.strike > strike), key=lambda p: p.strike)
    assert lower.implied_vol is not None and upper.implied_vol is not None
    x0, x1 = math.log(lower.strike / fwd), math.log(upper.strike / fwd)
    x = math.log(strike / fwd)
    weight = (x - x0) / (x1 - x0)
    iv = lower.implied_vol + weight * (upper.implied_vol - lower.implied_vol)
    degraded = AnalyticsStatus.DEGRADED in (lower.status, upper.status)
    return IVSurfacePoint(
        expiry_ts_utc=smile.expiry_ts_utc,
        t_cal_years=smile.t_cal_years,
        strike=strike,
        forward=fwd,
        log_moneyness=x,
        contract_type=smile.contract_type,
        implied_vol=iv,
        source=SurfacePointSource.INTERPOLATED,
        is_inferred=True,
        method=INTERPOLATION_METHOD,
        status=AnalyticsStatus.DEGRADED if degraded else AnalyticsStatus.VALID,
        warnings=(AnalyticsWarning.DEGRADED_SOURCE_IV,) if degraded else (),
    )


def surface_lookup(
    surface: IVSurface,
    *,
    expiry_ts_utc: datetime,
    contract_type: ContractType,
    strike: float,
    forward: float | None = None,
) -> IVSurfacePoint:
    """Look up an IV on an observed expiry; unobserved expiries are never interpolated."""
    smile = next(
        (
            s
            for s in surface.slices
            if s.expiry_ts_utc == expiry_ts_utc and s.contract_type == contract_type
        ),
        None,
    )
    if smile is None:
        return IVSurfacePoint(
            expiry_ts_utc=expiry_ts_utc,
            t_cal_years=(expiry_ts_utc - surface.as_of_utc).total_seconds()
            / SECONDS_PER_YEAR_ACT365F,
            strike=strike,
            forward=forward,
            log_moneyness=None,
            contract_type=contract_type,
            implied_vol=None,
            source=SurfacePointSource.INTERPOLATED,
            is_inferred=True,
            status=AnalyticsStatus.UNAVAILABLE,
            reason="NO_OBSERVED_EXPIRY_NO_CROSS_MATURITY_INTERPOLATION",
        )
    return interpolate_smile(smile, strike, forward)
