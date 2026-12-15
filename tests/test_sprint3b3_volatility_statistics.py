"""Sprint 3B.3: volatility analytics & statistical/Hurst engine tests.

All data is deterministic synthetic data (seeded NumPy PCG64) or hand-built series with
closed-form reference values computed independently inside the tests.
"""

import ast
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from backend.app.domain.analytics import (
    AnalyticsDisclosure,
    AnalyticsStatus,
    AnalyticsWarning,
    IVQuote,
    OHLCBar,
    PriceObservation,
    ReturnType,
    SurfacePointSource,
    inputs_sha256,
)
from backend.app.domain.enums import ContractType
from backend.app.services.quant.statistics import (
    autocorrelation,
    describe_returns,
    hurst_exponent,
    stationarity_tests,
    stationary_bootstrap_ci,
    variance_ratio,
)
from backend.app.services.quant.volatility import (
    build_iv_surface,
    close_to_close_volatility,
    interpolate_smile,
    intraday_realized_volatility,
    parkinson_volatility,
    rolling_close_to_close_volatility,
    surface_lookup,
)

S = AnalyticsStatus
W = AnalyticsWarning
T0 = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
IST = timedelta(hours=5, minutes=30)


def _rng(seed: int) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64(seed))


def _closes_from_returns(
    returns: list[float] | np.ndarray, start: float = 100.0
) -> list[PriceObservation]:
    prices = start * np.exp(np.concatenate([[0.0], np.cumsum(returns)]))
    return [PriceObservation(T0 + timedelta(days=i), float(p)) for i, p in enumerate(prices)]


def fractional_gaussian_noise(n: int, hurst: float, seed: int) -> np.ndarray:
    """Exact fGn via Davies-Harte circulant embedding (test-only reference generator)."""
    k = np.arange(0, n + 1)
    gamma = 0.5 * (
        np.abs(k - 1) ** (2 * hurst) - 2 * np.abs(k) ** (2 * hurst) + np.abs(k + 1) ** (2 * hurst)
    )
    circ = np.concatenate([gamma, gamma[-2:0:-1]])
    lam = np.fft.fft(circ).real
    assert lam.min() > -1e-9
    m = circ.size
    rng = _rng(seed)
    z = rng.standard_normal(m) + 1j * rng.standard_normal(m)
    return np.fft.fft(np.sqrt(np.clip(lam, 0.0, None) / m) * z).real[:n]


def _ar1(n: int, phi: float, seed: int) -> np.ndarray:
    e = _rng(seed).standard_normal(n)
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = phi * x[t - 1] + e[t]
    return x


WHITE = _rng(42).standard_normal(2048)


# ===================================================================== close-to-close


def test_close_to_close_exact_reference() -> None:
    a = 0.01
    rets = [a if i % 2 == 0 else -a for i in range(40)]
    est = close_to_close_volatility(_closes_from_returns(rets))
    expected = a * math.sqrt(40 / 39)  # mean 0, sum sq = 40 a^2, ddof=1
    assert est.status == S.VALID
    assert est.sigma_per_period == pytest.approx(expected, abs=1e-12)
    assert est.sigma_annualized == pytest.approx(math.sqrt(252) * expected, abs=1e-12)
    assert est.n_returns == 40 and est.time_basis == "TRADING_252"
    assert est.provenance.parameters["ddof"] == 1
    assert est.provenance.calculation_version == "S3B_ANALYTICS_V1"


def test_close_to_close_matches_numpy_on_random_series() -> None:
    rets = _rng(1).normal(0.0, 0.012, 60)
    est = close_to_close_volatility(
        _closes_from_returns(rets), periods_per_year=365.0, time_basis="CALENDAR_365"
    )
    log_r = np.diff(np.log([o.close for o in _closes_from_returns(rets)]))
    assert est.sigma_per_period == pytest.approx(float(np.std(log_r, ddof=1)), abs=1e-12)
    assert est.sigma_annualized == pytest.approx(
        math.sqrt(365) * float(np.std(log_r, ddof=1)), abs=1e-12
    )


