"""Sprint 3B.3 volatility & statistical analytics domain contracts.

Every analytics result carries:
- an explicit ``AnalyticsStatus`` (never VALID on missing, stale, sparse or invalid input);
- explicit ``warnings`` (why a result is DEGRADED) and ``disclosures`` (permanent caveats);
- ``AnalyticsProvenance``: calculation version, estimator name, every estimator parameter, and a
  SHA-256 of the canonicalized inputs + parameters, for exact reproducibility.

Pure contracts: no FastAPI or SQLAlchemy imports.
"""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from backend.app.domain.enums import ContractType

ANALYTICS_CALCULATION_VERSION = "S3B_ANALYTICS_V1"

ParamValue = str | int | float | bool | None


class AnalyticsStatus(StrEnum):
    """Result status for volatility and statistical analytics."""

    VALID = "VALID"
    DEGRADED = "DEGRADED"  # computed, but with explicit reliability/quality warnings
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"  # below the estimator's minimum sample; no value
    INVALID_INPUT = "INVALID_INPUT"  # non-finite, non-positive, unordered or inconsistent input
    UNAVAILABLE = "UNAVAILABLE"  # e.g. outside observed IV support, sparse chain, unobserved expiry


class AnalyticsWarning(StrEnum):
    """Reasons a computed analytics result is DEGRADED rather than VALID."""

    LOW_CONFIDENCE_SAMPLE = "LOW_CONFIDENCE_SAMPLE"
    STALE_DATA = "STALE_DATA"
    DATA_GAP = "DATA_GAP"
    INCOMPLETE_SESSION_COVERAGE = "INCOMPLETE_SESSION_COVERAGE"
    ZERO_RANGE_BARS = "ZERO_RANGE_BARS"
    DEGRADED_SOURCE_IV = "DEGRADED_SOURCE_IV"
    STALE_QUOTES_EXCLUDED = "STALE_QUOTES_EXCLUDED"
    UNUSABLE_IV_EXCLUDED = "UNUSABLE_IV_EXCLUDED"
    FUTURE_DATED_QUOTES_EXCLUDED = "FUTURE_DATED_QUOTES_EXCLUDED"  # quote_ts_utc > as_of_utc
    POOR_SCALING_FIT = "POOR_SCALING_FIT"
    BOOTSTRAP_FAILURES = "BOOTSTRAP_FAILURES"
    BOOTSTRAP_CI_UNAVAILABLE = "BOOTSTRAP_CI_UNAVAILABLE"  # requested CI could not be computed


class AnalyticsDisclosure(StrEnum):
    """Permanent methodological caveats attached regardless of status."""

    PARKINSON_DOWNWARD_BIAS = "PARKINSON_DOWNWARD_BIAS_UNDER_GAPS_AND_DISCRETE_SAMPLING"
    OVERNIGHT_EXCLUDED_FROM_RV = "OVERNIGHT_RETURN_EXCLUDED_FROM_INTRADAY_RV"
    HURST_DESCRIPTIVE_ONLY = "HURST_IS_DESCRIPTIVE_NOT_A_DIRECTIONAL_OR_MEAN_REVERSION_SIGNAL"
    DFA_INPUT_IS_INCREMENTS = "DFA_INPUT_IS_INCREMENTS_INTEGRATED_ONCE"
    RS_SMALL_SAMPLE_BIAS = "RS_HURST_UPWARD_BIASED_IN_SMALL_SAMPLES"
    BOOTSTRAP_CI_SHORT_MEMORY = "STATIONARY_BOOTSTRAP_CI_PRESERVES_ONLY_BLOCK_SCALE_DEPENDENCE"
    NO_WING_EXTRAPOLATION = "IV_SURFACE_NO_WING_EXTRAPOLATION"
    NO_CROSS_MATURITY_INTERPOLATION = "IV_SURFACE_NO_CROSS_MATURITY_INTERPOLATION"


class ReturnType(StrEnum):
    """Return definition supplied to statistical estimators."""

    LOG = "LOG"
    ARITHMETIC = "ARITHMETIC"


class SurfacePointSource(StrEnum):
    """Whether an IV surface value was observed or derived."""

    OBSERVED = "OBSERVED"
    INTERPOLATED = "INTERPOLATED"


@dataclass(frozen=True)
class PriceObservation:
    """Closing price at a UTC timestamp."""

    ts_utc: datetime
    close: float


@dataclass(frozen=True)
class OHLCBar:
    """OHLC bar keyed by its UTC start timestamp."""

    ts_utc: datetime
    open: float
    high: float
    low: float
    close: float


