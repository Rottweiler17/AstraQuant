"""Sprint 3B.5 read-only quantitative analytics API (``/api/v1/quant``).

Every route is GET (pure computation or point-in-time reads; nothing is written). Handlers only
validate requests, load point-in-time data through ``services.quant.facade`` and call the
approved Slice 3B.1-3B.4 engines; they implement no mathematics themselves.

Error contract:
- malformed / unsupported request -> HTTP 422 ``{"error", "message", "status": "INVALID_INPUT",
  "details"}`` (``QuantRequestError`` and request-validation errors on this router);
- missing data, rate, entitlement or capability -> HTTP 422 ``CapabilityError`` envelope
  (``"status": "UNAVAILABLE"``);
- an engine result with status ``INVALID_INPUT`` / ``INSUFFICIENT_SAMPLE`` / ``UNAVAILABLE`` /
  ``UNSUPPORTED_ASSUMPTION`` / ``DEGRADED`` / ``VALID`` is returned with HTTP 200 and the status
  preserved verbatim; values are never substituted.
"""

import math
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from backend.app.core.exceptions import QuantRequestError
from backend.app.db.session import get_db
from backend.app.domain.analytics import (
    AutocorrelationResult,
    DistributionSummary,
    HurstEstimate,
    ReturnType,
    StationarityTestResult,
    VarianceRatioResult,
    VolatilityEstimate,
)
from backend.app.domain.enums import ContractType
from backend.app.domain.quant import (
    ImpliedVolResult,
    OptionValuation,
    PriceSource,
    PricingModel,
    RatePolicy,
    RateProvenance,
    is_blank_or_sentinel,
)
from backend.app.domain.risk import (
    BacktestResult,
    HorizonMethod,
    MarketInput,
    MCValuationResult,
    OptionPosition,
    Position,
    ProbabilityMeasure,
    RiskMethod,
    SimulationSummary,
    UnderlyingKind,
    UnderlyingPosition,
    VaRESResult,
)
from backend.app.services.quant import monte_carlo, risk_metrics, statistics, volatility
from backend.app.services.quant.facade import (
    FACADE_VERSION,
    BarWindow,
    load_bar_window,
    resolve_rate,
    rolling_historical_backtest,
)
from backend.app.services.quant.iv_solver import implied_volatility
from backend.app.services.quant.pricing import (
    contract_days_from_year_fraction,
    year_fraction_act365f,
)
from backend.app.services.quant.valuation import value_option

router = APIRouter(prefix="/quant", tags=["quant"])

# ----------------------------------------------------------------------- resource limits
MAX_LOOKBACK_BARS = 5_000
MAX_OPTION_LEGS = 10
MAX_PATH_STEPS = 10_000_000  # n_paths * n_steps per Monte Carlo request
MAX_REPRICINGS = 500_000  # scenarios * option legs per VaR request (full revaluation)
MAX_BACKTEST_FORECASTS = 500
MAX_BACKTEST_WINDOW = 1_000
MAX_HURST_BOOTSTRAP = 1_000
DAILY_TIMEFRAME = "1d"
DAILY_DEFAULT_MAX_GAP = timedelta(days=5)

GREEK_CONVENTIONS: dict[str, str] = {
    "theta_daily": "INR change for +1 calendar day closer to expiry (theta_annual / 365)",
    "theta_annual": "dV/dt per year (ACT/365F)",
    "vega_1pct": "INR change for +0.01 absolute volatility",
    "vega_unit": "INR change for +1.00 absolute volatility",
    "rho_1pct": "INR change for +100 bp in the continuous rate",
    "rho_unit": "INR change for +1.00 in the continuous rate",
    "implied_vol_units": "decimal annualized (0.185 = 18.5 %)",
}
RISK_CONVENTIONS: dict[str, str] = {
    "pnl": "PnL = V(t0 + horizon_calendar, S_h) - V(t0, S_0), INR",
    "loss": "L = -PnL (positive = loss)",
    "var": "VaR_a = a-quantile of L (numpy linear interpolation for empirical methods)",
    "es": "ES_a = E[L | L >= VaR_a]",
    "measure": "P (real world). Q-measure scenarios are never used for VaR/ES.",
    "not_a_limit": "VaR/ES are model estimates under stated assumptions, not loss limits.",
}


