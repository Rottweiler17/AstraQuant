"""Sprint 3B.4: Monte Carlo GBM (P vs Q), VaR / Expected Shortfall and VaR backtesting."""

import ast
import hashlib
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from scipy import integrate, stats

from backend.app.domain.enums import ContractType, VerificationStatus
from backend.app.domain.quant import (
    MacroRateObservation,
    PricingModel,
    RateBenchmarkId,
    RatePolicy,
    RateProvenance,
)
from backend.app.domain.risk import (
    RNG_ALGORITHM,
    BacktestObservation,
    HorizonMethod,
    MarketInput,
    OptionPosition,
    ProbabilityMeasure,
    ReturnObservation,
    RiskDisclosure,
    RiskMethod,
    RiskStatus,
    RiskWarning,
    SimulationSummary,
    UnderlyingKind,
    UnderlyingPosition,
)
from backend.app.services.quant import monte_carlo as mc
from backend.app.services.quant import risk_metrics as rm
from backend.app.services.quant.pricing import (
    black76_price,
    bsm_price,
    model_price,
    year_fraction_act365f,
)
from backend.app.services.quant.rates import RateSelectionService
from tests.test_sprint3b_pricing_greeks_iv import _SRC, _TEST_VERIFIED_REF, _entitlement

ROOT = Path(__file__).resolve().parents[1]
CE, PE = ContractType.CE, ContractType.PE
B76, BSM = PricingModel.BLACK76, PricingModel.BSM
P, Q = ProbabilityMeasure.P, ProbabilityMeasure.Q
SPOT, FUT = UnderlyingKind.SPOT, UnderlyingKind.FUTURES
AS_OF = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
OBS_TS = AS_OF - timedelta(minutes=5)
DAY = timedelta(days=1)
SRC = "TEST_ONLY_SYNTHETIC_SNAPSHOT"


def mi(value: float, ts: datetime = OBS_TS, source: str = SRC) -> MarketInput:
    return MarketInput(value=value, observed_ts_utc=ts, source_reference=source)


def rbi_rate(days: int, *, verified: bool = True, pricing: datetime = AS_OF) -> RateProvenance:
    status = VerificationStatus.VERIFIED if verified else VerificationStatus.UNVERIFIED
    obs = MacroRateObservation(
        source_id=_SRC,
        benchmark_id=RateBenchmarkId.RBI_TBILL_91D,
        raw_yield_pct=Decimal("6.5"),
        tenor_days=91,
        observation_date=datetime(2026, 12, 9).date(),
        effective_date=datetime(2026, 12, 9).date(),
        publication_ts_utc=datetime(2026, 12, 9, 12, 30, tzinfo=UTC),
        methodology_version="RBI_TBILL_91D_CUTOFF_YIELD_V1",
        source_reference=_TEST_VERIFIED_REF if verified else "SYNTHETIC_TEST_FIXTURE",
        verification_status=status,
    )
    return RateSelectionService().select(
        RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED,
        pricing_ts_utc=pricing,
        contract_days=days,
        observations=[obs],
        entitlement=_entitlement(_SRC),
        allow_unverified_research_override=not verified,
    )


def sim_p(**kw: object) -> mc.SimulationOutput:  # type: ignore[name-defined]
    args: dict[str, object] = {
        "measure": P,
        "underlying_kind": FUT,
        "s0": mi(25_000.0),
        "sigma": mi(0.15, source="TEST_ONLY_CLOSE_TO_CLOSE_VOL"),
        "horizon_years": 1 / 252,
        "time_basis": "TRADING_252",
        "as_of_utc": AS_OF,
        "seed": 20261215,
        "n_paths": 20_000,
        "real_world_drift": 0.08,
        "drift_source": "TEST_ONLY_CALLER_ASSUMPTION",
    }
    args.update(kw)
    return mc.simulate_gbm(**args)  # type: ignore[arg-type]


def sim_q(days: int = 91, **kw: object) -> mc.SimulationOutput:  # type: ignore[name-defined]
    args: dict[str, object] = {
        "measure": Q,
        "underlying_kind": FUT,
        "s0": mi(25_000.0),
        "sigma": mi(0.15, source="TEST_ONLY_IV_SNAPSHOT"),
        "horizon_years": days / 365,
        "time_basis": "ACT/365F",
        "as_of_utc": AS_OF,
        "seed": 7,
        "n_paths": 100_000,
        "rate": rbi_rate(days),
    }
    args.update(kw)
    return mc.simulate_gbm(**args)  # type: ignore[arg-type]


def daily_returns(n: int, *, seed: int = 11, sd: float = 0.01, df: float | None = None) -> list:
    rng = np.random.default_rng(seed)
    draws = rng.standard_t(df, n) * sd if df is not None else rng.normal(0.0002, sd, n)
    start = AS_OF - n * DAY
    return [
        ReturnObservation(ts_utc=start + (i + 1) * DAY, simple_return=float(r))
        for i, r in enumerate(draws)
    ]


def option(
    pid: str = "opt1",
    *,
    ct: ContractType = CE,
    strike: float = 25_000.0,
    days: int = 91,
    qty: float = -75.0,
    model: PricingModel = B76,
    iv: MarketInput | None = None,
    dividend: float | None = None,
) -> OptionPosition:
    return OptionPosition(
        position_id=pid,
        contract_type=ct,
        strike=strike,
        expiry_ts_utc=AS_OF + days * DAY,
        quantity=qty,
        model=model,
        implied_vol=iv or mi(0.16, source="TEST_ONLY_IV_SNAPSHOT"),
        dividend_yield=dividend,
    )


