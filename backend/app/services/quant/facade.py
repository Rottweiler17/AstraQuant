"""Sprint 3B.5 quant facade: point-in-time data access and orchestration for the read-only API.

This module performs NO new quantitative mathematics. It:
- loads committed OHLCV bars for one (instrument, timeframe, source) strictly at or before
  ``as_of_utc`` (SQL filter + Python re-check), after the source display-entitlement gate;
- resolves a ``RateProvenance`` through the approved ``RateSelectionService`` using only
  published ``macro_rates`` rows and the rate source's registered entitlement (no defaults);
- shapes data for the approved estimators (closes, OHLC bars, period returns);
- orchestrates a rolling point-in-time historical-VaR backtest from the approved
  ``historical_var_es`` and ``backtest_var`` functions.

Errors that make a request unserviceable raise ``CapabilityError`` (HTTP 422 in the API).
"""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError, QuantRequestError
from backend.app.db.models import (
    DataSourceModel,
    InstrumentModel,
    OhlcvBarModel,
    ProviderEntitlementModel,
)
from backend.app.domain.analytics import OHLCBar, PriceObservation
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import EntitlementApprovalStatus
from backend.app.domain.quant import (
    RateBenchmarkId,
    RatePolicy,
    RateProvenance,
    is_blank_or_sentinel,
)
from backend.app.domain.risk import (
    BacktestObservation,
    BacktestResult,
    HorizonMethod,
    MarketInput,
    ReturnObservation,
    RiskStatus,
    UnderlyingKind,
    UnderlyingPosition,
)
from backend.app.services.capability_gates import require_source_display_entitlement
from backend.app.services.quant.rates import RateSelectionService, load_published_rates
from backend.app.services.quant.risk_metrics import backtest_var, historical_var_es

FACADE_VERSION = "S3B5_FACADE_V1"
_POLICY_BENCHMARK: dict[RatePolicy, RateBenchmarkId] = {
    RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED: RateBenchmarkId.RBI_TBILL_91D,
    RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED: RateBenchmarkId.FBIL_ON_MIBOR,
}
_KIND_BY_ASSET_CLASS: dict[str, UnderlyingKind] = {
    "FUTURE": UnderlyingKind.FUTURES,
    "INDEX": UnderlyingKind.SPOT,
    "EQUITY": UnderlyingKind.SPOT,
}


def _utc(ts: datetime) -> datetime:
    """SQLite returns naive datetimes for TIMESTAMPTZ columns; values are stored as UTC."""
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


@dataclass(frozen=True)
class BarRecord:
    ts_utc: datetime
    open: float
    high: float
    low: float
    close: float
    quality_flags: int


@dataclass(frozen=True)
class BarWindow:
    """Committed bars for one instrument/timeframe/source, all at or before ``as_of_utc``."""

    canonical_symbol: str
    asset_class: str
    underlying_kind: UnderlyingKind | None
    timeframe: str
    source_id: UUID
    provider_name: str
    is_synthetic: bool
    as_of_utc: datetime
    bars: tuple[BarRecord, ...]
    entitlement_id: UUID
    permitted_use: str

    @property
    def source_reference(self) -> str:
        return f"ohlcv_bars:{self.provider_name}:{self.source_id}:{self.timeframe}"

    @property
    def quality_flagged_bars(self) -> int:
        return sum(1 for b in self.bars if b.quality_flags != 0)

    def closes(self) -> list[PriceObservation]:
        return [PriceObservation(ts_utc=b.ts_utc, close=b.close) for b in self.bars]

    def ohlc(self) -> list[OHLCBar]:
        return [
            OHLCBar(ts_utc=b.ts_utc, open=b.open, high=b.high, low=b.low, close=b.close)
            for b in self.bars
        ]

    def log_returns(self) -> list[float]:
        """Period log returns ``ln(C_t / C_{t-1})`` between consecutive committed bars."""
        return [
            math.log(cur.close / prev.close)
            for prev, cur in zip(self.bars[:-1], self.bars[1:], strict=True)
        ]

    def simple_returns(self) -> list[ReturnObservation]:
        """Period simple returns ``C_t / C_{t-1} - 1`` stamped at the later bar."""
        return [
            ReturnObservation(ts_utc=cur.ts_utc, simple_return=cur.close / prev.close - 1.0)
            for prev, cur in zip(self.bars[:-1], self.bars[1:], strict=True)
        ]

    def last_close_input(self) -> MarketInput:
        last = self.bars[-1]
        return MarketInput(
            value=last.close, observed_ts_utc=last.ts_utc, source_reference=self.source_reference
        )


