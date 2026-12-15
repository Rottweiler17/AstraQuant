"""Single-contract valuation: price + standardized Greeks + rate provenance (Sprint 3B.2).

This is the service-layer entry point future ``/api/v1/quant/options/price-and-greeks`` routes will
delegate to. It converts pure-math ``QuantInputError`` into an ``INVALID_INPUT`` status and lets
``CapabilityError`` (e.g. ``UNSUPPORTED_EXERCISE_STYLE``) propagate for HTTP 422 mapping.

A valuation is ``VALID`` only when its rate provenance is VERIFIED. Any UNVERIFIED rate (research
override, ``USER_EXPLICIT_CONSTANT``) yields ``DEGRADED`` for both price and Greeks (review R1).
BSM requires an explicit ``dividend_yield``; ``None`` yields ``INVALID_INPUT`` (review R3).
"""

from datetime import datetime

from backend.app.domain.enums import ContractType
from backend.app.domain.quant import (
    ExerciseStyle,
    Greeks,
    OptionValuation,
    PricingModel,
    QuantStatus,
    RateProvenance,
)
from backend.app.services.quant.greeks import model_greeks
from backend.app.services.quant.pricing import (
    QuantInputError,
    intrinsic_value,
    model_price,
    require_european,
    year_fraction_act365f,
)


def value_option(
    model: PricingModel,
    contract_type: ContractType,
    *,
    underlying: float,
    strike: float,
    pricing_ts_utc: datetime,
    expiry_ts_utc: datetime,
    volatility: float,
    rate: RateProvenance,
    dividend_yield: float | None = None,
    exercise_style: ExerciseStyle = ExerciseStyle.EUROPEAN,
) -> OptionValuation:
    """Value a European option at ``pricing_ts_utc`` with an explicit resolved rate."""
    require_european(exercise_style)
    try:
        t = year_fraction_act365f(pricing_ts_utc, expiry_ts_utc)
        price = model_price(
            model, contract_type, underlying, strike, t, rate.rate_cc, volatility, dividend_yield
        )
        greeks = model_greeks(
            model, contract_type, underlying, strike, t, rate.rate_cc, volatility, dividend_yield
        )
    except QuantInputError as exc:
        status = (
            QuantStatus.UNAVAILABLE
            if exc.code == "NUMERICAL_INSTABILITY"
            else QuantStatus.INVALID_INPUT
        )
        return OptionValuation(
            status=status,
            model=model,
            contract_type=contract_type,
            theoretical_price=None,
            intrinsic_value=None,
            time_to_expiry_years=None,
            volatility=volatility,
            greeks=Greeks(status=status, reason=exc.code),
            rate_provenance=rate,
            reason=str(exc),
        )
    reason: str | None = None
    if t == 0.0:
        status = QuantStatus.EXPIRED
    elif not rate.is_verified:
        status = QuantStatus.DEGRADED
        reason = (
            "RESEARCH_OVERRIDE_UNVERIFIED_RATE"
            if rate.is_research_override
            else "UNVERIFIED_RATE_PROVENANCE"
        )
        if greeks.status == QuantStatus.VALID:
            greeks = greeks.model_copy(update={"status": QuantStatus.DEGRADED, "reason": reason})
    else:
        status = QuantStatus.VALID
    return OptionValuation(
        status=status,
        reason=reason,
        model=model,
        contract_type=contract_type,
        theoretical_price=price,
        intrinsic_value=intrinsic_value(contract_type, underlying, strike),
        time_to_expiry_years=t,
        volatility=volatility,
        greeks=greeks,
        rate_provenance=rate,
    )
