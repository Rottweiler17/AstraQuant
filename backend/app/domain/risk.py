"""Sprint 3B.4 Monte Carlo & risk (VaR / Expected Shortfall / backtesting) domain contracts.

Conventions (SPRINT3B_MATHEMATICAL_SPECIFICATION.md §7.1, §8.1):
- Probability measures are explicit: ``P`` (real world, caller-supplied drift ``mu`` with a
  source) and ``Q`` (risk neutral, drift ``r - q`` from a ``RateProvenance`` and explicit carry).
  Risk-neutral paths are for valuation only; VaR/ES are P-measure quantities.
- Portfolio PnL over the horizon ``h``: ``PnL = V(t0 + h, S_h) - V(t0, S_0)`` in INR; loss
  ``L = -PnL``; ``VaR_a`` is the ``a``-quantile of ``L`` (positive = loss) and
  ``ES_a = E[L | L >= VaR_a]``; ``a`` is the confidence level, the tail probability is ``1 - a``.
- Every simulated path is a scenario, never a market forecast (``is_forecast = False``).
- Every result carries ``RiskProvenance``: calculation version, estimator, RNG algorithm and seed,
  software versions, every parameter, and a SHA-256 of canonical inputs + parameters.

Pure contracts: no FastAPI or SQLAlchemy imports.
"""

import hashlib
import json
import platform
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal

import numpy as np
import scipy
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from backend.app.domain.analytics import ParamValue as ParamValue
from backend.app.domain.analytics import _canonical
from backend.app.domain.enums import ContractType
from backend.app.domain.quant import PricingModel, RateQualityWarning

RISK_CALCULATION_VERSION = "S3B_RISK_V1"
RNG_ALGORITHM = "numpy.random.Generator(PCG64)"


class ProbabilityMeasure(StrEnum):
    """Probability measure of a simulation. P and Q are never interchangeable."""

    P = "P"  # real world: explicit caller-supplied drift; used for risk (VaR/ES)
    Q = "Q"  # risk neutral: drift r - q from rate provenance; used for valuation only


class UnderlyingKind(StrEnum):
    """Risk-neutral drift convention of the simulated underlying."""

    SPOT = "SPOT"  # Q drift = r - q (explicit carry/dividend yield q)
    FUTURES = "FUTURES"  # Q drift = 0 (a futures price is a Q-martingale)


class RiskStatus(StrEnum):
    """Result status for simulation and risk analytics."""

    VALID = "VALID"
    DEGRADED = "DEGRADED"  # computed with explicit warnings
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"
    INVALID_INPUT = "INVALID_INPUT"
    UNAVAILABLE = "UNAVAILABLE"  # e.g. data gaps, numerical failure
    UNSUPPORTED_ASSUMPTION = "UNSUPPORTED_ASSUMPTION"  # model assumption not valid for inputs


class RiskMethod(StrEnum):
    HISTORICAL = "HISTORICAL"
    PARAMETRIC_NORMAL = "PARAMETRIC_NORMAL"
    PARAMETRIC_STUDENT_T = "PARAMETRIC_STUDENT_T"
    MONTE_CARLO_GBM = "MONTE_CARLO_GBM"


class HorizonMethod(StrEnum):
    """How a multi-period horizon is reached. Square-root-of-time is never applied implicitly."""

    SINGLE_PERIOD = "SINGLE_PERIOD"  # horizon equals the return sampling period
    OVERLAPPING_H_PERIOD = "OVERLAPPING_H_PERIOD"  # compounded overlapping h-period returns
    SQRT_TIME_IID = "SQRT_TIME_IID"  # parametric normal, linear book, i.i.d. evidence required
    SIMULATED_HORIZON = "SIMULATED_HORIZON"  # Monte Carlo: dynamics simulated to the horizon