def hist(returns: list, positions: list, **kw: object):  # type: ignore[no-untyped-def]
    args: dict[str, object] = {
        "positions": positions,
        "underlying": mi(25_000.0),
        "underlying_kind": FUT,
        "as_of_utc": AS_OF,
        "confidence": 0.95,
        "horizon_method": HorizonMethod.SINGLE_PERIOD,
        "horizon_periods": 1,
        "horizon_calendar": DAY,
    }
    args.update(kw)
    return rm.historical_var_es(returns, **args)  # type: ignore[arg-type]


def para(returns: list, positions: list, **kw: object):  # type: ignore[no-untyped-def]
    args: dict[str, object] = {
        "positions": positions,
        "underlying": mi(25_000.0),
        "underlying_kind": FUT,
        "as_of_utc": AS_OF,
        "confidence": 0.99,
        "distribution": RiskMethod.PARAMETRIC_NORMAL,
        "horizon_method": HorizonMethod.SINGLE_PERIOD,
        "horizon_periods": 1,
        "horizon_calendar": DAY,
    }
    args.update(kw)
    return rm.parametric_var_es(returns, **args)  # type: ignore[arg-type]


LONG = [UnderlyingPosition(position_id="fut1", quantity=75.0)]


# ===================================================================== reproducibility


def test_seeded_simulation_is_bit_reproducible_and_seed_sensitive() -> None:
    a, b, c = sim_p(), sim_p(), sim_p(seed=20261216)
    assert np.array_equal(a.terminal_levels, b.terminal_levels)
    assert a.summary.provenance.inputs_sha256 == b.summary.provenance.inputs_sha256
    assert not np.array_equal(a.terminal_levels, c.terminal_levels)
    assert a.summary.provenance.inputs_sha256 != c.summary.provenance.inputs_sha256


@pytest.mark.parametrize("seed", [None, -1, 1.5, True, "42"])
def test_unseeded_or_invalid_seed_is_refused(seed: object) -> None:
    out = sim_p(seed=seed)
    assert out.summary.status == RiskStatus.INVALID_INPUT
    assert "seed" in (out.summary.reason or "")
    assert out.terminal_levels.size == 0


def test_provenance_records_rng_seed_versions_parameters_and_sources() -> None:
    prov = sim_p().summary.provenance
    assert prov.calculation_version == "S3B_RISK_V1"
    assert prov.rng_algorithm == RNG_ALGORITHM == "numpy.random.Generator(PCG64)"
    assert prov.seed == 20261215
    assert set(prov.software_versions) == {"python", "numpy", "scipy"}
    assert prov.software_versions["numpy"] == np.__version__
    assert prov.parameters["measure"] == "P"
    assert prov.parameters["real_world_drift"] == 0.08
    assert prov.parameters["s0_observed_ts_utc"] == OBS_TS.isoformat()
    assert prov.parameters["as_of_utc"] == AS_OF.isoformat()
    assert "TEST_ONLY_CALLER_ASSUMPTION" in prov.source_references
    assert "TEST_ONLY_CLOSE_TO_CLOSE_VOL" in prov.source_references
    assert len(prov.inputs_sha256) == 64 and prov.n_used == prov.n_input == 20_000


def test_simulation_is_never_a_forecast() -> None:
    for out in (sim_p(), sim_q(n_paths=1_000)):
        s = out.summary
        assert s.is_simulation is True and s.is_forecast is False
        assert RiskDisclosure.SIMULATED_SCENARIO_NOT_FORECAST in s.disclosures
    with pytest.raises(ValidationError):
        SimulationSummary(**{**sim_p().summary.model_dump(), "is_forecast": True})


# ========================================================================== GBM math


def test_p_measure_mean_matches_analytic_lognormal_mean() -> None:
    out = sim_p(horizon_years=0.5, n_paths=100_000, n_steps=10)
    s = out.summary
    assert s.status == RiskStatus.VALID and s.drift_annual == 0.08
    assert s.analytic_mean_terminal == pytest.approx(25_000.0 * math.exp(0.04))
    assert s.mean_z_score is not None and abs(s.mean_z_score) < 4.0
    assert s.ci95_low is not None and s.ci95_high is not None
    assert s.ci95_low < s.mean_terminal < s.ci95_high  # type: ignore[operator]
    # log-returns ~ N((mu - sigma^2/2) T, sigma^2 T)
    log_r = np.log(out.terminal_levels / 25_000.0)
    se_log = 0.15 * math.sqrt(0.5) / math.sqrt(100_000)
    assert log_r.mean() == pytest.approx((0.08 - 0.5 * 0.15**2) * 0.5, abs=4 * se_log)
    assert log_r.std(ddof=1) == pytest.approx(0.15 * math.sqrt(0.5), rel=0.01)
    assert set(s.quantiles) == {"0.01", "0.05", "0.50", "0.95", "0.99"}
    assert [c.n_paths for c in s.convergence] == [12_500, 25_000, 50_000, 100_000]


def test_zero_volatility_is_deterministic_drift() -> None:
    out = sim_p(sigma=mi(0.0), horizon_years=1.0, n_steps=4)
    assert np.allclose(out.terminal_levels, 25_000.0 * math.exp(0.08))
    assert out.summary.max_drawdown_quantiles["0.99"] == 0.0


def test_stored_paths_and_drawdown_are_consistent() -> None:
    out = sim_p(n_paths=500, n_steps=20, store_paths=True, horizon_years=20 / 252)
    assert out.paths is not None and out.paths.shape == (500, 21)
    assert np.all(out.paths[:, 0] == 25_000.0)
    assert np.allclose(out.paths[:, -1], out.terminal_levels)
    running = np.maximum.accumulate(out.paths, axis=1)
    dd = (1.0 - out.paths / running).max(axis=1)
    assert out.summary.max_drawdown_quantiles["0.95"] == pytest.approx(np.quantile(dd, 0.95))
    assert all(0.0 <= v < 1.0 for v in out.summary.max_drawdown_quantiles.values())