def test_close_to_close_fail_closed_cases() -> None:
    obs = _closes_from_returns([0.01] * 25)
    assert close_to_close_volatility(obs[:20]).status == S.INSUFFICIENT_SAMPLE
    bad = list(obs)
    bad[5] = PriceObservation(bad[5].ts_utc, float("nan"))
    assert close_to_close_volatility(bad).status == S.INVALID_INPUT
    bad[5] = PriceObservation(bad[5].ts_utc, -1.0)
    assert close_to_close_volatility(bad).status == S.INVALID_INPUT
    unordered = [obs[1], obs[0], *obs[2:]]
    assert close_to_close_volatility(unordered).status == S.INVALID_INPUT
    naive = [PriceObservation(o.ts_utc.replace(tzinfo=None), o.close) for o in obs]
    assert close_to_close_volatility(naive).status == S.INVALID_INPUT
    assert close_to_close_volatility(obs, periods_per_year=0.0).status == S.INVALID_INPUT


def test_close_to_close_gap_and_staleness_degrade_never_valid() -> None:
    obs = _closes_from_returns(_rng(2).normal(0, 0.01, 30))
    gapped = obs[:10] + [PriceObservation(o.ts_utc + timedelta(days=30), o.close) for o in obs[10:]]
    est = close_to_close_volatility(gapped)
    assert est.status == S.DEGRADED and W.DATA_GAP in est.warnings
    assert est.sigma_annualized is not None
    stale = close_to_close_volatility(
        obs, as_of_utc=obs[-1].ts_utc + timedelta(days=10), max_staleness=timedelta(days=3)
    )
    assert stale.status == S.DEGRADED and stale.warnings == (W.STALE_DATA,)


def test_rolling_windows_are_independent_estimates() -> None:
    rets = _rng(3).normal(0, 0.01, 45)
    obs = _closes_from_returns(rets)
    roll = rolling_close_to_close_volatility(obs, window=20, step=5)
    assert roll.status == S.VALID
    ends = list(range(20, 46, 5))
    assert len(roll.windows) == len(ends)
    for w, end in zip(roll.windows, ends, strict=True):
        ref = close_to_close_volatility(obs[end - 20 : end + 1])
        assert w.sigma_annualized == pytest.approx(ref.sigma_annualized, abs=1e-15)
        assert w.window_end_utc == obs[end].ts_utc and w.n_returns == 20
    assert rolling_close_to_close_volatility(obs[:15], window=20).status == S.INSUFFICIENT_SAMPLE
    assert rolling_close_to_close_volatility(obs, window=10).status == S.INVALID_INPUT


# ========================================================================== Parkinson


def _ohlc(n: int, ratio: float) -> list[OHLCBar]:
    return [
        OHLCBar(T0 + timedelta(days=i), 100.0, 100.0 * ratio, 100.0, 100.0 * ratio)
        for i in range(n)
    ]


def test_parkinson_exact_reference_and_disclosure() -> None:
    est = parkinson_volatility(_ohlc(25, 1.02))
    expected = math.log(1.02) / math.sqrt(4 * math.log(2))  # constant range
    assert est.status == S.VALID
    assert est.sigma_per_period == pytest.approx(expected, abs=1e-14)
    assert est.sigma_annualized == pytest.approx(math.sqrt(252) * expected, abs=1e-13)
    assert AnalyticsDisclosure.PARKINSON_DOWNWARD_BIAS in est.disclosures


