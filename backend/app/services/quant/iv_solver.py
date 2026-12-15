"""Guaranteed-bracket Brent implied-volatility solver (ADR-007 §4, review conditions R1/R2).

Order of operations:
1. Exercise style (non-European -> ``CapabilityError`` 422).
2. Market price provenance: BBO mid requires ``0 < bid <= ask`` and a non-stale quote.
3. Domain validation, expiry check.
4. Strict no-arbitrage bounds ``lower < price < upper`` -> else ``OUT_OF_BOUNDS``.
5. Identifiability: if price <= model(σ_min) the IV is not identifiable -> ``OUT_OF_BOUNDS``
   (``INDETERMINATE_AT_INTRINSIC``); a fabricated σ is never returned.
6. ``brentq`` on ``[1e-6, 10]`` (expanding to 20 only if needed), then residual verification.
7. Rate quality (reviews IR1, R6): a solved IV is ``VALID`` only with a VERIFIED, maturity-matched
   ``rate_provenance``. Otherwise the IV is kept but ``DEGRADED`` with explicit ``warnings``
   (``UNVERIFIED_RATE_PROVENANCE``, ``RESEARCH_OVERRIDE_UNVERIFIED_RATE``, ``RATE_TERM_MISMATCH``,
   or ``RATE_PROVENANCE_MISSING`` when only a raw ``rate_cc`` is supplied).
"""

import math
import sys

from scipy.optimize import brentq

from backend.app.domain.enums import ContractType
from backend.app.domain.quant import (
    ExerciseStyle,
    ImpliedVolResult,
    PriceSource,
    PricingModel,
    QuantStatus,
    RateProvenance,
    RateQualityWarning,
)
from backend.app.services.quant.pricing import (
    QuantInputError,
    contract_days_from_year_fraction,
    model_price,
    require_bsm_carry,
    require_european,
    require_option_type,
    validate_inputs,
)

SIGMA_MIN = 1e-6
SIGMA_MAX = 10.0
SIGMA_MAX_EXPANDED = 20.0
BRENT_XTOL = 1e-14
BRENT_RTOL = 4.0 * sys.float_info.epsilon
BRENT_MAXITER = 100
RESIDUAL_ABS_TOL = 1e-6
RESIDUAL_REL_TOL = 1e-12


def residual_tolerance(underlying: float, strike: float) -> float:
    """Price residual acceptance: ``max(1e-6 INR, 1e-12 * max(F|S, K))`` (R1)."""
    return max(RESIDUAL_ABS_TOL, RESIDUAL_REL_TOL * max(underlying, strike))


def no_arbitrage_bounds(
    model: PricingModel,
    contract_type: ContractType,
    underlying: float,
    strike: float,
    t: float,
    rate_cc: float,
    dividend_yield: float = 0.0,
) -> tuple[float, float]:
    """Return ``(lower, upper)`` strict European no-arbitrage price bounds."""
    df = math.exp(-rate_cc * t)
    if model == PricingModel.BLACK76:
        disc_u, disc_k = df * underlying, df * strike
    else:
        disc_u, disc_k = underlying * math.exp(-dividend_yield * t), df * strike
    if contract_type == ContractType.CE:
        return max(disc_u - disc_k, 0.0), disc_u
    return max(disc_k - disc_u, 0.0), disc_k


def resolve_market_price(
    price_source: PriceSource,
    *,
    market_price: float | None,
    bid: float | None,
    ask: float | None,
    ltp: float | None,
    quote_is_stale: bool,
) -> tuple[float | None, str | None]:
    """Return ``(price, None)`` or ``(None, reason)`` for an unusable quote."""
    if price_source == PriceSource.BBO_MID:
        if quote_is_stale:
            return None, "STALE_QUOTE"
        if bid is None or ask is None or not (math.isfinite(bid) and math.isfinite(ask)):
            return None, "MISSING_BBO"
        if bid <= 0.0 or bid > ask:
            return None, "CROSSED_OR_NON_POSITIVE_BBO"
        return 0.5 * (bid + ask), None
    if price_source == PriceSource.LTP_EXPLICIT:
        if ltp is None or not math.isfinite(ltp):
            return None, "MISSING_LTP"
        return ltp, None
    if market_price is None or not math.isfinite(market_price):
        return None, "MISSING_MARKET_PRICE"
    return market_price, None