@pytest.mark.parametrize("ct", [CE, PE])
def test_q_measure_futures_value_converges_to_black76(ct: ContractType) -> None:
    out = sim_q()
    assert out.summary.status == RiskStatus.VALID and out.summary.drift_annual == 0.0
    t = 91 / 365
    rate = rbi_rate(91)
    val = mc.risk_neutral_european_value(out, ct, 25_200.0)
    ref = black76_price(ct, 25_000.0, 25_200.0, t, rate.rate_cc, 0.15)
    assert val.status == RiskStatus.VALID and val.standard_error is not None
    assert abs(val.value - ref) < 3.5 * val.standard_error  # type: ignore[operator]
    assert val.discount_factor == pytest.approx(math.exp(-rate.rate_cc * t))
    assert RiskDisclosure.RISK_NEUTRAL_FOR_VALUATION_ONLY in val.disclosures


@pytest.mark.parametrize("ct", [CE, PE])
def test_q_measure_spot_value_converges_to_bsm_with_explicit_carry(ct: ContractType) -> None:
    out = sim_q(underlying_kind=SPOT, carry_yield=0.012, antithetic=True)
    rate = rbi_rate(91)
    assert out.summary.drift_annual == pytest.approx(rate.rate_cc - 0.012)
    val = mc.risk_neutral_european_value(out, ct, 24_800.0)
    ref = bsm_price(ct, 25_000.0, 24_800.0, 91 / 365, rate.rate_cc, 0.15, 0.012)
    assert abs(val.value - ref) < 3.5 * val.standard_error  # type: ignore[operator]


def test_antithetic_variates_reduce_standard_error() -> None:
    plain = sim_q(n_paths=40_000)
    anti = sim_q(n_paths=40_000, antithetic=True)
    v_plain = mc.risk_neutral_european_value(plain, CE, 25_000.0)
    v_anti = mc.risk_neutral_european_value(anti, CE, 25_000.0)
    assert v_anti.standard_error < v_plain.standard_error  # type: ignore[operator]
    assert RiskDisclosure.ANTITHETIC_PAIRS in anti.summary.disclosures
    assert sim_q(n_paths=1_001, antithetic=True).summary.status == RiskStatus.INVALID_INPUT


# ====================================================================== P / Q separation


@pytest.mark.parametrize(
    ("kw", "status", "fragment"),
    [
        ({"rate": "RATE"}, RiskStatus.UNSUPPORTED_ASSUMPTION, "real-world drift"),
        ({"carry_yield": 0.01}, RiskStatus.UNSUPPORTED_ASSUMPTION, "real-world drift"),
        ({"real_world_drift": None}, RiskStatus.INVALID_INPUT, "explicit finite"),
        ({"real_world_drift": math.nan}, RiskStatus.INVALID_INPUT, "explicit finite"),
        ({"drift_source": None}, RiskStatus.INVALID_INPUT, "drift_source"),
        ({"drift_source": "UNKNOWN"}, RiskStatus.INVALID_INPUT, "drift_source"),
    ],
)
def test_p_measure_requires_explicit_real_world_drift_and_no_rate(
    kw: dict[str, object], status: RiskStatus, fragment: str
) -> None:
    if kw.get("rate") == "RATE":
        kw = {"rate": rbi_rate(1)}
    out = sim_p(**kw)
    assert out.summary.status == status and fragment in (out.summary.reason or "")


@pytest.mark.parametrize(
    ("kw", "status", "fragment"),
    [
        ({"real_world_drift": 0.08}, RiskStatus.UNSUPPORTED_ASSUMPTION, "risk-neutral drift"),
        ({"drift_source": "X"}, RiskStatus.UNSUPPORTED_ASSUMPTION, "risk-neutral drift"),
        ({"rate": None}, RiskStatus.INVALID_INPUT, "RateProvenance"),
        ({"time_basis": "TRADING_252"}, RiskStatus.UNSUPPORTED_ASSUMPTION, "ACT/365F"),
        ({"carry_yield": 0.01}, RiskStatus.INVALID_INPUT, "carry_yield must be None"),
        ({"horizon_years": 30 / 365}, RiskStatus.INVALID_INPUT, "RATE_CONTRACT_DAYS_MISMATCH"),
        ({"underlying_kind": SPOT}, RiskStatus.INVALID_INPUT, "explicit finite carry_yield"),
    ],
)
def test_q_measure_uses_only_risk_neutral_drift(
    kw: dict[str, object], status: RiskStatus, fragment: str
) -> None:
    out = sim_q(n_paths=1_000, **kw)
    assert out.summary.status == status and fragment in (out.summary.reason or "")


def test_unverified_rate_degrades_q_simulation() -> None:
    out = sim_q(n_paths=1_000, rate=rbi_rate(91, verified=False))
    assert out.summary.status == RiskStatus.DEGRADED
    assert RiskWarning.UNVERIFIED_RATE_PROVENANCE in out.summary.warnings


def test_valuation_refuses_p_measure_scenarios() -> None:
    val = mc.risk_neutral_european_value(sim_p(), CE, 25_000.0)
    assert val.status == RiskStatus.UNSUPPORTED_ASSUMPTION and val.value is None


