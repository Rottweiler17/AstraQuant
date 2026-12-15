"""Sprint 3B.2: Black-76 / BSM pricing, analytical Greeks, and Brent IV solver tests.

Tolerances follow SPRINT3B_TEST_STRATEGY.md as amended by SPRINT3B_ARCHITECT_REVIEW.md (R1-R3).
"""

import ast
import itertools
import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.core.exceptions import CapabilityError
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import ContractType, EntitlementApprovalStatus, VerificationStatus
from backend.app.domain.quant import (
    FBIL_METHODOLOGY_POST,
    ExerciseStyle,
    MacroRateObservation,
    PriceSource,
    PricingModel,
    QuantStatus,
    RateBenchmarkId,
    RatePolicy,
    RateProvenance,
    RateQualityWarning,
    fbil_earliest_publication_utc,
)
from backend.app.services.quant.greeks import black76_greeks, bsm_greeks, model_greeks
from backend.app.services.quant.iv_solver import (
    implied_volatility,
    no_arbitrage_bounds,
    residual_tolerance,
)
from backend.app.services.quant.pricing import (
    QuantInputError,
    black76_price,
    bsm_price,
    clean_price,
    model_price,
    year_fraction_act365f,
)
from backend.app.services.quant.rates import RateSelectionService
from backend.app.services.quant.valuation import value_option

CE, PE = ContractType.CE, ContractType.PE
B76, BSM = PricingModel.BLACK76, PricingModel.BSM


# ---------------------------------------------------------------- reference values


def test_black76_reference_value_and_parity() -> None:
    t = 30 / 365
    c = black76_price(CE, 25000.0, 25000.0, t, 0.065, 0.18)
    p = black76_price(PE, 25000.0, 25000.0, t, 0.065, 0.18)
    assert c == pytest.approx(511.880263, abs=1e-6)
    assert p == pytest.approx(511.880263, abs=1e-6)
    for k in (20000.0, 24000.0, 25000.0, 26500.0, 32000.0):
        c = black76_price(CE, 25000.0, k, t, 0.065, 0.18)
        p = black76_price(PE, 25000.0, k, t, 0.065, 0.18)
        assert c - p == pytest.approx(math.exp(-0.065 * t) * (25000.0 - k), abs=1e-9)


def test_bsm_reference_values_and_parity() -> None:
    c = bsm_price(CE, 100.0, 100.0, 0.5, 0.05, 0.20, 0.02)
    p = bsm_price(PE, 100.0, 100.0, 0.5, 0.05, 0.20, 0.02)
    assert c == pytest.approx(6.307635, abs=1e-6)
    assert p == pytest.approx(4.833643, abs=1e-6)
    assert c - p == pytest.approx(100 * math.exp(-0.01) - 100 * math.exp(-0.025), abs=1e-12)


def test_bsm_equals_black76_on_equivalent_forward() -> None:
    s, r, q, t, sigma = 24850.0, 0.064, 0.013, 45 / 365, 0.21
    fwd = s * math.exp((r - q) * t)
    for k, ct in itertools.product((22000.0, 24850.0, 27000.0), (CE, PE)):
        assert bsm_price(ct, s, k, t, r, sigma, q) == pytest.approx(
            black76_price(ct, fwd, k, t, r, sigma), rel=1e-12, abs=1e-9
        )


# --------------------------------------------------------------- boundaries & domain


def test_expiry_and_zero_vol_limits() -> None:
    assert black76_price(CE, 25100.0, 25000.0, 0.0, 0.065, 0.2) == 100.0
    assert black76_price(PE, 25100.0, 25000.0, 0.0, 0.065, 0.2) == 0.0
    t = 10 / 365
    df = math.exp(-0.065 * t)
    assert black76_price(CE, 25100.0, 25000.0, t, 0.065, 1e-13) == pytest.approx(
        df * 100.0, abs=1e-12
    )
    assert black76_price(PE, 25100.0, 25000.0, t, 0.065, 1e-13) == 0.0
    expected = max(100 * math.exp(-0.02 * 0.5) - 90 * math.exp(-0.05 * 0.5), 0.0)
    assert bsm_price(CE, 100.0, 90.0, 0.5, 0.05, 0.0, 0.02) == pytest.approx(expected, abs=1e-12)


