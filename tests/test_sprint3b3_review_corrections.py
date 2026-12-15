"""Sprint 3B.3 independent-review corrections R8-R10.

R8  Public numerical parameter validation in volatility.py (INVALID_INPUT, never an exception,
    never NaN/Inf, never VALID).
R9  Future-dated IV quote protection in build_iv_surface() (point-in-time; no look-ahead).
R10 Hurst bootstrap status propagation in statistics.py (no successful CI claimed on failure).

All data is deterministic synthetic data (seeded NumPy PCG64) or hand-built quotes.
"""

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from backend.app.domain.analytics import (
    AnalyticsStatus,
    AnalyticsWarning,
    BootstrapCI,
    IVQuote,
    OHLCBar,
    PriceObservation,
)
from backend.app.domain.enums import ContractType
from backend.app.services.quant import statistics as stats_mod
from backend.app.services.quant.statistics import hurst_exponent, stationary_bootstrap_ci
from backend.app.services.quant.volatility import (
    build_iv_surface,
    close_to_close_volatility,
    interpolate_smile,
    intraday_realized_volatility,
    parkinson_volatility,
    rolling_close_to_close_volatility,
)

S = AnalyticsStatus
W = AnalyticsWarning
T0 = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
IST = timedelta(hours=5, minutes=30)
BAD_PERIODS = [0.0, 0, -252.0, math.nan, math.inf, -math.inf]


def _rng(seed: int) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64(seed))


def _obs(n_returns: int = 30, seed: int = 4) -> list[PriceObservation]:
    r = _rng(seed).normal(0, 0.01, n_returns)
    prices = 100.0 * np.exp(np.concatenate([[0.0], np.cumsum(r)]))
    return [PriceObservation(T0 + timedelta(days=i), float(p)) for i, p in enumerate(prices)]


def _bars(n: int = 30) -> list[OHLCBar]:
    return [
        OHLCBar(o.ts_utc, o.close, o.close * 1.01, o.close * 0.99, o.close) for o in _obs(n - 1)
    ]


def _intraday(n: int = 75) -> list[PriceObservation]:
    open_utc = datetime(2026, 1, 5, 9, 15, tzinfo=UTC) - IST
    closes = 100.0 * np.exp(np.cumsum(_rng(5).normal(0, 0.001, n)))
    return [
        PriceObservation(open_utc + timedelta(minutes=5 * i), float(c))
        for i, c in enumerate(closes)
    ]


def _no_nonfinite(result: object) -> None:
    """No computed float field of an analytics result may be NaN/Inf."""
    for name in ("sigma_annualized", "sigma_per_period", "rv_daily_variance", "hurst"):
        value = getattr(result, name, None)
        assert value is None or math.isfinite(value), f"{name}={value!r}"


# ================================================================ R8 parameter validation


@pytest.mark.parametrize("ppy", BAD_PERIODS)
def test_r8_periods_per_year_rejected_by_all_three_estimators(ppy: float) -> None:
    c2c = close_to_close_volatility(_obs(), periods_per_year=ppy)
    park = parkinson_volatility(_bars(), periods_per_year=ppy)
    rv = intraday_realized_volatility(_intraday(), bar_interval_minutes=5, periods_per_year=ppy)
    roll = rolling_close_to_close_volatility(_obs(40), periods_per_year=ppy)
    for res in (c2c, park, rv, roll):
        assert res.status == S.INVALID_INPUT
        assert "periods_per_year" in (res.reason or "")
        _no_nonfinite(res)
    assert c2c.sigma_annualized is None and park.sigma_annualized is None
    assert rv.sigma_annualized is None and rv.rv_daily_variance is None
    assert roll.windows == ()


@pytest.mark.parametrize("min_returns", [0, 1, -3])
def test_r8_min_returns_below_two_is_invalid(min_returns: int) -> None:
    res = close_to_close_volatility(_obs(1), min_returns=min_returns)  # 1 return: std undefined
    assert res.status == S.INVALID_INPUT and "min_returns" in (res.reason or "")
    assert res.sigma_annualized is None
    _no_nonfinite(res)