def test_parkinson_brownian_range_expectation() -> None:
    """E[ln(H/L)^2] = 4 ln2 sigma^2 for Brownian motion; a fine-grid GBM recovers sigma.

    Discrete sampling of the path biases the observed range (and Parkinson) slightly downward.
    """
    rng = _rng(3)
    sigma, steps, days = 0.20, 390, 250
    dt = 1 / 252 / steps
    bars, p = [], 100.0
    for d in range(days):
        path = p * np.exp(np.cumsum(rng.standard_normal(steps) * sigma * math.sqrt(dt)))
        bars.append(
            OHLCBar(
                T0 + timedelta(days=d), p, max(p, path.max()), min(p, path.min()), float(path[-1])
            )
        )
        p = float(path[-1])
    est = parkinson_volatility(bars)
    assert est.sigma_annualized is not None
    assert 0.17 < est.sigma_annualized < 0.20  # discrete sampling biases the range downward


def test_parkinson_invalid_and_zero_range() -> None:
    bars = _ohlc(25, 1.01)
    inconsistent = [OHLCBar(bars[0].ts_utc, 100.0, 99.0, 98.0, 100.5), *bars[1:]]
    assert parkinson_volatility(inconsistent).status == S.INVALID_INPUT
    nonpos = [OHLCBar(bars[0].ts_utc, 0.0, 1.0, 0.0, 1.0), *bars[1:]]
    assert parkinson_volatility(nonpos).status == S.INVALID_INPUT
    flat = [OHLCBar(bars[0].ts_utc, 100.0, 100.0, 100.0, 100.0), *bars[1:]]
    est = parkinson_volatility(flat)
    assert est.status == S.DEGRADED and W.ZERO_RANGE_BARS in est.warnings
    assert parkinson_volatility(bars[:10]).status == S.INSUFFICIENT_SAMPLE


# ===================================================================== realized vol


def _session_bars(
    day: date,
    interval: int,
    returns: list[float],
    start: float = 100.0,
    skip: set[int] | None = None,
) -> list[PriceObservation]:
    open_utc = datetime(day.year, day.month, day.day, 9, 15, tzinfo=UTC) - IST
    prices = start * np.exp(np.concatenate([[0.0], np.cumsum(returns)]))
    return [
        PriceObservation(open_utc + timedelta(minutes=interval * i), float(p))
        for i, p in enumerate(prices)
        if not skip or i not in skip
    ]


def test_realized_vol_excludes_overnight_jump() -> None:
    day = date(2026, 12, 14)
    rets = [0.001 if i % 2 == 0 else -0.001 for i in range(74)]  # 75 five-minute bars
    bars = _session_bars(day, 5, rets, start=105.0)
    rv = intraday_realized_volatility(bars, bar_interval_minutes=5, previous_session_close=100.0)
    assert rv.status == S.VALID and rv.bars_expected == 75 and rv.coverage_ratio == 1.0
    assert rv.rv_daily_variance == pytest.approx(74 * 1e-6, abs=1e-15)
    assert rv.sigma_annualized == pytest.approx(math.sqrt(252 * 74e-6), abs=1e-12)
    assert rv.overnight_log_return == pytest.approx(math.log(105 / 100), abs=1e-15)
    assert AnalyticsDisclosure.OVERNIGHT_EXCLUDED_FROM_RV in rv.disclosures
    # Close-to-close including the +4.9 % overnight gap is far larger than intraday RV.
    cc_sq = math.log(bars[-1].close / 100.0) ** 2
    assert cc_sq > rv.rv_daily_variance * 10
    assert rv.session_date == day


def test_realized_vol_coverage_and_session_guards() -> None:
    day = date(2026, 12, 14)
    rets = [0.001] * 74
    partial = _session_bars(day, 5, rets, skip=set(range(60, 75)))  # 60/75 = 0.8
    rv = intraday_realized_volatility(partial, bar_interval_minutes=5)
    assert rv.status == S.DEGRADED and rv.warnings == (W.INCOMPLETE_SESSION_COVERAGE,)
    sparse = _session_bars(day, 5, rets, skip=set(range(30, 75)))  # 30/75 = 0.4
    assert intraday_realized_volatility(sparse, bar_interval_minutes=5).status == (
        S.INSUFFICIENT_SAMPLE
    )
    bars = _session_bars(day, 5, rets)
    late = [*bars[:-1], PriceObservation(bars[-1].ts_utc + timedelta(minutes=10), 101.0)]
    assert intraday_realized_volatility(late, bar_interval_minutes=5).status == S.INVALID_INPUT
    off_grid = [PriceObservation(bars[0].ts_utc + timedelta(minutes=2), 100.0), *bars[1:]]
    assert intraday_realized_volatility(off_grid, bar_interval_minutes=5).status == (
        S.INVALID_INPUT
    )
    assert intraday_realized_volatility(bars, bar_interval_minutes=7).status == S.INVALID_INPUT