def test_extreme_tails_have_no_nan_or_inf() -> None:
    for k, ct, sigma, t in itertools.product(
        (100.0, 1e6), (CE, PE), (0.01, 0.18, 5.0), (1 / 365, 2.0)
    ):
        price = black76_price(ct, 25000.0, k, t, 0.065, sigma)
        assert math.isfinite(price) and price >= 0.0
        greeks = black76_greeks(ct, 25000.0, k, t, 0.065, sigma)
        for field in ("delta", "gamma", "theta_annual", "vega_unit", "rho_unit"):
            value = getattr(greeks, field)
            assert value is not None and math.isfinite(value)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"forward": -1.0},
        {"forward": 0.0},
        {"strike": 0.0},
        {"t": -0.01},
        {"sigma": -0.1},
        {"sigma": float("nan")},
        {"rate_cc": float("inf")},
    ],
)
def test_invalid_domains_rejected(kwargs: dict[str, float]) -> None:
    args = {"forward": 25000.0, "strike": 25000.0, "t": 0.1, "rate_cc": 0.065, "sigma": 0.2}
    args.update(kwargs)
    with pytest.raises(QuantInputError) as exc:
        black76_price(CE, **args)
    assert exc.value.code == "INVALID_INPUT"


def test_fut_contract_type_and_black76_dividend_rejected() -> None:
    with pytest.raises(QuantInputError):
        black76_price(ContractType.FUT, 25000.0, 25000.0, 0.1, 0.065, 0.2)
    with pytest.raises(QuantInputError):
        model_price(B76, CE, 25000.0, 25000.0, 0.1, 0.065, 0.2, dividend_yield=0.01)


def test_dust_clamp_scaled_and_material_negative_raises() -> None:
    assert clean_price(-1e-12, 25000.0) == 0.0  # within 64*eps*scale ≈ 3.6e-10
    with pytest.raises(QuantInputError) as exc:
        clean_price(-1e-6, 25000.0)
    assert exc.value.code == "NUMERICAL_INSTABILITY"


def test_act365f_year_fraction_uses_exact_seconds() -> None:
    pricing = datetime(2026, 12, 15, 4, 0, tzinfo=UTC)  # 09:30 IST
    expiry = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)  # 15:30 IST
    expected = (7 * 86400 + 6 * 3600) / (365 * 86400)
    assert year_fraction_act365f(pricing, expiry) == pytest.approx(expected, abs=1e-15)
    assert year_fraction_act365f(expiry + timedelta(hours=1), expiry) == 0.0
    with pytest.raises(QuantInputError):
        year_fraction_act365f(datetime(2026, 12, 15), expiry)


# ----------------------------------------------------------- Greeks vs finite differences

_FD_CASES = list(
    itertools.product(
        (21000.0, 25000.0, 29000.0),  # ITM/ATM/OTM strikes vs F = S = 25000
        (CE, PE),
        (7 / 365, 60 / 365),
    )
)


def _rel_close(analytic: float, numeric: float, rel: float = 1e-5, abs_: float = 1e-6) -> bool:
    return abs(analytic - numeric) <= max(abs_, rel * abs(numeric))


@pytest.mark.parametrize(("strike", "ct", "t"), _FD_CASES)
def test_black76_greeks_match_central_differences(
    strike: float, ct: ContractType, t: float
) -> None:
    f, r, s = 25000.0, 0.065, 0.18

    def v(ff: float = f, tt: float = t, rr: float = r, ss: float = s) -> float:
        return black76_price(ct, ff, strike, tt, rr, ss)

    g = black76_greeks(ct, f, strike, t, r, s)
    hf, hs, hr, ht = 1e-4 * f, 1e-5, 1e-5, 1 / 36500
    assert g.status == QuantStatus.VALID
    assert g.delta is not None and g.gamma is not None and g.vega_unit is not None
    assert g.theta_annual is not None and g.rho_unit is not None
    assert _rel_close(g.delta, (v(ff=f + hf) - v(ff=f - hf)) / (2 * hf))
    assert _rel_close(g.gamma, (v(ff=f + hf) - 2 * v() + v(ff=f - hf)) / hf**2, rel=1e-4, abs_=1e-7)
    assert _rel_close(g.vega_unit, (v(ss=s + hs) - v(ss=s - hs)) / (2 * hs))
    assert _rel_close(g.rho_unit, (v(rr=r + hr) - v(rr=r - hr)) / (2 * hr))
    # theta = dV/dt (forward calendar time) = -dV/dT
    assert _rel_close(g.theta_annual, -(v(tt=t + ht) - v(tt=t - ht)) / (2 * ht), rel=1e-4)