def test_r8_min_bars_zero_is_invalid_even_with_no_bars() -> None:
    for bars in ([], _bars()):
        res = parkinson_volatility(bars, min_bars=0)
        assert res.status == S.INVALID_INPUT and "min_bars" in (res.reason or "")
        assert res.sigma_annualized is None


@pytest.mark.parametrize("min_strikes", [0, -1])
def test_r8_min_strikes_below_one_with_empty_or_unusable_chain(min_strikes: int) -> None:
    as_of = datetime(2026, 1, 5, 6, 0, tzinfo=UTC)
    unusable = [
        IVQuote(
            expiry_ts_utc=as_of + timedelta(days=10),
            strike=25000.0,
            contract_type=ContractType.CE,
            forward=25000.0,
            implied_vol=None,
            iv_status="OUT_OF_BOUNDS",
            quote_ts_utc=as_of - timedelta(minutes=1),
        )
    ]
    for quotes in ([], unusable):
        surface = build_iv_surface(quotes, as_of_utc=as_of, min_strikes=min_strikes)
        assert surface.status == S.INVALID_INPUT and "min_strikes" in (surface.reason or "")
        assert surface.slices == () and surface.put_call_spreads == ()


def test_r8_negative_max_quote_age_is_invalid() -> None:
    surface = build_iv_surface(_chain(), as_of_utc=AS_OF, max_quote_age=timedelta(seconds=-1))
    assert surface.status == S.INVALID_INPUT and "max_quote_age" in (surface.reason or "")
    assert surface.slices == ()
    # zero is a valid (strict) age limit: every quote older than as_of is stale, never invalid
    strict = build_iv_surface(_chain(), as_of_utc=AS_OF, max_quote_age=timedelta(0))
    assert strict.status == S.UNAVAILABLE
    assert all(W.STALE_QUOTES_EXCLUDED in s.warnings for s in strict.slices)


@pytest.mark.parametrize(
    ("kwargs", "needle"),
    [
        ({"max_gap": timedelta(days=-1)}, "max_gap"),
        ({"max_gap": timedelta(microseconds=-1)}, "max_gap"),
        ({"max_gap": 5}, "max_gap"),
        ({"max_staleness": timedelta(hours=-1), "as_of_utc": T0}, "max_staleness"),
        ({"max_staleness": "1d", "as_of_utc": T0}, "max_staleness"),
    ],
)
def test_r8_invalid_gap_and_staleness_durations(kwargs: dict[str, object], needle: str) -> None:
    for res in (
        close_to_close_volatility(_obs(), **kwargs),  # type: ignore[arg-type]
        parkinson_volatility(_bars(), **kwargs),  # type: ignore[arg-type]
    ):
        assert res.status == S.INVALID_INPUT and needle in (res.reason or "")
        assert res.sigma_annualized is None
    if "max_gap" in kwargs:
        roll = rolling_close_to_close_volatility(_obs(40), max_gap=kwargs["max_gap"])  # type: ignore[arg-type]
        assert roll.status == S.INVALID_INPUT and roll.windows == ()
    # zero durations are non-negative and therefore valid (they only degrade)
    zero = close_to_close_volatility(_obs(), max_gap=timedelta(0))
    assert zero.status == S.DEGRADED and W.DATA_GAP in zero.warnings


def test_r8_naive_as_of_is_invalid_before_any_comparison() -> None:
    naive = datetime(2026, 3, 1, 10, 0)
    c2c = close_to_close_volatility(_obs(), as_of_utc=naive, max_staleness=timedelta(days=1))
    park = parkinson_volatility(_bars(), as_of_utc=naive, max_staleness=timedelta(days=1))
    surface = build_iv_surface(_chain(), as_of_utc=naive)
    for res in (c2c, park, surface):
        assert res.status == S.INVALID_INPUT and "as_of_utc" in (res.reason or "")
    # naive as_of without max_staleness is still rejected (validated, not merely unused)
    assert close_to_close_volatility(_obs(), as_of_utc=naive).status == S.INVALID_INPUT


