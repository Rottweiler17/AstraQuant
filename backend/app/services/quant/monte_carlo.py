"""Sprint 3B.4 Monte Carlo simulation: Geometric Brownian Motion under P or Q (pure math).

Conventions (SPRINT3B_MATHEMATICAL_SPECIFICATION.md §7.1):
- Exact log-Euler GBM step: ``S_{t+dt} = S_t exp((m - sigma^2/2) dt + sigma sqrt(dt) Z)``,
  ``Z ~ N(0, 1)`` from ``numpy.random.Generator(PCG64(seed))``; ``seed`` is mandatory.
- Measures are never mixed:
  * ``P`` (real world): ``m = mu`` is an explicit caller assumption with a ``drift_source``; no
    rate may be supplied. P paths feed risk (VaR / ES).
  * ``Q`` (risk neutral): ``m = r - q`` for ``SPOT`` (explicit carry ``q``) or ``0`` for
    ``FUTURES``; ``r`` comes from an approved ``RateProvenance`` (no raw rates) whose
    ``contract_days`` must equal the horizon days; no real-world drift may be supplied; time basis
    must be ACT/365F (the discounting basis). Q paths are for valuation only.
- Point-in-time: ``as_of_utc`` must be aware; the underlying level, volatility and the rate
  publication must be observed at or before it.
- Diagnostics: mean, SE (pair-averaged under antithetic variates), 95 % CI, analytic
  ``E[S_T] = S_0 exp(m T)`` with z-score, terminal and max-drawdown quantiles, convergence table.
- Every path is a SCENARIO, never a market forecast (``is_forecast = False``).
"""

import math
from datetime import datetime

import numpy as np
from numpy.typing import NDArray
from scipy.stats import norm

from backend.app.domain.enums import ContractType
from backend.app.domain.quant import RateProvenance, is_blank_or_sentinel
from backend.app.domain.risk import (
    RNG_ALGORITHM,
    ConvergencePoint,
    MarketInput,
    MCValuationResult,
    ParamValue,
    ProbabilityMeasure,
    RiskDisclosure,
    RiskProvenance,
    RiskStatus,
    RiskWarning,
    SimulationOutput,
    SimulationSummary,
    UnderlyingKind,
    risk_inputs_sha256,
    software_versions,
)

MAX_PATHS = 200_000
MAX_STEPS = 2_520
MAX_PATH_BYTES = 512 * 1024 * 1024
DEFAULT_N_PATHS = 10_000
MEAN_Z_ALERT = 3.290526731491926  # two-sided 99.9 % normal critical value
_Z95 = float(norm.ppf(0.975))
_TERMINAL_Q = (0.01, 0.05, 0.50, 0.95, 0.99)
_DRAWDOWN_Q = (0.50, 0.95, 0.99)


def is_aware(ts: object) -> bool:
    return isinstance(ts, datetime) and ts.tzinfo is not None and ts.utcoffset() is not None