def implied_volatility(
    model: PricingModel,
    contract_type: ContractType,
    *,
    underlying: float,
    strike: float,
    time_to_expiry_years: float,
    rate_cc: float,
    market_price: float | None = None,
    price_source: PriceSource = PriceSource.EXPLICIT_PRICE,
    bid: float | None = None,
    ask: float | None = None,
    ltp: float | None = None,
    quote_is_stale: bool = False,
    dividend_yield: float | None = None,
    exercise_style: ExerciseStyle = ExerciseStyle.EUROPEAN,
    rate_provenance: RateProvenance | None = None,
) -> ImpliedVolResult:
    """Solve for decimal annualized implied volatility with an explicit status."""
    require_european(exercise_style)
    t = time_to_expiry_years
    warnings: tuple[RateQualityWarning, ...] = (
        rate_provenance.quality_warnings()
        if rate_provenance is not None
        else (RateQualityWarning.RATE_PROVENANCE_MISSING,)
    )
    base = {
        "model": model,
        "contract_type": contract_type,
        "price_source": price_source,
        "time_to_expiry_years": t,
        "rate_provenance": rate_provenance,
        "warnings": warnings,
    }

    price, unusable = resolve_market_price(
        price_source,
        market_price=market_price,
        bid=bid,
        ask=ask,
        ltp=ltp,
        quote_is_stale=quote_is_stale,
    )
    if price is None:
        return ImpliedVolResult(status=QuantStatus.UNAVAILABLE, reason=unusable, **base)

    try:
        require_option_type(contract_type)
        if model == PricingModel.BLACK76:
            if dividend_yield not in (None, 0.0):
                raise QuantInputError("dividend_yield is not applicable to Black-76")
            q = 0.0
        else:
            q = require_bsm_carry(dividend_yield)
        if rate_provenance is not None and rate_provenance.rate_cc != rate_cc:
            raise QuantInputError("rate_cc does not match the supplied rate_provenance.rate_cc")
        if rate_provenance is not None and math.isfinite(t) and t >= 0.0:
            days = contract_days_from_year_fraction(t)
            if rate_provenance.contract_days != days:
                raise QuantInputError(
                    f"RATE_CONTRACT_DAYS_MISMATCH: rate provenance resolved for "
                    f"{rate_provenance.contract_days} days but the contract has {days} days"
                )
        validate_inputs(
            underlying=underlying,
            strike=strike,
            time_to_expiry=t,
            rate_cc=rate_cc,
            dividend_yield=q,
        )
        if price <= 0.0:
            raise QuantInputError("market price must be > 0")
    except QuantInputError as exc:
        return ImpliedVolResult(
            status=QuantStatus.INVALID_INPUT, market_price=price, reason=str(exc), **base
        )

    if t == 0.0:
        return ImpliedVolResult(
            status=QuantStatus.EXPIRED, market_price=price, reason="AT_EXPIRY", **base
        )

    lower, upper = no_arbitrage_bounds(model, contract_type, underlying, strike, t, rate_cc, q)
    bounded = {"market_price": price, "lower_bound": lower, "upper_bound": upper}
    if price <= lower:
        return ImpliedVolResult(
            status=QuantStatus.OUT_OF_BOUNDS, reason="AT_OR_BELOW_LOWER_BOUND", **bounded, **base
        )
    if price >= upper:
        return ImpliedVolResult(
            status=QuantStatus.OUT_OF_BOUNDS, reason="AT_OR_ABOVE_UPPER_BOUND", **bounded, **base
        )

    div = None if model == PricingModel.BLACK76 else q

    def objective(sigma: float) -> float:
        return model_price(model, contract_type, underlying, strike, t, rate_cc, sigma, div) - price

    f_low = objective(SIGMA_MIN)
    if f_low >= 0.0:
        return ImpliedVolResult(
            status=QuantStatus.OUT_OF_BOUNDS,
            reason="INDETERMINATE_AT_INTRINSIC",
            **bounded,
            **base,
        )
    hi = SIGMA_MAX
    if objective(hi) < 0.0:
        hi = SIGMA_MAX_EXPANDED
        if objective(hi) < 0.0:
            return ImpliedVolResult(
                status=QuantStatus.NO_CONVERGENCE,
                reason="ROOT_ABOVE_MAX_VOL_BRACKET",
                **bounded,
                **base,
            )

    root, info = brentq(
        objective,
        SIGMA_MIN,
        hi,
        xtol=BRENT_XTOL,
        rtol=BRENT_RTOL,
        maxiter=BRENT_MAXITER,
        full_output=True,
        disp=False,
    )
    sigma_hat = float(root)
    residual = abs(objective(sigma_hat))
    if not info.converged or residual > residual_tolerance(underlying, strike):
        return ImpliedVolResult(
            status=QuantStatus.NO_CONVERGENCE,
            iterations=int(info.iterations),
            price_residual=residual,
            reason="RESIDUAL_ABOVE_TOLERANCE" if info.converged else str(info.flag),
            **bounded,
            **base,
        )
    return ImpliedVolResult(
        status=QuantStatus.DEGRADED if warnings else QuantStatus.VALID,
        reason="|".join(w.value for w in warnings) or None,
        implied_vol=sigma_hat,
        iterations=int(info.iterations),
        price_residual=residual,
        **bounded,
        **base,
    )