@pytest.mark.parametrize(("strike", "ct", "t"), _FD_CASES)
def test_bsm_greeks_match_central_differences(strike: float, ct: ContractType, t: float) -> None:
    spot, r, q, s = 25000.0, 0.065, 0.012, 0.18

    def v(sp: float = spot, tt: float = t, rr: float = r, ss: float = s) -> float:
        return bsm_price(ct, sp, strike, tt, rr, ss, q)

    g = bsm_greeks(ct, spot, strike, t, r, s, q)
    hs_, hv, hr, ht = 1e-4 * spot, 1e-5, 1e-5, 1 / 36500
    assert g.delta is not None and g.gamma is not None and g.vega_unit is not None
    assert g.theta_annual is not None and g.rho_unit is not None
    assert _rel_close(g.delta, (v(sp=spot + hs_) - v(sp=spot - hs_)) / (2 * hs_))
    assert _rel_close(
        g.gamma, (v(sp=spot + hs_) - 2 * v() + v(sp=spot - hs_)) / hs_**2, rel=1e-4, abs_=1e-7
    )
    assert _rel_close(g.vega_unit, (v(ss=s + hv) - v(ss=s - hv)) / (2 * hv))
    assert _rel_close(g.rho_unit, (v(rr=r + hr) - v(rr=r - hr)) / (2 * hr))
    assert _rel_close(g.theta_annual, -(v(tt=t + ht) - v(tt=t - ht)) / (2 * ht), rel=1e-4)


def test_greek_scaling_conventions_and_rho_signs() -> None:
    for ct in (CE, PE):
        g76 = black76_greeks(ct, 25000.0, 25200.0, 30 / 365, 0.065, 0.18)
        assert g76.rho_unit is not None and g76.rho_unit < 0  # F held fixed
        assert g76.theta_daily == pytest.approx(g76.theta_annual / 365.0, rel=1e-15)  # type: ignore[operator]
        assert g76.vega_1pct == pytest.approx(0.01 * g76.vega_unit, rel=1e-15)  # type: ignore[operator]
        assert g76.rho_1pct == pytest.approx(0.01 * g76.rho_unit, rel=1e-15)
        assert g76.rho_convention == "BLACK76_FORWARD_HELD_FIXED"
    assert (bsm_greeks(CE, 100.0, 100.0, 0.5, 0.05, 0.2, 0.0).rho_unit or 0.0) > 0
    assert (bsm_greeks(PE, 100.0, 100.0, 0.5, 0.05, 0.2, 0.0).rho_unit or 0.0) < 0


def test_greeks_singular_at_expiry_and_zero_vol() -> None:
    expired = black76_greeks(CE, 25000.0, 25000.0, 0.0, 0.065, 0.18)
    assert expired.status == QuantStatus.EXPIRED and expired.delta is None and expired.gamma is None
    flat = bsm_greeks(PE, 100.0, 100.0, 0.5, 0.05, 0.0, 0.0)
    assert flat.status == QuantStatus.UNAVAILABLE and flat.vega_unit is None


# ------------------------------------------------------------------------- IV solver


_IV_GRID = list(
    itertools.product(
        (B76, BSM),
        (CE, PE),
        (0.02, 0.18, 0.85, 2.50),
        (20000.0, 25000.0, 30000.0),
        (1 / 365, 30 / 365, 1.0),
    )
)