# ========================================================================== IV surface

AS_OF = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
EXP1 = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
EXP2 = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
FWD = 25000.0


def _q(
    strike: float,
    iv: float | None,
    *,
    ct: ContractType = ContractType.CE,
    status: str = "VALID",
    age_min: float = 1.0,
    expiry: datetime = EXP1,
) -> IVQuote:
    return IVQuote(
        expiry_ts_utc=expiry,
        strike=strike,
        contract_type=ct,
        forward=FWD,
        implied_vol=iv,
        iv_status=status,
        quote_ts_utc=AS_OF - timedelta(minutes=age_min),
    )


def _chain() -> list[IVQuote]:
    ce = [_q(k, v) for k, v in [(24500, 0.17), (25000, 0.15), (25500, 0.16), (26000, 0.18)]]
    pe = [_q(k, v, ct=ContractType.PE) for k, v in [(24500, 0.175), (25000, 0.152), (25500, 0.158)]]
    return ce + pe


def test_surface_observed_grid_log_moneyness_and_put_call_spread() -> None:
    surface = build_iv_surface(_chain(), as_of_utc=AS_OF)
    assert surface.status == S.VALID
    ce = next(s for s in surface.slices if s.contract_type == ContractType.CE)
    assert ce.k_min == 24500 and ce.k_max == 26000 and ce.n_valid_strikes == 4
    assert ce.t_cal_years == pytest.approx((EXP1 - AS_OF).total_seconds() / (365 * 86400))
    p = ce.points[0]
    assert p.source == SurfacePointSource.OBSERVED and not p.is_inferred
    assert p.log_moneyness == pytest.approx(math.log(24500 / 25000), abs=1e-15)
    spreads = {s.strike: s.abs_spread for s in surface.put_call_spreads}
    assert spreads == pytest.approx({24500: 0.005, 25000: 0.002, 25500: 0.002})
    assert AnalyticsDisclosure.NO_WING_EXTRAPOLATION in surface.disclosures


def test_interior_interpolation_is_linear_in_log_moneyness_and_tagged() -> None:
    surface = build_iv_surface(_chain(), as_of_utc=AS_OF)
    ce = next(s for s in surface.slices if s.contract_type == ContractType.CE)
    k = 25250.0
    pt = interpolate_smile(ce, k)
    x0, x1, x = (math.log(v / FWD) for v in (25000.0, 25500.0, k))
    expected = 0.15 + (x - x0) / (x1 - x0) * (0.16 - 0.15)
    assert pt.implied_vol == pytest.approx(expected, abs=1e-15)
    assert pt.source == SurfacePointSource.INTERPOLATED and pt.is_inferred
    assert pt.method == "INTERIOR_LINEAR_LOG_M" and pt.status == S.VALID
    observed = interpolate_smile(ce, 25500.0)
    assert observed.source == SurfacePointSource.OBSERVED and observed.implied_vol == 0.16


@pytest.mark.parametrize("strike", [24499.0, 26001.0, 20000.0, 30000.0])
def test_no_wing_extrapolation(strike: float) -> None:
    surface = build_iv_surface(_chain(), as_of_utc=AS_OF)
    ce = next(s for s in surface.slices if s.contract_type == ContractType.CE)
    pt = interpolate_smile(ce, strike)
    assert pt.status == S.UNAVAILABLE and pt.implied_vol is None
    assert pt.reason == "UNAVAILABLE_OUTSIDE_SUPPORT"