def test_r8_other_public_numeric_parameters() -> None:
    assert rolling_close_to_close_volatility(_obs(40), window=19).status == S.INVALID_INPUT
    assert rolling_close_to_close_volatility(_obs(40), step=0).status == S.INVALID_INPUT
    for interval in (0, -5, 7, 2.5):
        rv = intraday_realized_volatility(_intraday(), bar_interval_minutes=interval)  # type: ignore[arg-type]
        assert rv.status == S.INVALID_INPUT and "bar_interval_minutes" in (rv.reason or "")
    for prev in (0.0, -1.0, math.nan, math.inf):
        rv = intraday_realized_volatility(
            _intraday(), bar_interval_minutes=5, previous_session_close=prev
        )
        assert rv.status == S.INVALID_INPUT and rv.overnight_log_return is None
    assert close_to_close_volatility(_obs(), time_basis="").status == S.INVALID_INPUT


def test_r8_valid_defaults_and_provenance_hashes_unchanged() -> None:
    """Hashes recorded from the pre-correction implementation: valid inputs are unaffected."""
    c2c = close_to_close_volatility(_obs())
    park = parkinson_volatility(
        [OHLCBar(o.ts_utc, o.close, o.close * 1.01, o.close * 0.99, o.close) for o in _obs()]
    )
    assert c2c.status == S.VALID and park.status == S.VALID
    assert c2c.provenance.inputs_sha256 == (
        "39ab076209a4ec5e6afc9ac2a24d21ab5d28163b9a82817ae22a071b53097511"
    )
    assert park.provenance.inputs_sha256 == (
        "31bba1612147d885c739ef5a2684b46e62db3fb9b9b8addbe28629ac339858c1"
    )
    surface = build_iv_surface(_chain(), as_of_utc=AS_OF)
    assert surface.status == S.VALID
    assert surface.provenance.inputs_sha256 == (
        "180638640824f81a8492abc9961701fc17c8e85ef88dcacc00a559fd9c0b7478"
    )


# ============================================================ R9 future-dated IV quotes

AS_OF = datetime(2026, 1, 5, 6, 0, tzinfo=UTC)
EXP1 = datetime(2026, 1, 27, 10, 0, tzinfo=UTC)
FWD = 25000.0


def _q(
    strike: float,
    iv: float | None,
    ct: ContractType = ContractType.CE,
    *,
    age_min: float = 1.0,
    quote_ts: datetime | None = None,
    expiry: datetime = EXP1,
) -> IVQuote:
    return IVQuote(
        expiry_ts_utc=expiry,
        strike=strike,
        contract_type=ct,
        forward=FWD,
        implied_vol=iv,
        iv_status="VALID",
        quote_ts_utc=quote_ts if quote_ts is not None else AS_OF - timedelta(minutes=age_min),
    )


def _chain() -> list[IVQuote]:
    ce = [_q(k, v) for k, v in [(24500, 0.17), (25000, 0.15), (25500, 0.16)]]
    pe = [_q(k, v, ContractType.PE) for k, v in [(24500, 0.175), (25000, 0.152), (25500, 0.158)]]
    return ce + pe


def _slice(surface: object, ct: ContractType) -> object:
    return next(s for s in surface.slices if s.contract_type == ct)  # type: ignore[attr-defined]


FUTURE = AS_OF + timedelta(seconds=1)