def _canonical(value: object) -> object:
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else f"NONFINITE:{value!r}"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, PriceObservation | OHLCBar):
        return {k: _canonical(v) for k, v in vars(value).items()}
    if isinstance(value, Mapping):
        return {str(k): _canonical(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_canonical(v) for v in value]
    if hasattr(value, "tolist"):  # numpy arrays
        return _canonical(value.tolist())
    return value


def inputs_sha256(estimator: str, parameters: Mapping[str, ParamValue], data: object) -> str:
    """SHA-256 over canonical JSON of (version, estimator, parameters, data). Floats use repr."""
    payload = {
        "calculation_version": ANALYTICS_CALCULATION_VERSION,
        "estimator": estimator,
        "parameters": _canonical(dict(parameters)),
        "data": _canonical(data),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class AnalyticsProvenance(BaseModel):
    """Reproducibility record for one analytics computation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_version: str = ANALYTICS_CALCULATION_VERSION
    estimator: str
    parameters: dict[str, ParamValue]
    inputs_sha256: str
    n_input: int
    n_used: int


class _AnalyticsResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: AnalyticsStatus
    warnings: tuple[AnalyticsWarning, ...] = ()
    disclosures: tuple[AnalyticsDisclosure, ...] = ()
    reason: str | None = None
    provenance: AnalyticsProvenance


class VolatilityEstimate(_AnalyticsResult):
    """Annualized volatility estimate with explicit units and time basis.

    ``sigma_per_period`` is the per-observation standard deviation (decimal); ``sigma_annualized``
    = ``sqrt(periods_per_year) * sigma_per_period`` (decimal, e.g. 0.18 = 18 %).
    """

    estimator: str
    sigma_annualized: float | None = None
    sigma_per_period: float | None = None
    periods_per_year: float
    time_basis: str
    n_returns: int = 0
    window_start_utc: datetime | None = None
    window_end_utc: datetime | None = None


class RollingVolatility(_AnalyticsResult):
    """Rolling-window series; each window is an independent ``VolatilityEstimate``."""

    window: int
    step: int
    windows: tuple[VolatilityEstimate, ...] = ()


class RealizedVolatilityDay(_AnalyticsResult):
    """One regular-session realized volatility; the overnight return is reported separately."""

    session_date: date
    rv_daily_variance: float | None = None
    sigma_annualized: float | None = None
    periods_per_year: float
    bar_interval_minutes: int
    bars_observed: int
    bars_expected: int
    coverage_ratio: float
    overnight_log_return: float | None = None


class IVQuote(BaseModel):
    """One solved IV observation feeding the surface (from the approved IV solver)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    expiry_ts_utc: datetime
    strike: float
    contract_type: ContractType
    forward: float
    implied_vol: float | None
    iv_status: str  # QuantStatus value from ImpliedVolResult
    quote_ts_utc: datetime


class IVSurfacePoint(BaseModel):
    """Surface grid point; ``source`` distinguishes OBSERVED from INTERPOLATED values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    expiry_ts_utc: datetime
    t_cal_years: float
    strike: float
    forward: float | None
    log_moneyness: float | None
    contract_type: ContractType
    implied_vol: float | None
    source: SurfacePointSource
    is_inferred: bool
    method: str | None = None
    status: AnalyticsStatus
    warnings: tuple[AnalyticsWarning, ...] = ()
    reason: str | None = None


class IVSmileSlice(_AnalyticsResult):
    """Observed IV smile for one (expiry, contract_type); the support is [k_min, k_max]."""

    expiry_ts_utc: datetime
    contract_type: ContractType
    t_cal_years: float
    points: tuple[IVSurfacePoint, ...] = ()
    k_min: float | None = None
    k_max: float | None = None
    n_valid_strikes: int = 0
    n_excluded: int = 0


class PutCallIVSpread(BaseModel):
    """|IV_CE - IV_PE| at a strike observed on both sides (liquidity/arbitrage diagnostic)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    expiry_ts_utc: datetime
    strike: float
    iv_ce: float
    iv_pe: float
    abs_spread: float


class IVSurface(_AnalyticsResult):
    """Observed-grid IV surface: one smile slice per (expiry, contract_type), no extrapolation."""

    as_of_utc: datetime
    slices: tuple[IVSmileSlice, ...] = ()
    put_call_spreads: tuple[PutCallIVSpread, ...] = ()


class DistributionSummary(_AnalyticsResult):
    """Moments + Jarque-Bera of a return series."""

    return_type: ReturnType
    n: int
    mean: float | None = None
    std: float | None = None
    skewness: float | None = None
    excess_kurtosis: float | None = None
    jarque_bera_stat: float | None = None
    jarque_bera_pvalue: float | None = None


class AutocorrelationResult(_AnalyticsResult):
    """Sample ACF and Ljung-Box Q statistics at the requested lags."""

    n: int
    acf: tuple[float, ...] = ()
    ljung_box_lags: tuple[int, ...] = ()
    ljung_box_stat: tuple[float, ...] = ()
    ljung_box_pvalue: tuple[float, ...] = ()


class StationarityTestResult(_AnalyticsResult):
    """ADF (H0: unit root) and KPSS (H0: level-stationary) reported side by side."""

    n: int
    adf_stat: float | None = None
    adf_pvalue: float | None = None
    adf_used_lag: int | None = None
    kpss_stat: float | None = None
    kpss_pvalue: float | None = None
    kpss_pvalue_bound: str | None = None  # "AT_LEAST" (p >= 0.10) / "AT_MOST" (p <= 0.01)
    kpss_used_lag: int | None = None


class HurstEstimate(_AnalyticsResult):
    """Descriptive Hurst exponent (DFA or R/S) with the scaling fit and optional bootstrap CI."""

    method: str
    n: int
    hurst: float | None = None
    fit_r_squared: float | None = None
    scales: tuple[int, ...] = ()
    fluctuations: tuple[float, ...] = ()
    ci_lower: float | None = None
    ci_upper: float | None = None
    ci_level: float | None = None
    # Status of the requested bootstrap CI (None when no CI was requested, n_boot == 0).
    # ci_lower/ci_upper/ci_level are populated ONLY when ci_status is VALID or DEGRADED.
    ci_status: AnalyticsStatus | None = None
    ci_reason: str | None = None
    ci_n_failed: int = 0


class VarianceRatioResult(_AnalyticsResult):
    """Lo-MacKinlay variance ratio VR(q) with homoskedastic and heteroskedasticity-robust z."""

    q: int
    n: int
    variance_ratio: float | None = None
    z_homoskedastic: float | None = None
    z_robust: float | None = None


class BootstrapCI(_AnalyticsResult):
    """Seeded stationary-bootstrap percentile confidence interval."""

    estimate: float | None = None
    lower: float | None = None
    upper: float | None = None
    level: float
    n_boot: int
    n_failed: int = 0
    mean_block_length: float
    seed: int
