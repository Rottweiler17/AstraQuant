"""Pure deterministic European option pricing: Black-76 (primary) and BSM (secondary).

Conventions (ADR-007, SPRINT3B_MATHEMATICAL_SPECIFICATION §1-2):
- Time to expiry is ACT/365F calendar seconds: ``max(0, expiry - pricing) / (365 * 86400)``.
- Rates are continuously compounded decimals; volatility is decimal annualized σ.
- ``Φ(-x)`` is evaluated as ``ndtr(-x)`` (never ``1 - ndtr(x)``) to avoid tail cancellation.
This module imports neither FastAPI nor SQLAlchemy.
"""

import math
import sys
from datetime import UTC, datetime

from scipy.special import ndtr

from backend.app.core.exceptions import CapabilityError
from backend.app.domain.enums import ContractType
from backend.app.domain.quant import ExerciseStyle, PricingModel

SECONDS_PER_YEAR_ACT365F = 365.0 * 86400.0
SIGMA_ZERO_LIMIT = 1e-12
_SQRT_2PI = math.sqrt(2.0 * math.pi)
_DUST_FACTOR = 64.0 * sys.float_info.epsilon  # review condition R3


class QuantInputError(ValueError):
    """Pure-math domain violation, mapped to ``INVALID_INPUT`` / ``NUMERICAL_INSTABILITY``."""

    def __init__(self, message: str, *, code: str = "INVALID_INPUT") -> None:
        super().__init__(message)
        self.code = code


def norm_cdf(x: float) -> float:
    """Standard normal CDF Φ(x) via ``scipy.special.ndtr``."""
    return float(ndtr(x))


def norm_pdf(x: float) -> float:
    """Standard normal density φ(x)."""
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def year_fraction_act365f(pricing_ts_utc: datetime, expiry_ts_utc: datetime) -> float:
    """ACT/365F year fraction from exact elapsed seconds; post-expiry clamps to 0."""
    for name, ts in (("pricing_ts_utc", pricing_ts_utc), ("expiry_ts_utc", expiry_ts_utc)):
        if ts.tzinfo is None or ts.utcoffset() is None:
            raise QuantInputError(f"{name} must be timezone-aware UTC")
    seconds = (expiry_ts_utc.astimezone(UTC) - pricing_ts_utc.astimezone(UTC)).total_seconds()
    return max(0.0, seconds) / SECONDS_PER_YEAR_ACT365F


def contract_days_from_year_fraction(t_years: float) -> int:
    """Whole calendar days to expiry: ``ceil(T * 365)`` (rate provenance ``contract_days``)."""
    return max(0, math.ceil(t_years * 365.0 - 1e-9))


def require_european(exercise_style: ExerciseStyle) -> None:
    """Fail closed on non-European exercise (HTTP 422 ``UNSUPPORTED_EXERCISE_STYLE``)."""
    if exercise_style != ExerciseStyle.EUROPEAN:
        raise CapabilityError(
            f"Exercise style '{exercise_style.value}' is not supported; only EUROPEAN",
            code="UNSUPPORTED_EXERCISE_STYLE",
            feature="OPTION_PRICING",
        )


def require_option_type(contract_type: ContractType) -> None:
    if contract_type not in (ContractType.CE, ContractType.PE):
        raise QuantInputError(f"contract_type must be CE or PE, got '{contract_type.value}'")


def validate_inputs(
    *,
    underlying: float,
    strike: float,
    time_to_expiry: float,
    rate_cc: float,
    sigma: float | None = None,
    dividend_yield: float = 0.0,
) -> None:
    """Reject non-finite or out-of-domain inputs with ``INVALID_INPUT``."""
    values = {
        "underlying": underlying,
        "strike": strike,
        "time_to_expiry": time_to_expiry,
        "rate_cc": rate_cc,
        "dividend_yield": dividend_yield,
    }
    if sigma is not None:
        values["sigma"] = sigma
    for name, value in values.items():
        if not math.isfinite(value):
            raise QuantInputError(f"{name} must be finite")
    if underlying <= 0.0:
        raise QuantInputError("underlying (F or S) must be > 0")
    if strike <= 0.0:
        raise QuantInputError("strike must be > 0")
    if time_to_expiry < 0.0:
        raise QuantInputError("time_to_expiry must be >= 0")
    if sigma is not None and sigma < 0.0:
        raise QuantInputError("sigma must be >= 0")


def intrinsic_value(contract_type: ContractType, underlying: float, strike: float) -> float:
    """Undiscounted exercise payoff."""
    if contract_type == ContractType.CE:
        return max(underlying - strike, 0.0)
    return max(strike - underlying, 0.0)