@pytest.mark.parametrize("ct", [ContractType.CE, ContractType.PE])
def test_r9_future_quote_excluded_counted_and_warned(ct: ContractType) -> None:
    quotes = [*_chain(), _q(26000, 0.40, ct, quote_ts=FUTURE)]
    surface = build_iv_surface(quotes, as_of_utc=AS_OF)
    sl = _slice(surface, ct)
    assert sl.status == S.DEGRADED  # excluded, not an invalidated slice
    assert W.FUTURE_DATED_QUOTES_EXCLUDED in sl.warnings
    assert W.FUTURE_DATED_QUOTES_EXCLUDED in surface.warnings
    assert sl.n_excluded == 1 and sl.n_valid_strikes == 3
    assert 26000 not in {p.strike for p in sl.points} and sl.k_max == 25500
    assert all(p.implied_vol != 0.40 for p in sl.points)
    other = _slice(surface, ContractType.PE if ct == ContractType.CE else ContractType.CE)
    assert other.status == S.VALID and W.FUTURE_DATED_QUOTES_EXCLUDED not in other.warnings
    # the future strike is outside support: no extrapolation from the excluded quote
    assert interpolate_smile(sl, 25750.0).status == S.UNAVAILABLE


def test_r9_future_quote_cannot_alter_existing_historical_point() -> None:
    quotes = [*_chain(), _q(25000, 0.99, quote_ts=AS_OF + timedelta(minutes=10))]
    surface = build_iv_surface(quotes, as_of_utc=AS_OF)
    ce = _slice(surface, ContractType.CE)
    # without R9 the future duplicate strike would either overwrite 0.15 or invalidate the slice
    assert ce.status == S.DEGRADED and ce.n_excluded == 1
    assert {p.strike: p.implied_vol for p in ce.points} == {24500: 0.17, 25000: 0.15, 25500: 0.16}
    assert interpolate_smile(ce, 25000.0).implied_vol == 0.15
    mid = interpolate_smile(ce, 25250.0)
    baseline = interpolate_smile(
        _slice(build_iv_surface(_chain(), as_of_utc=AS_OF), ContractType.CE), 25250.0
    )
    assert mid.implied_vol == baseline.implied_vol
    spreads = {s.strike: s.iv_ce for s in surface.put_call_spreads}
    assert spreads[25000] == 0.15


def test_r9_future_quote_cannot_create_put_call_spread() -> None:
    quotes = [
        *_chain(),
        _q(26000, 0.18),  # historical CE at 26000
        _q(26000, 0.19, ContractType.PE, quote_ts=FUTURE),  # future PE at 26000
    ]
    surface = build_iv_surface(quotes, as_of_utc=AS_OF)
    assert 26000 not in {s.strike for s in surface.put_call_spreads}
    assert {s.strike for s in surface.put_call_spreads} == {24500, 25000, 25500}
    # a future-only PE side never pairs either
    only_future_pe = [
        *[_q(k, 0.16) for k in (24500, 25000, 25500)],
        *[_q(k, 0.16, ContractType.PE, quote_ts=FUTURE) for k in (24500, 25000, 25500)],
    ]
    surf2 = build_iv_surface(only_future_pe, as_of_utc=AS_OF)
    assert surf2.put_call_spreads == ()
    pe = _slice(surf2, ContractType.PE)
    assert pe.status == S.UNAVAILABLE and pe.points == () and pe.n_excluded == 3


def test_r9_naive_quote_timestamp_is_invalid_input() -> None:
    naive_quote = _q(26000, 0.18, quote_ts=datetime(2026, 1, 5, 5, 59))
    surface = build_iv_surface([*_chain(), naive_quote], as_of_utc=AS_OF)
    assert surface.status == S.INVALID_INPUT
    assert "quote_ts_utc" in (surface.reason or "") and "quote[6]" in (surface.reason or "")
    assert surface.slices == () and surface.put_call_spreads == ()


def test_r9_naive_expiry_timestamp_is_invalid_input() -> None:
    naive_expiry = _q(26000, 0.18, expiry=datetime(2026, 1, 27, 10, 0))
    surface = build_iv_surface([naive_expiry, *_chain()], as_of_utc=AS_OF)
    assert surface.status == S.INVALID_INPUT
    assert "expiry_ts_utc" in (surface.reason or "") and "quote[0]" in (surface.reason or "")
    assert surface.slices == ()