@pytest.mark.parametrize(
    ("kw", "fragment"),
    [
        ({"s0": mi(25_000.0, ts=AS_OF + timedelta(seconds=1))}, "FUTURE_DATED_INPUT: s0"),
        ({"sigma": mi(0.15, ts=AS_OF + DAY)}, "FUTURE_DATED_INPUT: sigma"),
        ({"s0": mi(25_000.0, source="UNKNOWN")}, "source_reference"),
        ({"s0": mi(-1.0)}, "s0.value must be > 0"),
        ({"sigma": mi(math.inf)}, "sigma.value must be finite"),
        ({"as_of_utc": AS_OF.replace(tzinfo=None)}, "timezone-aware"),
        ({"n_paths": mc.MAX_PATHS + 1}, "n_paths"),
        ({"n_steps": mc.MAX_STEPS + 1}, "n_steps"),
        ({"n_paths": 200_000, "n_steps": 2_520, "store_paths": True}, "512"),
        ({"horizon_years": 0.0}, "horizon_years"),
        ({"measure": "P"}, "measure"),
    ],
)
def test_simulation_fails_closed_on_invalid_or_future_dated_inputs(
    kw: dict[str, object], fragment: str
) -> None:
    out = sim_p(**kw)
    assert out.summary.status == RiskStatus.INVALID_INPUT
    assert fragment in (out.summary.reason or "")


def test_input_observed_exactly_at_as_of_is_permitted() -> None:
    assert sim_p(s0=mi(25_000.0, ts=AS_OF)).summary.status == RiskStatus.VALID


def test_rate_published_after_as_of_is_rejected() -> None:
    early = AS_OF.replace(year=2026, month=12, day=9, hour=12, minute=0)
    rate = rbi_rate(91)
    out = sim_q(n_paths=1_000, as_of_utc=early, s0=mi(25_000.0, ts=early), sigma=mi(0.15, early))
    assert rate.publication_ts_utc is not None and rate.publication_ts_utc > early
    assert out.summary.status == RiskStatus.INVALID_INPUT
    assert "FUTURE_DATED_INPUT: rate" in (out.summary.reason or "")


# ======================================================================= closed forms


@pytest.mark.parametrize(
    ("conf", "var_ref", "es_ref"),
    [(0.95, 0.02467280, 0.03094069), (0.99, 0.03489522, 0.03997821)],
)
def test_normal_var_es_reference_values(conf: float, var_ref: float, es_ref: float) -> None:
    var, es = rm.normal_var_es(0.0, 0.015, conf)
    assert var == pytest.approx(var_ref, abs=5e-8) and es == pytest.approx(es_ref, abs=5e-8)


@pytest.mark.parametrize("df", [2.5, 4.0, 10.0])
@pytest.mark.parametrize("conf", [0.95, 0.99])
def test_student_t_es_matches_numerical_tail_integral(df: float, conf: float) -> None:
    var, es = rm.student_t_var_es(0.001, 0.01, df, conf)
    assert var == pytest.approx(-0.001 + 0.01 * stats.t.ppf(conf, df))
    integral, _ = integrate.quad(lambda u: stats.t.ppf(u, df), conf, 1.0, limit=200)
    assert es == pytest.approx(-0.001 + 0.01 * integral / (1 - conf), rel=1e-6)
    assert es > var


def test_student_t_requires_finite_variance() -> None:
    with pytest.raises(ValueError, match="df > 2"):
        rm.student_t_var_es(0.0, 0.01, 2.0, 0.99)


def test_empirical_var_es_definition_and_order_statistic_ci() -> None:
    losses = np.arange(1.0, 1001.0)
    var, es, n_tail, lo, hi, se = rm.empirical_var_es(losses, 0.99)
    assert var == pytest.approx(np.quantile(losses, 0.99, method="linear")) == 990.01
    assert n_tail == 10 and es == pytest.approx(np.arange(991.0, 1001.0).mean())
    assert lo <= var <= hi and se is not None


# ======================================================================== historical


def test_historical_linear_var_es_matches_manual_quantile() -> None:
    rets = daily_returns(500)
    res = hist(rets, LONG)
    r = np.array([o.simple_return for o in rets])
    losses = -(75.0 * 25_000.0 * r)
    assert res.status == RiskStatus.VALID and res.measure == P
    assert res.var_loss == pytest.approx(np.quantile(losses, 0.95))
    assert res.es_loss == pytest.approx(losses[losses >= res.var_loss].mean())
    assert res.tail_probability == pytest.approx(0.05) and res.n_scenarios == 500
    assert res.portfolio_value_t0 == pytest.approx(75.0 * 25_000.0)
    assert res.ljung_box_pvalue is not None and res.outlier_count == 0
    assert RiskDisclosure.HISTORICAL_PAST_NOT_PREDICTIVE in res.disclosures


def test_historical_options_are_fully_repriced_per_scenario() -> None:
    rets = daily_returns(300)
    pos = [option(), option("put1", ct=PE, strike=24_500.0, qty=150.0), *LONG]
    rate = rbi_rate(91)
    res = hist(rets, pos, option_rates={"opt1": rate, "put1": rate})
    assert res.status == RiskStatus.VALID, res.reason
    assert RiskDisclosure.FULL_REVALUATION in res.disclosures
    t0 = year_fraction_act365f(AS_OF, AS_OF + 91 * DAY)
    th = year_fraction_act365f(AS_OF + DAY, AS_OF + 91 * DAY)
    pnl = []
    for o in rets:
        s = 25_000.0 * (1 + o.simple_return)
        total = 75.0 * (s - 25_000.0)
        for k, ct, q in ((25_000.0, CE, -75.0), (24_500.0, PE, 150.0)):
            v0 = model_price(B76, ct, 25_000.0, k, t0, rate.rate_cc, 0.16)
            total += q * (model_price(B76, ct, s, k, th, rate.rate_cc, 0.16) - v0)
        pnl.append(total)
    losses = -np.array(pnl)
    assert res.var_loss == pytest.approx(np.quantile(losses, 0.95), rel=1e-12)
    assert res.es_loss == pytest.approx(losses[losses >= res.var_loss].mean(), rel=1e-12)
    assert [p.position_id for p in res.position_pnl] == ["opt1", "put1", "fut1"]
    # a delta-only (linear) approximation would differ: the book is nonlinear
    delta_losses = -(75.0 * 25_000.0 * np.array([o.simple_return for o in rets]))
    assert abs(res.var_loss - np.quantile(delta_losses, 0.95)) > 1.0  # type: ignore[operator]


