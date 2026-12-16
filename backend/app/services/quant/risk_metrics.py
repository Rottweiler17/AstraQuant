"""Sprint 3B.4 Value-at-Risk, Expected Shortfall and VaR backtesting (pure math).

Conventions (SPRINT3B_MATHEMATICAL_SPECIFICATION.md §8.1):
- Portfolio PnL over the horizon: ``PnL = V(t0 + h_cal, S_h) - V(t0, S_0)`` in INR, where
  ``h_cal`` is the explicit calendar horizon used for option time decay. Loss ``L = -PnL``.
- ``VaR_a = Q_a(L)`` (positive = loss), ``ES_a = E[L | L >= VaR_a]``; ``a`` is the confidence
  level in {0.95, 0.99}; the tail probability is ``1 - a``. Empirical quantiles use NumPy
  ``method="linear"``.
- Options are FULLY repriced per scenario with the approved 3B.1/3B.2 ``pricing.model_price``
  (IV held constant = sticky strike; rate held constant; both disclosed). Parametric VaR is
  restricted to linear books.
- No implicit square-root-of-time scaling: ``SQRT_TIME_IID`` is allowed only for parametric
  NORMAL VaR of a linear book when Ljung-Box shows no autocorrelation in returns or squared
  returns (p >= 0.05); otherwise ``UNSUPPORTED_ASSUMPTION``.
- Point-in-time: every observation and market input must be at or before ``as_of_utc``.
  Future-dated data, gaps, non-finite values and invalid distributions fail closed; outliers
  are counted, never trimmed or winsorized.
- VaR/ES are P-measure quantities; Q-measure scenarios are refused.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
from numpy.typing import NDArray
from scipy import stats
from scipy.special import xlogy
from statsmodels.stats.diagnostic import acorr_ljungbox

from backend.app.domain.enums import ContractType
from backend.app.domain.quant import PricingModel, RateProvenance
from backend.app.domain.risk import (
    BacktestObservation,
    BacktestResult,
    ConvergencePoint,
    HorizonMethod,
    MarketInput,
    OptionPosition,
    ParamValue,
    Position,
    PositionPnL,
    ProbabilityMeasure,
    ReturnObservation,
    RiskDisclosure,
    RiskMethod,
    RiskProvenance,
    RiskStatus,
    RiskWarning,
    SimulationOutput,
    UnderlyingKind,
    UnderlyingPosition,
    VaRESResult,
    risk_inputs_sha256,
    software_versions,
)
from backend.app.services.quant.monte_carlo import (
    _param,
    finite,
    is_aware,
    is_int,
    is_real,
    market_input_problem,
    rate_problem,
    rate_warnings,
)
from backend.app.services.quant.pricing import (
    QuantInputError,
    contract_days_from_year_fraction,
    model_price,
    year_fraction_act365f,
)

SUPPORTED_CONFIDENCE = (0.95, 0.99)
RECOMMENDED_OBSERVATIONS = 250
MIN_OBSERVATIONS_FLOOR = 30
MIN_TAIL_OBSERVATIONS = 10
LJUNG_BOX_ALPHA = 0.05
LJUNG_BOX_MAX_LAG = 10
OUTLIER_MAD_MULTIPLE = 5.0
MC_MAX_RELATIVE_CI_WIDTH = 0.25
BACKTEST_MIN_OBSERVATIONS = 100
DEFAULT_MAX_GAP = timedelta(days=5)


# ------------------------------------------------------------------------ closed forms


def normal_var_es(mu: float, sigma: float, confidence: float) -> tuple[float, float]:
    """Loss VaR/ES of a unit LONG exposure to ``R ~ N(mu, sigma^2)``: ``L = -R``.

    ``VaR = -mu + sigma z_a``, ``ES = -mu + sigma phi(z_a) / (1 - a)``.
    """
    z = float(stats.norm.ppf(confidence))
    return -mu + sigma * z, -mu + sigma * float(stats.norm.pdf(z)) / (1.0 - confidence)


def student_t_var_es(loc: float, scale: float, df: float, confidence: float) -> tuple[float, float]:
    """Loss VaR/ES of a unit LONG exposure to ``R = loc + scale T_df`` (``df > 2`` required).

    ``VaR = -loc + scale q``, ``ES = -loc + scale f(q) / (1 - a) (df + q^2) / (df - 1)`` with
    ``q = t_df^{-1}(a)`` and ``f`` the standard Student-t density.
    """
    if not (math.isfinite(df) and df > 2.0):
        raise ValueError("Student-t VaR/ES requires finite df > 2 (finite variance)")
    q = float(stats.t.ppf(confidence, df))
    es_std = float(stats.t.pdf(q, df)) / (1.0 - confidence) * (df + q * q) / (df - 1.0)
    return -loc + scale * q, -loc + scale * es_std


def empirical_var_es(
    losses: NDArray[np.float64], confidence: float
) -> tuple[float, float, int, float, float, float | None]:
    """Empirical ``(VaR, ES, n_tail, var_ci_low, var_ci_high, es_se)`` of a loss sample.

    The VaR 95 % CI is the distribution-free binomial order-statistic interval.
    """
    n = losses.size
    var = float(np.quantile(losses, confidence, method="linear"))
    tail = losses[losses >= var]
    es = float(tail.mean())
    ordered = np.sort(losses)
    lo = int(stats.binom.ppf(0.025, n, confidence))
    hi = int(stats.binom.ppf(0.975, n, confidence)) + 1
    ci_low = float(ordered[min(max(lo, 1), n) - 1])
    ci_high = float(ordered[min(max(hi, 1), n) - 1])
    es_se = float(tail.std(ddof=1) / math.sqrt(tail.size)) if tail.size >= 2 else None
    return var, es, int(tail.size), ci_low, ci_high, es_se


def ljung_box_pvalue(x: NDArray[np.float64]) -> float | None:
    lag = min(LJUNG_BOX_MAX_LAG, x.size // 5)
    if lag < 1 or float(np.std(x)) == 0.0:
        return None
    lb = acorr_ljungbox(x, lags=[lag], return_df=True)
    p = float(lb["lb_pvalue"].iloc[0])
    return p if math.isfinite(p) else None


def robust_outlier_count(x: NDArray[np.float64]) -> int:
    """Observations beyond ``5 * 1.4826 * MAD`` from the median (reported, never removed)."""
    med = float(np.median(x))
    mad = 1.4826 * float(np.median(np.abs(x - med)))
    if mad == 0.0:
        return 0
    return int(np.sum(np.abs(x - med) > OUTLIER_MAD_MULTIPLE * mad))


# ----------------------------------------------------------------------- portfolio


@dataclass(frozen=True)
class _OptionContext:
    position: OptionPosition
    t0: float
    t_h: float
    rate_cc: float


@dataclass(frozen=True)
class _Portfolio:
    positions: tuple[Position, ...]
    options: dict[str, _OptionContext]
    warnings: tuple[RiskWarning, ...]


class _Fail(Exception):
    def __init__(self, status: RiskStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _check_common(as_of_utc: datetime, confidence: float, horizon_calendar: timedelta) -> None:
    if not is_aware(as_of_utc):
        raise _Fail(RiskStatus.INVALID_INPUT, "as_of_utc must be timezone-aware")
    if not (is_real(confidence) and confidence in SUPPORTED_CONFIDENCE):
        raise _Fail(
            RiskStatus.INVALID_INPUT,
            f"confidence must be one of {SUPPORTED_CONFIDENCE} (got {confidence!r})",
        )
    if not (isinstance(horizon_calendar, timedelta) and horizon_calendar > timedelta(0)):
        raise _Fail(
            RiskStatus.INVALID_INPUT,
            f"horizon_calendar must be a positive timedelta (got {horizon_calendar!r})",
        )


def _validate_portfolio(
    positions: Sequence[Position],
    *,
    underlying_kind: UnderlyingKind,
    as_of_utc: datetime,
    horizon_calendar: timedelta,
    option_rates: Mapping[str, RateProvenance] | None,
) -> _Portfolio:
    if not isinstance(underlying_kind, UnderlyingKind):
        raise _Fail(RiskStatus.INVALID_INPUT, "underlying_kind must be SPOT or FUTURES")
    if isinstance(positions, str | bytes) or not isinstance(positions, Sequence) or not positions:
        raise _Fail(RiskStatus.INVALID_INPUT, "positions must be a non-empty sequence")
    rates = dict(option_rates or {})
    seen: set[str] = set()
    options: dict[str, _OptionContext] = {}
    warnings: list[RiskWarning] = []
    horizon_end = as_of_utc + horizon_calendar
    expected_model = (
        PricingModel.BLACK76 if underlying_kind == UnderlyingKind.FUTURES else PricingModel.BSM
    )
    for i, pos in enumerate(positions):
        if not isinstance(pos, UnderlyingPosition | OptionPosition):
            raise _Fail(RiskStatus.INVALID_INPUT, f"positions[{i}] is not a supported position")
        if not pos.position_id.strip() or pos.position_id in seen:
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                f"positions[{i}].position_id must be non-blank and unique",
            )
        seen.add(pos.position_id)
        if not finite(pos.quantity):
            raise _Fail(RiskStatus.INVALID_INPUT, f"positions[{i}].quantity must be finite")
        if isinstance(pos, UnderlyingPosition):
            continue
        pid = pos.position_id
        if pos.contract_type not in (ContractType.CE, ContractType.PE):
            raise _Fail(RiskStatus.INVALID_INPUT, f"option {pid}: contract_type must be CE/PE")
        if not (finite(pos.strike) and pos.strike > 0):
            raise _Fail(RiskStatus.INVALID_INPUT, f"option {pid}: strike must be finite and > 0")
        if not is_aware(pos.expiry_ts_utc):
            raise _Fail(RiskStatus.INVALID_INPUT, f"option {pid}: expiry must be timezone-aware")
        if pos.model != expected_model:
            raise _Fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                f"option {pid}: {pos.model.value} is inconsistent with a "
                f"{underlying_kind.value} underlying (expected {expected_model.value})",
            )
        if pos.model == PricingModel.BLACK76 and pos.dividend_yield not in (None, 0.0):
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                f"option {pid}: dividend_yield is not applicable to Black-76",
            )
        if pos.model == PricingModel.BSM and not finite(pos.dividend_yield):
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                f"option {pid}: BSM requires an explicit finite dividend_yield (0.0 allowed)",
            )
        if pos.expiry_ts_utc <= horizon_end:
            raise _Fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                f"OPTION_EXPIRES_WITHIN_HORIZON: option {pid} expires at "
                f"{pos.expiry_ts_utc.isoformat()}, at or before the horizon end "
                f"{horizon_end.isoformat()} (settlement within the horizon is not modelled)",
            )
        problem = market_input_problem(f"option {pid} implied_vol", pos.implied_vol, as_of_utc)
        if problem is None and not pos.implied_vol.value > 0:
            problem = f"option {pid}: implied_vol.value must be > 0"
        if problem is not None:
            raise _Fail(RiskStatus.INVALID_INPUT, problem)
        rate = rates.get(pid)
        if not isinstance(rate, RateProvenance):
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                f"option {pid}: a RateProvenance is required in option_rates (no raw rates)",
            )
        problem = rate_problem(rate, as_of_utc)
        if problem is not None:
            raise _Fail(RiskStatus.INVALID_INPUT, f"option {pid}: {problem}")
        t0 = year_fraction_act365f(as_of_utc, pos.expiry_ts_utc)
        days = contract_days_from_year_fraction(t0)
        if rate.contract_days != days:
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                f"RATE_CONTRACT_DAYS_MISMATCH: option {pid} rate provenance resolved for "
                f"{rate.contract_days} days but the option has {days} days to expiry",
            )
        for w in rate_warnings(rate):
            if w not in warnings:
                warnings.append(w)
        options[pid] = _OptionContext(
            position=pos,
            t0=t0,
            t_h=year_fraction_act365f(horizon_end, pos.expiry_ts_utc),
            rate_cc=rate.rate_cc,
        )
    unknown = sorted(set(rates) - set(options))
    if unknown:
        raise _Fail(
            RiskStatus.INVALID_INPUT,
            f"option_rates has entries for non-option positions: {unknown}",
        )
    return _Portfolio(tuple(positions), options, tuple(warnings))


def _option_value(ctx: _OptionContext, underlying: float, t: float) -> float:
    pos = ctx.position
    return model_price(
        pos.model,
        pos.contract_type,
        underlying,
        pos.strike,
        t,
        ctx.rate_cc,
        pos.implied_vol.value,
        pos.dividend_yield,
    )


def reprice_portfolio(
    portfolio: _Portfolio, s0: float, scenarios: NDArray[np.float64]
) -> tuple[NDArray[np.float64], tuple[PositionPnL, ...], float]:
    """Full revaluation: per-scenario portfolio PnL, per-position PnL summary and ``V(t0)``."""
    total = np.zeros(scenarios.size)
    summaries: list[PositionPnL] = []
    v0_total = 0.0
    for pos in portfolio.positions:
        if isinstance(pos, UnderlyingPosition):
            v0 = pos.quantity * s0
            pnl = pos.quantity * (scenarios - s0)
        else:
            ctx = portfolio.options[pos.position_id]
            try:
                unit0 = _option_value(ctx, s0, ctx.t0)
                unit_h = np.fromiter(
                    (_option_value(ctx, float(s), ctx.t_h) for s in scenarios),
                    dtype=np.float64,
                    count=scenarios.size,
                )
            except QuantInputError as exc:
                raise _Fail(
                    RiskStatus.UNAVAILABLE,
                    f"option {pos.position_id} repricing failed ({exc.code}): {exc}",
                ) from exc
            v0 = pos.quantity * unit0
            pnl = pos.quantity * (unit_h - unit0)
        total += pnl
        v0_total += v0
        summaries.append(
            PositionPnL(
                position_id=pos.position_id,
                value_t0=float(v0),
                mean_pnl=float(pnl.mean()),
                min_pnl=float(pnl.min()),
                max_pnl=float(pnl.max()),
            )
        )
    return total, tuple(summaries), v0_total


def _positions_payload(positions: Sequence[object]) -> list[object]:
    return [p.model_dump(mode="json") if hasattr(p, "model_dump") else repr(p) for p in positions]


def _rates_payload(option_rates: Mapping[str, RateProvenance] | None) -> dict[str, object]:
    return {
        str(k): (v.model_dump(mode="json") if isinstance(v, RateProvenance) else repr(v))
        for k, v in (option_rates or {}).items()
    }


def _sources(
    underlying: MarketInput | None,
    positions: Sequence[object],
    option_rates: Mapping[str, RateProvenance] | None,
    extra: Sequence[str] = (),
) -> tuple[str, ...]:
    out: list[str] = list(extra)
    if isinstance(underlying, MarketInput):
        out.append(underlying.source_reference)
    for p in positions:
        if isinstance(p, OptionPosition):
            out.append(p.implied_vol.source_reference)
    for r in (option_rates or {}).values():
        if isinstance(r, RateProvenance):
            out.append(r.source_reference)
    return tuple(dict.fromkeys(x for x in out if isinstance(x, str)))


# ------------------------------------------------------------------------- returns


def _validate_returns(
    returns: Sequence[ReturnObservation], as_of_utc: datetime, max_gap: timedelta
) -> NDArray[np.float64]:
    if isinstance(returns, str | bytes) or not isinstance(returns, Sequence):
        raise _Fail(RiskStatus.INVALID_INPUT, "returns must be a sequence of ReturnObservation")
    if not (isinstance(max_gap, timedelta) and max_gap > timedelta(0)):
        raise _Fail(RiskStatus.INVALID_INPUT, "max_gap must be a positive timedelta")
    values: list[float] = []
    future: list[str] = []
    prev: datetime | None = None
    for i, obs in enumerate(returns):
        if not isinstance(obs, ReturnObservation):
            raise _Fail(RiskStatus.INVALID_INPUT, f"returns[{i}] is not a ReturnObservation")
        if not is_aware(obs.ts_utc):
            raise _Fail(RiskStatus.INVALID_INPUT, f"returns[{i}].ts_utc must be timezone-aware")
        if not finite(obs.simple_return) or obs.simple_return <= -1.0:
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                f"returns[{i}].simple_return must be finite and > -1 "
                f"(got {obs.simple_return!r}); non-finite data is never dropped silently",
            )
        if prev is not None:
            if obs.ts_utc <= prev:
                raise _Fail(
                    RiskStatus.INVALID_INPUT,
                    f"returns[{i}].ts_utc must be strictly increasing",
                )
            if obs.ts_utc - prev > max_gap:
                raise _Fail(
                    RiskStatus.UNAVAILABLE,
                    f"RETURN_GAP: {obs.ts_utc - prev} between returns[{i - 1}] and "
                    f"returns[{i}] exceeds max_gap={max_gap}",
                )
        if obs.ts_utc > as_of_utc:
            future.append(f"returns[{i}] ts_utc={obs.ts_utc.isoformat()}")
        prev = obs.ts_utc
        values.append(float(obs.simple_return))
    if future:
        more = f" (+{len(future) - 5} more)" if len(future) > 5 else ""
        raise _Fail(
            RiskStatus.INVALID_INPUT,
            f"FUTURE_DATED_OBSERVATION: {len(future)} return(s) after "
            f"as_of_utc={as_of_utc.isoformat()} (look-ahead; not filtered): "
            + "; ".join(future[:5])
            + more,
        )
    if prev is not None and as_of_utc - prev > max_gap:
        raise _Fail(
            RiskStatus.UNAVAILABLE,
            f"STALE_RETURNS: last return at {prev.isoformat()} is more than max_gap={max_gap} "
            f"before as_of_utc={as_of_utc.isoformat()}",
        )
    return np.asarray(values, dtype=np.float64)


def _horizon_returns(
    r: NDArray[np.float64], method: HorizonMethod, h: int
) -> tuple[NDArray[np.float64], list[RiskWarning]]:
    if method == HorizonMethod.SINGLE_PERIOD:
        if h != 1:
            raise _Fail(RiskStatus.INVALID_INPUT, "SINGLE_PERIOD requires horizon_periods == 1")
        return r, []
    if method == HorizonMethod.OVERLAPPING_H_PERIOD:
        if h < 2:
            raise _Fail(
                RiskStatus.INVALID_INPUT, "OVERLAPPING_H_PERIOD requires horizon_periods >= 2"
            )
        log_growth = np.log1p(r)
        csum = np.concatenate([[0.0], np.cumsum(log_growth)])
        return np.expm1(csum[h:] - csum[:-h]), [RiskWarning.OVERLAPPING_RETURNS]
    raise _Fail(RiskStatus.INVALID_INPUT, f"unsupported horizon_method {method!r} here")


def _check_sample(n: int, min_observations: int) -> list[RiskWarning]:
    if n < min_observations:
        raise _Fail(
            RiskStatus.INSUFFICIENT_SAMPLE,
            f"{n} horizon observations < min_observations={min_observations}",
        )
    return [RiskWarning.BELOW_RECOMMENDED_SAMPLE] if n < RECOMMENDED_OBSERVATIONS else []


def _check_min_obs(min_observations: int) -> None:
    if not (is_int(min_observations) and min_observations >= MIN_OBSERVATIONS_FLOOR):
        raise _Fail(
            RiskStatus.INVALID_INPUT,
            f"min_observations must be an integer >= {MIN_OBSERVATIONS_FLOOR}",
        )


def _status(warnings: Sequence[RiskWarning]) -> RiskStatus:
    return RiskStatus.DEGRADED if warnings else RiskStatus.VALID


def _dedupe(items: Sequence[RiskWarning]) -> tuple[RiskWarning, ...]:
    return tuple(dict.fromkeys(items))


# ---------------------------------------------------------------------- historical


def historical_var_es(
    returns: Sequence[ReturnObservation],
    *,
    positions: Sequence[Position],
    underlying: MarketInput,
    underlying_kind: UnderlyingKind,
    as_of_utc: datetime,
    confidence: float,
    horizon_method: HorizonMethod,
    horizon_periods: int,
    horizon_calendar: timedelta,
    option_rates: Mapping[str, RateProvenance] | None = None,
    min_observations: int = RECOMMENDED_OBSERVATIONS,
    max_gap: timedelta = DEFAULT_MAX_GAP,
) -> VaRESResult:
    """Historical-simulation VaR/ES with full revaluation of every position per scenario.

    Scenario ``k``: ``S_h = S_0 (1 + R_k)`` where ``R_k`` is a historical single-period return
    or a compounded overlapping ``h``-period return. Never raises on invalid inputs.
    """
    params: dict[str, ParamValue] = {
        "method": RiskMethod.HISTORICAL.value,
        "underlying_kind": _param(getattr(underlying_kind, "value", underlying_kind)),
        "underlying": _param(underlying.value),
        "underlying_observed_ts_utc": _param(underlying.observed_ts_utc),
        "as_of_utc": _param(as_of_utc),
        "confidence": _param(confidence),
        "horizon_method": _param(getattr(horizon_method, "value", horizon_method)),
        "horizon_periods": _param(horizon_periods),
        "horizon_calendar_seconds": _horizon_seconds(horizon_calendar),
        "min_observations": _param(min_observations),
        "max_gap_seconds": _horizon_seconds(max_gap),
        "quantile_method": "numpy.quantile(linear)",
        "repricing": "FULL_REVALUATION",
    }
    data = {
        "returns": [[_canonical_ts(o), _canonical_ret(o)] for o in returns],
        "positions": _positions_payload(positions),
        "option_rates": _rates_payload(option_rates),
    }
    ctx = _ResultContext(
        method=RiskMethod.HISTORICAL,
        estimator="HISTORICAL_VAR_ES",
        params=params,
        data=data,
        confidence=confidence,
        horizon_method=horizon_method,
        horizon_periods=horizon_periods,
        horizon_calendar=horizon_calendar,
        n_input=len(returns) if isinstance(returns, Sequence) else 0,
        sources=_sources(underlying, positions, option_rates),
        disclosures=(
            RiskDisclosure.HISTORICAL_PAST_NOT_PREDICTIVE,
            RiskDisclosure.FULL_REVALUATION,
            RiskDisclosure.STICKY_STRIKE_IV,
            RiskDisclosure.RATE_HELD_CONSTANT,
        ),
    )
    try:
        _check_common(as_of_utc, confidence, horizon_calendar)
        _check_min_obs(min_observations)
        if not isinstance(horizon_method, HorizonMethod) or not is_int(horizon_periods):
            raise _Fail(RiskStatus.INVALID_INPUT, "horizon_method / horizon_periods invalid")
        if horizon_method == HorizonMethod.SQRT_TIME_IID:
            raise _Fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "square-root-of-time scaling is not applied to historical simulation; use "
                "OVERLAPPING_H_PERIOD returns or a SIMULATED_HORIZON Monte Carlo",
            )
        if horizon_method == HorizonMethod.SIMULATED_HORIZON:
            raise _Fail(RiskStatus.INVALID_INPUT, "SIMULATED_HORIZON applies to Monte Carlo")
        problem = market_input_problem("underlying", underlying, as_of_utc)
        if problem is None and not underlying.value > 0:
            problem = "underlying.value must be > 0"
        if problem is not None:
            raise _Fail(RiskStatus.INVALID_INPUT, problem)
        portfolio = _validate_portfolio(
            positions,
            underlying_kind=underlying_kind,
            as_of_utc=as_of_utc,
            horizon_calendar=horizon_calendar,
            option_rates=option_rates,
        )
        r = _validate_returns(returns, as_of_utc, max_gap)
        if r.size < 2:
            raise _Fail(RiskStatus.INSUFFICIENT_SAMPLE, f"{r.size} returns")
        r_h, warnings = _horizon_returns(r, horizon_method, horizon_periods)
        warnings += _check_sample(int(r_h.size), min_observations)
        s0 = float(underlying.value)
        scenarios = s0 * (1.0 + r_h)
        pnl, pos_pnl, v0 = reprice_portfolio(portfolio, s0, scenarios)
        return ctx.empirical(
            pnl,
            warnings=[*portfolio.warnings, *warnings],
            position_pnl=pos_pnl,
            v0=v0,
            n_used=int(r.size),
            ljung_box=ljung_box_pvalue(r),
            outliers=robust_outlier_count(r),
        )
    except _Fail as exc:
        return ctx.fail(exc)


# ---------------------------------------------------------------------- parametric


def parametric_var_es(
    returns: Sequence[ReturnObservation],
    *,
    positions: Sequence[Position],
    underlying: MarketInput,
    underlying_kind: UnderlyingKind,
    as_of_utc: datetime,
    confidence: float,
    distribution: RiskMethod,
    horizon_method: HorizonMethod,
    horizon_periods: int,
    horizon_calendar: timedelta,
    min_observations: int = RECOMMENDED_OBSERVATIONS,
    max_gap: timedelta = DEFAULT_MAX_GAP,
) -> VaRESResult:
    """Parametric (Normal or Student-t MLE) VaR/ES of a LINEAR book ``PnL = E R``.

    ``E = sum(quantity) * S_0``. Option books are refused (nonlinear: use historical or Monte
    Carlo full revaluation). Never raises on invalid inputs.
    """
    params: dict[str, ParamValue] = {
        "method": _param(getattr(distribution, "value", distribution)),
        "underlying_kind": _param(getattr(underlying_kind, "value", underlying_kind)),
        "underlying": _param(underlying.value),
        "underlying_observed_ts_utc": _param(underlying.observed_ts_utc),
        "as_of_utc": _param(as_of_utc),
        "confidence": _param(confidence),
        "horizon_method": _param(getattr(horizon_method, "value", horizon_method)),
        "horizon_periods": _param(horizon_periods),
        "horizon_calendar_seconds": _horizon_seconds(horizon_calendar),
        "min_observations": _param(min_observations),
        "max_gap_seconds": _horizon_seconds(max_gap),
        "estimation": "sample mean/std(ddof=1) | scipy.stats.t.fit MLE",
    }
    data = {
        "returns": [[_canonical_ts(o), _canonical_ret(o)] for o in returns],
        "positions": _positions_payload(positions),
    }
    method = (
        distribution
        if distribution in (RiskMethod.PARAMETRIC_NORMAL, RiskMethod.PARAMETRIC_STUDENT_T)
        else RiskMethod.PARAMETRIC_NORMAL
    )
    disclosures: tuple[RiskDisclosure, ...] = (RiskDisclosure.HISTORICAL_PAST_NOT_PREDICTIVE,)
    if horizon_method == HorizonMethod.SQRT_TIME_IID:
        disclosures += (RiskDisclosure.SQRT_TIME_IID_APPROXIMATION,)
    ctx = _ResultContext(
        method=method,
        estimator=f"{method.value}_VAR_ES",
        params=params,
        data=data,
        confidence=confidence,
        horizon_method=horizon_method,
        horizon_periods=horizon_periods,
        horizon_calendar=horizon_calendar,
        n_input=len(returns) if isinstance(returns, Sequence) else 0,
        sources=_sources(underlying, positions, None),
        disclosures=disclosures,
    )
    try:
        if distribution not in (RiskMethod.PARAMETRIC_NORMAL, RiskMethod.PARAMETRIC_STUDENT_T):
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                "distribution must be PARAMETRIC_NORMAL or PARAMETRIC_STUDENT_T",
            )
        _check_common(as_of_utc, confidence, horizon_calendar)
        _check_min_obs(min_observations)
        if not isinstance(horizon_method, HorizonMethod) or not is_int(horizon_periods):
            raise _Fail(RiskStatus.INVALID_INPUT, "horizon_method / horizon_periods invalid")
        problem = market_input_problem("underlying", underlying, as_of_utc)
        if problem is None and not underlying.value > 0:
            problem = "underlying.value must be > 0"
        if problem is not None:
            raise _Fail(RiskStatus.INVALID_INPUT, problem)
        if isinstance(positions, Sequence) and any(
            isinstance(p, OptionPosition) for p in positions
        ):
            raise _Fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "parametric VaR/ES is linear; option positions require full revaluation "
                "(historical or Monte Carlo)",
            )
        _validate_portfolio(
            positions,
            underlying_kind=underlying_kind,
            as_of_utc=as_of_utc,
            horizon_calendar=horizon_calendar,
            option_rates=None,
        )
        s0 = float(underlying.value)
        exposure = float(sum(p.quantity for p in positions)) * s0
        if exposure == 0.0:
            raise _Fail(RiskStatus.INVALID_INPUT, "net linear exposure is zero")
        r = _validate_returns(returns, as_of_utc, max_gap)
        if r.size < 2:
            raise _Fail(RiskStatus.INSUFFICIENT_SAMPLE, f"{r.size} returns")
        lb_r = ljung_box_pvalue(r)
        scale_h = 1.0
        warnings: list[RiskWarning] = []
        if horizon_method == HorizonMethod.SQRT_TIME_IID:
            if not (is_int(horizon_periods) and horizon_periods >= 1):
                raise _Fail(RiskStatus.INVALID_INPUT, "SQRT_TIME_IID requires horizon_periods >= 1")
            if distribution != RiskMethod.PARAMETRIC_NORMAL:
                raise _Fail(
                    RiskStatus.UNSUPPORTED_ASSUMPTION,
                    "square-root-of-time scaling is only defined here for the Normal "
                    "distribution (Student-t is not closed under summation)",
                )
            lb_sq = ljung_box_pvalue(r * r)
            if lb_r is None or lb_sq is None or min(lb_r, lb_sq) < LJUNG_BOX_ALPHA:
                raise _Fail(
                    RiskStatus.UNSUPPORTED_ASSUMPTION,
                    f"SQRT_TIME_IID refused: Ljung-Box p(returns)={lb_r}, "
                    f"p(squared returns)={lb_sq}; i.i.d. evidence requires both >= "
                    f"{LJUNG_BOX_ALPHA}",
                )
            r_h = r
            scale_h = float(horizon_periods)
        else:
            r_h, warnings = _horizon_returns(r, horizon_method, horizon_periods)
        warnings += _check_sample(int(r_h.size), min_observations)
        abs_e = abs(exposure)
        sign = 1.0 if exposure > 0 else -1.0
        dist: dict[str, float]
        if distribution == RiskMethod.PARAMETRIC_NORMAL:
            mu, sd = float(r_h.mean()), float(r_h.std(ddof=1))
            if not (math.isfinite(sd) and sd > 0):
                raise _Fail(RiskStatus.UNSUPPORTED_ASSUMPTION, "zero or non-finite volatility")
            mu_h, sd_h = mu * scale_h, sd * math.sqrt(scale_h)
            # loss of exposure E: L = -E R  ~  N(-E mu, (|E| sd)^2) = |E| * N(-sign mu, sd^2)
            var_u, es_u = normal_var_es(sign * mu_h, sd_h, confidence)
            dist = {"mu": mu, "sigma": sd, "mu_horizon": mu_h, "sigma_horizon": sd_h}
            mean_pnl = exposure * mu_h
        else:
            try:
                df, loc, scale = (float(v) for v in stats.t.fit(r_h))
            except (ValueError, RuntimeError, FloatingPointError) as exc:
                raise _Fail(RiskStatus.UNAVAILABLE, f"Student-t MLE failed: {exc}") from exc
            if not all(math.isfinite(v) for v in (df, loc, scale)) or scale <= 0:
                raise _Fail(RiskStatus.INVALID_INPUT, "INVALID_DISTRIBUTION: non-finite t fit")
            if df <= 2.0:
                raise _Fail(
                    RiskStatus.UNSUPPORTED_ASSUMPTION,
                    f"INVALID_DISTRIBUTION: fitted Student-t df={df:.4g} <= 2 (infinite "
                    "variance); ES and VaR are not reported",
                )
            var_u, es_u = student_t_var_es(sign * loc, scale, df, confidence)
            dist = {"df": df, "loc": loc, "scale": scale}
            mean_pnl = exposure * loc
        n_used = int(r.size)
        return ctx.closed_form(
            var=abs_e * var_u,
            es=abs_e * es_u,
            mean_pnl=mean_pnl,
            v0=exposure,
            dist=dist,
            warnings=warnings,
            n_scenarios=int(r_h.size),
            n_used=n_used,
            ljung_box=lb_r,
            outliers=robust_outlier_count(r),
        )
    except _Fail as exc:
        return ctx.fail(exc)


# --------------------------------------------------------------------- Monte Carlo


def monte_carlo_var_es(
    simulation: SimulationOutput,
    *,
    positions: Sequence[Position],
    as_of_utc: datetime,
    confidence: float,
    horizon_calendar: timedelta,
    option_rates: Mapping[str, RateProvenance] | None = None,
) -> VaRESResult:
    """Monte Carlo VaR/ES from P-measure GBM scenarios with full revaluation per scenario.

    ``simulation`` must come from ``simulate_gbm(measure=P, antithetic=False)`` at the same
    ``as_of_utc``; its horizon is the simulated dynamics horizon, ``horizon_calendar`` is the
    calendar time used for option decay. Q-measure scenarios are refused.
    """
    summary = simulation.summary
    params: dict[str, ParamValue] = {
        "method": RiskMethod.MONTE_CARLO_GBM.value,
        "simulation_inputs_sha256": summary.provenance.inputs_sha256,
        "as_of_utc": _param(as_of_utc),
        "confidence": _param(confidence),
        "horizon_calendar_seconds": _horizon_seconds(horizon_calendar),
        "quantile_method": "numpy.quantile(linear)",
        "repricing": "FULL_REVALUATION",
    }
    data = {
        "positions": _positions_payload(positions),
        "option_rates": _rates_payload(option_rates),
    }
    ctx = _ResultContext(
        method=RiskMethod.MONTE_CARLO_GBM,
        estimator="MONTE_CARLO_VAR_ES",
        params=params,
        data=data,
        confidence=confidence,
        horizon_method=HorizonMethod.SIMULATED_HORIZON,
        horizon_periods=summary.n_steps,
        horizon_calendar=horizon_calendar,
        n_input=summary.n_paths,
        sources=_sources(None, positions, option_rates, summary.provenance.source_references),
        disclosures=(
            RiskDisclosure.SIMULATED_SCENARIO_NOT_FORECAST,
            RiskDisclosure.REAL_WORLD_DRIFT_CALLER_SUPPLIED,
            RiskDisclosure.GBM_CONSTANT_VOLATILITY,
            RiskDisclosure.FULL_REVALUATION,
            RiskDisclosure.STICKY_STRIKE_IV,
            RiskDisclosure.RATE_HELD_CONSTANT,
        ),
        rng=(summary.provenance.rng_algorithm, summary.provenance.seed),
    )
    try:
        if summary.measure != ProbabilityMeasure.P:
            raise _Fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "VaR/ES are real-world (P) quantities; Q-measure scenarios are for valuation "
                "only and are refused",
            )
        if summary.status not in (RiskStatus.VALID, RiskStatus.DEGRADED):
            raise _Fail(RiskStatus.UNAVAILABLE, f"simulation {summary.status.value}")
        if summary.antithetic:
            raise _Fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "antithetic paths are paired, not independent; the order-statistic VaR "
                "interval requires independent scenarios",
            )
        _check_common(as_of_utc, confidence, horizon_calendar)
        if summary.provenance.parameters.get("as_of_utc") != as_of_utc.isoformat():
            raise _Fail(
                RiskStatus.INVALID_INPUT,
                "as_of_utc differs from the simulation's as_of_utc (point-in-time mismatch)",
            )
        portfolio = _validate_portfolio(
            positions,
            underlying_kind=summary.underlying_kind,
            as_of_utc=as_of_utc,
            horizon_calendar=horizon_calendar,
            option_rates=option_rates,
        )
        scenarios = simulation.terminal_levels
        pnl, pos_pnl, v0 = reprice_portfolio(portfolio, summary.s0, scenarios)
        losses = -pnl
        convergence: list[ConvergencePoint] = []
        for frac in (4, 2, 1):
            m = losses.size // frac
            if m >= 2:
                v, _, _, lo, hi, _ = empirical_var_es(losses[:m], confidence)
                convergence.append(ConvergencePoint(n_paths=m, estimate=v, standard_error=None))
        warnings: list[RiskWarning] = [*summary.warnings]
        _, _, _, lo, hi, _ = empirical_var_es(losses, confidence)
        var_full = convergence[-1].estimate
        if var_full > 0 and (hi - lo) / var_full > MC_MAX_RELATIVE_CI_WIDTH:
            warnings.append(RiskWarning.MC_CONVERGENCE_NOT_REACHED)
        return ctx.empirical(
            pnl,
            warnings=[*portfolio.warnings, *warnings],
            position_pnl=pos_pnl,
            v0=v0,
            n_used=int(losses.size),
            convergence=tuple(convergence),
        )
    except _Fail as exc:
        return ctx.fail(exc)


# ----------------------------------------------------------------------- backtesting


def kupiec_pof(n: int, x: int, p: float) -> tuple[float, float]:
    """Kupiec proportion-of-failures LR statistic and chi-square(1) p-value."""
    pi = x / n
    ll0 = xlogy(n - x, 1.0 - p) + xlogy(x, p)
    ll1 = xlogy(n - x, 1.0 - pi) + xlogy(x, pi)
    lr = max(0.0, float(-2.0 * (ll0 - ll1)))
    return lr, float(stats.chi2.sf(lr, 1))


def christoffersen_independence(hits: NDArray[np.bool_]) -> tuple[float, float, dict[str, int]]:
    """Christoffersen (1998) Markov independence LR and chi-square(1) p-value."""
    prev, cur = hits[:-1], hits[1:]
    n00 = int(np.sum(~prev & ~cur))
    n01 = int(np.sum(~prev & cur))
    n10 = int(np.sum(prev & ~cur))
    n11 = int(np.sum(prev & cur))
    counts = {"n00": n00, "n01": n01, "n10": n10, "n11": n11}
    total = n00 + n01 + n10 + n11
    pi = (n01 + n11) / total if total else 0.0
    pi01 = n01 / (n00 + n01) if n00 + n01 else 0.0
    pi11 = n11 / (n10 + n11) if n10 + n11 else 0.0
    ll0 = xlogy(n00 + n10, 1.0 - pi) + xlogy(n01 + n11, pi)
    ll1 = xlogy(n00, 1.0 - pi01) + xlogy(n01, pi01) + xlogy(n10, 1.0 - pi11) + xlogy(n11, pi11)
    lr = max(0.0, float(-2.0 * (ll0 - ll1)))
    return lr, float(stats.chi2.sf(lr, 1)), counts


def backtest_var(
    observations: Sequence[BacktestObservation],
    *,
    confidence: float,
    as_of_utc: datetime,
    min_observations: int = BACKTEST_MIN_OBSERVATIONS,
) -> BacktestResult:
    """Exception analysis: an exception is ``-realized_pnl > var_forecast`` (loss beyond VaR).

    Each forecast must be made strictly before its realization (no look-ahead) and every
    realization must be at or before ``as_of_utc``. Never raises on invalid inputs.
    """
    n_in = len(observations) if isinstance(observations, Sequence) else 0
    params: dict[str, ParamValue] = {
        "confidence": _param(confidence),
        "as_of_utc": _param(as_of_utc),
        "min_observations": _param(min_observations),
        "exception_rule": "-realized_pnl > var_forecast",
    }
    data = [
        [
            _param(getattr(o, "forecast_ts_utc", None)),
            _param(getattr(o, "realized_ts_utc", None)),
            _param(getattr(o, "var_forecast", None)),
            _param(getattr(o, "realized_pnl", None)),
        ]
        for o in (observations if isinstance(observations, Sequence) else ())
    ]
    prov = RiskProvenance(
        estimator="VAR_BACKTEST",
        parameters=params,
        inputs_sha256=risk_inputs_sha256("VAR_BACKTEST", params, data),
        software_versions=software_versions(),
        n_input=n_in,
        n_used=0,
    )
    conf = float(confidence) if is_real(confidence) else math.nan

    def fail(status: RiskStatus, reason: str) -> BacktestResult:
        return BacktestResult(
            status=status,
            reason=reason,
            provenance=prov,
            confidence_level=conf,
            n_observations=n_in,
        )

    if not is_aware(as_of_utc):
        return fail(RiskStatus.INVALID_INPUT, "as_of_utc must be timezone-aware")
    if not (is_real(confidence) and confidence in SUPPORTED_CONFIDENCE):
        return fail(RiskStatus.INVALID_INPUT, f"confidence must be one of {SUPPORTED_CONFIDENCE}")
    if not (is_int(min_observations) and min_observations >= MIN_OBSERVATIONS_FLOOR):
        return fail(RiskStatus.INVALID_INPUT, "min_observations must be an integer >= 30")
    if isinstance(observations, str | bytes) or not isinstance(observations, Sequence):
        return fail(RiskStatus.INVALID_INPUT, "observations must be a sequence")
    hits: list[bool] = []
    stamps: list[datetime] = []
    prev: datetime | None = None
    for i, o in enumerate(observations):
        if not isinstance(o, BacktestObservation):
            return fail(RiskStatus.INVALID_INPUT, f"observations[{i}] is not a BacktestObservation")
        if not (is_aware(o.forecast_ts_utc) and is_aware(o.realized_ts_utc)):
            return fail(RiskStatus.INVALID_INPUT, f"observations[{i}] timestamps must be aware")
        if not (finite(o.var_forecast) and finite(o.realized_pnl)):
            return fail(RiskStatus.INVALID_INPUT, f"observations[{i}] values must be finite")
        if o.forecast_ts_utc >= o.realized_ts_utc:
            return fail(
                RiskStatus.INVALID_INPUT,
                f"LOOK_AHEAD: observations[{i}] forecast_ts_utc="
                f"{o.forecast_ts_utc.isoformat()} is not before realized_ts_utc="
                f"{o.realized_ts_utc.isoformat()}",
            )
        if o.realized_ts_utc > as_of_utc:
            return fail(
                RiskStatus.INVALID_INPUT,
                f"FUTURE_DATED_OBSERVATION: observations[{i}] realized_ts_utc="
                f"{o.realized_ts_utc.isoformat()} after as_of_utc={as_of_utc.isoformat()}",
            )
        if prev is not None and o.realized_ts_utc <= prev:
            return fail(
                RiskStatus.INVALID_INPUT,
                f"observations[{i}].realized_ts_utc must be strictly increasing",
            )
        prev = o.realized_ts_utc
        hits.append(-o.realized_pnl > o.var_forecast)
        stamps.append(o.realized_ts_utc)
    n = len(hits)
    if n < min_observations:
        return fail(
            RiskStatus.INSUFFICIENT_SAMPLE,
            f"{n} observations < min_observations={min_observations}",
        )
    hit_arr = np.asarray(hits, dtype=bool)
    x = int(hit_arr.sum())
    p = 1.0 - confidence
    lr_pof, p_pof = kupiec_pof(n, x, p)
    lr_ind, p_ind, counts = christoffersen_independence(hit_arr)
    lr_cc = lr_pof + lr_ind
    warnings = [RiskWarning.BELOW_RECOMMENDED_SAMPLE] if n < RECOMMENDED_OBSERVATIONS else []
    return BacktestResult(
        status=_status(warnings),
        warnings=tuple(warnings),
        provenance=prov.model_copy(update={"n_used": n}),
        confidence_level=conf,
        n_observations=n,
        n_exceptions=x,
        expected_exceptions=n * p,
        exception_rate=x / n,
        kupiec_lr=lr_pof,
        kupiec_pvalue=p_pof,
        christoffersen_ind_lr=lr_ind,
        christoffersen_ind_pvalue=p_ind,
        conditional_coverage_lr=lr_cc,
        conditional_coverage_pvalue=float(stats.chi2.sf(lr_cc, 2)),
        transition_counts=counts,
        exception_timestamps=tuple(s for s, h in zip(stamps, hits, strict=True) if h),
    )


# ------------------------------------------------------------------------ plumbing


def _horizon_seconds(value: object) -> ParamValue:
    return value.total_seconds() if isinstance(value, timedelta) else _param(value)


def _canonical_ts(o: object) -> ParamValue:
    return _param(getattr(o, "ts_utc", None))


def _canonical_ret(o: object) -> ParamValue:
    return _param(getattr(o, "simple_return", None))


@dataclass
class _ResultContext:
    method: RiskMethod
    estimator: str
    params: dict[str, ParamValue]
    data: object
    confidence: object
    horizon_method: object
    horizon_periods: object
    horizon_calendar: object
    n_input: int
    sources: tuple[str, ...]
    disclosures: tuple[RiskDisclosure, ...]
    rng: tuple[str | None, int | None] = (None, None)

    def _prov(self, n_used: int) -> RiskProvenance:
        return RiskProvenance(
            estimator=self.estimator,
            parameters=self.params,
            inputs_sha256=risk_inputs_sha256(self.estimator, self.params, self.data),
            rng_algorithm=self.rng[0],
            seed=self.rng[1],
            software_versions=software_versions(),
            source_references=self.sources,
            n_input=self.n_input,
            n_used=n_used,
        )

    def _base(self) -> dict[str, object]:
        c = self.confidence
        conf = float(c) if isinstance(c, int | float) and not isinstance(c, bool) else math.nan
        hc = self.horizon_calendar
        return {
            "method": self.method,
            "confidence_level": conf,
            "tail_probability": 1.0 - conf,
            "horizon_method": self.horizon_method
            if isinstance(self.horizon_method, HorizonMethod)
            else HorizonMethod.SINGLE_PERIOD,
            "horizon_periods": self.horizon_periods if is_int(self.horizon_periods) else 0,
            "horizon_calendar_seconds": hc.total_seconds()
            if isinstance(hc, timedelta)
            else math.nan,
            "disclosures": self.disclosures,
        }

    def fail(self, exc: _Fail) -> VaRESResult:
        return VaRESResult(
            status=exc.status,
            reason=exc.reason,
            provenance=self._prov(0),
            **self._base(),
        )

    def empirical(
        self,
        pnl: NDArray[np.float64],
        *,
        warnings: Sequence[RiskWarning],
        position_pnl: tuple[PositionPnL, ...],
        v0: float,
        n_used: int,
        ljung_box: float | None = None,
        outliers: int | None = None,
        convergence: tuple[ConvergencePoint, ...] = (),
    ) -> VaRESResult:
        if not np.all(np.isfinite(pnl)):
            raise _Fail(RiskStatus.UNAVAILABLE, "non-finite scenario PnL")
        losses = -pnl
        conf = float(self.confidence)  # type: ignore[arg-type]
        var, es, n_tail, lo, hi, es_se = empirical_var_es(losses, conf)
        w = list(warnings)
        if n_tail < MIN_TAIL_OBSERVATIONS:
            w.append(RiskWarning.LOW_TAIL_SAMPLE)
        w_t = _dedupe(w)
        return VaRESResult(
            status=_status(w_t),
            warnings=w_t,
            provenance=self._prov(n_used),
            var_loss=var,
            es_loss=es,
            var_ci_low=lo,
            var_ci_high=hi,
            es_standard_error=es_se,
            n_scenarios=int(losses.size),
            n_tail=n_tail,
            mean_pnl=float(pnl.mean()),
            portfolio_value_t0=v0,
            ljung_box_pvalue=ljung_box,
            outlier_count=outliers,
            position_pnl=position_pnl,
            convergence=convergence,
            **self._base(),
        )

    def closed_form(
        self,
        *,
        var: float,
        es: float,
        mean_pnl: float,
        v0: float,
        dist: dict[str, float],
        warnings: Sequence[RiskWarning],
        n_scenarios: int,
        n_used: int,
        ljung_box: float | None,
        outliers: int,
    ) -> VaRESResult:
        if not (math.isfinite(var) and math.isfinite(es)):
            raise _Fail(RiskStatus.UNAVAILABLE, "non-finite parametric VaR/ES")
        w_t = _dedupe(warnings)
        return VaRESResult(
            status=_status(w_t),
            warnings=w_t,
            provenance=self._prov(n_used),
            var_loss=var,
            es_loss=es,
            n_scenarios=n_scenarios,
            mean_pnl=mean_pnl,
            portfolio_value_t0=v0,
            distribution_params=dist,
            ljung_box_pvalue=ljung_box,
            outlier_count=outliers,
            **self._base(),
        )