def test_no_cross_maturity_interpolation() -> None:
    quotes = _chain() + [_q(k, 0.2, expiry=EXP2) for k in (24500, 25000, 25500)]
    surface = build_iv_surface(quotes, as_of_utc=AS_OF)
    mid = EXP1 + (EXP2 - EXP1) / 2
    pt = surface_lookup(surface, expiry_ts_utc=mid, contract_type=ContractType.CE, strike=25000)
    assert pt.status == S.UNAVAILABLE and pt.implied_vol is None
    assert pt.reason == "NO_OBSERVED_EXPIRY_NO_CROSS_MATURITY_INTERPOLATION"
    ok = surface_lookup(surface, expiry_ts_utc=EXP2, contract_type=ContractType.CE, strike=25000)
    assert ok.implied_vol == 0.2


def test_sparse_stale_and_unusable_quotes() -> None:
    quotes = [
        _q(24500, 0.17),
        _q(25000, 0.15, age_min=30),  # stale
        _q(25500, None, status="OUT_OF_BOUNDS"),  # unusable solver status
        _q(26000, 0.18),
        _q(24500, 0.17, ct=ContractType.PE),
        _q(25000, 0.15, ct=ContractType.PE),
        _q(25500, 0.16, ct=ContractType.PE),
    ]
    surface = build_iv_surface(quotes, as_of_utc=AS_OF)
    ce = next(s for s in surface.slices if s.contract_type == ContractType.CE)
    assert ce.status == S.UNAVAILABLE and (ce.reason or "").startswith("SPARSE_CHAIN")
    assert ce.n_excluded == 2 and ce.n_valid_strikes == 2
    assert {W.STALE_QUOTES_EXCLUDED, W.UNUSABLE_IV_EXCLUDED} <= set(ce.warnings)
    assert interpolate_smile(ce, 25000.0).status == S.UNAVAILABLE
    pe = next(s for s in surface.slices if s.contract_type == ContractType.PE)
    assert pe.status == S.VALID
    assert surface.status == S.DEGRADED  # never VALID when a slice is unavailable


def test_degraded_source_iv_propagates_and_expired_slice_unavailable() -> None:
    quotes = [_q(24500, 0.17), _q(25000, 0.15, status="DEGRADED"), _q(25500, 0.16)]
    surface = build_iv_surface(quotes, as_of_utc=AS_OF)
    ce = surface.slices[0]
    assert ce.status == S.DEGRADED and W.DEGRADED_SOURCE_IV in ce.warnings
    pt = interpolate_smile(ce, 24750.0)
    assert pt.status == S.DEGRADED and pt.warnings == (W.DEGRADED_SOURCE_IV,)
    expired = build_iv_surface(
        [_q(k, 0.2, expiry=AS_OF - timedelta(days=1)) for k in (24500, 25000, 25500)],
        as_of_utc=AS_OF,
    )
    assert expired.status == S.UNAVAILABLE and expired.slices[0].reason == "EXPIRED"
    dup = build_iv_surface([_q(25000, 0.15), _q(25000, 0.16), _q(25500, 0.16)], as_of_utc=AS_OF)
    assert dup.slices[0].status == S.INVALID_INPUT


# ==================================================================== distribution