def test_historical_overlapping_h_period_returns_are_compounded() -> None:
    rets = daily_returns(400)
    res = hist(
        rets,
        LONG,
        horizon_method=HorizonMethod.OVERLAPPING_H_PERIOD,
        horizon_periods=5,
        horizon_calendar=7 * DAY,
    )
    r = np.array([o.simple_return for o in rets])
    r5 = np.array([np.prod(1 + r[i : i + 5]) - 1 for i in range(len(r) - 4)])
    assert res.n_scenarios == 396 and RiskWarning.OVERLAPPING_RETURNS in res.warnings
    assert res.status == RiskStatus.DEGRADED
    assert res.var_loss == pytest.approx(np.quantile(-75.0 * 25_000.0 * r5, 0.95), rel=1e-10)


def test_historical_refuses_square_root_of_time() -> None:
    res = hist(
        daily_returns(300), LONG, horizon_method=HorizonMethod.SQRT_TIME_IID, horizon_periods=10
    )
    assert res.status == RiskStatus.UNSUPPORTED_ASSUMPTION and res.var_loss is None


def test_historical_rejects_future_dated_return_but_allows_cutoff() -> None:
    rets = daily_returns(300)
    assert rets[-1].ts_utc == AS_OF and hist(rets, LONG).status == RiskStatus.VALID
    bad = [*rets[1:], ReturnObservation(ts_utc=AS_OF + DAY, simple_return=0.0)]
    res = hist(bad, LONG)
    assert res.status == RiskStatus.INVALID_INPUT
    assert "FUTURE_DATED_OBSERVATION" in (res.reason or "")
    assert f"returns[299] ts_utc={(AS_OF + DAY).isoformat()}" in (res.reason or "")


@pytest.mark.parametrize(
    ("mutate", "status", "fragment"),
    [
        (lambda r: r[:100] + r[105:], RiskStatus.UNAVAILABLE, "RETURN_GAP"),
        (lambda r: r[:-10], RiskStatus.UNAVAILABLE, "STALE_RETURNS"),
        (
            lambda r: [*r[:5], r[5].model_copy(update={"simple_return": math.nan}), *r[6:]],
            RiskStatus.INVALID_INPUT,
            "never dropped silently",
        ),
        (
            lambda r: [*r[:5], r[5].model_copy(update={"simple_return": -1.0}), *r[6:]],
            RiskStatus.INVALID_INPUT,
            "> -1",
        ),
        (lambda r: [r[1], r[0], *r[2:]], RiskStatus.INVALID_INPUT, "strictly increasing"),
        (lambda r: r[-100:], RiskStatus.INSUFFICIENT_SAMPLE, "min_observations=250"),
    ],
)
def test_historical_fails_closed_on_bad_data(mutate, status, fragment) -> None:  # type: ignore[no-untyped-def]
    res = hist(mutate(daily_returns(300)), LONG, max_gap=timedelta(days=4))
    assert res.status == status and fragment in (res.reason or ""), res.reason
    assert res.var_loss is None and res.es_loss is None


def test_thin_tail_at_99_percent_is_degraded_not_hidden() -> None:
    res = hist(daily_returns(500), LONG, confidence=0.99)
    assert res.status == RiskStatus.DEGRADED and res.n_tail == 5
    assert res.warnings == (RiskWarning.LOW_TAIL_SAMPLE,)
    assert res.var_loss is not None and res.es_loss is not None


def test_below_recommended_sample_is_degraded() -> None:
    res = hist(daily_returns(150), LONG, min_observations=100)
    assert res.status == RiskStatus.DEGRADED
    assert RiskWarning.BELOW_RECOMMENDED_SAMPLE in res.warnings


def test_outliers_are_counted_never_trimmed() -> None:
    rets = daily_returns(300)
    rets[50] = rets[50].model_copy(update={"simple_return": -0.25})
    res = hist(rets, LONG)
    assert res.outlier_count == 1
    assert res.var_ci_high is not None and res.position_pnl[0].min_pnl == pytest.approx(
        75.0 * 25_000.0 * -0.25
    )


@pytest.mark.parametrize(
    ("pos", "rates", "status", "fragment"),
    [
        (
            [option(days=1)],
            {"opt1": "R1"},
            RiskStatus.UNSUPPORTED_ASSUMPTION,
            "OPTION_EXPIRES_WITHIN_HORIZON",
        ),
        (
            [option(model=BSM, dividend=0.0)],
            {"opt1": "R91"},
            RiskStatus.UNSUPPORTED_ASSUMPTION,
            "inconsistent",
        ),
        ([option()], {}, RiskStatus.INVALID_INPUT, "RateProvenance is required"),
        ([option()], {"opt1": "R30"}, RiskStatus.INVALID_INPUT, "RATE_CONTRACT_DAYS_MISMATCH"),
        (
            [option(iv=mi(0.16, ts=AS_OF + DAY))],
            {"opt1": "R91"},
            RiskStatus.INVALID_INPUT,
            "FUTURE_DATED_INPUT",
        ),
        ([option(), option()], {"opt1": "R91"}, RiskStatus.INVALID_INPUT, "unique"),
        ([*LONG], {"opt1": "R91"}, RiskStatus.INVALID_INPUT, "non-option"),
        ([], {}, RiskStatus.INVALID_INPUT, "non-empty"),
    ],
)
def test_portfolio_validation_fails_closed(pos, rates, status, fragment) -> None:  # type: ignore[no-untyped-def]
    resolved = {k: rbi_rate(int(v[1:])) for k, v in rates.items()}
    res = hist(daily_returns(300), pos, option_rates=resolved)
    assert res.status == status and fragment in (res.reason or ""), res.reason