def test_r9_historical_quotes_remain_usable_after_future_exclusion() -> None:
    future = [
        _q(k, 0.5, ct, quote_ts=FUTURE)
        for k in (24000, 25000)
        for ct in (ContractType.CE, ContractType.PE)
    ]
    with_future = build_iv_surface([*_chain(), *future], as_of_utc=AS_OF)
    clean = build_iv_surface(_chain(), as_of_utc=AS_OF)
    assert with_future.status == S.DEGRADED and clean.status == S.VALID
    for ct in (ContractType.CE, ContractType.PE):
        a, b = _slice(with_future, ct), _slice(clean, ct)
        assert a.points == b.points and (a.k_min, a.k_max) == (b.k_min, b.k_max)
        assert a.n_excluded == 2 and b.n_excluded == 0
        assert (
            interpolate_smile(a, 24750.0).implied_vol == interpolate_smile(b, 24750.0).implied_vol
        )
    assert with_future.put_call_spreads == clean.put_call_spreads
    # a quote stamped exactly at as_of is not future-dated
    at_as_of = build_iv_surface([*_chain(), _q(26000, 0.18, quote_ts=AS_OF)], as_of_utc=AS_OF)
    assert _slice(at_as_of, ContractType.CE).n_valid_strikes == 4
    # provenance stays deterministic and still hashes every supplied quote
    again = build_iv_surface([*_chain(), *future], as_of_utc=AS_OF)
    assert again.provenance.inputs_sha256 == with_future.provenance.inputs_sha256
    assert with_future.provenance.inputs_sha256 != clean.provenance.inputs_sha256
    assert with_future.provenance.n_input == 10 and with_future.provenance.n_used == 6


# ========================================================== R10 Hurst bootstrap status

WHITE = _rng(42).standard_normal(2048)


@pytest.mark.parametrize("level", [0.0, 1.0, 1.5, -0.1, math.nan, math.inf])
def test_r10_invalid_ci_level(level: float) -> None:
    res = hurst_exponent(WHITE, n_boot=100, ci_level=level)
    assert res.status == S.INVALID_INPUT and "ci_level" in (res.reason or "")
    assert res.hurst is None and res.ci_lower is None and res.ci_upper is None


@pytest.mark.parametrize("n_boot", [-1, -100, 10, 49])
def test_r10_negative_or_too_small_n_boot(n_boot: int) -> None:
    res = hurst_exponent(WHITE, n_boot=n_boot)
    assert res.status == S.INVALID_INPUT and "n_boot" in (res.reason or "")
    assert res.ci_lower is None and res.ci_upper is None


@pytest.mark.parametrize("block", [0.0, 0.5, -3.0, math.nan, math.inf])
def test_r10_invalid_mean_block_length(block: float) -> None:
    res = hurst_exponent(WHITE, n_boot=100, mean_block_length=block)
    assert res.status == S.INVALID_INPUT and "mean_block_length" in (res.reason or "")
    assert res.ci_lower is None
    direct = stationary_bootstrap_ci(WHITE, np.mean, n_boot=100, mean_block_length=block)
    assert direct.status == S.INVALID_INPUT and direct.lower is None


def test_r10_other_hurst_and_bootstrap_configuration_never_raises() -> None:
    assert hurst_exponent(WHITE, min_box=0).status == S.INVALID_INPUT
    assert hurst_exponent(WHITE, n_scales=-1).status == S.INVALID_INPUT
    assert hurst_exponent(WHITE, n_boot=100, seed=-1).status == S.INVALID_INPUT
    assert stationary_bootstrap_ci(WHITE, np.mean, n_boot=100, seed=-1).status == S.INVALID_INPUT


def _fake_ci(status: AnalyticsStatus, reason: str) -> BootstrapCI:
    template = stationary_bootstrap_ci(WHITE[:10], np.mean, n_boot=100)
    return template.model_copy(update={"status": status, "reason": reason, "lower": None})