def test_moments_and_jarque_bera_known_reference() -> None:
    x = np.array([0.01, -0.02, 0.03, 0.005, -0.015, 0.04, -0.01, 0.0, 0.02, -0.03] * 4)
    res = describe_returns(x, return_type=ReturnType.LOG)
    n = x.size
    d = x - x.mean()
    m2, m3, m4 = (np.mean(d**k) for k in (2, 3, 4))
    g1, g2 = m3 / m2**1.5, m4 / m2**2 - 3.0
    skew_adj = math.sqrt(n * (n - 1)) / (n - 2) * g1
    kurt_adj = (n - 1) / ((n - 2) * (n - 3)) * ((n + 1) * g2 + 6.0)
    jb = n / 6.0 * (g1**2 + g2**2 / 4.0)
    assert res.status == S.VALID and res.n == n
    assert res.mean == pytest.approx(float(x.mean()), abs=1e-15)
    assert res.std == pytest.approx(float(np.std(x, ddof=1)), abs=1e-15)
    assert res.skewness == pytest.approx(skew_adj, abs=1e-12)
    assert res.excess_kurtosis == pytest.approx(kurt_adj, abs=1e-12)
    assert res.jarque_bera_stat == pytest.approx(jb, abs=1e-10)
    assert res.jarque_bera_pvalue == pytest.approx(math.exp(-jb / 2.0), abs=1e-12)  # chi2(2) sf


def test_distribution_guards() -> None:
    assert describe_returns([0.01] * 10, return_type=ReturnType.LOG).status == S.INSUFFICIENT_SAMPLE
    assert describe_returns([0.01] * 40, return_type=ReturnType.LOG).status == S.INVALID_INPUT
    bad = list(WHITE[:40])
    bad[3] = float("inf")
    assert describe_returns(bad, return_type=ReturnType.ARITHMETIC).status == S.INVALID_INPUT


def test_ljung_box_matches_closed_form() -> None:
    x = _ar1(300, 0.4, seed=5)
    res = autocorrelation(x, lags=(1, 5, 10))
    n = x.size
    d = x - x.mean()
    rho = [float(np.sum(d[k:] * d[:-k]) / np.sum(d**2)) for k in range(1, 11)]
    for lag, q in zip((1, 5, 10), res.ljung_box_stat, strict=True):
        expected = n * (n + 2) * sum(rho[k - 1] ** 2 / (n - k) for k in range(1, lag + 1))
        assert q == pytest.approx(expected, rel=1e-10)
    assert res.acf[1] == pytest.approx(rho[0], abs=1e-12)
    assert res.ljung_box_pvalue[0] < 1e-6  # strong AR(1) dependence detected
    white = autocorrelation(WHITE[:500])
    assert min(white.ljung_box_pvalue) > 0.01
    assert autocorrelation(WHITE[:20]).status == S.INSUFFICIENT_SAMPLE


def test_adf_kpss_white_noise_vs_random_walk() -> None:
    wn = stationarity_tests(WHITE)
    assert wn.status == S.VALID
    assert wn.adf_pvalue is not None and wn.adf_pvalue < 0.01  # rejects unit root
    assert wn.kpss_pvalue is not None and wn.kpss_pvalue >= 0.05  # does not reject stationarity
    assert wn.kpss_pvalue_bound == "AT_LEAST"  # statsmodels table truncation made explicit
    rw = stationarity_tests(np.cumsum(WHITE))
    assert rw.adf_pvalue is not None and rw.adf_pvalue > 0.10  # cannot reject unit root
    assert rw.kpss_pvalue is not None and rw.kpss_pvalue <= 0.05  # rejects stationarity
    assert stationarity_tests(WHITE[:20]).status == S.INSUFFICIENT_SAMPLE


# ============================================================================ Hurst


def test_dfa_white_noise_band_and_descriptive_disclosures() -> None:
    res = hurst_exponent(WHITE)
    assert res.status == S.VALID and res.hurst is not None
    assert 0.42 <= res.hurst <= 0.58
    assert res.fit_r_squared is not None and res.fit_r_squared > 0.95
    assert AnalyticsDisclosure.HURST_DESCRIPTIVE_ONLY in res.disclosures
    assert AnalyticsDisclosure.DFA_INPUT_IS_INCREMENTS in res.disclosures
    assert res.provenance.parameters["integration_order"] == 1
    assert res.provenance.parameters["dfa_order"] == 1
    assert res.scales[0] == 10 and res.scales[-1] <= 2048 // 4