@pytest.mark.parametrize(("model", "ct", "sigma", "strike", "t"), _IV_GRID)
def test_iv_round_trip_or_honest_out_of_bounds(
    model: PricingModel, ct: ContractType, sigma: float, strike: float, t: float
) -> None:
    """Identifiable prices round-trip; non-identifiable ones must NOT return a fabricated σ (R2)."""
    u, r = 25000.0, 0.065
    q = 0.01 if model == BSM else None
    price = model_price(model, ct, u, strike, t, r, sigma, q)
    lower, _ = no_arbitrage_bounds(model, ct, u, strike, t, r, q or 0.0)
    res = implied_volatility(
        model,
        ct,
        underlying=u,
        strike=strike,
        time_to_expiry_years=t,
        rate_cc=r,
        market_price=price,
        dividend_yield=q,
    )
    vega = (
        black76_greeks(ct, u, strike, t, r, sigma)
        if model == B76
        else bsm_greeks(ct, u, strike, t, r, sigma, q or 0.0)
    ).vega_unit
    assert vega is not None
    if price - lower > 1e-6 and vega > 1e-3:
        # Numerically solved; no rate provenance supplied -> DEGRADED (R6), never VALID.
        assert res.status == QuantStatus.DEGRADED, res.reason
        assert res.warnings == (RateQualityWarning.RATE_PROVENANCE_MISSING,)
        assert res.implied_vol is not None
        assert abs(res.implied_vol - sigma) <= 1e-7 * max(1.0, 1.0 / vega) + 1e-9
        assert res.price_residual is not None
        assert res.price_residual <= residual_tolerance(u, strike)
    elif res.status not in (QuantStatus.VALID, QuantStatus.DEGRADED):
        # A price that underflows to exactly 0.0 is not a usable market price (INVALID_INPUT);
        # any positive non-identifiable price must be OUT_OF_BOUNDS. Never a fabricated σ.
        expected = QuantStatus.INVALID_INPUT if price == 0.0 else QuantStatus.OUT_OF_BOUNDS
        assert res.status == expected, res.reason
        assert res.implied_vol is None
    else:
        # Low-vega but still identifiable: residual must still meet tolerance.
        assert res.price_residual is not None
        assert res.price_residual <= residual_tolerance(u, strike)


def test_iv_nifty_atm_residual_meets_r1_tolerance() -> None:
    t, sigma = 30 / 365, 0.1834567
    price = black76_price(CE, 25000.0, 25000.0, t, 0.065, sigma)
    res = implied_volatility(
        B76,
        CE,
        underlying=25000.0,
        strike=25000.0,
        time_to_expiry_years=t,
        rate_cc=0.065,
        market_price=price,
    )
    assert res.status == QuantStatus.DEGRADED  # raw rate_cc only: RATE_PROVENANCE_MISSING
    assert res.implied_vol == pytest.approx(sigma, abs=1e-10)
    assert res.price_residual is not None and res.price_residual <= 1e-6


def test_iv_bounds_and_indeterminate_cases() -> None:
    t, r = 30 / 365, 0.065
    common = {"underlying": 25000.0, "time_to_expiry_years": t, "rate_cc": r}
    df = math.exp(-r * t)
    below = implied_volatility(B76, CE, strike=24000.0, market_price=df * 1000.0 - 0.01, **common)
    assert below.status == QuantStatus.OUT_OF_BOUNDS and below.reason == "AT_OR_BELOW_LOWER_BOUND"
    above = implied_volatility(B76, CE, strike=24000.0, market_price=df * 25000.0, **common)
    assert above.status == QuantStatus.OUT_OF_BOUNDS and above.reason == "AT_OR_ABOVE_UPPER_BOUND"
    tiny = implied_volatility(B76, CE, strike=25000.0, market_price=1e-4, **common)
    assert tiny.status == QuantStatus.OUT_OF_BOUNDS
    assert tiny.reason == "INDETERMINATE_AT_INTRINSIC" and tiny.implied_vol is None
    expired = implied_volatility(
        B76,
        CE,
        underlying=25000.0,
        strike=25000.0,
        time_to_expiry_years=0.0,
        rate_cc=r,
        market_price=10.0,
    )
    assert expired.status == QuantStatus.EXPIRED
    bad = implied_volatility(B76, CE, strike=-1.0, market_price=10.0, **common)
    assert bad.status == QuantStatus.INVALID_INPUT