@pytest.mark.parametrize("ci_status", [S.INVALID_INPUT, S.INSUFFICIENT_SAMPLE, S.UNAVAILABLE])
def test_r10_bootstrap_failure_statuses_propagate(
    ci_status: AnalyticsStatus, monkeypatch: pytest.MonkeyPatch
) -> None:
    point = hurst_exponent(WHITE)
    monkeypatch.setattr(
        stats_mod, "stationary_bootstrap_ci", lambda *a, **k: _fake_ci(ci_status, "forced")
    )
    res = hurst_exponent(WHITE, n_boot=100, seed=11)
    assert res.status == S.DEGRADED  # never VALID when the requested CI failed
    assert res.hurst == point.hurst  # point estimate preserved
    assert res.ci_lower is None and res.ci_upper is None and res.ci_level is None
    assert res.ci_status == ci_status
    assert W.BOOTSTRAP_CI_UNAVAILABLE in res.warnings
    assert ci_status.value in (res.reason or "") and "forced" in (res.ci_reason or "")


def test_r10_bootstrap_below_minimum_sample() -> None:
    small = stationary_bootstrap_ci(WHITE[:20], np.mean, n_boot=100)
    assert small.status == S.INSUFFICIENT_SAMPLE and small.lower is None and small.upper is None
    # below the Hurst minimum the whole estimate is INSUFFICIENT_SAMPLE: no value, no CI
    res = hurst_exponent(WHITE[:200], n_boot=100)
    assert res.status == S.INSUFFICIENT_SAMPLE and res.hurst is None
    assert res.ci_lower is None and res.ci_upper is None and res.ci_level is None


def _flaky_core(fail_calls: set[int], monkeypatch: pytest.MonkeyPatch) -> None:
    real = stats_mod._hurst_core
    calls = {"n": 0}

    def flaky(x: np.ndarray, method: str, scales: object) -> tuple[float, float, np.ndarray]:
        calls["n"] += 1
        if calls["n"] in fail_calls:
            raise ValueError("degenerate fluctuation function")
        return real(x, method, scales)  # type: ignore[arg-type]

    monkeypatch.setattr(stats_mod, "_hurst_core", flaky)


def test_r10_more_than_ten_percent_failed_replicates(monkeypatch: pytest.MonkeyPatch) -> None:
    point = hurst_exponent(WHITE)
    # call 1 = point estimate, call 2 = bootstrap "estimate" re-evaluation, then 100 replicates
    _flaky_core(set(range(3, 14)), monkeypatch)  # 11 of 100 replicates fail (> 10 %)
    res = hurst_exponent(WHITE, n_boot=100, seed=11)
    assert res.status == S.DEGRADED and res.hurst == point.hurst
    assert res.ci_lower is None and res.ci_upper is None and res.ci_level is None
    assert res.ci_status == S.UNAVAILABLE and res.ci_n_failed == 11
    assert {W.BOOTSTRAP_FAILURES, W.BOOTSTRAP_CI_UNAVAILABLE} <= set(res.warnings)