def is_real(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def finite(value: object) -> bool:
    return is_real(value) and math.isfinite(value)  # type: ignore[arg-type]


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def market_input_problem(name: str, item: MarketInput, as_of_utc: datetime) -> str | None:
    """Point-in-time + provenance check for one market input (value checked by the caller)."""
    if not finite(item.value):
        return f"{name}.value must be finite"
    if not is_aware(item.observed_ts_utc):
        return f"{name}.observed_ts_utc must be timezone-aware"
    if item.observed_ts_utc > as_of_utc:
        return (
            f"FUTURE_DATED_INPUT: {name} observed at {item.observed_ts_utc.isoformat()} after "
            f"as_of_utc={as_of_utc.isoformat()}"
        )
    if is_blank_or_sentinel(item.source_reference):
        return f"{name}.source_reference must be a real source reference"
    return None


def rate_problem(rate: RateProvenance, as_of_utc: datetime) -> str | None:
    """Point-in-time + provenance check for a rate (R12). ``as_of_utc`` must already be aware.

    Order: finite rate; ``publication_ts_utc`` (when present) timezone-aware BEFORE any
    comparison; not after ``as_of_utc`` (equality allowed); real ``source_reference``.
    """
    if not finite(rate.rate_cc):
        return "rate.rate_cc must be finite"
    published = rate.publication_ts_utc
    if published is not None:
        if not is_aware(published):
            return (
                f"rate.publication_ts_utc must be timezone-aware (got naive or non-datetime "
                f"{published!r})"
            )
        if published > as_of_utc:
            return (
                f"FUTURE_DATED_INPUT: rate published at {published.isoformat()} after "
                f"as_of_utc={as_of_utc.isoformat()}"
            )
    source = rate.source_reference
    if not isinstance(source, str) or is_blank_or_sentinel(source):
        return f"rate.source_reference must be a real source reference (got {source!r})"
    return None


def rate_warnings(rate: RateProvenance | None) -> list[RiskWarning]:
    if rate is None:
        return []
    return [RiskWarning(w.value) for w in rate.quality_warnings()]


def _param(value: object) -> ParamValue:
    if value is None or isinstance(value, str | bool) or is_real(value):
        return value  # type: ignore[return-value]
    if isinstance(value, datetime):
        return value.isoformat()
    return f"INVALID:{value!r}"


def _mean_and_se(values: NDArray[np.float64], antithetic: bool) -> tuple[float, float]:
    """Sample mean and its standard error; antithetic pairs are averaged first."""
    if antithetic:
        half = values.size // 2
        pairs = 0.5 * (values[:half] + values[half:])
        return float(pairs.mean()), float(pairs.std(ddof=1) / math.sqrt(half))
    return float(values.mean()), float(values.std(ddof=1) / math.sqrt(values.size))


def simulate_gbm(
    *,
    measure: ProbabilityMeasure,
    underlying_kind: UnderlyingKind,
    s0: MarketInput,
    sigma: MarketInput,
    horizon_years: float,
    time_basis: str,
    as_of_utc: datetime,
    seed: int,
    n_paths: int = DEFAULT_N_PATHS,
    n_steps: int = 1,
    real_world_drift: float | None = None,
    drift_source: str | None = None,
    rate: RateProvenance | None = None,
    carry_yield: float | None = None,
    antithetic: bool = False,
    store_paths: bool = False,
) -> SimulationOutput:
    """Simulate GBM scenarios under an explicit measure. Never raises on invalid inputs."""
    params: dict[str, ParamValue] = {
        "process": "GBM_EXACT_LOG_EULER",
        "measure": _param(getattr(measure, "value", measure)),
        "underlying_kind": _param(getattr(underlying_kind, "value", underlying_kind)),
        "s0": _param(s0.value),
        "s0_observed_ts_utc": _param(s0.observed_ts_utc),
        "sigma_annual": _param(sigma.value),
        "sigma_observed_ts_utc": _param(sigma.observed_ts_utc),
        "horizon_years": _param(horizon_years),
        "time_basis": _param(time_basis),
        "as_of_utc": _param(as_of_utc),
        "seed": _param(seed),
        "n_paths": _param(n_paths),
        "n_steps": _param(n_steps),
        "real_world_drift": _param(real_world_drift),
        "drift_source": _param(drift_source),
        "rate_cc": None if rate is None else _param(rate.rate_cc),
        "rate_benchmark": None if rate is None else rate.benchmark_id.value,
        "carry_yield": _param(carry_yield),
        "antithetic": _param(antithetic),
    }
    sources = tuple(
        x
        for x in (
            s0.source_reference,
            sigma.source_reference,
            drift_source,
            None if rate is None else rate.source_reference,
        )
        if isinstance(x, str)
    )
    n_in = n_paths if is_int(n_paths) else 0
    prov = RiskProvenance(
        estimator="GBM_SIMULATION",
        parameters=params,
        inputs_sha256=risk_inputs_sha256("GBM_SIMULATION", params, []),
        rng_algorithm=RNG_ALGORITHM,
        seed=seed if is_int(seed) else None,
        software_versions=software_versions(),
        source_references=sources,
        n_input=n_in,
        n_used=0,
    )
    disclosures: tuple[RiskDisclosure, ...] = (
        RiskDisclosure.SIMULATED_SCENARIO_NOT_FORECAST,
        RiskDisclosure.GBM_CONSTANT_VOLATILITY,
        RiskDisclosure.RISK_NEUTRAL_FOR_VALUATION_ONLY
        if measure == ProbabilityMeasure.Q
        else RiskDisclosure.REAL_WORLD_DRIFT_CALLER_SUPPLIED,
    )
    if antithetic is True:
        disclosures += (RiskDisclosure.ANTITHETIC_PAIRS,)
    base = {
        "measure": measure if isinstance(measure, ProbabilityMeasure) else ProbabilityMeasure.P,
        "underlying_kind": underlying_kind
        if isinstance(underlying_kind, UnderlyingKind)
        else UnderlyingKind.SPOT,
        "s0": float(s0.value) if is_real(s0.value) else math.nan,
        "sigma_annual": float(sigma.value) if is_real(sigma.value) else math.nan,
        "horizon_years": float(horizon_years) if is_real(horizon_years) else math.nan,
        "time_basis": str(time_basis),
        "n_paths": n_in,
        "n_steps": n_steps if is_int(n_steps) else 0,
        "antithetic": bool(antithetic),
        "disclosures": disclosures,
        "provenance": prov,
    }
    empty = np.empty(0, dtype=np.float64)

    def fail(status: RiskStatus, reason: str) -> SimulationOutput:
        return SimulationOutput(
            summary=SimulationSummary(status=status, reason=reason, **base),
            terminal_levels=empty,
        )

    # ---------------------------------------------------------------- configuration
    problem: str | None = None
    if not isinstance(measure, ProbabilityMeasure):
        problem = "measure must be ProbabilityMeasure.P or ProbabilityMeasure.Q"
    elif not isinstance(underlying_kind, UnderlyingKind):
        problem = "underlying_kind must be SPOT or FUTURES"
    elif not is_aware(as_of_utc):
        problem = "as_of_utc must be timezone-aware"
    elif not (is_int(seed) and seed >= 0):
        problem = f"seed must be a non-negative integer (got {seed!r}); unseeded runs are refused"
    elif not (is_int(n_paths) and 2 <= n_paths <= MAX_PATHS):
        problem = f"n_paths must be an integer in [2, {MAX_PATHS}] (got {n_paths!r})"
    elif not (is_int(n_steps) and 1 <= n_steps <= MAX_STEPS):
        problem = f"n_steps must be an integer in [1, {MAX_STEPS}] (got {n_steps!r})"
    elif not isinstance(antithetic, bool):
        problem = "antithetic must be a bool"
    elif antithetic and n_paths % 2 != 0:
        problem = "antithetic variates require an even n_paths"
    elif not (finite(horizon_years) and horizon_years > 0):
        problem = f"horizon_years must be finite and > 0 (got {horizon_years!r})"
    elif not (isinstance(time_basis, str) and time_basis.strip()):
        problem = "time_basis must be a non-empty label (e.g. ACT/365F, TRADING_252)"
    elif not isinstance(store_paths, bool):
        problem = "store_paths must be a bool"
    elif store_paths and n_paths * (n_steps + 1) * 8 > MAX_PATH_BYTES:
        problem = f"stored paths would exceed {MAX_PATH_BYTES // 2**20} MiB; use store_paths=False"
    if problem is None:
        problem = market_input_problem("s0", s0, as_of_utc) or market_input_problem(
            "sigma", sigma, as_of_utc
        )
    if problem is None and not s0.value > 0:
        problem = "s0.value must be > 0"
    if problem is None and not sigma.value >= 0:
        problem = "sigma.value must be >= 0"
    if problem is not None:
        return fail(RiskStatus.INVALID_INPUT, problem)

    # --------------------------------------------------------------- measure / drift
    warnings: list[RiskWarning] = []
    discount_factor: float | None = None
    if measure == ProbabilityMeasure.P:
        if rate is not None or carry_yield is not None:
            return fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "P-measure simulation takes an explicit real_world_drift; a risk-free rate or "
                "carry must not be used as a real-world drift",
            )
        if not finite(real_world_drift):
            return fail(
                RiskStatus.INVALID_INPUT,
                "P-measure simulation requires an explicit finite real_world_drift",
            )
        if is_blank_or_sentinel(drift_source):
            return fail(
                RiskStatus.INVALID_INPUT,
                "P-measure simulation requires drift_source documenting the drift assumption",
            )
        drift = float(real_world_drift)  # type: ignore[arg-type]
    else:
        if real_world_drift is not None or drift_source is not None:
            return fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "Q-measure simulation uses the risk-neutral drift only; real_world_drift and "
                "drift_source must be None",
            )
        if rate is None:
            return fail(
                RiskStatus.INVALID_INPUT,
                "Q-measure simulation requires a RateProvenance (no raw rates)",
            )
        if time_basis != "ACT/365F":
            return fail(
                RiskStatus.UNSUPPORTED_ASSUMPTION,
                "Q-measure simulation must use the ACT/365F discounting time basis",
            )
        problem = rate_problem(rate, as_of_utc)
        if problem is not None:
            return fail(RiskStatus.INVALID_INPUT, problem)
        days = max(0, math.ceil(horizon_years * 365.0 - 1e-9))
        if rate.contract_days != days:
            return fail(
                RiskStatus.INVALID_INPUT,
                f"RATE_CONTRACT_DAYS_MISMATCH: rate provenance resolved for "
                f"{rate.contract_days} days but the horizon is {days} days",
            )
        if underlying_kind == UnderlyingKind.SPOT:
            if not finite(carry_yield):
                return fail(
                    RiskStatus.INVALID_INPUT,
                    "Q-measure SPOT simulation requires an explicit finite carry_yield "
                    "(0.0 allowed)",
                )
            drift = rate.rate_cc - float(carry_yield)  # type: ignore[arg-type]
        else:
            if carry_yield not in (None, 0.0):
                return fail(
                    RiskStatus.INVALID_INPUT,
                    "FUTURES underlyings have zero Q drift; carry_yield must be None",
                )
            drift = 0.0
        warnings.extend(rate_warnings(rate))
        discount_factor = math.exp(-rate.rate_cc * horizon_years)

    # ------------------------------------------------------------------- simulation
    s_0, vol, t = float(s0.value), float(sigma.value), float(horizon_years)
    dt = t / n_steps
    step_drift = (drift - 0.5 * vol * vol) * dt
    step_vol = vol * math.sqrt(dt)
    rng = np.random.Generator(np.random.PCG64(seed))
    n_draw = n_paths // 2 if antithetic else n_paths
    log_s = np.full(n_paths, math.log(s_0))
    running_max = np.full(n_paths, s_0)
    max_dd = np.zeros(n_paths)
    paths = np.empty((n_paths, n_steps + 1)) if store_paths else None
    if paths is not None:
        paths[:, 0] = s_0
    for k in range(n_steps):
        z = rng.standard_normal(n_draw)
        if antithetic:
            z = np.concatenate([z, -z])
        log_s += step_drift + step_vol * z
        level = np.exp(log_s)
        np.maximum(running_max, level, out=running_max)
        np.maximum(max_dd, 1.0 - level / running_max, out=max_dd)
        if paths is not None:
            paths[:, k + 1] = level
    terminal = np.exp(log_s)
    if not np.all(np.isfinite(terminal)):
        return fail(RiskStatus.UNAVAILABLE, "non-finite simulated levels (numerical overflow)")

    mean, se = _mean_and_se(terminal, antithetic)
    analytic = s_0 * math.exp(drift * t)
    z_score = (mean - analytic) / se if se > 0 else None
    if z_score is not None and abs(z_score) > MEAN_Z_ALERT:
        warnings.append(RiskWarning.MC_MEAN_OUTSIDE_ANALYTIC_CI)
    convergence = []
    for frac in (8, 4, 2, 1):
        m = n_paths // frac
        if antithetic:
            m -= m % 2
            half = m // 2
            sub = np.concatenate([terminal[:half], terminal[n_draw : n_draw + half]])
        else:
            sub = terminal[:m]
        if sub.size >= 2:
            sm, sse = _mean_and_se(sub, antithetic)
            convergence.append(
                ConvergencePoint(n_paths=int(sub.size), estimate=sm, standard_error=sse)
            )
    summary = SimulationSummary(
        status=RiskStatus.DEGRADED if warnings else RiskStatus.VALID,
        warnings=tuple(warnings),
        drift_annual=drift,
        mean_terminal=mean,
        std_terminal=float(terminal.std(ddof=1)),
        standard_error=se,
        ci95_low=mean - _Z95 * se,
        ci95_high=mean + _Z95 * se,
        analytic_mean_terminal=analytic,
        mean_z_score=z_score,
        discount_factor=discount_factor,
        quantiles={
            f"{q:.2f}": float(v)
            for q, v in zip(_TERMINAL_Q, np.quantile(terminal, _TERMINAL_Q), strict=True)
        },
        max_drawdown_quantiles={
            f"{q:.2f}": float(v)
            for q, v in zip(_DRAWDOWN_Q, np.quantile(max_dd, _DRAWDOWN_Q), strict=True)
        },
        convergence=tuple(convergence),
        **{**base, "provenance": prov.model_copy(update={"n_used": n_paths})},
    )
    return SimulationOutput(summary=summary, terminal_levels=terminal, paths=paths)