def load_bar_window(
    db: Session,
    *,
    canonical_symbol: str,
    timeframe: str,
    source_id: UUID,
    as_of_utc: datetime,
    lookback_bars: int,
    display_date: date,
) -> BarWindow:
    """Load the last ``lookback_bars`` committed bars with ``ts <= as_of_utc`` (point-in-time)."""
    if as_of_utc.tzinfo is None or as_of_utc.utcoffset() is None:
        raise QuantRequestError("as_of_utc must be timezone-aware")
    as_of = as_of_utc.astimezone(UTC)
    instrument = db.execute(
        select(InstrumentModel).where(InstrumentModel.canonical_symbol == canonical_symbol)
    ).scalar_one_or_none()
    if instrument is None:
        raise CapabilityError(
            f"Instrument '{canonical_symbol}' is not registered in the Instrument Master",
            code="INSTRUMENT_NOT_FOUND",
        )
    source = db.get(DataSourceModel, source_id)
    if source is None:
        raise CapabilityError(
            f"DataSource '{source_id}' does not exist", code="DATA_SOURCE_NOT_FOUND"
        )
    entitlement = require_source_display_entitlement(db, source_id, display_date)

    cutoff = as_of.replace(tzinfo=None) if db.get_bind().dialect.name == "sqlite" else as_of
    rows = (
        db.execute(
            select(OhlcvBarModel)
            .where(
                OhlcvBarModel.instrument_id == instrument.instrument_id,
                OhlcvBarModel.timeframe == timeframe,
                OhlcvBarModel.source_id == source_id,
                OhlcvBarModel.ts_exchange_utc <= cutoff,
            )
            .order_by(OhlcvBarModel.ts_exchange_utc.desc())
            .limit(lookback_bars)
        )
        .scalars()
        .all()
    )
    bars = tuple(
        BarRecord(
            ts_utc=_utc(r.ts_exchange_utc),
            open=float(r.open),
            high=float(r.high),
            low=float(r.low),
            close=float(r.close),
            quality_flags=int(r.quality_flags),
        )
        for r in reversed(rows)
    )
    future = [b.ts_utc for b in bars if b.ts_utc > as_of]
    if future:  # defence in depth: the SQL filter must already have excluded these
        raise QuantRequestError(
            f"FUTURE_DATED_OBSERVATION: {len(future)} bar(s) after as_of_utc",
            code="FUTURE_DATED_INPUT",
        )
    bad = [
        b.ts_utc
        for b in bars
        if not all(math.isfinite(v) and v > 0 for v in (b.open, b.high, b.low, b.close))
    ]
    if bad:  # never repair or drop bad observations silently
        raise CapabilityError(
            f"{len(bad)} bar(s) with non-finite or non-positive prices in the window "
            f"(first at {bad[0].isoformat()})",
            code="DATA_QUALITY_REJECTED",
        )
    if not bars:
        raise CapabilityError(
            f"No committed {timeframe} bars for '{canonical_symbol}' from source '{source_id}' "
            f"at or before {as_of.isoformat()}",
            code="DATA_UNAVAILABLE",
            details={"canonical_symbol": canonical_symbol, "timeframe": timeframe},
        )
    return BarWindow(
        canonical_symbol=instrument.canonical_symbol,
        asset_class=instrument.asset_class,
        underlying_kind=_KIND_BY_ASSET_CLASS.get(instrument.asset_class),
        timeframe=timeframe,
        source_id=source_id,
        provider_name=source.provider_name,
        is_synthetic=bool(source.is_synthetic),
        as_of_utc=as_of,
        bars=bars,
        entitlement_id=entitlement.entitlement_id,
        permitted_use=entitlement.permitted_use,
    )


def _entitlement_for_source(db: Session, source_id: UUID) -> ProviderEntitlement | None:
    row = db.execute(
        select(ProviderEntitlementModel).where(ProviderEntitlementModel.source_id == source_id)
    ).scalar_one_or_none()
    if row is None:
        return None
    return ProviderEntitlement(
        entitlement_id=row.entitlement_id,
        source_id=row.source_id,
        data_product=row.data_product,
        permitted_use=row.permitted_use,
        permitted_storage=row.permitted_storage,
        permitted_display=row.permitted_display,
        permitted_simulation=row.permitted_simulation,
        redistribution_allowed=row.redistribution_allowed,
        retention_limit_days=row.retention_limit_days,
        agreement_reference=row.agreement_reference,
        approval_status=EntitlementApprovalStatus(row.approval_status),
        effective_from=row.effective_from,
        effective_to=row.effective_to,
    )