def test_iv_quote_provenance_rules() -> None:
    common = {
        "underlying": 25000.0,
        "strike": 25000.0,
        "time_to_expiry_years": 30 / 365,
        "rate_cc": 0.065,
    }
    crossed = implied_volatility(
        B76, CE, price_source=PriceSource.BBO_MID, bid=520.0, ask=500.0, **common
    )
    assert (
        crossed.status == QuantStatus.UNAVAILABLE
        and crossed.reason == "CROSSED_OR_NON_POSITIVE_BBO"
    )
    zero_bid = implied_volatility(
        B76, CE, price_source=PriceSource.BBO_MID, bid=0.0, ask=5.0, **common
    )
    assert zero_bid.status == QuantStatus.UNAVAILABLE
    stale = implied_volatility(
        B76,
        CE,
        price_source=PriceSource.BBO_MID,
        bid=505.0,
        ask=515.0,
        quote_is_stale=True,
        **common,
    )
    assert stale.status == QuantStatus.UNAVAILABLE and stale.reason == "STALE_QUOTE"
    mid = implied_volatility(
        B76, CE, price_source=PriceSource.BBO_MID, bid=505.0, ask=515.0, **common
    )
    assert mid.status == QuantStatus.DEGRADED and mid.market_price == 510.0
    assert mid.warnings == (RateQualityWarning.RATE_PROVENANCE_MISSING,)
    ltp = implied_volatility(B76, CE, price_source=PriceSource.LTP_EXPLICIT, ltp=510.0, **common)
    assert ltp.status == QuantStatus.DEGRADED and ltp.price_source == PriceSource.LTP_EXPLICIT


def test_american_exercise_fails_closed_422() -> None:
    with pytest.raises(CapabilityError) as exc:
        implied_volatility(
            B76,
            CE,
            underlying=25000.0,
            strike=25000.0,
            time_to_expiry_years=0.1,
            rate_cc=0.065,
            market_price=500.0,
            exercise_style=ExerciseStyle.AMERICAN,
        )
    assert exc.value.code == "UNSUPPORTED_EXERCISE_STYLE"
    assert exc.value.to_payload()["status"] == "UNAVAILABLE"


# ----------------------------------------------------------------------- valuation

_SRC = uuid.UUID("00000000-0000-0000-0000-00000000b001")
_FBIL_SRC = uuid.UUID("00000000-0000-0000-0000-00000000f001")
_PRICING = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)  # 14:30 IST
_TEST_VERIFIED_REF = "TEST_ONLY_SIMULATED_VERIFIED_RECORD (synthetic, not real RBI/FBIL data)"
_W = RateQualityWarning


def _expiry(days: int) -> datetime:
    return _PRICING + timedelta(days=days)


def _entitlement(source_id: uuid.UUID, agreement: str | None = None) -> ProviderEntitlement:
    return ProviderEntitlement(
        entitlement_id=uuid.uuid4(),
        source_id=source_id,
        data_product="REFERENCE_RATES",
        permitted_use="NON_COMMERCIAL_RESEARCH",
        agreement_reference=agreement,
        approval_status=EntitlementApprovalStatus.APPROVED,
        effective_from=date(2020, 1, 1),
    )


def _prov(benchmark: RateBenchmarkId, days: int, *, verified: bool = True) -> RateProvenance:
    """Resolve provenance via RateSelectionService (UNVERIFIED only through research override)."""
    status = VerificationStatus.VERIFIED if verified else VerificationStatus.UNVERIFIED
    ref = _TEST_VERIFIED_REF if verified else "SYNTHETIC_TEST_FIXTURE"
    if benchmark == RateBenchmarkId.RBI_TBILL_91D:
        obs = MacroRateObservation(
            source_id=_SRC,
            benchmark_id=benchmark,
            raw_yield_pct=Decimal("6.5"),
            tenor_days=91,
            observation_date=date(2026, 12, 9),
            effective_date=date(2026, 12, 9),
            publication_ts_utc=datetime(2026, 12, 9, 12, 30, tzinfo=UTC),
            methodology_version="RBI_TBILL_91D_CUTOFF_YIELD_V1",
            source_reference=ref,
            verification_status=status,
        )
        policy, ent = RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED, _entitlement(_SRC)
    else:
        obs = MacroRateObservation(
            source_id=_FBIL_SRC,
            benchmark_id=benchmark,
            raw_yield_pct=Decimal("6.4"),
            tenor_days=1,
            observation_date=date(2026, 12, 14),
            effective_date=date(2026, 12, 14),
            publication_ts_utc=fbil_earliest_publication_utc(date(2026, 12, 14)),
            methodology_version=FBIL_METHODOLOGY_POST,
            source_reference=ref,
            verification_status=status,
        )
        policy = RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED
        ent = _entitlement(_FBIL_SRC, agreement="SYNTHETIC-TEST-FBIL-LICENSE")
    return RateSelectionService().select(
        policy,
        pricing_ts_utc=_PRICING,
        contract_days=days,
        observations=[obs],
        entitlement=ent,
        allow_unverified_research_override=not verified,
    )


