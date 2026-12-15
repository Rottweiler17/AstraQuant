"""Sprint 3B.3 statistical analytics & Hurst estimators (pure math; no FastAPI / SQLAlchemy).

Conventions (SPRINT3B_MATHEMATICAL_SPECIFICATION.md §6, as amended for 3B.3):
- Inputs are *returns / increments*; the caller states ``ReturnType`` (LOG or ARITHMETIC).
  Non-finite values are INVALID_INPUT (never dropped).
- Moments: mean; ``std`` with ``ddof=1``; skewness and excess kurtosis are the bias-corrected
  sample estimators (``scipy.stats.skew/kurtosis(bias=False)``). Jarque-Bera uses the classic
  ``n/6 * (S^2 + K^2/4)`` with *biased* moment estimators (``scipy.stats.jarque_bera``), chi2(2).
- Ljung-Box ``Q(h) = n(n+2) * sum_{k<=h} rho_k^2 / (n-k)`` (statsmodels), default lags (1, 5, 10).
- ADF (H0: unit root; regression 'c', autolag AIC) and KPSS (H0: level stationarity; regression
  'c', nlags 'auto') side by side. KPSS p-values outside statsmodels' lookup table are
  truncated to [0.01, 0.10]; the truncation is reported explicitly in ``kpss_pvalue_bound``
  ("AT_LEAST" when p >= 0.10, "AT_MOST" when p <= 0.01) instead of as an exact p-value.
- DFA (order 1): input increments x_t are integrated ONCE into the profile
  ``Y_k = sum_{t<=k}(x_t - mean(x))``; boxes of size n are taken from both ends; ``F(n)`` is the
  RMS of linear-detrended residuals; ``H = slope of log F(n) vs log n``. For fractional Gaussian
  noise (e.g. returns) H is the Hurst exponent; feeding *levels* (already integrated) yields
  ``alpha ~ H + 1`` (~1.5 for a random walk) - callers must pass increments.
- R/S: classic rescaled range over non-overlapping boxes; upward-biased in small samples.
- Sample guards for Hurst: N < 256 -> INSUFFICIENT_SAMPLE; 256 <= N < 512 -> DEGRADED
  (LOW_CONFIDENCE_SAMPLE). Moments/ACF/stationarity: N < 30 -> INSUFFICIENT_SAMPLE.
- Bootstrap: Politis-Romano stationary bootstrap with geometric block lengths (mean
  ``ceil(N^(1/3))`` unless given), NumPy PCG64 seeded, percentile CI.
- Hurst is DESCRIPTIVE ONLY - never a directional, mean-reversion or entry signal.
- Hurst bootstrap status propagation (R10): ``n_boot`` (0 = no CI, else >= 50), ``ci_level``
  (finite, 0 < level < 1), ``mean_block_length`` (None or finite >= 1), ``seed`` (int >= 0) and
  the scale parameters are validated up front -> INVALID_INPUT. When a requested CI cannot be
  completed (BootstrapCI INVALID_INPUT / INSUFFICIENT_SAMPLE / UNAVAILABLE), the point estimate is
  kept, ``ci_lower``/``ci_upper``/``ci_level`` stay None, ``ci_status``/``ci_reason`` carry the
  bootstrap outcome and the estimate is DEGRADED with BOOTSTRAP_CI_UNAVAILABLE - never VALID.
"""

import math
import warnings as py_warnings
from collections.abc import Callable, Sequence

import numpy as np
from numpy.typing import NDArray
from scipy import stats as sps
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.tools.sm_exceptions import InterpolationWarning
from statsmodels.tsa.stattools import acf as sm_acf
from statsmodels.tsa.stattools import adfuller, kpss

from backend.app.domain.analytics import (
    AnalyticsDisclosure,
    AnalyticsProvenance,
    AnalyticsStatus,
    AnalyticsWarning,
    AutocorrelationResult,
    BootstrapCI,
    DistributionSummary,
    HurstEstimate,
    ParamValue,
    ReturnType,
    StationarityTestResult,
    VarianceRatioResult,
    inputs_sha256,
)

FloatArray = NDArray[np.float64]