def clean_price(price: float, scale: float) -> float:
    """Clamp floating-point dust below zero; raise on real negativity or non-finite output."""
    if not math.isfinite(price):
        raise QuantInputError("non-finite model price", code="NUMERICAL_INSTABILITY")
    if price < 0.0:
        if price >= -_DUST_FACTOR * scale:
            return 0.0
        raise QuantInputError(
            f"model price {price!r} is materially negative", code="NUMERICAL_INSTABILITY"
        )
    return price


def black76_d1_d2(forward: float, strike: float, t: float, sigma: float) -> tuple[float, float]:
    """Black-76 ``d1, d2`` (requires ``t > 0`` and ``sigma > 0``)."""
    vol_sqrt_t = sigma * math.sqrt(t)
    d1 = (math.log(forward / strike) + 0.5 * sigma * sigma * t) / vol_sqrt_t
    return d1, d1 - vol_sqrt_t


def bsm_d1_d2(
    spot: float, strike: float, t: float, rate_cc: float, dividend_yield: float, sigma: float
) -> tuple[float, float]:
    """BSM ``d1, d2`` with continuous yield ``q`` (requires ``t > 0`` and ``sigma > 0``)."""
    vol_sqrt_t = sigma * math.sqrt(t)
    d1 = (
        math.log(spot / strike) + (rate_cc - dividend_yield + 0.5 * sigma * sigma) * t
    ) / vol_sqrt_t
    return d1, d1 - vol_sqrt_t


def black76_price(
    contract_type: ContractType,
    forward: float,
    strike: float,
    t: float,
    rate_cc: float,
    sigma: float,
) -> float:
    """Black-76 European option price on a futures/forward level ``F``."""
    require_option_type(contract_type)
    validate_inputs(
        underlying=forward, strike=strike, time_to_expiry=t, rate_cc=rate_cc, sigma=sigma
    )
    if t == 0.0:
        return intrinsic_value(contract_type, forward, strike)
    df = math.exp(-rate_cc * t)
    if sigma < SIGMA_ZERO_LIMIT:
        return df * intrinsic_value(contract_type, forward, strike)
    d1, d2 = black76_d1_d2(forward, strike, t, sigma)
    if contract_type == ContractType.CE:
        price = df * (forward * norm_cdf(d1) - strike * norm_cdf(d2))
    else:
        price = df * (strike * norm_cdf(-d2) - forward * norm_cdf(-d1))
    return clean_price(price, df * max(forward, strike))


def bsm_price(
    contract_type: ContractType,
    spot: float,
    strike: float,
    t: float,
    rate_cc: float,
    sigma: float,
    dividend_yield: float,
) -> float:
    """Generalized BSM European option price with explicit continuous yield ``q`` (required)."""
    require_option_type(contract_type)
    validate_inputs(
        underlying=spot,
        strike=strike,
        time_to_expiry=t,
        rate_cc=rate_cc,
        sigma=sigma,
        dividend_yield=dividend_yield,
    )
    if t == 0.0:
        return intrinsic_value(contract_type, spot, strike)
    disc_s = spot * math.exp(-dividend_yield * t)
    disc_k = strike * math.exp(-rate_cc * t)
    if sigma < SIGMA_ZERO_LIMIT:
        if contract_type == ContractType.CE:
            return max(disc_s - disc_k, 0.0)
        return max(disc_k - disc_s, 0.0)
    d1, d2 = bsm_d1_d2(spot, strike, t, rate_cc, dividend_yield, sigma)
    if contract_type == ContractType.CE:
        price = disc_s * norm_cdf(d1) - disc_k * norm_cdf(d2)
    else:
        price = disc_k * norm_cdf(-d2) - disc_s * norm_cdf(-d1)
    return clean_price(price, max(disc_s, disc_k))


def model_price(
    model: PricingModel,
    contract_type: ContractType,
    underlying: float,
    strike: float,
    t: float,
    rate_cc: float,
    sigma: float,
    dividend_yield: float | None = None,
) -> float:
    """Dispatch to Black-76 or BSM.

    Black-76 rejects a non-zero ``dividend_yield`` (carry lives in F). BSM requires an explicit
    ``dividend_yield`` (``0.0`` allowed); ``None`` is rejected so a missing carry assumption is
    never silently replaced by zero (review R3).
    """
    if model == PricingModel.BLACK76:
        if dividend_yield not in (None, 0.0):
            raise QuantInputError("dividend_yield is not applicable to Black-76 (carry is in F)")
        return black76_price(contract_type, underlying, strike, t, rate_cc, sigma)
    return bsm_price(
        contract_type, underlying, strike, t, rate_cc, sigma, require_bsm_carry(dividend_yield)
    )


def require_bsm_carry(dividend_yield: float | None) -> float:
    """Return the explicit BSM carry/dividend yield or raise ``INVALID_INPUT`` when missing."""
    if dividend_yield is None:
        raise QuantInputError(
            "BSM requires an explicit dividend_yield (use 0.0 for zero carry); none supplied"
        )
    return dividend_yield