class RiskWarning(StrEnum):
    """Reasons a computed risk result is DEGRADED rather than VALID."""

    UNVERIFIED_RATE_PROVENANCE = RateQualityWarning.UNVERIFIED_RATE_PROVENANCE.value
    RESEARCH_OVERRIDE_UNVERIFIED_RATE = RateQualityWarning.RESEARCH_OVERRIDE_UNVERIFIED_RATE.value
    RATE_TERM_MISMATCH = RateQualityWarning.RATE_TERM_MISMATCH.value
    LOW_TAIL_SAMPLE = "LOW_TAIL_SAMPLE"  # fewer than 10 observations beyond VaR
    OVERLAPPING_RETURNS = "OVERLAPPING_RETURNS"  # h-period samples are serially dependent
    BELOW_RECOMMENDED_SAMPLE = "BELOW_RECOMMENDED_SAMPLE"  # n below the recommended 250
    MC_CONVERGENCE_NOT_REACHED = "MC_CONVERGENCE_NOT_REACHED"
    MC_MEAN_OUTSIDE_ANALYTIC_CI = "MC_MEAN_OUTSIDE_ANALYTIC_CI"


class RiskDisclosure(StrEnum):
    """Permanent methodological caveats attached regardless of status."""

    SIMULATED_SCENARIO_NOT_FORECAST = "SIMULATED_SCENARIO_NOT_FORECAST"
    RISK_NEUTRAL_FOR_VALUATION_ONLY = "Q_MEASURE_PATHS_ARE_FOR_VALUATION_ONLY_NOT_RISK"
    REAL_WORLD_DRIFT_CALLER_SUPPLIED = "P_MEASURE_DRIFT_IS_A_CALLER_ASSUMPTION_NOT_AN_ESTIMATE"
    GBM_CONSTANT_VOLATILITY = "GBM_ASSUMES_CONSTANT_VOLATILITY_AND_LOGNORMAL_RETURNS"
    FULL_REVALUATION = "OPTIONS_FULLY_REPRICED_PER_SCENARIO"
    STICKY_STRIKE_IV = "OPTION_IV_HELD_CONSTANT_OVER_HORIZON_STICKY_STRIKE"
    RATE_HELD_CONSTANT = "DISCOUNT_RATE_HELD_CONSTANT_OVER_HORIZON"
    HISTORICAL_PAST_NOT_PREDICTIVE = "HISTORICAL_SCENARIOS_ASSUME_PAST_RETURNS_REPRESENTATIVE"
    SQRT_TIME_IID_APPROXIMATION = "SQRT_TIME_IID_APPROXIMATION"
    ANTITHETIC_PAIRS = "ANTITHETIC_VARIATES_PATHS_ARE_PAIRED_NOT_INDEPENDENT"


def software_versions() -> dict[str, str]:
    """Versions that determine bit-level reproducibility of a simulation."""
    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": str(scipy.__version__),
    }