def test_r10_at_most_ten_percent_failures_keeps_disclosed_ci(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _flaky_core(set(range(3, 13)), monkeypatch)  # exactly 10 of 100 fail
    res = hurst_exponent(WHITE, n_boot=100, seed=11)
    assert res.status == S.DEGRADED and res.ci_status == S.DEGRADED
    assert res.ci_lower is not None and res.ci_upper is not None and res.ci_n_failed == 10
    assert W.BOOTSTRAP_FAILURES in res.warnings
    assert W.BOOTSTRAP_CI_UNAVAILABLE not in res.warnings


def test_r10_successful_deterministic_bootstrap_unchanged() -> None:
    """Values and hash recorded from the pre-correction implementation (same seed/inputs)."""
    a = hurst_exponent(WHITE, n_boot=100, seed=11)
    b = hurst_exponent(WHITE, n_boot=100, seed=11)
    assert a.status == S.VALID and a.ci_status == S.VALID and a.warnings == ()
    assert a.hurst == pytest.approx(0.47118437360316445, rel=1e-12)
    assert a.ci_lower == pytest.approx(0.4295553646064409, rel=1e-12)
    assert a.ci_upper == pytest.approx(0.5574442414697747, rel=1e-12)
    assert a.ci_level == 0.95 and a.ci_n_failed == 0 and a.reason is None
    assert (a.ci_lower, a.ci_upper) == (b.ci_lower, b.ci_upper)
    assert a.provenance.inputs_sha256 == (
        "d7868c180b3c8e7186ad63529ac0e45113b94137604b70c4b75f7e75c87f06c3"
    )
    no_ci = hurst_exponent(WHITE)
    assert no_ci.ci_status is None and no_ci.ci_level is None and no_ci.status == S.VALID


# ================================================ R11 price-series point-in-time cutoff


def test_r11_one_future_dated_close_is_rejected() -> None:
    obs = _obs()  # 31 closes, T0 .. T0+30d
    as_of = obs[-2].ts_utc  # only obs[30] is after the cutoff
    res = close_to_close_volatility(obs, as_of_utc=as_of)
    assert res.status == S.INVALID_INPUT and res.sigma_annualized is None
    reason = res.reason or ""
    assert reason.startswith("FUTURE_DATED_OBSERVATION: 1 observation(s)")
    assert f"observation[30] ts_utc={obs[30].ts_utc.isoformat()}" in reason
    assert as_of.isoformat() in reason


def test_r11_multiple_future_dated_closes_are_rejected_not_filtered() -> None:
    obs = _obs()
    as_of = obs[27].ts_utc + timedelta(hours=1)  # obs[28], obs[29], obs[30] are future
    res = close_to_close_volatility(obs, as_of_utc=as_of, min_returns=20)
    assert res.status == S.INVALID_INPUT and res.sigma_annualized is None
    reason = res.reason or ""
    assert "3 observation(s)" in reason
    for i in (28, 29, 30):
        assert f"observation[{i}] ts_utc={obs[i].ts_utc.isoformat()}" in reason
    # not silently filtered: the result is not the estimate on the 28 historical closes
    assert res.n_returns == 0 and res.provenance.n_used == 0
    # report is capped but the count is exact
    many = close_to_close_volatility(obs, as_of_utc=obs[20].ts_utc)
    assert "10 observation(s)" in (many.reason or "") and "(+5 more)" in (many.reason or "")


def test_r11_one_future_dated_ohlc_bar_is_rejected() -> None:
    bars = _bars()  # 30 bars, T0 .. T0+29d
    res = parkinson_volatility(bars, as_of_utc=bars[-2].ts_utc)
    assert res.status == S.INVALID_INPUT and res.sigma_annualized is None
    reason = res.reason or ""
    assert reason.startswith("FUTURE_DATED_OBSERVATION: 1 bar(s)")
    assert f"bar[29] ts_utc={bars[29].ts_utc.isoformat()}" in reason


def test_r11_multiple_future_dated_ohlc_bars_are_rejected() -> None:
    bars = _bars()
    res = parkinson_volatility(bars, as_of_utc=bars[25].ts_utc + timedelta(minutes=1))
    assert res.status == S.INVALID_INPUT and res.sigma_annualized is None
    assert "4 bar(s)" in (res.reason or "")
    for i in (26, 27, 28, 29):
        assert f"bar[{i}] ts_utc={bars[i].ts_utc.isoformat()}" in (res.reason or "")


def test_r11_observation_exactly_at_as_of_is_accepted() -> None:
    obs, bars = _obs(), _bars()
    c2c = close_to_close_volatility(obs, as_of_utc=obs[-1].ts_utc, max_staleness=timedelta(0))
    park = parkinson_volatility(bars, as_of_utc=bars[-1].ts_utc, max_staleness=timedelta(0))
    assert c2c.status == S.VALID and park.status == S.VALID
    assert c2c.sigma_annualized == close_to_close_volatility(obs).sigma_annualized
    assert park.sigma_annualized == parkinson_volatility(bars).sigma_annualized


def test_r11_valid_historical_dataset_unchanged() -> None:
    """Values and hashes recorded from the R8-R10 implementation (before R11)."""
    obs = _obs()
    bars = _bars()
    as_of = obs[-1].ts_utc + timedelta(hours=1)
    c2c = close_to_close_volatility(obs, as_of_utc=as_of, max_staleness=timedelta(days=2))
    park = parkinson_volatility(bars, as_of_utc=as_of, max_staleness=timedelta(days=2))
    assert c2c.status == S.VALID and park.status == S.VALID
    assert c2c.sigma_annualized == pytest.approx(0.17989438117636888, rel=1e-12)
    assert park.sigma_annualized == pytest.approx(0.19067862739149574, rel=1e-12)
    assert c2c.provenance.inputs_sha256 == (
        "c79a173edda1948b924e9c5b6b547bac826baaa9791273f929ecfd09774f4193"
    )
    assert park.provenance.inputs_sha256 == (
        "be269b3dd86ba4d47dc706da713d84e3b2336b2c8698cc10c81a36d1c8adf6f7"
    )
    at_cutoff = close_to_close_volatility(obs, as_of_utc=obs[-1].ts_utc)
    assert at_cutoff.provenance.inputs_sha256 == (
        "0755bba0c84c9ef6dd7d593eaa64fd40aef7ef34c0a882e3dd4f509bf12e5275"
    )


def test_r11_staleness_and_future_validation_work_together() -> None:
    obs, bars = _obs(), _bars()
    # stale but not future: computed, DEGRADED STALE_DATA (unchanged rule)
    late = obs[-1].ts_utc + timedelta(days=10)
    stale = close_to_close_volatility(obs, as_of_utc=late, max_staleness=timedelta(days=1))
    assert stale.status == S.DEGRADED and W.STALE_DATA in stale.warnings
    assert stale.sigma_annualized is not None
    stale_p = parkinson_volatility(bars, as_of_utc=late, max_staleness=timedelta(days=1))
    assert stale_p.status == S.DEGRADED and W.STALE_DATA in stale_p.warnings
    # future-dated data is rejected even when a staleness limit is also configured
    early = obs[-3].ts_utc
    for res in (
        close_to_close_volatility(obs, as_of_utc=early, max_staleness=timedelta(days=1)),
        parkinson_volatility(bars, as_of_utc=early, max_staleness=timedelta(days=1)),
    ):
        assert res.status == S.INVALID_INPUT and res.warnings == ()
        assert (res.reason or "").startswith("FUTURE_DATED_OBSERVATION")
    # within both limits: VALID
    fresh = close_to_close_volatility(
        obs, as_of_utc=obs[-1].ts_utc + timedelta(hours=12), max_staleness=timedelta(days=1)
    )
    assert fresh.status == S.VALID


def test_r11_naive_as_of_remains_invalid() -> None:
    naive = datetime(2026, 1, 15, 10, 0)  # would also be "inside" the series
    for res in (
        close_to_close_volatility(_obs(), as_of_utc=naive),
        parkinson_volatility(_bars(), as_of_utc=naive),
    ):
        assert res.status == S.INVALID_INPUT and "as_of_utc" in (res.reason or "")
        assert not (res.reason or "").startswith("FUTURE_DATED_OBSERVATION")


def test_r11_as_of_none_preserves_existing_behaviour() -> None:
    obs, bars = _obs(), _bars()
    c2c, park = close_to_close_volatility(obs), parkinson_volatility(bars)
    assert c2c.status == S.VALID and park.status == S.VALID
    assert c2c.provenance.inputs_sha256 == (
        "39ab076209a4ec5e6afc9ac2a24d21ab5d28163b9a82817ae22a071b53097511"
    )
    # far-future-dated data is not a look-ahead when no cutoff is requested
    shifted = [PriceObservation(o.ts_utc + timedelta(days=3650), o.close) for o in obs]
    res = close_to_close_volatility(shifted)
    assert res.status == S.VALID and res.sigma_annualized == c2c.sigma_annualized
    # rolling windows (no as_of_utc) are unaffected
    assert rolling_close_to_close_volatility(obs).status == S.VALID