def _explicit_rate(days: int) -> RateProvenance:
    return RateSelectionService().select(
        RatePolicy.USER_EXPLICIT_CONSTANT,
        pricing_ts_utc=_PRICING,
        contract_days=days,
        explicit_rate_cc=0.065,
    )


RBI, FBIL = RateBenchmarkId.RBI_TBILL_91D, RateBenchmarkId.FBIL_ON_MIBOR
_UNVERIFIED = (_W.UNVERIFIED_RATE_PROVENANCE, _W.RESEARCH_OVERRIDE_UNVERIFIED_RATE)

# (benchmark, contract_days, verified, expected_status, expected_warnings)
_R6_MATRIX = [
    (RBI, 91, True, QuantStatus.VALID, ()),
    (RBI, 7, True, QuantStatus.DEGRADED, (_W.RATE_TERM_MISMATCH,)),
    (RBI, 30, True, QuantStatus.DEGRADED, (_W.RATE_TERM_MISMATCH,)),
    (FBIL, 1, True, QuantStatus.VALID, ()),
    (FBIL, 7, True, QuantStatus.DEGRADED, (_W.RATE_TERM_MISMATCH,)),
    (FBIL, 30, True, QuantStatus.DEGRADED, (_W.RATE_TERM_MISMATCH,)),
    (RBI, 91, False, QuantStatus.DEGRADED, _UNVERIFIED),
    (FBIL, 1, False, QuantStatus.DEGRADED, _UNVERIFIED),
    (RBI, 7, False, QuantStatus.DEGRADED, (*_UNVERIFIED, _W.RATE_TERM_MISMATCH)),
    (FBIL, 30, False, QuantStatus.DEGRADED, (*_UNVERIFIED, _W.RATE_TERM_MISMATCH)),
]
_R6_IDS = [f"{b.value}-{d}d-{'verified' if v else 'unverified'}" for b, d, v, _, _ in _R6_MATRIX]


@pytest.mark.parametrize(
    ("bench", "days", "verified", "status", "warnings"), _R6_MATRIX, ids=_R6_IDS
)
@pytest.mark.parametrize("model", [B76, BSM])
def test_r6_valuation_and_greeks_status_matrix(
    model: PricingModel,
    bench: RateBenchmarkId,
    days: int,
    verified: bool,
    status: QuantStatus,
    warnings: tuple[RateQualityWarning, ...],
) -> None:
    rate = _prov(bench, days, verified=verified)
    assert rate.is_term_matched is (_W.RATE_TERM_MISMATCH not in warnings)
    q = 0.0 if model == BSM else None
    val = value_option(
        model,
        CE,
        underlying=25000.0,
        strike=25100.0,
        pricing_ts_utc=_PRICING,
        expiry_ts_utc=_expiry(days),
        volatility=0.15,
        rate=rate,
        dividend_yield=q,
    )
    assert val.status == status
    assert val.warnings == warnings
    assert val.reason == ("|".join(w.value for w in warnings) or None)
    # The price is never discarded when an explicitly selected proxy/override is used.
    assert val.theoretical_price == pytest.approx(
        model_price(model, CE, 25000.0, 25100.0, days / 365, rate.rate_cc, 0.15, q), rel=1e-12
    )
    # Greeks inherit the same status and warnings as the valuation.
    assert val.greeks.status == status
    assert val.greeks.warnings == warnings
    assert val.greeks.delta is not None