def test_unverified_option_rate_degrades_result() -> None:
    res = hist(daily_returns(300), [option()], option_rates={"opt1": rbi_rate(91, verified=False)})
    assert res.status == RiskStatus.DEGRADED
    assert RiskWarning.UNVERIFIED_RATE_PROVENANCE in res.warnings


@pytest.mark.parametrize("conf", [0.9, 0.975, 1.0, math.nan, True])
def test_unsupported_confidence_levels_rejected(conf: object) -> None:
    assert hist(daily_returns(300), LONG, confidence=conf).status == RiskStatus.INVALID_INPUT


# ======================================================================== parametric


@pytest.mark.parametrize("qty", [75.0, -75.0])
def test_parametric_normal_linear_book(qty: float) -> None:
    rets = daily_returns(500)
    res = para(rets, [UnderlyingPosition(position_id="f", quantity=qty)])
    r = np.array([o.simple_return for o in rets])
    e = qty * 25_000.0
    mu, sd = r.mean(), r.std(ddof=1)
    z = stats.norm.ppf(0.99)
    assert res.status == RiskStatus.VALID
    assert res.var_loss == pytest.approx(-e * mu + abs(e) * sd * z, rel=1e-12)
    assert res.es_loss == pytest.approx(-e * mu + abs(e) * sd * stats.norm.pdf(z) / 0.01, rel=1e-12)
    assert res.distribution_params["sigma"] == pytest.approx(sd)


def test_parametric_refuses_option_books() -> None:
    res = para(daily_returns(300), [option()])
    assert res.status == RiskStatus.UNSUPPORTED_ASSUMPTION
    assert "full revaluation" in (res.reason or "")


def test_sqrt_time_allowed_only_with_iid_evidence() -> None:
    rets = daily_returns(500)
    res = para(
        rets,
        LONG,
        horizon_method=HorizonMethod.SQRT_TIME_IID,
        horizon_periods=10,
        horizon_calendar=14 * DAY,
    )
    assert res.status == RiskStatus.VALID, res.reason
    assert RiskDisclosure.SQRT_TIME_IID_APPROXIMATION in res.disclosures
    r = np.array([o.simple_return for o in rets])
    e = 75.0 * 25_000.0
    expected = -e * 10 * r.mean() + e * r.std(ddof=1) * math.sqrt(10) * stats.norm.ppf(0.99)
    assert res.var_loss == pytest.approx(expected, rel=1e-12)
    assert res.ljung_box_pvalue is not None and res.ljung_box_pvalue >= 0.05


def test_sqrt_time_refused_for_autocorrelated_returns() -> None:
    rng = np.random.default_rng(3)
    x = np.zeros(500)
    for i in range(1, 500):
        x[i] = 0.6 * x[i - 1] + rng.normal(0, 0.01)
    rets = [
        ReturnObservation(ts_utc=AS_OF - (499 - i) * DAY, simple_return=float(v))
        for i, v in enumerate(x)
    ]
    res = para(
        rets,
        LONG,
        horizon_method=HorizonMethod.SQRT_TIME_IID,
        horizon_periods=10,
        horizon_calendar=14 * DAY,
    )
    assert res.status == RiskStatus.UNSUPPORTED_ASSUMPTION
    assert "Ljung-Box" in (res.reason or "")


def test_sqrt_time_refused_for_student_t() -> None:
    res = para(
        daily_returns(500),
        LONG,
        distribution=RiskMethod.PARAMETRIC_STUDENT_T,
        horizon_method=HorizonMethod.SQRT_TIME_IID,
        horizon_periods=10,
        horizon_calendar=14 * DAY,
    )
    assert res.status == RiskStatus.UNSUPPORTED_ASSUMPTION


def test_student_t_fit_and_fat_tail_es() -> None:
    rets = daily_returns(1_000, df=4.0, seed=5)
    t_res = para(rets, LONG, distribution=RiskMethod.PARAMETRIC_STUDENT_T)
    n_res = para(rets, LONG)
    assert t_res.status == RiskStatus.VALID, t_res.reason
    assert 2.0 < t_res.distribution_params["df"] < 10.0
    assert t_res.es_loss > n_res.es_loss  # type: ignore[operator]
    df, loc, scale = (t_res.distribution_params[k] for k in ("df", "loc", "scale"))
    var_u, es_u = rm.student_t_var_es(loc, scale, df, 0.99)
    assert t_res.var_loss == pytest.approx(75.0 * 25_000.0 * var_u, rel=1e-12)


def test_student_t_with_infinite_variance_is_refused() -> None:
    rets = daily_returns(1_000, df=1.0, seed=9)  # Cauchy
    res = para(rets, LONG, distribution=RiskMethod.PARAMETRIC_STUDENT_T)
    assert res.status == RiskStatus.UNSUPPORTED_ASSUMPTION
    assert "INVALID_DISTRIBUTION" in (res.reason or "") and res.es_loss is None


# ======================================================================= Monte Carlo