def test_dfa_separates_mean_reverting_and_persistent() -> None:
    anti = hurst_exponent(_ar1(2048, -0.6, seed=42))
    persistent = hurst_exponent(fractional_gaussian_noise(2048, 0.8, seed=7))
    anti_fgn = hurst_exponent(fractional_gaussian_noise(2048, 0.3, seed=7))
    assert anti.hurst is not None and anti.hurst < 0.45
    assert persistent.hurst is not None and persistent.hurst > 0.65
    assert persistent.hurst == pytest.approx(0.8, abs=0.06)
    assert anti_fgn.hurst is not None and anti_fgn.hurst == pytest.approx(0.3, abs=0.06)


def test_dfa_integration_order_documented_levels_give_alpha_near_1p5() -> None:
    on_returns = hurst_exponent(WHITE)
    on_levels = hurst_exponent(np.cumsum(WHITE))  # misuse: already-integrated input
    assert on_returns.hurst is not None and on_levels.hurst is not None
    assert on_levels.hurst > 0.85
    assert on_levels.hurst == pytest.approx(on_returns.hurst + 1.0, abs=0.15)


def test_rescaled_range_hurst() -> None:
    wn = hurst_exponent(WHITE, method="RS")
    pers = hurst_exponent(fractional_gaussian_noise(2048, 0.8, seed=7), method="RS")
    assert wn.hurst is not None and 0.45 <= wn.hurst <= 0.65
    assert pers.hurst is not None and pers.hurst > 0.65
    assert AnalyticsDisclosure.RS_SMALL_SAMPLE_BIAS in wn.disclosures


def test_hurst_sample_guards() -> None:
    assert hurst_exponent(WHITE[:255]).status == S.INSUFFICIENT_SAMPLE
    assert hurst_exponent(WHITE[:255]).hurst is None
    low = hurst_exponent(WHITE[:300])
    assert low.status == S.DEGRADED and W.LOW_CONFIDENCE_SAMPLE in low.warnings
    assert low.hurst is not None
    assert hurst_exponent(WHITE[:600]).status == S.VALID
    nan = WHITE.copy()
    nan[10] = np.nan
    assert hurst_exponent(nan).status == S.INVALID_INPUT
    assert hurst_exponent(WHITE, method="XYZ").status == S.INVALID_INPUT
    assert hurst_exponent(np.zeros(600)).status == S.INVALID_INPUT


def test_hurst_bootstrap_ci_deterministic() -> None:
    a = hurst_exponent(WHITE, n_boot=100, seed=11)
    b = hurst_exponent(WHITE, n_boot=100, seed=11)
    c = hurst_exponent(WHITE, n_boot=100, seed=12)
    assert a.ci_lower is not None and a.ci_upper is not None
    assert (a.ci_lower, a.ci_upper) == (b.ci_lower, b.ci_upper)  # bit-identical with same seed
    assert (a.ci_lower, a.ci_upper) != (c.ci_lower, c.ci_upper)
    assert a.ci_lower < 0.5 < a.ci_upper
    assert AnalyticsDisclosure.BOOTSTRAP_CI_SHORT_MEMORY in a.disclosures
    assert a.provenance.inputs_sha256 == b.provenance.inputs_sha256
    assert a.provenance.inputs_sha256 != c.provenance.inputs_sha256  # seed is a parameter


# ================================================================== variance ratio