# ------------------------------------------------------------------------- views
class _View(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DataWindowView(_View):
    """Point-in-time data window and its provenance (every bar is at or before as_of_utc)."""

    canonical_symbol: str
    asset_class: str
    underlying_kind: UnderlyingKind | None
    timeframe: str
    source_id: UUID
    provider_name: str
    is_synthetic: bool
    entitlement_id: UUID
    permitted_use: str
    as_of_utc: datetime
    n_bars: int
    first_bar_ts_utc: datetime
    last_bar_ts_utc: datetime
    quality_flagged_bars: int
    source_reference: str
    facade_version: str = FACADE_VERSION


class RateResolveResponse(_View):
    status: Literal["VALID", "DEGRADED"]
    warnings: list[str]
    rate_provenance: RateProvenance


class PriceAndGreeksResponse(_View):
    contract_days: int
    underlying: float
    strike: float
    pricing_ts_utc: datetime
    expiry_ts_utc: datetime
    greek_conventions: dict[str, str]
    valuation: OptionValuation


class ImpliedVolatilityResponse(_View):
    contract_days: int
    quote_ts_utc: datetime
    quote_age_seconds: float
    quote_is_stale: bool
    result: ImpliedVolResult


class HistoricalVolatilityResponse(_View):
    data: DataWindowView
    periods_per_year: float
    time_basis: str
    close_to_close: VolatilityEstimate | None
    parkinson: VolatilityEstimate | None


class StatisticsResponse(_View):
    data: DataWindowView
    return_type: ReturnType
    n_returns: int
    caveat: Literal["DESCRIPTIVE_FEATURE_NOT_SIGNAL"] = "DESCRIPTIVE_FEATURE_NOT_SIGNAL"
    distribution: DistributionSummary
    autocorrelation: AutocorrelationResult
    stationarity: StationarityTestResult
    stationarity_series: Literal["LOG_RETURNS"] = "LOG_RETURNS"
    hurst_dfa: HurstEstimate
    hurst_rs: HurstEstimate
    variance_ratio: VarianceRatioResult


class MonteCarloResponse(_View):
    measure: ProbabilityMeasure
    measure_note: str
    summary: SimulationSummary
    rate_provenance: RateProvenance | None
    valuation: MCValuationResult | None


class VaRESResponse(_View):
    data: DataWindowView
    conventions: dict[str, str]
    result: VaRESResult
    simulation: SimulationSummary | None
    option_rates: dict[str, RateProvenance]


class BacktestResponse(_View):
    data: DataWindowView
    method: Literal["ROLLING_HISTORICAL_SINGLE_PERIOD"] = "ROLLING_HISTORICAL_SINGLE_PERIOD"
    quantity: float
    estimation_window: int
    n_forecasts_attempted: int
    n_forecasts_used: int
    forecast_statuses: dict[str, int]
    first_forecast_ts_utc: datetime | None
    last_forecast_ts_utc: datetime | None
    conventions: dict[str, str]
    result: BacktestResult


# ----------------------------------------------------------------------- helpers
def _aware(name: str, ts: datetime) -> datetime:
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise QuantRequestError(f"{name} must be timezone-aware (e.g. ...Z or +05:30)")
    return ts.astimezone(UTC)


def _utc_now() -> datetime:
    """Server UTC clock (module-level so tests can inject a fixed instant)."""
    return datetime.now(UTC)


def _not_after(name: str, ts: datetime, cutoff_name: str, cutoff: datetime) -> None:
    if ts > cutoff:
        raise QuantRequestError(
            f"FUTURE_DATED_INPUT: {name}={ts.isoformat()} is after "
            f"{cutoff_name}={cutoff.isoformat()}",
            code="FUTURE_DATED_INPUT",
        )


def _point_in_time(name: str, ts: datetime) -> tuple[datetime, datetime]:
    """R13: aware -> UTC, and not later than server UTC time (equality allowed).

    Returns ``(ts_utc, now_utc)``. Shared by every valuation / as-of timestamp on this router.
    """
    ts_utc = _aware(name, ts)
    now = _utc_now()
    _not_after(name, ts_utc, "server time", now)
    return ts_utc, now


def _real_source(name: str, value: str | None) -> str:
    if value is None or is_blank_or_sentinel(value):
        raise QuantRequestError(f"{name} must be a real, non-sentinel source reference")
    return value.strip()


def _time_basis(
    timeframe: str, periods_per_year: float | None, time_basis: str | None
) -> tuple[float, str]:
    if periods_per_year is None and time_basis is None and timeframe == DAILY_TIMEFRAME:
        return volatility.TRADING_DAYS_PER_YEAR, "TRADING_252"
    if periods_per_year is None or time_basis is None:
        raise QuantRequestError(
            f"timeframe '{timeframe}' requires explicit periods_per_year and time_basis "
            "(defaults exist only for daily bars)"
        )
    return periods_per_year, time_basis


def _max_gap(timeframe: str, max_gap_hours: float | None) -> timedelta:
    if max_gap_hours is not None:
        return timedelta(hours=max_gap_hours)
    if timeframe == DAILY_TIMEFRAME:
        return DAILY_DEFAULT_MAX_GAP
    raise QuantRequestError(
        f"timeframe '{timeframe}' requires an explicit max_gap_hours (default only for daily bars)"
    )


def _window_view(w: BarWindow) -> DataWindowView:
    return DataWindowView(
        canonical_symbol=w.canonical_symbol,
        asset_class=w.asset_class,
        underlying_kind=w.underlying_kind,
        timeframe=w.timeframe,
        source_id=w.source_id,
        provider_name=w.provider_name,
        is_synthetic=w.is_synthetic,
        entitlement_id=w.entitlement_id,
        permitted_use=w.permitted_use,
        as_of_utc=w.as_of_utc,
        n_bars=len(w.bars),
        first_bar_ts_utc=w.bars[0].ts_utc,
        last_bar_ts_utc=w.bars[-1].ts_utc,
        quality_flagged_bars=w.quality_flagged_bars,
        source_reference=w.source_reference,
    )


def _load(
    db: Session,
    *,
    canonical_symbol: str,
    timeframe: str,
    source_id: UUID,
    as_of_utc: datetime,
    lookback_bars: int,
) -> BarWindow:
    as_of, now = _point_in_time("as_of_utc", as_of_utc)
    return load_bar_window(
        db,
        canonical_symbol=canonical_symbol,
        timeframe=timeframe,
        source_id=source_id,
        as_of_utc=as_of,
        lookback_bars=lookback_bars,
        display_date=now.date(),
    )


def _rate(
    db: Session,
    *,
    policy: RatePolicy,
    pricing_ts_utc: datetime,
    contract_days: int,
    explicit_rate_cc: float | None,
    explicit_reference: str | None,
    allow_override: bool,
) -> RateProvenance:
    return resolve_rate(
        db,
        policy=policy,
        pricing_ts_utc=pricing_ts_utc,
        contract_days=contract_days,
        explicit_rate_cc=explicit_rate_cc,
        explicit_reference=explicit_reference,
        allow_unverified_research_override=allow_override,
    )


def _confidence(value: float) -> float:
    if value not in risk_metrics.SUPPORTED_CONFIDENCE:
        raise QuantRequestError(
            f"confidence must be one of {risk_metrics.SUPPORTED_CONFIDENCE} (got {value})"
        )
    return value


def _contract_days(pricing: datetime, expiry: datetime) -> int:
    return contract_days_from_year_fraction(year_fraction_act365f(pricing, expiry))


def _parse_leg(i: int, raw: str) -> tuple[ContractType, float, datetime, float, float]:
    """``CE|PE,strike,expiry_iso,quantity,implied_vol`` (comma separated, no spaces needed)."""
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 5:
        raise QuantRequestError(
            f"option_leg[{i}] must be 'CE|PE,strike,expiry_ts_utc,quantity,implied_vol'"
        )
    ct_raw, strike_raw, expiry_raw, qty_raw, iv_raw = parts
    if ct_raw.upper() not in ("CE", "PE"):
        raise QuantRequestError(f"option_leg[{i}] contract type must be CE or PE")
    try:
        strike, qty, iv = float(strike_raw), float(qty_raw), float(iv_raw)
        expiry = datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise QuantRequestError(f"option_leg[{i}] has an unparseable field") from exc
    if not all(math.isfinite(v) for v in (strike, qty, iv)) or strike <= 0 or iv <= 0:
        raise QuantRequestError(f"option_leg[{i}] needs finite strike > 0 and implied_vol > 0")
    if qty == 0:
        raise QuantRequestError(f"option_leg[{i}] quantity must be non-zero")
    return ContractType(ct_raw.upper()), strike, _aware(f"option_leg[{i}] expiry", expiry), qty, iv


def _option_positions(
    db: Session,
    *,
    legs: list[str],
    kind: UnderlyingKind,
    as_of: datetime,
    iv_observed_ts_utc: datetime | None,
    iv_source_reference: str | None,
    dividend_yield: float | None,
    rate_policy: RatePolicy | None,
    explicit_rate_cc: float | None,
    explicit_reference: str | None,
    allow_override: bool,
) -> tuple[list[OptionPosition], dict[str, RateProvenance]]:
    if not legs:
        return [], {}
    if len(legs) > MAX_OPTION_LEGS:
        raise QuantRequestError(f"at most {MAX_OPTION_LEGS} option legs per request")
    if iv_observed_ts_utc is None or rate_policy is None:
        raise QuantRequestError("option legs require iv_observed_ts_utc and rate_policy")
    iv_ts = _aware("iv_observed_ts_utc", iv_observed_ts_utc)
    iv_src = _real_source("iv_source_reference", iv_source_reference)
    model = PricingModel.BLACK76 if kind == UnderlyingKind.FUTURES else PricingModel.BSM
    positions: list[OptionPosition] = []
    rates: dict[str, RateProvenance] = {}
    for i, raw in enumerate(legs):
        ct, strike, expiry, qty, iv = _parse_leg(i, raw)
        pid = f"leg{i + 1}_{ct.value}_{strike:g}"
        positions.append(
            OptionPosition(
                position_id=pid,
                contract_type=ct,
                strike=strike,
                expiry_ts_utc=expiry,
                quantity=qty,
                model=model,
                implied_vol=MarketInput(value=iv, observed_ts_utc=iv_ts, source_reference=iv_src),
                dividend_yield=dividend_yield if model == PricingModel.BSM else None,
            )
        )
        rates[pid] = _rate(
            db,
            policy=rate_policy,
            pricing_ts_utc=as_of,
            contract_days=_contract_days(as_of, expiry),
            explicit_rate_cc=explicit_rate_cc,
            explicit_reference=explicit_reference,
            allow_override=allow_override,
        )
    return positions, rates


# Shared query parameter annotations ------------------------------------------------------
Finite = Annotated[float, Query(allow_inf_nan=False)]
OptFinite = Annotated[float | None, Query(allow_inf_nan=False)]
Symbol = Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")]
Timeframe = Annotated[str, Query(min_length=1, max_length=8, pattern=r"^[0-9]+[smhdw]$")]
Ref = Annotated[str | None, Query(max_length=256)]
Confidence = Annotated[float, Query(allow_inf_nan=False, description="0.95 or 0.99")]


# --------------------------------------------------------------------------- routes
@router.get("/rates/resolve", response_model=RateResolveResponse)
def resolve_rate_route(
    db: Annotated[Session, Depends(get_db)],
    rate_policy: Annotated[RatePolicy, Query()],
    pricing_ts_utc: Annotated[datetime, Query()],
    contract_days: Annotated[int, Query(ge=0, le=3_650)],
    explicit_rate_cc: OptFinite = None,
    explicit_reference: Ref = None,
    allow_unverified_research_override: bool = False,
) -> RateResolveResponse:
    """Resolve a point-in-time discount rate under an explicit policy (no default benchmark)."""
    prov = _rate(
        db,
        policy=rate_policy,
        pricing_ts_utc=_point_in_time("pricing_ts_utc", pricing_ts_utc)[0],
        contract_days=contract_days,
        explicit_rate_cc=explicit_rate_cc,
        explicit_reference=explicit_reference,
        allow_override=allow_unverified_research_override,
    )
    warnings = [w.value for w in prov.quality_warnings()]
    return RateResolveResponse(
        status="DEGRADED" if warnings else "VALID", warnings=warnings, rate_provenance=prov
    )


@router.get("/options/price-and-greeks", response_model=PriceAndGreeksResponse)
def price_and_greeks(
    db: Annotated[Session, Depends(get_db)],
    model: Annotated[PricingModel, Query()],
    contract_type: Annotated[Literal["CE", "PE"], Query()],
    underlying: Annotated[float, Query(gt=0, allow_inf_nan=False)],
    strike: Annotated[float, Query(gt=0, allow_inf_nan=False)],
    pricing_ts_utc: Annotated[datetime, Query()],
    expiry_ts_utc: Annotated[datetime, Query()],
    volatility_: Annotated[float, Query(alias="volatility", gt=0, le=10, allow_inf_nan=False)],
    rate_policy: Annotated[RatePolicy, Query()],
    dividend_yield: OptFinite = None,
    explicit_rate_cc: OptFinite = None,
    explicit_reference: Ref = None,
    allow_unverified_research_override: bool = False,
) -> PriceAndGreeksResponse:
    """European Black-76 / BSM price and standardized Greeks via ``valuation.value_option``."""
    pricing, _ = _point_in_time("pricing_ts_utc", pricing_ts_utc)
    expiry = _aware("expiry_ts_utc", expiry_ts_utc)
    if model == PricingModel.BSM and dividend_yield is None:
        raise QuantRequestError("BSM requires an explicit dividend_yield (0.0 allowed)")
    if model == PricingModel.BLACK76 and dividend_yield not in (None, 0.0):
        raise QuantRequestError("dividend_yield is not applicable to BLACK76 (carry is in F)")
    days = _contract_days(pricing, expiry)
    rate = _rate(
        db,
        policy=rate_policy,
        pricing_ts_utc=pricing,
        contract_days=days,
        explicit_rate_cc=explicit_rate_cc,
        explicit_reference=explicit_reference,
        allow_override=allow_unverified_research_override,
    )
    valuation = value_option(
        model,
        ContractType(contract_type),
        underlying=underlying,
        strike=strike,
        pricing_ts_utc=pricing,
        expiry_ts_utc=expiry,
        volatility=volatility_,
        rate=rate,
        dividend_yield=dividend_yield,
    )
    return PriceAndGreeksResponse(
        contract_days=days,
        underlying=underlying,
        strike=strike,
        pricing_ts_utc=pricing,
        expiry_ts_utc=expiry,
        greek_conventions=GREEK_CONVENTIONS,
        valuation=valuation,
    )


@router.get("/options/implied-volatility", response_model=ImpliedVolatilityResponse)
def implied_volatility_route(
    db: Annotated[Session, Depends(get_db)],
    model: Annotated[PricingModel, Query()],
    contract_type: Annotated[Literal["CE", "PE"], Query()],
    underlying: Annotated[float, Query(gt=0, allow_inf_nan=False)],
    strike: Annotated[float, Query(gt=0, allow_inf_nan=False)],
    pricing_ts_utc: Annotated[datetime, Query()],
    expiry_ts_utc: Annotated[datetime, Query()],
    quote_ts_utc: Annotated[datetime, Query()],
    price_source: Annotated[PriceSource, Query()],
    rate_policy: Annotated[RatePolicy, Query()],
    market_price: OptFinite = None,
    bid: OptFinite = None,
    ask: OptFinite = None,
    ltp: OptFinite = None,
    max_quote_age_seconds: Annotated[int, Query(ge=0, le=86_400)] = 300,
    dividend_yield: OptFinite = None,
    explicit_rate_cc: OptFinite = None,
    explicit_reference: Ref = None,
    allow_unverified_research_override: bool = False,
) -> ImpliedVolatilityResponse:
    """Bracketed Brent implied volatility via ``iv_solver.implied_volatility``."""
    pricing, _ = _point_in_time("pricing_ts_utc", pricing_ts_utc)
    expiry = _aware("expiry_ts_utc", expiry_ts_utc)
    quote_ts = _aware("quote_ts_utc", quote_ts_utc)
    _not_after("quote_ts_utc", quote_ts, "pricing_ts_utc", pricing)
    age = (pricing - quote_ts).total_seconds()
    days = _contract_days(pricing, expiry)
    rate = _rate(
        db,
        policy=rate_policy,
        pricing_ts_utc=pricing,
        contract_days=days,
        explicit_rate_cc=explicit_rate_cc,
        explicit_reference=explicit_reference,
        allow_override=allow_unverified_research_override,
    )
    result = implied_volatility(
        model,
        ContractType(contract_type),
        underlying=underlying,
        strike=strike,
        time_to_expiry_years=year_fraction_act365f(pricing, expiry),
        rate_cc=rate.rate_cc,
        market_price=market_price,
        price_source=price_source,
        bid=bid,
        ask=ask,
        ltp=ltp,
        quote_is_stale=age > max_quote_age_seconds,
        dividend_yield=dividend_yield,
        rate_provenance=rate,
    )
    return ImpliedVolatilityResponse(
        contract_days=days,
        quote_ts_utc=quote_ts,
        quote_age_seconds=age,
        quote_is_stale=age > max_quote_age_seconds,
        result=result,
    )


@router.get("/volatility/historical", response_model=HistoricalVolatilityResponse)
def historical_volatility(
    db: Annotated[Session, Depends(get_db)],
    canonical_symbol: Symbol,
    source_id: Annotated[UUID, Query()],
    as_of_utc: Annotated[datetime, Query()],
    timeframe: Timeframe = DAILY_TIMEFRAME,
    lookback_bars: Annotated[int, Query(ge=2, le=MAX_LOOKBACK_BARS)] = 252,
    periods_per_year: Annotated[float | None, Query(gt=0, allow_inf_nan=False)] = None,
    time_basis: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    max_gap_hours: Annotated[float | None, Query(ge=0, allow_inf_nan=False)] = None,
    min_returns: Annotated[int, Query(ge=2, le=MAX_LOOKBACK_BARS)] = volatility.MIN_RETURNS,
) -> HistoricalVolatilityResponse:
    """Close-to-close and Parkinson volatility over committed bars at or before ``as_of_utc``."""
    ppy, basis = _time_basis(timeframe, periods_per_year, time_basis)
    gap = _max_gap(timeframe, max_gap_hours)
    w = _load(
        db,
        canonical_symbol=canonical_symbol,
        timeframe=timeframe,
        source_id=source_id,
        as_of_utc=as_of_utc,
        lookback_bars=lookback_bars,
    )
    cc = volatility.close_to_close_volatility(
        w.closes(),
        periods_per_year=ppy,
        time_basis=basis,
        max_gap=gap,
        as_of_utc=w.as_of_utc,
        min_returns=min_returns,
    )
    pk = volatility.parkinson_volatility(
        w.ohlc(),
        periods_per_year=ppy,
        time_basis=basis,
        max_gap=gap,
        as_of_utc=w.as_of_utc,
        min_bars=min_returns,
    )
    return HistoricalVolatilityResponse(
        data=_window_view(w),
        periods_per_year=ppy,
        time_basis=basis,
        close_to_close=cc,
        parkinson=pk,
    )


@router.get("/statistics/series", response_model=StatisticsResponse)
def statistics_series(
    db: Annotated[Session, Depends(get_db)],
    canonical_symbol: Symbol,
    source_id: Annotated[UUID, Query()],
    as_of_utc: Annotated[datetime, Query()],
    timeframe: Timeframe = DAILY_TIMEFRAME,
    lookback_bars: Annotated[int, Query(ge=2, le=MAX_LOOKBACK_BARS)] = 1_000,
    hurst_bootstrap_samples: Annotated[int, Query(ge=0, le=MAX_HURST_BOOTSTRAP)] = 0,
    seed: Annotated[int, Query(ge=0, le=2**32 - 1)] = 0,
    variance_ratio_q: Annotated[int, Query(ge=2, le=64)] = 5,
) -> StatisticsResponse:
    """Moments, Ljung-Box, ADF/KPSS, DFA & R/S Hurst and variance ratio on bar log returns."""
    if 0 < hurst_bootstrap_samples < statistics.MIN_BOOTSTRAP_REPLICATES:
        raise QuantRequestError(
            f"hurst_bootstrap_samples must be 0 or >= {statistics.MIN_BOOTSTRAP_REPLICATES}"
        )
    w = _load(
        db,
        canonical_symbol=canonical_symbol,
        timeframe=timeframe,
        source_id=source_id,
        as_of_utc=as_of_utc,
        lookback_bars=lookback_bars,
    )
    r = w.log_returns()
    return StatisticsResponse(
        data=_window_view(w),
        return_type=ReturnType.LOG,
        n_returns=len(r),
        distribution=statistics.describe_returns(r, return_type=ReturnType.LOG),
        autocorrelation=statistics.autocorrelation(r),
        stationarity=statistics.stationarity_tests(r),
        hurst_dfa=statistics.hurst_exponent(
            r, method="DFA", n_boot=hurst_bootstrap_samples, seed=seed
        ),
        hurst_rs=statistics.hurst_exponent(
            r, method="RS", n_boot=hurst_bootstrap_samples, seed=seed
        ),
        variance_ratio=statistics.variance_ratio(r, q=variance_ratio_q),
    )


@router.get("/monte-carlo/simulate", response_model=MonteCarloResponse)
def monte_carlo_simulate(
    db: Annotated[Session, Depends(get_db)],
    measure: Annotated[ProbabilityMeasure, Query()],
    underlying_kind: Annotated[UnderlyingKind, Query()],
    s0: Annotated[float, Query(gt=0, allow_inf_nan=False)],
    s0_observed_ts_utc: Annotated[datetime, Query()],
    s0_source_reference: Annotated[str, Query(min_length=1, max_length=256)],
    sigma: Annotated[float, Query(ge=0, le=10, allow_inf_nan=False)],
    sigma_observed_ts_utc: Annotated[datetime, Query()],
    sigma_source_reference: Annotated[str, Query(min_length=1, max_length=256)],
    horizon_years: Annotated[float, Query(gt=0, le=10, allow_inf_nan=False)],
    as_of_utc: Annotated[datetime, Query()],
    seed: Annotated[int, Query(ge=0, le=2**63 - 1)],
    time_basis: Annotated[str, Query(min_length=1, max_length=32)] = "ACT/365F",
    n_paths: Annotated[int, Query(ge=2, le=monte_carlo.MAX_PATHS)] = monte_carlo.DEFAULT_N_PATHS,
    n_steps: Annotated[int, Query(ge=1, le=monte_carlo.MAX_STEPS)] = 1,
    antithetic: bool = False,
    real_world_drift: OptFinite = None,
    drift_source: Ref = None,
    carry_yield: OptFinite = None,
    rate_policy: Annotated[RatePolicy | None, Query()] = None,
    explicit_rate_cc: OptFinite = None,
    explicit_reference: Ref = None,
    allow_unverified_research_override: bool = False,
    option_contract_type: Annotated[Literal["CE", "PE"] | None, Query()] = None,
    option_strike: Annotated[float | None, Query(gt=0, allow_inf_nan=False)] = None,
) -> MonteCarloResponse:
    """Seeded GBM scenarios under an explicit measure (P: risk; Q: valuation only)."""
    if n_paths * n_steps > MAX_PATH_STEPS:
        raise QuantRequestError(
            f"n_paths * n_steps = {n_paths * n_steps} exceeds the {MAX_PATH_STEPS} limit",
            code="RESOURCE_LIMIT_EXCEEDED",
        )
    as_of, _ = _point_in_time("as_of_utc", as_of_utc)
    rate: RateProvenance | None = None
    if measure == ProbabilityMeasure.Q:
        if rate_policy is None:
            raise QuantRequestError("Q-measure simulation requires rate_policy (no default rate)")
        rate = _rate(
            db,
            policy=rate_policy,
            pricing_ts_utc=as_of,
            contract_days=contract_days_from_year_fraction(horizon_years),
            explicit_rate_cc=explicit_rate_cc,
            explicit_reference=explicit_reference,
            allow_override=allow_unverified_research_override,
        )
    elif rate_policy is not None:
        raise QuantRequestError(
            "P-measure simulation takes real_world_drift + drift_source; rate_policy must be "
            "omitted (a risk-free rate is never a real-world drift)",
            code="UNSUPPORTED_ASSUMPTION",
        )
    if (option_contract_type is None) != (option_strike is None):
        raise QuantRequestError("option_contract_type and option_strike go together")
    out = monte_carlo.simulate_gbm(
        measure=measure,
        underlying_kind=underlying_kind,
        s0=MarketInput(
            value=s0,
            observed_ts_utc=_aware("s0_observed_ts_utc", s0_observed_ts_utc),
            source_reference=s0_source_reference,
        ),
        sigma=MarketInput(
            value=sigma,
            observed_ts_utc=_aware("sigma_observed_ts_utc", sigma_observed_ts_utc),
            source_reference=sigma_source_reference,
        ),
        horizon_years=horizon_years,
        time_basis=time_basis,
        as_of_utc=as_of,
        seed=seed,
        n_paths=n_paths,
        n_steps=n_steps,
        real_world_drift=real_world_drift,
        drift_source=drift_source,
        rate=rate,
        carry_yield=carry_yield,
        antithetic=antithetic,
        store_paths=False,
    )
    valuation = None
    if option_contract_type is not None and option_strike is not None:
        valuation = monte_carlo.risk_neutral_european_value(
            out, ContractType(option_contract_type), option_strike
        )
    note = (
        "Q (risk-neutral): drift from the rate provenance; for valuation only, not a forecast."
        if measure == ProbabilityMeasure.Q
        else "P (real-world): drift is the caller's stated assumption; scenarios, not a forecast."
    )
    return MonteCarloResponse(
        measure=measure,
        measure_note=note,
        summary=out.summary,
        rate_provenance=rate,
        valuation=valuation,
    )


@router.get("/risk/var-es", response_model=VaRESResponse)
def var_es(
    db: Annotated[Session, Depends(get_db)],
    canonical_symbol: Symbol,
    source_id: Annotated[UUID, Query()],
    as_of_utc: Annotated[datetime, Query()],
    method: Annotated[RiskMethod, Query()],
    confidence: Confidence,
    horizon_calendar_hours: Annotated[float, Query(gt=0, le=24 * 366, allow_inf_nan=False)],
    timeframe: Timeframe = DAILY_TIMEFRAME,
    lookback_bars: Annotated[int, Query(ge=2, le=MAX_LOOKBACK_BARS)] = 501,
    underlying_quantity: Finite = 0.0,
    option_leg: Annotated[list[str] | None, Query(max_length=MAX_OPTION_LEGS + 1)] = None,
    iv_observed_ts_utc: Annotated[datetime | None, Query()] = None,
    iv_source_reference: Ref = None,
    dividend_yield: OptFinite = None,
    rate_policy: Annotated[RatePolicy | None, Query()] = None,
    explicit_rate_cc: OptFinite = None,
    explicit_reference: Ref = None,
    allow_unverified_research_override: bool = False,
    horizon_method: Annotated[HorizonMethod, Query()] = HorizonMethod.SINGLE_PERIOD,
    horizon_periods: Annotated[int, Query(ge=1, le=250)] = 1,
    max_gap_hours: Annotated[float | None, Query(ge=0, allow_inf_nan=False)] = None,
    min_observations: Annotated[int, Query(ge=30, le=MAX_LOOKBACK_BARS)] = 250,
    seed: Annotated[int | None, Query(ge=0, le=2**63 - 1)] = None,
    n_paths: Annotated[int, Query(ge=2, le=monte_carlo.MAX_PATHS)] = monte_carlo.DEFAULT_N_PATHS,
    n_steps: Annotated[int, Query(ge=1, le=monte_carlo.MAX_STEPS)] = 1,
    horizon_years: Annotated[float | None, Query(gt=0, le=10, allow_inf_nan=False)] = None,
    time_basis: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    real_world_drift: OptFinite = None,
    drift_source: Ref = None,
    sigma: Annotated[float | None, Query(ge=0, le=10, allow_inf_nan=False)] = None,
    sigma_observed_ts_utc: Annotated[datetime | None, Query()] = None,
    sigma_source_reference: Ref = None,
) -> VaRESResponse:
    """VaR/ES (P measure) of a linear position plus optional fully repriced option legs."""
    confidence = _confidence(confidence)
    w = _load(
        db,
        canonical_symbol=canonical_symbol,
        timeframe=timeframe,
        source_id=source_id,
        as_of_utc=as_of_utc,
        lookback_bars=lookback_bars,
    )
    if w.underlying_kind is None:
        raise QuantRequestError(
            f"asset_class '{w.asset_class}' is not a supported VaR underlying "
            "(FUTURE, INDEX, EQUITY)",
            code="UNSUPPORTED_UNDERLYING",
        )
    legs, rates = _option_positions(
        db,
        legs=option_leg or [],
        kind=w.underlying_kind,
        as_of=w.as_of_utc,
        iv_observed_ts_utc=iv_observed_ts_utc,
        iv_source_reference=iv_source_reference,
        dividend_yield=dividend_yield,
        rate_policy=rate_policy,
        explicit_rate_cc=explicit_rate_cc,
        explicit_reference=explicit_reference,
        allow_override=allow_unverified_research_override,
    )
    positions: list[Position] = list(legs)
    if underlying_quantity != 0.0:
        positions.insert(
            0, UnderlyingPosition(position_id="underlying", quantity=underlying_quantity)
        )
    if not positions:
        raise QuantRequestError("supply a non-zero underlying_quantity and/or option_leg values")
    horizon = timedelta(hours=horizon_calendar_hours)
    simulation: SimulationSummary | None = None
    if method == RiskMethod.MONTE_CARLO_GBM:
        if (
            seed is None
            or horizon_years is None
            or time_basis is None
            or sigma is None
            or sigma_observed_ts_utc is None
        ):
            raise QuantRequestError(
                "MONTE_CARLO_GBM requires seed, horizon_years, time_basis, sigma and "
                "sigma_observed_ts_utc (no default volatility)"
            )
        if n_paths * n_steps > MAX_PATH_STEPS or n_paths * len(legs) > MAX_REPRICINGS:
            raise QuantRequestError(
                "Monte Carlo request exceeds path-step or repricing limits",
                code="RESOURCE_LIMIT_EXCEEDED",
            )
        out = monte_carlo.simulate_gbm(
            measure=ProbabilityMeasure.P,
            underlying_kind=w.underlying_kind,
            s0=w.last_close_input(),
            sigma=MarketInput(
                value=sigma,
                observed_ts_utc=_aware("sigma_observed_ts_utc", sigma_observed_ts_utc),
                source_reference=_real_source("sigma_source_reference", sigma_source_reference),
            ),
            horizon_years=horizon_years,
            time_basis=time_basis,
            as_of_utc=w.as_of_utc,
            seed=seed,
            n_paths=n_paths,
            n_steps=n_steps,
            real_world_drift=real_world_drift,
            drift_source=drift_source,
        )
        simulation = out.summary
        result = risk_metrics.monte_carlo_var_es(
            out,
            positions=positions,
            as_of_utc=w.as_of_utc,
            confidence=confidence,
            horizon_calendar=horizon,
            option_rates=rates,
        )
    else:
        returns = w.simple_returns()
        if len(returns) * len(legs) > MAX_REPRICINGS:
            raise QuantRequestError(
                "historical repricing count exceeds the limit", code="RESOURCE_LIMIT_EXCEEDED"
            )
        gap = _max_gap(timeframe, max_gap_hours)
        if method == RiskMethod.HISTORICAL:
            result = risk_metrics.historical_var_es(
                returns,
                positions=positions,
                underlying=w.last_close_input(),
                underlying_kind=w.underlying_kind,
                as_of_utc=w.as_of_utc,
                confidence=confidence,
                horizon_method=horizon_method,
                horizon_periods=horizon_periods,
                horizon_calendar=horizon,
                option_rates=rates,
                min_observations=min_observations,
                max_gap=gap,
            )
        else:
            result = risk_metrics.parametric_var_es(
                returns,
                positions=positions,
                underlying=w.last_close_input(),
                underlying_kind=w.underlying_kind,
                as_of_utc=w.as_of_utc,
                confidence=confidence,
                distribution=method,
                horizon_method=horizon_method,
                horizon_periods=horizon_periods,
                horizon_calendar=horizon,
                min_observations=min_observations,
                max_gap=gap,
            )
    return VaRESResponse(
        data=_window_view(w),
        conventions=RISK_CONVENTIONS,
        result=result,
        simulation=simulation,
        option_rates=rates,
    )


@router.get("/risk/backtest", response_model=BacktestResponse)
def risk_backtest(
    db: Annotated[Session, Depends(get_db)],
    canonical_symbol: Symbol,
    source_id: Annotated[UUID, Query()],
    as_of_utc: Annotated[datetime, Query()],
    confidence: Confidence,
    horizon_calendar_hours: Annotated[float, Query(gt=0, le=24 * 31, allow_inf_nan=False)],
    timeframe: Timeframe = DAILY_TIMEFRAME,
    underlying_quantity: Finite = 1.0,
    estimation_window: Annotated[int, Query(ge=30, le=MAX_BACKTEST_WINDOW)] = 250,
    max_forecasts: Annotated[int, Query(ge=1, le=MAX_BACKTEST_FORECASTS)] = 250,
    max_gap_hours: Annotated[float | None, Query(ge=0, allow_inf_nan=False)] = None,
) -> BacktestResponse:
    """Rolling one-period historical VaR forecasts (strictly prior data) + Kupiec/Christoffersen."""
    confidence = _confidence(confidence)
    if underlying_quantity == 0.0:
        raise QuantRequestError("underlying_quantity must be non-zero")
    gap = _max_gap(timeframe, max_gap_hours)
    w = _load(
        db,
        canonical_symbol=canonical_symbol,
        timeframe=timeframe,
        source_id=source_id,
        as_of_utc=as_of_utc,
        lookback_bars=estimation_window + max_forecasts + 1,
    )
    if w.underlying_kind is None:
        raise QuantRequestError(
            f"asset_class '{w.asset_class}' is not a supported VaR underlying",
            code="UNSUPPORTED_UNDERLYING",
        )
    bt = rolling_historical_backtest(
        w,
        quantity=underlying_quantity,
        confidence=confidence,
        estimation_window=estimation_window,
        max_forecasts=max_forecasts,
        horizon_calendar=timedelta(hours=horizon_calendar_hours),
        max_gap=gap,
        min_observations=min(estimation_window, risk_metrics.RECOMMENDED_OBSERVATIONS),
    )
    return BacktestResponse(
        data=_window_view(w),
        quantity=underlying_quantity,
        estimation_window=estimation_window,
        n_forecasts_attempted=bt.n_forecasts_attempted,
        n_forecasts_used=bt.n_forecasts_used,
        forecast_statuses=bt.forecast_statuses,
        first_forecast_ts_utc=bt.first_forecast_ts_utc,
        last_forecast_ts_utc=bt.last_forecast_ts_utc,
        conventions={
            "exception": "-realized_pnl > var_forecast",
            "forecast": "historical VaR from the estimation_window returns ending at the "
            "forecast bar (as_of = forecast bar); realized PnL is the next bar's change",
            **RISK_CONVENTIONS,
        },
        result=bt.result,
    )