def test_monte_carlo_linear_var_matches_lognormal_quantile() -> None:
    sim = sim_p(n_paths=100_000)
    res = rm.monte_carlo_var_es(
        sim, positions=LONG, as_of_utc=AS_OF, confidence=0.99, horizon_calendar=DAY
    )
    assert res.status == RiskStatus.VALID, res.reason
    assert res.horizon_method == HorizonMethod.SIMULATED_HORIZON
    t, mu, sd = 1 / 252, 0.08, 0.15
    q01 = 25_000.0 * math.exp((mu - 0.5 * sd * sd) * t + sd * math.sqrt(t) * stats.norm.ppf(0.01))
    analytic = 75.0 * (25_000.0 - q01)
    assert res.var_ci_low <= analytic <= res.var_ci_high  # type: ignore[operator]
    assert res.provenance.seed == 20261215 and res.provenance.rng_algorithm == RNG_ALGORITHM
    assert res.provenance.parameters["simulation_inputs_sha256"] == (
        sim.summary.provenance.inputs_sha256
    )
    assert RiskDisclosure.SIMULATED_SCENARIO_NOT_FORECAST in res.disclosures
    assert [c.n_paths for c in res.convergence] == [25_000, 50_000, 100_000]


def test_monte_carlo_options_full_revaluation() -> None:
    sim = sim_p(n_paths=2_000)
    rate = rbi_rate(91)
    res = rm.monte_carlo_var_es(
        sim,
        positions=[option()],
        as_of_utc=AS_OF,
        confidence=0.95,
        horizon_calendar=DAY,
        option_rates={"opt1": rate},
    )
    t0 = year_fraction_act365f(AS_OF, AS_OF + 91 * DAY)
    th = year_fraction_act365f(AS_OF + DAY, AS_OF + 91 * DAY)
    v0 = model_price(B76, CE, 25_000.0, 25_000.0, t0, rate.rate_cc, 0.16)
    pnl = np.array(
        [
            -75.0 * (model_price(B76, CE, float(s), 25_000.0, th, rate.rate_cc, 0.16) - v0)
            for s in sim.terminal_levels
        ]
    )
    assert res.var_loss == pytest.approx(np.quantile(-pnl, 0.95), rel=1e-12)
    assert res.portfolio_value_t0 == pytest.approx(-75.0 * v0)


def test_monte_carlo_var_refuses_q_antithetic_and_as_of_mismatch() -> None:
    kw = {"positions": LONG, "confidence": 0.99, "horizon_calendar": DAY}
    q_res = rm.monte_carlo_var_es(sim_q(1, n_paths=1_000), as_of_utc=AS_OF, **kw)  # type: ignore[arg-type]
    assert q_res.status == RiskStatus.UNSUPPORTED_ASSUMPTION
    anti = rm.monte_carlo_var_es(sim_p(antithetic=True), as_of_utc=AS_OF, **kw)  # type: ignore[arg-type]
    assert anti.status == RiskStatus.UNSUPPORTED_ASSUMPTION
    late = rm.monte_carlo_var_es(sim_p(), as_of_utc=AS_OF + DAY, **kw)  # type: ignore[arg-type]
    assert late.status == RiskStatus.INVALID_INPUT and "point-in-time" in (late.reason or "")
    bad = rm.monte_carlo_var_es(sim_p(seed=None), as_of_utc=AS_OF, **kw)  # type: ignore[arg-type]
    assert bad.status == RiskStatus.UNAVAILABLE


def test_monte_carlo_convergence_warning_for_small_samples() -> None:
    res = rm.monte_carlo_var_es(
        sim_p(n_paths=200), positions=LONG, as_of_utc=AS_OF, confidence=0.99, horizon_calendar=DAY
    )
    assert res.status == RiskStatus.DEGRADED
    assert RiskWarning.MC_CONVERGENCE_NOT_REACHED in res.warnings
    assert RiskWarning.LOW_TAIL_SAMPLE in res.warnings


def test_risk_input_hash_is_deterministic_and_data_sensitive() -> None:
    rets = daily_returns(300)
    a, b = hist(rets, LONG), hist(rets, LONG)
    assert a.provenance.inputs_sha256 == b.provenance.inputs_sha256
    changed = [*rets[:-1], rets[-1].model_copy(update={"simple_return": 0.001})]
    assert hist(changed, LONG).provenance.inputs_sha256 != a.provenance.inputs_sha256
    assert a.provenance.n_used == 300 and SRC in a.provenance.source_references


# ======================================================================= backtesting


def _bt(hits: list[bool], *, var: float = 100.0) -> list[BacktestObservation]:
    start = AS_OF - (len(hits) + 1) * DAY
    return [
        BacktestObservation(
            forecast_ts_utc=start + i * DAY,
            realized_ts_utc=start + (i + 1) * DAY,
            var_forecast=var,
            realized_pnl=-150.0 if h else 10.0,
        )
        for i, h in enumerate(hits)
    ]