def test_variance_ratio_reference_and_direction() -> None:
    x = WHITE[:1000]
    res = variance_ratio(x, q=2)
    n = x.size
    mu = x.mean()
    var1 = np.sum((x - mu) ** 2) / (n - 1)
    q2 = x[1:] + x[:-1]
    m = 2 * (n - 1) * (1 - 2 / n)
    expected_vr = (np.sum((q2 - 2 * mu) ** 2) / m) / var1
    assert res.variance_ratio == pytest.approx(float(expected_vr), rel=1e-12)
    assert res.z_homoskedastic is not None and abs(res.z_homoskedastic) < 3
    assert res.z_robust is not None and abs(res.z_robust) < 3
    # Under homoskedastic white noise the two z statistics agree closely.
    assert res.z_robust == pytest.approx(res.z_homoskedastic, rel=0.25)
    mr = variance_ratio(_ar1(2048, -0.6, seed=42), q=4)
    assert mr.variance_ratio is not None and mr.variance_ratio < 0.6
    assert mr.z_robust is not None and mr.z_robust < -3
    assert variance_ratio(x, q=1).status == S.INVALID_INPUT
    assert variance_ratio(x[:20], q=10).status == S.INSUFFICIENT_SAMPLE


# ======================================================================= bootstrap


def test_stationary_bootstrap_ci_mean() -> None:
    x = _rng(9).normal(0.001, 0.01, 500)
    ci = stationary_bootstrap_ci(
        x, lambda s: float(np.mean(s)), n_boot=400, seed=3, estimator_name="MEAN"
    )
    assert ci.status == S.VALID and ci.lower is not None and ci.upper is not None
    assert ci.lower < float(np.mean(x)) < ci.upper
    se = 0.01 / math.sqrt(500)
    assert 2.5 * se < ci.upper - ci.lower < 6 * se
    assert ci.mean_block_length == math.ceil(500 ** (1 / 3))
    again = stationary_bootstrap_ci(
        x, lambda s: float(np.mean(s)), n_boot=400, seed=3, estimator_name="MEAN"
    )
    assert (again.lower, again.upper) == (ci.lower, ci.upper)
    assert stationary_bootstrap_ci(x[:10], np.mean, n_boot=100).status == S.INSUFFICIENT_SAMPLE
    assert stationary_bootstrap_ci(x, np.mean, n_boot=10).status == S.INVALID_INPUT


def test_bootstrap_failures_are_reported_not_hidden() -> None:
    x = _rng(9).normal(0, 1, 200)
    calls = {"n": 0}

    def flaky(sample: np.ndarray) -> float:
        calls["n"] += 1
        if calls["n"] % 3 == 0:
            raise ValueError("degenerate")
        return float(np.mean(sample))

    ci = stationary_bootstrap_ci(x, flaky, n_boot=100, seed=1)
    assert ci.status == S.UNAVAILABLE and ci.lower is None and ci.n_failed > 10


# ================================================================== reproducibility


def test_input_hash_reproducibility_and_sensitivity() -> None:
    obs = _closes_from_returns(_rng(4).normal(0, 0.01, 30))
    a = close_to_close_volatility(obs)
    b = close_to_close_volatility(list(obs))
    c = close_to_close_volatility(obs, periods_per_year=365.0, time_basis="CALENDAR_365")
    tweaked = [*obs[:-1], PriceObservation(obs[-1].ts_utc, obs[-1].close * (1 + 1e-12))]
    d = close_to_close_volatility(tweaked)
    assert a.provenance.inputs_sha256 == b.provenance.inputs_sha256
    assert (
        len({a.provenance.inputs_sha256, c.provenance.inputs_sha256, d.provenance.inputs_sha256})
        == 3
    )
    assert inputs_sha256("X", {"p": 1.0}, [1.0, 2.0]) == inputs_sha256("X", {"p": 1.0}, [1.0, 2.0])
    assert inputs_sha256("X", {"p": 1.0}, [1.0, 2.0]) != inputs_sha256("Y", {"p": 1.0}, [1.0, 2.0])


def test_pure_math_modules_do_not_import_web_db_or_frontend() -> None:
    root = Path(__file__).resolve().parent.parent / "backend/app"
    for rel in (
        "services/quant/volatility.py",
        "services/quant/statistics.py",
        "domain/analytics.py",
    ):
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert not imported & {"fastapi", "sqlalchemy", "starlette"}, rel
