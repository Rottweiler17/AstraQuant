"""Sprint 3B quantitative core: rates, pricing, Greeks, implied volatility.

Pure math modules (``pricing``, ``greeks``, ``iv_solver``) never import FastAPI or SQLAlchemy.
"""

from backend.app.services.quant.greeks import black76_greeks, bsm_greeks, model_greeks
from backend.app.services.quant.iv_solver import implied_volatility, no_arbitrage_bounds
from backend.app.services.quant.pricing import (
    QuantInputError,
    black76_price,
    bsm_price,
    model_price,
    year_fraction_act365f,
)
from backend.app.services.quant.rates import (
    RateSelectionService,
    load_published_rates,
    record_macro_rate,
    simple_yield_to_continuous,
)
from backend.app.services.quant.valuation import value_option

__all__ = [
    "QuantInputError",
    "RateSelectionService",
    "black76_greeks",
    "black76_price",
    "bsm_greeks",
    "bsm_price",
    "implied_volatility",
    "load_published_rates",
    "model_greeks",
    "model_price",
    "no_arbitrage_bounds",
    "record_macro_rate",
    "simple_yield_to_continuous",
    "value_option",
    "year_fraction_act365f",
]