@pytest.mark.parametrize(
    ("bench", "days", "verified", "status", "warnings"), _R6_MATRIX, ids=_R6_IDS
)
def test_r6_implied_volatility_status_matrix(
    bench: RateBenchmarkId,
    days: int,
    verified: bool,
    status: QuantStatus,
    warnings: tuple[RateQualityWarning, ...],
) -> None:
    rate = _prov(bench, days, verified=verified)
    t = days / 365
    price = black76_price(CE, 25000.0, 25100.0, t, rate.rate_cc, 0.17)
    res = implied_volatility(
        B76,
        CE,
        underlying=25000.0,
        strike=25100.0,
        time_to_expiry_years=t,
        rate_cc=rate.rate_cc,
        market_price=price,
        rate_provenance=rate,
    )
    assert res.status == status
    assert res.warnings == warnings
    assert res.implied_vol == pytest.approx(0.17, abs=1e-9)  # kept, not discarded
    assert res.rate_provenance is not None
    assert res.rate_provenance.tenor_mismatch_days == abs(days - (91 if bench == RBI else 1))


def test_explicit_constant_is_degraded_and_never_term_matched() -> None:
    rate = _explicit_rate(91)
    assert rate.is_term_matched is False and rate.is_term_proxy is False
    assert rate.quality_warnings() == (_W.UNVERIFIED_RATE_PROVENANCE, _W.RATE_TERM_MISMATCH)
    val = value_option(
        B76,
        CE,
        underlying=25000.0,
        strike=25100.0,
        pricing_ts_utc=_PRICING,
        expiry_ts_utc=_expiry(91),
        volatility=0.15,
        rate=rate,
    )
    assert val.status == QuantStatus.DEGRADED and val.greeks.status == QuantStatus.DEGRADED
    assert val.warnings == (_W.UNVERIFIED_RATE_PROVENANCE, _W.RATE_TERM_MISMATCH)
    with pytest.raises(ValidationError, match="cannot be term-matched"):
        RateProvenance(**{**rate.model_dump(), "is_term_matched": True})


def test_term_proxy_can_never_be_labelled_matched() -> None:
    proxy = _prov(RBI, 7)
    with pytest.raises(ValidationError, match="never be labelled maturity-matched"):
        RateProvenance(**{**proxy.model_dump(), "is_term_matched": True, "is_term_proxy": False})
    with pytest.raises(ValidationError, match="never be labelled maturity-matched"):
        RateProvenance(**{**proxy.model_dump(), "tenor_mismatch_days": 0})
    with pytest.raises(ValidationError, match="research_override"):
        RateProvenance(**{**_prov(RBI, 91).model_dump(), "is_research_override": True})


def test_provenance_resolved_for_another_maturity_is_rejected() -> None:
    matched_91 = _prov(RBI, 91)
    val = value_option(
        B76,
        CE,
        underlying=25000.0,
        strike=25100.0,
        pricing_ts_utc=_PRICING,
        expiry_ts_utc=_expiry(7),
        volatility=0.15,
        rate=matched_91,
    )
    assert val.status == QuantStatus.INVALID_INPUT
    assert "RATE_CONTRACT_DAYS_MISMATCH" in (val.reason or "")
    res = implied_volatility(
        B76,
        CE,
        underlying=25000.0,
        strike=25100.0,
        time_to_expiry_years=7 / 365,
        rate_cc=matched_91.rate_cc,
        market_price=150.0,
        rate_provenance=matched_91,
    )
    assert res.status == QuantStatus.INVALID_INPUT
    assert "RATE_CONTRACT_DAYS_MISMATCH" in (res.reason or "")


def test_iv_without_provenance_is_degraded_and_rate_must_match_provenance() -> None:
    price = black76_price(CE, 25000.0, 25000.0, 91 / 365, 0.065, 0.16)
    raw = implied_volatility(
        B76,
        CE,
        underlying=25000.0,
        strike=25000.0,
        time_to_expiry_years=91 / 365,
        rate_cc=0.065,
        market_price=price,
    )
    assert raw.status == QuantStatus.DEGRADED
    assert raw.warnings == (_W.RATE_PROVENANCE_MISSING,)
    verified = _prov(RBI, 91)
    mismatch = implied_volatility(
        B76,
        CE,
        underlying=25000.0,
        strike=25000.0,
        time_to_expiry_years=91 / 365,
        rate_cc=0.07,
        market_price=price,
        rate_provenance=verified,
    )
    assert mismatch.status == QuantStatus.INVALID_INPUT


