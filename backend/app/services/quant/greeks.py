"""Analytical Black-76 and BSM Greeks with explicit, standardized scaling (ADR-007 §3).

- ``delta``: ∂V/∂F (Black-76) or ∂V/∂S (BSM), dimensionless.
- ``gamma``: change in delta per 1 INR move of the underlying.
- ``theta_annual``: ∂V/∂t (forward calendar time, INR/year); ``theta_daily = theta_annual / 365``.
- ``vega_unit``: INR per +1.00 vol; ``vega_1pct = 0.01 * vega_unit``.
- ``rho_unit``: INR per +1.00 rate; ``rho_1pct = 0.01 * rho_unit``. Black-76 holds F fixed, so
  ``rho = -T·V < 0`` for CE and PE; BSM holds S fixed.
At expiry (T = 0) Greeks are singular and returned as ``None`` with status ``EXPIRED``.
"""

import math

from backend.app.domain.enums import ContractType
from backend.app.domain.quant import Greeks, PricingModel, QuantStatus
from backend.app.services.quant.pricing import (
    SIGMA_ZERO_LIMIT,
    QuantInputError,
    black76_d1_d2,
    black76_price,
    bsm_d1_d2,
    norm_cdf,
    norm_pdf,
    require_bsm_carry,
    require_option_type,
    validate_inputs,
)

_BLACK76_DELTA_REF = "dV/dF (futures/forward level)"
_BSM_DELTA_REF = "dV/dS (spot level)"
_BLACK76_RHO = "BLACK76_FORWARD_HELD_FIXED"
_BSM_RHO = "BSM_SPOT_HELD_FIXED"


def _singular(t: float, sigma: float, delta_ref: str, rho_conv: str) -> Greeks | None:
    if t == 0.0:
        return Greeks(
            status=QuantStatus.EXPIRED,
            delta_reference=delta_ref,
            rho_convention=rho_conv,
            reason="AT_EXPIRY_GREEKS_SINGULAR",
        )
    if sigma < SIGMA_ZERO_LIMIT:
        return Greeks(
            status=QuantStatus.UNAVAILABLE,
            delta_reference=delta_ref,
            rho_convention=rho_conv,
            reason="ZERO_VOLATILITY_LIMIT_GREEKS_SINGULAR",
        )
    return None


def _scaled(
    delta: float,
    gamma: float,
    theta_annual: float,
    vega_unit: float,
    rho_unit: float,
    delta_ref: str,
    rho_conv: str,
) -> Greeks:
    return Greeks(
        status=QuantStatus.VALID,
        delta=delta,
        gamma=gamma,
        theta_annual=theta_annual,
        theta_daily=theta_annual / 365.0,
        vega_unit=vega_unit,
        vega_1pct=0.01 * vega_unit,
        rho_unit=rho_unit,
        rho_1pct=0.01 * rho_unit,
        delta_reference=delta_ref,
        rho_convention=rho_conv,
    )


def black76_greeks(
    contract_type: ContractType,
    forward: float,
    strike: float,
    t: float,
    rate_cc: float,
    sigma: float,
) -> Greeks:
    """Analytical Black-76 Greeks."""
    require_option_type(contract_type)
    validate_inputs(
        underlying=forward, strike=strike, time_to_expiry=t, rate_cc=rate_cc, sigma=sigma
    )
    singular = _singular(t, sigma, _BLACK76_DELTA_REF, _BLACK76_RHO)
    if singular is not None:
        return singular
    df = math.exp(-rate_cc * t)
    sqrt_t = math.sqrt(t)
    d1, _ = black76_d1_d2(forward, strike, t, sigma)
    pdf_d1 = norm_pdf(d1)
    value = black76_price(contract_type, forward, strike, t, rate_cc, sigma)
    is_call = contract_type == ContractType.CE
    delta = df * norm_cdf(d1) if is_call else -df * norm_cdf(-d1)
    gamma = df * pdf_d1 / (forward * sigma * sqrt_t)
    vega_unit = df * forward * pdf_d1 * sqrt_t
    theta_annual = -df * forward * pdf_d1 * sigma / (2.0 * sqrt_t) + rate_cc * value
    rho_unit = -t * value
    return _scaled(
        delta, gamma, theta_annual, vega_unit, rho_unit, _BLACK76_DELTA_REF, _BLACK76_RHO
    )


def bsm_greeks(
    contract_type: ContractType,
    spot: float,
    strike: float,
    t: float,
    rate_cc: float,
    sigma: float,
    dividend_yield: float,
) -> Greeks:
    """Analytical generalized BSM Greeks with explicit continuous yield ``q`` (required)."""
    require_option_type(contract_type)
    validate_inputs(
        underlying=spot,
        strike=strike,
        time_to_expiry=t,
        rate_cc=rate_cc,
        sigma=sigma,
        dividend_yield=dividend_yield,
    )
    singular = _singular(t, sigma, _BSM_DELTA_REF, _BSM_RHO)
    if singular is not None:
        return singular
    q = dividend_yield
    sqrt_t = math.sqrt(t)
    exp_q = math.exp(-q * t)
    disc_k = strike * math.exp(-rate_cc * t)
    d1, d2 = bsm_d1_d2(spot, strike, t, rate_cc, q, sigma)
    pdf_d1 = norm_pdf(d1)
    decay = -spot * exp_q * pdf_d1 * sigma / (2.0 * sqrt_t)
    if contract_type == ContractType.CE:
        delta = exp_q * norm_cdf(d1)
        theta_annual = decay - rate_cc * disc_k * norm_cdf(d2) + q * spot * exp_q * norm_cdf(d1)
        rho_unit = t * disc_k * norm_cdf(d2)
    else:
        delta = -exp_q * norm_cdf(-d1)
        theta_annual = decay + rate_cc * disc_k * norm_cdf(-d2) - q * spot * exp_q * norm_cdf(-d1)
        rho_unit = -t * disc_k * norm_cdf(-d2)
    gamma = exp_q * pdf_d1 / (spot * sigma * sqrt_t)
    vega_unit = spot * exp_q * pdf_d1 * sqrt_t
    return _scaled(delta, gamma, theta_annual, vega_unit, rho_unit, _BSM_DELTA_REF, _BSM_RHO)


def model_greeks(
    model: PricingModel,
    contract_type: ContractType,
    underlying: float,
    strike: float,
    t: float,
    rate_cc: float,
    sigma: float,
    dividend_yield: float | None = None,
) -> Greeks:
    """Dispatch to Black-76 or BSM Greeks."""
    if model == PricingModel.BLACK76:
        if dividend_yield not in (None, 0.0):
            raise QuantInputError("dividend_yield is not applicable to Black-76 (carry is in F)")
        return black76_greeks(contract_type, underlying, strike, t, rate_cc, sigma)
    return bsm_greeks(
        contract_type, underlying, strike, t, rate_cc, sigma, require_bsm_carry(dividend_yield)
    )