MIN_STATS_SAMPLE = 30
MIN_BOOTSTRAP_REPLICATES = 50
MAX_BOOTSTRAP_FAILURE_FRACTION = 0.10
HURST_MIN_SAMPLE = 256
HURST_FULL_CONFIDENCE_SAMPLE = 512
DFA_MIN_BOX = 10
DEFAULT_SCALES = 20
DEFAULT_LB_LAGS = (1, 5, 10)
POOR_FIT_R2 = 0.90
_HURST_DISCLOSURES = (AnalyticsDisclosure.HURST_DESCRIPTIVE_ONLY,)


def _prov(
    estimator: str, params: dict[str, ParamValue], data: object, n_in: int, n_used: int
) -> AnalyticsProvenance:
    return AnalyticsProvenance(
        estimator=estimator,
        parameters=params,
        inputs_sha256=inputs_sha256(estimator, params, data),
        n_input=n_in,
        n_used=n_used,
    )


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_real(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _bootstrap_config_problem(
    n_boot: object, level: object, mean_block_length: object, seed: object
) -> str | None:
    """Shared validation of public bootstrap configuration (``mean_block_length`` None = auto)."""
    if not (_is_int(n_boot) and n_boot >= MIN_BOOTSTRAP_REPLICATES):  # type: ignore[operator]
        return f"n_boot must be an integer >= {MIN_BOOTSTRAP_REPLICATES} (got {n_boot!r})"
    if not (_is_real(level) and math.isfinite(level) and 0.0 < level < 1.0):  # type: ignore[arg-type,operator]
        return f"ci_level must be finite with 0 < ci_level < 1 (got {level!r})"
    if mean_block_length is not None and not (
        _is_real(mean_block_length)
        and math.isfinite(mean_block_length)  # type: ignore[arg-type]
        and mean_block_length >= 1.0  # type: ignore[operator]
    ):
        return f"mean_block_length must be None or finite >= 1 (got {mean_block_length!r})"
    if not (_is_int(seed) and seed >= 0):  # type: ignore[operator]
        return f"seed must be a non-negative integer (got {seed!r})"
    return None


def _as_array(values: Sequence[float] | FloatArray) -> tuple[FloatArray, str | None]:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1:
        return arr, "input must be one-dimensional"
    if not np.all(np.isfinite(arr)):
        return arr, "input contains non-finite values (NaN/Inf are never dropped silently)"
    return arr, None


# ----------------------------------------------------------------------- distribution


def describe_returns(
    returns: Sequence[float] | FloatArray,
    *,
    return_type: ReturnType,
    min_sample: int = MIN_STATS_SAMPLE,
) -> DistributionSummary:
    """n, mean, std (ddof=1), bias-corrected skewness & excess kurtosis, Jarque-Bera."""
    x, problem = _as_array(returns)
    params: dict[str, ParamValue] = {
        "return_type": return_type.value,
        "ddof": 1,
        "skew_kurtosis": "bias_corrected",
        "jarque_bera_moments": "biased",
        "min_sample": min_sample,
    }
    prov = _prov("DISTRIBUTION_SUMMARY", params, x, int(x.size), int(x.size))
    base = {"return_type": return_type, "n": int(x.size), "provenance": prov}
    if problem is not None:
        return DistributionSummary(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    if x.size < min_sample:
        return DistributionSummary(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"n={x.size} < minimum {min_sample}",
            **base,
        )
    std = float(np.std(x, ddof=1))
    if std == 0.0:
        return DistributionSummary(
            status=AnalyticsStatus.INVALID_INPUT,
            reason="zero-variance series: higher moments undefined",
            mean=float(np.mean(x)),
            std=0.0,
            **base,
        )
    jb = sps.jarque_bera(x)
    return DistributionSummary(
        status=AnalyticsStatus.VALID,
        mean=float(np.mean(x)),
        std=std,
        skewness=float(sps.skew(x, bias=False)),
        excess_kurtosis=float(sps.kurtosis(x, fisher=True, bias=False)),
        jarque_bera_stat=float(jb.statistic),
        jarque_bera_pvalue=float(jb.pvalue),
        **base,
    )


def autocorrelation(
    returns: Sequence[float] | FloatArray,
    *,
    lags: Sequence[int] = DEFAULT_LB_LAGS,
    min_sample: int = MIN_STATS_SAMPLE,
) -> AutocorrelationResult:
    """Sample ACF up to max(lags) and Ljung-Box Q / p-values at each requested lag."""
    x, problem = _as_array(returns)
    lag_tuple = tuple(int(k) for k in lags)
    params: dict[str, ParamValue] = {
        "lags": ",".join(str(k) for k in lag_tuple),
        "acf_adjusted": False,
        "min_sample": min_sample,
    }
    prov = _prov("ACF_LJUNG_BOX", params, x, int(x.size), int(x.size))
    base = {"n": int(x.size), "provenance": prov}
    if problem is None and (not lag_tuple or min(lag_tuple) < 1):
        problem = "lags must be positive integers"
    if problem is not None:
        return AutocorrelationResult(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    max_lag = max(lag_tuple)
    if x.size < max(min_sample, max_lag + 2):
        return AutocorrelationResult(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"n={x.size} < minimum {max(min_sample, max_lag + 2)}",
            **base,
        )
    if float(np.var(x)) == 0.0:
        return AutocorrelationResult(
            status=AnalyticsStatus.INVALID_INPUT, reason="zero-variance series", **base
        )
    rho = sm_acf(x, nlags=max_lag, fft=False)
    lb = acorr_ljungbox(x, lags=list(lag_tuple), return_df=True)
    return AutocorrelationResult(
        status=AnalyticsStatus.VALID,
        acf=tuple(float(v) for v in rho),
        ljung_box_lags=lag_tuple,
        ljung_box_stat=tuple(float(v) for v in lb["lb_stat"]),
        ljung_box_pvalue=tuple(float(v) for v in lb["lb_pvalue"]),
        **base,
    )


def stationarity_tests(
    series: Sequence[float] | FloatArray, *, min_sample: int = MIN_STATS_SAMPLE
) -> StationarityTestResult:
    """ADF (H0 unit root) and KPSS (H0 level-stationary), regression 'c'."""
    x, problem = _as_array(series)
    params: dict[str, ParamValue] = {
        "adf_regression": "c",
        "adf_autolag": "AIC",
        "kpss_regression": "c",
        "kpss_nlags": "auto",
        "min_sample": min_sample,
    }
    prov = _prov("ADF_KPSS", params, x, int(x.size), int(x.size))
    base = {"n": int(x.size), "provenance": prov}
    if problem is not None:
        return StationarityTestResult(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    if x.size < min_sample:
        return StationarityTestResult(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"n={x.size} < minimum {min_sample}",
            **base,
        )
    if float(np.var(x)) == 0.0:
        return StationarityTestResult(
            status=AnalyticsStatus.INVALID_INPUT, reason="zero-variance series", **base
        )
    adf_stat, adf_p, adf_lag, *_ = adfuller(
        x, regression="c", autolag="AIC", result_object=False
    )
    with py_warnings.catch_warnings(record=True) as caught:
        py_warnings.simplefilter("always", InterpolationWarning)
        kpss_stat, kpss_p, kpss_lag, _crit = kpss(x, regression="c", nlags="auto")
    truncated = any(issubclass(w.category, InterpolationWarning) for w in caught)
    bound = None
    if truncated:
        bound = "AT_LEAST" if float(kpss_p) >= 0.10 else "AT_MOST"
    return StationarityTestResult(
        status=AnalyticsStatus.VALID,
        kpss_pvalue_bound=bound,
        adf_stat=float(adf_stat),
        adf_pvalue=float(adf_p),
        adf_used_lag=int(adf_lag),
        kpss_stat=float(kpss_stat),
        kpss_pvalue=float(kpss_p),
        kpss_used_lag=int(kpss_lag),
        **base,
    )


# ---------------------------------------------------------------------------- Hurst


def log_spaced_scales(n: int, min_box: int, max_box: int, n_scales: int) -> tuple[int, ...]:
    """Unique integer box sizes, log-spaced on [min_box, max_box]."""
    if max_box < min_box:
        return ()
    raw = np.unique(np.floor(np.geomspace(min_box, max_box, n_scales)).astype(int))
    return tuple(int(s) for s in raw if min_box <= s <= max_box)


def _dfa_fluctuations(x: FloatArray, scales: Sequence[int]) -> FloatArray:
    profile = np.cumsum(x - np.mean(x))  # single integration of the increments
    n_total = profile.size
    out = np.empty(len(scales))
    for i, s in enumerate(scales):
        n_boxes = n_total // s
        segments = np.concatenate(
            [
                profile[: n_boxes * s].reshape(n_boxes, s),
                profile[n_total - n_boxes * s :].reshape(n_boxes, s),
            ]
        )
        t = np.arange(s, dtype=float)
        t_c = t - t.mean()
        seg_mean = segments.mean(axis=1, keepdims=True)
        slope = ((segments - seg_mean) @ t_c) / np.dot(t_c, t_c)
        resid = segments - seg_mean - slope[:, None] * t_c[None, :]
        out[i] = math.sqrt(float(np.mean(resid**2)))
    return out


def _rs_values(x: FloatArray, scales: Sequence[int]) -> FloatArray:
    out = np.empty(len(scales))
    for i, s in enumerate(scales):
        n_boxes = x.size // s
        seg = x[: n_boxes * s].reshape(n_boxes, s)
        dev = np.cumsum(seg - seg.mean(axis=1, keepdims=True), axis=1)
        r = dev.max(axis=1) - dev.min(axis=1)
        sd = seg.std(axis=1, ddof=0)
        ok = sd > 0
        out[i] = float(np.mean(r[ok] / sd[ok])) if np.any(ok) else float("nan")
    return out


def _loglog_fit(scales: Sequence[int], values: FloatArray) -> tuple[float, float]:
    lx = np.log(np.asarray(scales, dtype=float))
    ly = np.log(values)
    slope, intercept = np.polyfit(lx, ly, 1)
    pred = slope * lx + intercept
    ss_res = float(np.sum((ly - pred) ** 2))
    ss_tot = float(np.sum((ly - ly.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return float(slope), r2


def _hurst_core(
    x: FloatArray, method: str, scales: Sequence[int]
) -> tuple[float, float, FloatArray]:
    values = _dfa_fluctuations(x, scales) if method == "DFA" else _rs_values(x, scales)
    if not np.all(np.isfinite(values)) or np.any(values <= 0):
        raise ValueError("degenerate fluctuation function")
    h, r2 = _loglog_fit(scales, values)
    return h, r2, values


def hurst_exponent(
    increments: Sequence[float] | FloatArray,
    *,
    method: str = "DFA",
    min_box: int = DFA_MIN_BOX,
    max_box: int | None = None,
    n_scales: int = DEFAULT_SCALES,
    n_boot: int = 0,
    ci_level: float = 0.95,
    seed: int = 0,
    mean_block_length: float | None = None,
) -> HurstEstimate:
    """Descriptive Hurst exponent via DFA (primary) or R/S, optional stationary-bootstrap CI.

    ``increments`` must be returns/increments (NOT price levels): DFA integrates once.
    """
    method = method.upper() if isinstance(method, str) else f"INVALID:{method!r}"
    x, problem = _as_array(increments)
    n = int(x.size)
    max_b = max_box if max_box is not None else n // 4
    # R8/R10: configuration is validated before any numerical work (np.geomspace raises on
    # zero/negative bounds and negative counts).
    config_problem: str | None = None
    if not (_is_int(min_box) and min_box >= 4):
        config_problem = f"min_box must be an integer >= 4 (got {min_box!r})"
    elif not _is_int(max_b):
        config_problem = f"max_box must be an integer (got {max_box!r})"
    elif not (_is_int(n_scales) and n_scales >= 4):
        config_problem = f"n_scales must be an integer >= 4 (got {n_scales!r})"
    elif not (_is_int(n_boot) and n_boot >= 0):
        config_problem = f"n_boot must be a non-negative integer (got {n_boot!r})"
    elif n_boot > 0:
        config_problem = _bootstrap_config_problem(n_boot, ci_level, mean_block_length, seed)
    elif not (_is_real(ci_level) and math.isfinite(ci_level) and 0.0 < ci_level < 1.0):
        config_problem = f"ci_level must be finite with 0 < ci_level < 1 (got {ci_level!r})"
    scales = log_spaced_scales(n, min_box, max_b, n_scales) if config_problem is None else ()
    disclosures: tuple[AnalyticsDisclosure, ...] = _HURST_DISCLOSURES + (
        (AnalyticsDisclosure.DFA_INPUT_IS_INCREMENTS,)
        if method == "DFA"
        else (AnalyticsDisclosure.RS_SMALL_SAMPLE_BIAS,)
    )
    if _is_int(n_boot) and n_boot > 0:
        disclosures += (AnalyticsDisclosure.BOOTSTRAP_CI_SHORT_MEMORY,)

    def _p(value: object) -> ParamValue:
        return value if value is None or _is_real(value) else f"INVALID:{value!r}"  # type: ignore[return-value]

    params: dict[str, ParamValue] = {
        "method": method,
        "dfa_order": 1 if method == "DFA" else None,
        "integration_order": 1 if method == "DFA" else 0,
        "min_box": _p(min_box),
        "max_box": _p(max_b),
        "n_scales": _p(n_scales),
        "scales": ",".join(str(s) for s in scales),
        "box_direction": "both_ends" if method == "DFA" else "forward",
        "n_boot": _p(n_boot),
        "ci_level": _p(ci_level),
        "seed": _p(seed),
        "mean_block_length": _p(mean_block_length),
        "min_sample": HURST_MIN_SAMPLE,
        "full_confidence_sample": HURST_FULL_CONFIDENCE_SAMPLE,
    }
    prov = _prov(f"HURST_{method}", params, x, n, n)
    base = {"method": method, "n": n, "disclosures": disclosures, "provenance": prov}
    if method not in ("DFA", "RS"):
        return HurstEstimate(
            status=AnalyticsStatus.INVALID_INPUT, reason="method must be DFA or RS", **base
        )
    if config_problem is not None:
        return HurstEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=config_problem, **base)
    if problem is not None:
        return HurstEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    if n < HURST_MIN_SAMPLE:
        return HurstEstimate(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"n={n} < minimum {HURST_MIN_SAMPLE}",
            **base,
        )
    if len(scales) < 4 or min_box < 4:
        return HurstEstimate(
            status=AnalyticsStatus.INVALID_INPUT,
            reason="need >= 4 distinct box sizes with min_box >= 4",
            **base,
        )
    if float(np.var(x)) == 0.0:
        return HurstEstimate(
            status=AnalyticsStatus.INVALID_INPUT, reason="zero-variance series", **base
        )
    try:
        h, r2, values = _hurst_core(x, method, scales)
    except ValueError as exc:
        return HurstEstimate(status=AnalyticsStatus.INVALID_INPUT, reason=str(exc), **base)

    warnings: list[AnalyticsWarning] = []
    if n < HURST_FULL_CONFIDENCE_SAMPLE:
        warnings.append(AnalyticsWarning.LOW_CONFIDENCE_SAMPLE)
    if r2 < POOR_FIT_R2:
        warnings.append(AnalyticsWarning.POOR_SCALING_FIT)
    ci_lower = ci_upper = ci_level_out = None
    ci_status: AnalyticsStatus | None = None
    ci_reason: str | None = None
    ci_n_failed = 0
    if n_boot > 0:
        ci = stationary_bootstrap_ci(
            x,
            lambda sample: _hurst_core(sample, method, scales)[0],
            n_boot=n_boot,
            level=ci_level,
            seed=seed,
            mean_block_length=mean_block_length,
            estimator_name=f"HURST_{method}",
        )
        ci_status, ci_reason, ci_n_failed = ci.status, ci.reason, ci.n_failed
        ci_ok = (
            ci.status in (AnalyticsStatus.VALID, AnalyticsStatus.DEGRADED)
            and ci.lower is not None
            and ci.upper is not None
            and math.isfinite(ci.lower)
            and math.isfinite(ci.upper)
        )
        if ci_ok:
            ci_lower, ci_upper, ci_level_out = ci.lower, ci.upper, ci_level
            if ci.n_failed:
                warnings.append(AnalyticsWarning.BOOTSTRAP_FAILURES)
        else:
            # R10: the requested CI could not be completed. Keep the point estimate, expose NO
            # bounds, and never report VALID.
            if ci.n_failed:
                warnings.append(AnalyticsWarning.BOOTSTRAP_FAILURES)
            warnings.append(AnalyticsWarning.BOOTSTRAP_CI_UNAVAILABLE)
            ci_reason = f"bootstrap CI {ci.status.value}: {ci.reason or 'no interval'}"
    return HurstEstimate(
        status=AnalyticsStatus.DEGRADED if warnings else AnalyticsStatus.VALID,
        warnings=tuple(warnings),
        reason=ci_reason if AnalyticsWarning.BOOTSTRAP_CI_UNAVAILABLE in warnings else None,
        hurst=h,
        fit_r_squared=r2,
        scales=tuple(scales),
        fluctuations=tuple(float(v) for v in values),
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        ci_level=ci_level_out,
        ci_status=ci_status,
        ci_reason=ci_reason,
        ci_n_failed=ci_n_failed,
        **base,
    )


def variance_ratio(
    returns: Sequence[float] | FloatArray, *, q: int, min_sample: int = MIN_STATS_SAMPLE
) -> VarianceRatioResult:
    """Lo-MacKinlay (1988) VR(q) with overlapping q-sums, bias-corrected variances.

    z_homoskedastic = (VR-1)/sqrt(phi), phi = 2(2q-1)(q-1)/(3q n); z_robust = sqrt(n)(VR-1)/
    sqrt(theta), theta = sum_j [2(q-j)/q]^2 delta_j with the heteroskedasticity-consistent
    delta_j = n * sum (x_t-mu)^2 (x_{t-j}-mu)^2 / [sum (x_t-mu)^2]^2.
    VR < 1 suggests negative serial correlation; descriptive only.
    """
    x, problem = _as_array(returns)
    n = int(x.size)
    params: dict[str, ParamValue] = {"q": q, "overlapping": True, "min_sample": min_sample}
    prov = _prov("VARIANCE_RATIO_LO_MACKINLAY", params, x, n, n)
    base = {"q": q, "n": n, "disclosures": _HURST_DISCLOSURES, "provenance": prov}
    if problem is None and q < 2:
        problem = "q must be >= 2"
    if problem is not None:
        return VarianceRatioResult(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    if n < max(min_sample, 4 * q):
        return VarianceRatioResult(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"n={n} < minimum {max(min_sample, 4 * q)}",
            **base,
        )
    mu = float(np.mean(x))
    dev = x - mu
    var1 = float(np.sum(dev**2) / (n - 1))
    if var1 == 0.0:
        return VarianceRatioResult(
            status=AnalyticsStatus.INVALID_INPUT, reason="zero-variance series", **base
        )
    csum = np.concatenate([[0.0], np.cumsum(x)])
    qsums = csum[q:] - csum[:-q]
    m = q * (n - q + 1) * (1.0 - q / n)
    varq = float(np.sum((qsums - q * mu) ** 2) / m)
    vr = varq / var1
    phi = 2.0 * (2 * q - 1) * (q - 1) / (3.0 * q * n)
    denom = float(np.sum(dev**2)) ** 2
    theta = 0.0
    for j in range(1, q):
        delta_j = n * float(np.sum(dev[j:] ** 2 * dev[:-j] ** 2)) / denom
        theta += (2.0 * (q - j) / q) ** 2 * delta_j
    return VarianceRatioResult(
        status=AnalyticsStatus.VALID,
        variance_ratio=vr,
        z_homoskedastic=(vr - 1.0) / math.sqrt(phi),
        z_robust=math.sqrt(n) * (vr - 1.0) / math.sqrt(theta) if theta > 0 else None,
        **base,
    )


# --------------------------------------------------------------------------- bootstrap


def stationary_bootstrap_indices(
    n: int, n_boot: int, mean_block_length: float, rng: np.random.Generator
) -> NDArray[np.int64]:
    """Politis-Romano stationary bootstrap index matrix (n_boot x n), circular wrap."""
    p = 1.0 / mean_block_length
    idx = np.empty((n_boot, n), dtype=np.int64)
    starts = rng.integers(0, n, size=(n_boot, n))
    new_block = rng.random((n_boot, n)) < p
    idx[:, 0] = starts[:, 0]
    for t in range(1, n):
        idx[:, t] = np.where(new_block[:, t], starts[:, t], (idx[:, t - 1] + 1) % n)
    return idx


def stationary_bootstrap_ci(
    data: Sequence[float] | FloatArray,
    statistic: Callable[[FloatArray], float],
    *,
    n_boot: int = 500,
    level: float = 0.95,
    seed: int = 0,
    mean_block_length: float | None = None,
    estimator_name: str = "CUSTOM",
) -> BootstrapCI:
    """Seeded (PCG64) stationary-bootstrap percentile CI for ``statistic``."""
    x, problem = _as_array(data)
    n = int(x.size)
    config_problem = _bootstrap_config_problem(n_boot, level, mean_block_length, seed)
    if mean_block_length is not None:
        block = float(mean_block_length) if _is_real(mean_block_length) else math.nan
    else:
        block = float(math.ceil(n ** (1 / 3))) if n > 0 else 1.0
    params: dict[str, ParamValue] = {
        "statistic": estimator_name,
        "n_boot": n_boot if _is_real(n_boot) else f"INVALID:{n_boot!r}",
        "level": level if _is_real(level) else f"INVALID:{level!r}",
        "seed": seed if _is_real(seed) else f"INVALID:{seed!r}",
        "rng": "numpy.PCG64",
        "mean_block_length": block,
        "interval": "percentile",
    }
    prov = _prov("STATIONARY_BOOTSTRAP_CI", params, x, n, n)
    base = {
        "level": float(level) if _is_real(level) else math.nan,
        "n_boot": n_boot if _is_int(n_boot) else -1,
        "mean_block_length": block,
        "seed": seed if _is_int(seed) else -1,
        "disclosures": (AnalyticsDisclosure.BOOTSTRAP_CI_SHORT_MEMORY,),
        "provenance": prov,
    }
    if config_problem is not None:
        problem = config_problem
    if problem is not None:
        return BootstrapCI(status=AnalyticsStatus.INVALID_INPUT, reason=problem, **base)
    if n < MIN_STATS_SAMPLE:
        return BootstrapCI(
            status=AnalyticsStatus.INSUFFICIENT_SAMPLE,
            reason=f"n={n} < minimum {MIN_STATS_SAMPLE}",
            **base,
        )
    try:
        estimate = float(statistic(x))
    except (ValueError, FloatingPointError, ZeroDivisionError) as exc:
        return BootstrapCI(
            status=AnalyticsStatus.UNAVAILABLE,
            reason=f"statistic failed on the full sample: {exc}",
            **base,
        )
    if not math.isfinite(estimate):
        return BootstrapCI(
            status=AnalyticsStatus.UNAVAILABLE,
            reason="statistic is non-finite on the full sample",
            **base,
        )
    rng = np.random.Generator(np.random.PCG64(seed))
    idx = stationary_bootstrap_indices(n, n_boot, block, rng)
    draws: list[float] = []
    failed = 0
    for row in idx:
        try:
            value = float(statistic(x[row]))
        except (ValueError, FloatingPointError, ZeroDivisionError):
            failed += 1
            continue
        if math.isfinite(value):
            draws.append(value)
        else:
            failed += 1
    if len(draws) < (1.0 - MAX_BOOTSTRAP_FAILURE_FRACTION) * n_boot:
        return BootstrapCI(
            status=AnalyticsStatus.UNAVAILABLE,
            reason=f"{failed} of {n_boot} bootstrap replicates failed",
            estimate=estimate,
            n_failed=failed,
            **base,
        )
    alpha = 1.0 - level
    lower, upper = np.quantile(np.asarray(draws), [alpha / 2.0, 1.0 - alpha / 2.0])
    return BootstrapCI(
        status=AnalyticsStatus.DEGRADED if failed else AnalyticsStatus.VALID,
        warnings=(AnalyticsWarning.BOOTSTRAP_FAILURES,) if failed else (),
        estimate=estimate,
        lower=float(lower),
        upper=float(upper),
        n_failed=failed,
        **base,
    )