def test_value_option_expiry_and_invalid_input() -> None:
    expiry = _expiry(1)
    at_expiry = value_option(
        B76,
        CE,
        underlying=25300.0,
        strike=25100.0,
        pricing_ts_utc=expiry,
        expiry_ts_utc=expiry,
        volatility=0.15,
        rate=_prov(FBIL, 1).model_copy(
            update={
                "contract_days": 0,
                "is_term_matched": False,
                "is_term_proxy": True,
                "tenor_mismatch_days": 1,
            }
        ),
    )
    assert at_expiry.status == QuantStatus.EXPIRED and at_expiry.theoretical_price == 200.0
    assert at_expiry.greeks.status == QuantStatus.EXPIRED
    assert at_expiry.warnings == (_W.RATE_TERM_MISMATCH,)  # warnings still surfaced
    invalid = value_option(
        B76,
        CE,
        underlying=-5.0,
        strike=25100.0,
        pricing_ts_utc=_PRICING,
        expiry_ts_utc=_expiry(91),
        volatility=0.15,
        rate=_prov(RBI, 91),
    )
    assert invalid.status == QuantStatus.INVALID_INPUT and invalid.theoretical_price is None


# ------------------------------------------------------------- R3: explicit BSM carry


def test_bsm_dispatch_rejects_missing_dividend_yield_but_accepts_explicit_zero() -> None:
    args = (BSM, CE, 100.0, 100.0, 0.5, 0.05, 0.2)
    with pytest.raises(QuantInputError, match="explicit dividend_yield"):
        model_price(*args)
    with pytest.raises(QuantInputError, match="explicit dividend_yield"):
        model_price(*args, dividend_yield=None)
    with pytest.raises(QuantInputError, match="explicit dividend_yield"):
        model_greeks(*args)
    assert model_price(*args, dividend_yield=0.0) == pytest.approx(
        bsm_price(CE, 100.0, 100.0, 0.5, 0.05, 0.2, 0.0), rel=1e-15
    )
    assert model_greeks(*args, dividend_yield=0.0).status == QuantStatus.VALID
    # Black-76 still rejects non-zero carry, accepts None/0.0.
    with pytest.raises(QuantInputError):
        model_greeks(B76, CE, 25000.0, 25000.0, 0.1, 0.065, 0.2, dividend_yield=0.01)
    assert model_greeks(B76, CE, 25000.0, 25000.0, 0.1, 0.065, 0.2, dividend_yield=0.0).delta


def test_bsm_missing_carry_in_iv_and_valuation_is_invalid_input() -> None:
    iv = implied_volatility(
        BSM,
        CE,
        underlying=100.0,
        strike=100.0,
        time_to_expiry_years=0.5,
        rate_cc=0.05,
        market_price=6.3,
    )
    assert iv.status == QuantStatus.INVALID_INPUT and "dividend_yield" in (iv.reason or "")
    val = value_option(
        BSM,
        CE,
        underlying=100.0,
        strike=100.0,
        pricing_ts_utc=_PRICING,
        expiry_ts_utc=_expiry(91),
        volatility=0.2,
        rate=_prov(RBI, 91),
    )
    assert val.status == QuantStatus.INVALID_INPUT and val.theoretical_price is None
    ok = value_option(
        BSM,
        CE,
        underlying=100.0,
        strike=100.0,
        pricing_ts_utc=_PRICING,
        expiry_ts_utc=_expiry(91),
        volatility=0.2,
        rate=_prov(RBI, 91),
        dividend_yield=0.0,
    )
    assert ok.status == QuantStatus.VALID


# --------------------------------------------------------------- architecture boundary


def test_pure_math_modules_do_not_import_web_or_db_layers() -> None:
    root = Path(__file__).resolve().parent.parent / "backend/app/services/quant"
    for name in ("pricing.py", "greeks.py", "iv_solver.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert not imported & {"fastapi", "sqlalchemy", "starlette"}, name