def risk_inputs_sha256(estimator: str, parameters: Mapping[str, ParamValue], data: object) -> str:
    """SHA-256 over canonical JSON of (risk version, estimator, parameters, data). Floats use repr.

    Software versions are recorded in the provenance but deliberately NOT hashed, so an input hash
    identifies *what* was computed; the versions identify *with what*.
    """
    payload = {
        "calculation_version": RISK_CALCULATION_VERSION,
        "estimator": estimator,
        "parameters": _canonical(dict(parameters)),
        "data": _canonical(data),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class RiskProvenance(BaseModel):
    """Reproducibility record for one simulation / risk computation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_version: str = RISK_CALCULATION_VERSION
    estimator: str
    parameters: dict[str, ParamValue]
    inputs_sha256: str
    rng_algorithm: str | None = None
    seed: int | None = None
    software_versions: dict[str, str]
    source_references: tuple[str, ...] = ()
    n_input: int
    n_used: int


class _RiskResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: RiskStatus
    warnings: tuple[RiskWarning, ...] = ()
    disclosures: tuple[RiskDisclosure, ...] = ()
    reason: str | None = None
    provenance: RiskProvenance


# ------------------------------------------------------------------------------ inputs


class MarketInput(BaseModel):
    """A point-in-time market input with its source (e.g. underlying level, volatility)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: float
    observed_ts_utc: datetime
    source_reference: str


class UnderlyingPosition(BaseModel):
    """Linear exposure: ``quantity`` units of the underlying (signed; short < 0)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    position_id: str
    quantity: float


class OptionPosition(BaseModel):
    """European option position, fully repriced per scenario (signed ``quantity`` in units)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    position_id: str
    contract_type: ContractType
    strike: float
    expiry_ts_utc: datetime
    quantity: float
    model: PricingModel
    implied_vol: MarketInput  # held constant over the horizon (sticky strike)
    dividend_yield: float | None = None  # BSM requires explicit carry; Black-76 must be None/0


Position = UnderlyingPosition | OptionPosition


class ReturnObservation(BaseModel):
    """Historical simple (arithmetic) return of the underlying over the period ending ts_utc."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ts_utc: datetime
    simple_return: float


class BacktestObservation(BaseModel):
    """A VaR forecast made at ``forecast_ts_utc`` and the PnL realized at ``realized_ts_utc``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    forecast_ts_utc: datetime
    realized_ts_utc: datetime
    var_forecast: float  # positive loss threshold
    realized_pnl: float


# ----------------------------------------------------------------------------- outputs


class ConvergencePoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    n_paths: int
    estimate: float
    standard_error: float | None = None


class SimulationSummary(_RiskResult):
    """Distribution summary of simulated terminal levels (scenarios, not forecasts)."""

    measure: ProbabilityMeasure
    underlying_kind: UnderlyingKind
    is_simulation: Literal[True] = True
    is_forecast: Literal[False] = False  # a simulated path is never a market forecast
    s0: float
    drift_annual: float | None = None  # mu (P) or r - q / 0 (Q), per year of time_basis
    sigma_annual: float
    horizon_years: float
    time_basis: str
    n_paths: int
    n_steps: int
    antithetic: bool
    mean_terminal: float | None = None
    std_terminal: float | None = None
    standard_error: float | None = None
    ci95_low: float | None = None
    ci95_high: float | None = None
    analytic_mean_terminal: float | None = None
    mean_z_score: float | None = None
    discount_factor: float | None = None  # Q only: exp(-r T)
    quantiles: dict[str, float] = {}
    max_drawdown_quantiles: dict[str, float] = {}
    convergence: tuple[ConvergencePoint, ...] = ()


class MCValuationResult(_RiskResult):
    """Risk-neutral (Q) Monte Carlo value of a European payoff with its sampling error."""

    contract_type: ContractType
    strike: float
    value: float | None = None
    standard_error: float | None = None
    ci95_low: float | None = None
    ci95_high: float | None = None
    discount_factor: float | None = None
    n_paths: int = 0


@dataclass(frozen=True)
class SimulationOutput:
    """Summary plus the raw scenario arrays (terminal levels; optional full paths)."""

    summary: SimulationSummary
    terminal_levels: NDArray[np.float64]
    paths: NDArray[np.float64] | None = None


class PositionPnL(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    position_id: str
    value_t0: float
    mean_pnl: float
    min_pnl: float
    max_pnl: float


class VaRESResult(_RiskResult):
    """VaR / ES of portfolio loss ``L = -PnL`` (INR, positive = loss) at ``confidence_level``."""

    method: RiskMethod
    measure: ProbabilityMeasure = ProbabilityMeasure.P
    confidence_level: float
    tail_probability: float
    horizon_method: HorizonMethod
    horizon_periods: int
    horizon_calendar_seconds: float
    var_loss: float | None = None
    es_loss: float | None = None
    var_ci_low: float | None = None
    var_ci_high: float | None = None
    es_standard_error: float | None = None
    n_scenarios: int = 0
    n_tail: int = 0
    mean_pnl: float | None = None
    portfolio_value_t0: float | None = None
    distribution_params: dict[str, float] = {}
    ljung_box_pvalue: float | None = None
    outlier_count: int | None = None
    position_pnl: tuple[PositionPnL, ...] = ()
    convergence: tuple[ConvergencePoint, ...] = ()


class BacktestResult(_RiskResult):
    """Kupiec POF, Christoffersen independence and conditional coverage on VaR exceptions."""

    confidence_level: float
    n_observations: int
    n_exceptions: int = 0
    expected_exceptions: float = 0.0
    exception_rate: float | None = None
    kupiec_lr: float | None = None
    kupiec_pvalue: float | None = None
    christoffersen_ind_lr: float | None = None
    christoffersen_ind_pvalue: float | None = None
    conditional_coverage_lr: float | None = None
    conditional_coverage_pvalue: float | None = None
    transition_counts: dict[str, int] = {}
    exception_timestamps: tuple[datetime, ...] = ()