def test_kupiec_and_christoffersen_closed_forms() -> None:
    hits = [False] * 250
    for i in (10, 11, 80, 150, 200):
        hits[i] = True
    res = rm.backtest_var(_bt(hits), confidence=0.99, as_of_utc=AS_OF)
    n, x, p = 250, 5, 0.01
    pi = x / n
    lr = -2 * (
        (n - x) * math.log(1 - p) + x * math.log(p) - (n - x) * math.log(1 - pi) - x * math.log(pi)
    )
    assert res.status == RiskStatus.VALID and res.n_exceptions == 5
    assert res.expected_exceptions == pytest.approx(2.5)
    assert res.kupiec_lr == pytest.approx(lr) and res.kupiec_pvalue == pytest.approx(
        stats.chi2.sf(lr, 1)
    )
    assert res.transition_counts == {"n00": 240, "n01": 4, "n10": 4, "n11": 1}
    n00, n01, n10, n11 = 240, 4, 4, 1
    pi0, pi1, pi_all = n01 / (n00 + n01), n11 / (n10 + n11), 5 / 249
    l0 = (n00 + n10) * math.log(1 - pi_all) + (n01 + n11) * math.log(pi_all)
    l1 = (
        n00 * math.log(1 - pi0)
        + n01 * math.log(pi0)
        + n10 * math.log(1 - pi1)
        + n11 * math.log(pi1)
    )
    assert res.christoffersen_ind_lr == pytest.approx(-2 * (l0 - l1))
    assert res.conditional_coverage_lr == pytest.approx(lr + res.christoffersen_ind_lr)
    assert res.conditional_coverage_pvalue == pytest.approx(
        stats.chi2.sf(res.conditional_coverage_lr, 2)
    )
    assert len(res.exception_timestamps) == 5


def test_backtest_zero_exceptions_is_finite() -> None:
    res = rm.backtest_var(_bt([False] * 300), confidence=0.99, as_of_utc=AS_OF)
    assert res.n_exceptions == 0 and math.isfinite(res.kupiec_lr)  # type: ignore[arg-type]
    assert res.kupiec_lr == pytest.approx(-2 * 300 * math.log(0.99))


def test_backtest_sample_size_rules() -> None:
    assert rm.backtest_var(_bt([False] * 50), confidence=0.99, as_of_utc=AS_OF).status == (
        RiskStatus.INSUFFICIENT_SAMPLE
    )
    mid = rm.backtest_var(_bt([False] * 150), confidence=0.99, as_of_utc=AS_OF)
    assert mid.status == RiskStatus.DEGRADED
    assert RiskWarning.BELOW_RECOMMENDED_SAMPLE in mid.warnings


def test_backtest_rejects_look_ahead_future_and_unordered_observations() -> None:
    obs = _bt([False] * 300)
    look = [
        *obs[:9],
        obs[9].model_copy(update={"forecast_ts_utc": obs[9].realized_ts_utc}),
        *obs[10:],
    ]
    res = rm.backtest_var(look, confidence=0.99, as_of_utc=AS_OF)
    assert res.status == RiskStatus.INVALID_INPUT and "LOOK_AHEAD" in (res.reason or "")
    res = rm.backtest_var(obs, confidence=0.99, as_of_utc=AS_OF - 3 * DAY)
    assert res.status == RiskStatus.INVALID_INPUT
    assert "FUTURE_DATED_OBSERVATION" in (res.reason or "")
    res = rm.backtest_var([obs[1], obs[0], *obs[2:]], confidence=0.99, as_of_utc=AS_OF)
    assert res.status == RiskStatus.INVALID_INPUT


# ================================================================ purity / preservation


def test_new_modules_are_pure_math() -> None:
    forbidden = {"fastapi", "sqlalchemy", "httpx", "requests", "kiteconnect", "alembic"}
    for rel in (
        "backend/app/services/quant/monte_carlo.py",
        "backend/app/services/quant/risk_metrics.py",
        "backend/app/domain/risk.py",
    ):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        names = {
            (n.module or "").split(".")[0]
            if isinstance(n, ast.ImportFrom)
            else a.name.split(".")[0]
            for n in ast.walk(tree)
            if isinstance(n, ast.Import | ast.ImportFrom)
            for a in (n.names if isinstance(n, ast.Import) else [n])  # type: ignore[attr-defined]
        }
        assert not names & forbidden, (rel, names & forbidden)


# SHA-256 (LF-normalized) of approved Slice 3B.1-3B.3 modules: 3B.4 must not modify them.
APPROVED = {
    "backend/app/services/quant/pricing.py": (
        "9b849397dec675077efe81a87d57344be68e83762cdb0534b9b7ba15fe177ab1"
    ),
    "backend/app/services/quant/greeks.py": (
        "170ec05b60c2e3c1410b66d35b56396b2369578bc281911dcff615628f5d9a7a"
    ),
    "backend/app/services/quant/iv_solver.py": (
        "6f6177fb14de514a2e81333bc812250812f7e221df82bb770d040b47b284ec00"
    ),
    "backend/app/services/quant/valuation.py": (
        "3bba0098ff72e7516fe62449601abecd274e812dc1b71b18d9a50c0f9b65b3c7"
    ),
    "backend/app/services/quant/rates.py": (
        "0c14d8b017b6ad7eae24be7c0ab141c9929f58af6445b09a118dd6b364be4eb3"
    ),
    "backend/app/services/quant/volatility.py": (
        "ce5e05ad7fc03470bebadca9dcb40a2682ddd5e2e5438dfafe8b5df578fa9235"
    ),
    "backend/app/services/quant/statistics.py": (
        "6f051bac2ff11319fefe7c7fb365422dad456d43efbf9e5e27d78666d34ac703"
    ),
    "backend/app/services/quant/__init__.py": (
        "514f65402bd0ca15e04ae5675a395388ee6259d685d1c77c54e7864ce54e5c8d"
    ),
    "backend/app/domain/quant.py": (
        "2b9fbd7bc4dd4a6e3e5d0b42514333ce4be93df73c5d7b1efd621c5cfaa72478"
    ),
    "backend/app/domain/analytics.py": (
        "9faac9e907d4c81b3eed951bc21aec0e2deb7bb0b2e3d2188660023d92494183"
    ),
}


@pytest.mark.parametrize("rel", sorted(APPROVED))
def test_approved_slices_are_unchanged(rel: str) -> None:
    text = (ROOT / rel).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(text).hexdigest() == APPROVED[rel]