def risk_neutral_european_value(
    simulation: SimulationOutput, contract_type: ContractType, strike: float
) -> MCValuationResult:
    """Discounted mean payoff ``exp(-rT) E_Q[payoff(S_T)]``; refuses P-measure scenarios."""
    summary = simulation.summary
    params: dict[str, ParamValue] = {
        "simulation_inputs_sha256": summary.provenance.inputs_sha256,
        "contract_type": _param(getattr(contract_type, "value", contract_type)),
        "strike": _param(strike),
    }
    prov = RiskProvenance(
        estimator="MC_EUROPEAN_VALUE_Q",
        parameters=params,
        inputs_sha256=risk_inputs_sha256("MC_EUROPEAN_VALUE_Q", params, []),
        rng_algorithm=summary.provenance.rng_algorithm,
        seed=summary.provenance.seed,
        software_versions=software_versions(),
        source_references=summary.provenance.source_references,
        n_input=summary.n_paths,
        n_used=0,
    )
    base = {
        "contract_type": contract_type,
        "strike": float(strike) if is_real(strike) else math.nan,
        "disclosures": (
            RiskDisclosure.SIMULATED_SCENARIO_NOT_FORECAST,
            RiskDisclosure.RISK_NEUTRAL_FOR_VALUATION_ONLY,
        ),
        "provenance": prov,
    }
    if summary.measure != ProbabilityMeasure.Q:
        return MCValuationResult(
            status=RiskStatus.UNSUPPORTED_ASSUMPTION,
            reason="valuation requires Q-measure (risk-neutral) scenarios; P paths refused",
            **base,
        )
    if summary.status not in (RiskStatus.VALID, RiskStatus.DEGRADED):
        return MCValuationResult(
            status=RiskStatus.UNAVAILABLE,
            reason=f"simulation {summary.status.value}",
            **base,
        )
    if contract_type not in (ContractType.CE, ContractType.PE) or not (
        finite(strike) and strike > 0
    ):
        return MCValuationResult(
            status=RiskStatus.INVALID_INPUT,
            reason="contract_type CE/PE and strike > 0",
            **base,
        )
    assert summary.discount_factor is not None
    s_t = simulation.terminal_levels
    payoff = (
        np.maximum(s_t - strike, 0.0)
        if contract_type == ContractType.CE
        else np.maximum(strike - s_t, 0.0)
    )
    discounted = summary.discount_factor * payoff
    value, se = _mean_and_se(discounted, summary.antithetic)
    return MCValuationResult(
        status=summary.status,
        warnings=summary.warnings,
        value=value,
        standard_error=se,
        ci95_low=value - _Z95 * se,
        ci95_high=value + _Z95 * se,
        discount_factor=summary.discount_factor,
        n_paths=int(s_t.size),
        **{**base, "provenance": prov.model_copy(update={"n_used": int(s_t.size)})},
    )