def resolve_rate(
    db: Session,
    *,
    policy: RatePolicy,
    pricing_ts_utc: datetime,
    contract_days: int,
    explicit_rate_cc: float | None = None,
    explicit_reference: str | None = None,
    allow_unverified_research_override: bool = False,
) -> RateProvenance:
    """Resolve a rate via the approved ``RateSelectionService``; never substitutes a default."""
    service = RateSelectionService()
    if policy == RatePolicy.USER_EXPLICIT_CONSTANT:
        if is_blank_or_sentinel(explicit_reference):
            # API-level provenance rule: an analyst constant must say where it came from; the
            # approved service would otherwise label it with the generic policy name.
            raise QuantRequestError(
                "USER_EXPLICIT_CONSTANT requires a real, non-sentinel explicit_reference"
            )
        return service.select(
            policy,
            pricing_ts_utc=pricing_ts_utc,
            contract_days=contract_days,
            explicit_rate_cc=explicit_rate_cc,
            explicit_reference=explicit_reference,
        )
    if explicit_rate_cc is not None or explicit_reference is not None:
        raise QuantRequestError(
            f"explicit_rate_cc/explicit_reference are only valid with USER_EXPLICIT_CONSTANT "
            f"(policy {policy.value} resolves a published benchmark)",
        )
    observations = load_published_rates(db, _POLICY_BENCHMARK[policy], pricing_ts_utc)
    if not observations:
        raise CapabilityError(
            f"No {_POLICY_BENCHMARK[policy].value} observation published at or before "
            f"{pricing_ts_utc.isoformat()}; no rate is substituted",
            code="RATE_BENCHMARK_UNAVAILABLE",
            feature=_POLICY_BENCHMARK[policy].value,
        )
    sources = {o.source_id for o in observations}
    if len(sources) > 1:
        raise CapabilityError(
            f"{len(sources)} distinct sources publish {policy.value}; ambiguous provenance",
            code="RATE_SOURCE_AMBIGUOUS",
        )
    entitlement = _entitlement_for_source(db, next(iter(sources))) if sources else None
    return service.select(
        policy,
        pricing_ts_utc=pricing_ts_utc,
        contract_days=contract_days,
        observations=observations,
        entitlement=entitlement,
        allow_unverified_research_override=allow_unverified_research_override,
    )


@dataclass(frozen=True)
class RollingBacktest:
    result: BacktestResult
    n_forecasts_attempted: int
    n_forecasts_used: int
    forecast_statuses: dict[str, int]
    first_forecast_ts_utc: datetime | None
    last_forecast_ts_utc: datetime | None


def rolling_historical_backtest(
    window: BarWindow,
    *,
    quantity: float,
    confidence: float,
    estimation_window: int,
    max_forecasts: int,
    horizon_calendar: timedelta,
    max_gap: timedelta,
    min_observations: int,
) -> RollingBacktest:
    """One-period-ahead historical VaR forecasts with strictly prior returns, then backtest.

    For each realization index ``k`` (return ending at bar ``k``) the forecast uses only the
    ``estimation_window`` returns ending at bar ``k-1`` with ``as_of_utc = ts[k-1]``; the realized
    PnL is ``quantity * (C_k - C_{k-1})``. Forecasts that are not VALID/DEGRADED are excluded and
    counted (never replaced).
    """
    returns = window.simple_returns()
    bars = window.bars
    position = [UnderlyingPosition(position_id="underlying", quantity=quantity)]
    observations: list[BacktestObservation] = []
    statuses: dict[str, int] = {}
    start = max(estimation_window, len(returns) - max_forecasts)
    attempted = 0
    for k in range(start, len(returns)):
        attempted += 1
        history = returns[k - estimation_window : k]
        forecast_bar = bars[k]  # return index k ends at bar k+1; history ends at bar k
        forecast = historical_var_es(
            history,
            positions=position,
            underlying=MarketInput(
                value=forecast_bar.close,
                observed_ts_utc=forecast_bar.ts_utc,
                source_reference=window.source_reference,
            ),
            underlying_kind=window.underlying_kind or UnderlyingKind.SPOT,
            as_of_utc=forecast_bar.ts_utc,
            confidence=confidence,
            horizon_method=HorizonMethod.SINGLE_PERIOD,
            horizon_periods=1,
            horizon_calendar=horizon_calendar,
            min_observations=min_observations,
            max_gap=max_gap,
        )
        statuses[forecast.status.value] = statuses.get(forecast.status.value, 0) + 1
        if forecast.status not in (RiskStatus.VALID, RiskStatus.DEGRADED):
            continue
        assert forecast.var_loss is not None
        realized_bar = bars[k + 1]
        observations.append(
            BacktestObservation(
                forecast_ts_utc=forecast_bar.ts_utc,
                realized_ts_utc=realized_bar.ts_utc,
                var_forecast=forecast.var_loss,
                realized_pnl=quantity * (realized_bar.close - forecast_bar.close),
            )
        )
    result = backtest_var(observations, confidence=confidence, as_of_utc=window.as_of_utc)
    return RollingBacktest(
        result=result,
        n_forecasts_attempted=attempted,
        n_forecasts_used=len(observations),
        forecast_statuses=statuses,
        first_forecast_ts_utc=observations[0].forecast_ts_utc if observations else None,
        last_forecast_ts_utc=observations[-1].forecast_ts_utc if observations else None,
    )
