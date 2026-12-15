"""Sprint 3B quantitative-core domain contracts (rates, pricing, Greeks, implied volatility).

All contracts are frozen Pydantic v2 models. Pure math engines in ``services/quant`` operate on
plain floats and return these typed results; they never import FastAPI or SQLAlchemy.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.domain.enums import ContractType, VerificationStatus

CALCULATION_VERSION = "S3B_CORE_V1"

_SENTINELS = frozenset({"", "UNKNOWN", "N/A", "NONE"})

# FBIL Press Release 7/2025-26: trading window 09:00-12:00 IST and publication at 12:45 IST
# effective 2025-08-04; before that, 09:00-10:00 IST window and publication at 10:45 IST.
FBIL_METHODOLOGY_CHANGE_DATE = date(2025, 8, 4)
FBIL_METHODOLOGY_PRE = "FBIL_MIBOR_PRE_20250804_1H"
FBIL_METHODOLOGY_POST = "FBIL_MIBOR_20250804_3H"
_IST_OFFSET = timedelta(hours=5, minutes=30)
_FBIL_PUBLICATION_IST_PRE = time(10, 45)
_FBIL_PUBLICATION_IST_POST = time(12, 45)


def is_blank_or_sentinel(value: str | None) -> bool:
    """Return True for None, blank, or placeholder provenance strings."""
    return value is None or value.strip().upper() in _SENTINELS


def fbil_earliest_publication_utc(observation_date: date) -> datetime:
    """Earliest legitimate FBIL O/N MIBOR publication instant (UTC) for an observation date."""
    ist_time = (
        _FBIL_PUBLICATION_IST_POST
        if observation_date >= FBIL_METHODOLOGY_CHANGE_DATE
        else _FBIL_PUBLICATION_IST_PRE
    )
    return datetime.combine(observation_date, ist_time, tzinfo=UTC) - _IST_OFFSET


def fbil_expected_methodology(observation_date: date) -> str:
    """FBIL O/N MIBOR methodology version in force on an observation date."""
    if observation_date >= FBIL_METHODOLOGY_CHANGE_DATE:
        return FBIL_METHODOLOGY_POST
    return FBIL_METHODOLOGY_PRE


class RateBenchmarkId(StrEnum):
    """Discount-rate benchmark identities (ADR-006)."""

    RBI_TBILL_91D = "RBI_TBILL_91D"
    FBIL_ON_MIBOR = "FBIL_ON_MIBOR"
    USER_EXPLICIT_CONSTANT = "USER_EXPLICIT_CONSTANT"
    UNAVAILABLE = "UNAVAILABLE"


BENCHMARK_TENOR_DAYS: dict[RateBenchmarkId, int] = {
    RateBenchmarkId.RBI_TBILL_91D: 91,
    RateBenchmarkId.FBIL_ON_MIBOR: 1,
}

# Benchmark-specific maturity-suitability tolerance (review IR2). The 91-day T-Bill is auctioned
# weekly, so +/-7 days of 91 is one auction cycle of the same tenor. O/N MIBOR is a 1-day rate and
# is maturity-matched only for a 1-day contract. No curve interpolation is ever performed.
TERM_MATCH_TOLERANCE_DAYS: dict[RateBenchmarkId, int] = {
    RateBenchmarkId.RBI_TBILL_91D: 7,
    RateBenchmarkId.FBIL_ON_MIBOR: 0,
}


def is_benchmark_term_matched(benchmark_id: RateBenchmarkId, contract_days: int) -> bool:
    """True only when the benchmark tenor is maturity-suitable for ``contract_days``."""
    tenor = BENCHMARK_TENOR_DAYS[benchmark_id]
    return abs(contract_days - tenor) <= TERM_MATCH_TOLERANCE_DAYS[benchmark_id]


class RateQualityWarning(StrEnum):
    """Explicit reasons a computed result is DEGRADED rather than VALID (reviews IR1, R6)."""

    UNVERIFIED_RATE_PROVENANCE = "UNVERIFIED_RATE_PROVENANCE"
    RESEARCH_OVERRIDE_UNVERIFIED_RATE = "RESEARCH_OVERRIDE_UNVERIFIED_RATE"
    RATE_TERM_MISMATCH = "RATE_TERM_MISMATCH"
    RATE_PROVENANCE_MISSING = "RATE_PROVENANCE_MISSING"


class RatePolicy(StrEnum):
    """Explicit, caller-selected rate policies. There is no implicit default fallback chain."""

    RBI_TBILL_91D_LATEST_PUBLISHED = "RBI_TBILL_91D_LATEST_PUBLISHED"
    FBIL_ON_MIBOR_LATEST_PUBLISHED = "FBIL_ON_MIBOR_LATEST_PUBLISHED"
    USER_EXPLICIT_CONSTANT = "USER_EXPLICIT_CONSTANT"


class PricingModel(StrEnum):
    """European option pricing models (ADR-007)."""

    BLACK76 = "BLACK76"
    BSM = "BSM"


class ExerciseStyle(StrEnum):
    """Option exercise style. Only EUROPEAN is supported."""

    EUROPEAN = "EUROPEAN"
    AMERICAN = "AMERICAN"
    BERMUDAN = "BERMUDAN"


class QuantStatus(StrEnum):
    """Explicit result status taxonomy for pricing, Greeks, and IV."""

    VALID = "VALID"
    DEGRADED = "DEGRADED"  # computed, but on UNVERIFIED inputs (e.g. research-override rate)
    INVALID_INPUT = "INVALID_INPUT"
    OUT_OF_BOUNDS = "OUT_OF_BOUNDS"
    NO_CONVERGENCE = "NO_CONVERGENCE"
    EXPIRED = "EXPIRED"
    UNAVAILABLE = "UNAVAILABLE"


class PriceSource(StrEnum):
    """Provenance of the market price fed to the IV solver."""

    BBO_MID = "BBO_MID"
    LTP_EXPLICIT = "LTP_EXPLICIT"
    EXPLICIT_PRICE = "EXPLICIT_PRICE"


class MacroRateObservation(BaseModel):
    """Point-in-time published benchmark rate observation (``macro_rates`` row)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    benchmark_id: RateBenchmarkId
    raw_yield_pct: Decimal = Field(gt=Decimal("-5"), lt=Decimal("50"))
    tenor_days: int = Field(gt=0)
    observation_date: date
    effective_date: date
    publication_ts_utc: datetime
    methodology_version: str = Field(min_length=1)
    is_fallback_repeat: bool = False
    source_reference: str
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED

    @field_validator("publication_ts_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("publication_ts_utc must be timezone-aware UTC")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _validate_provenance(self) -> "MacroRateObservation":
        if self.benchmark_id in (
            RateBenchmarkId.USER_EXPLICIT_CONSTANT,
            RateBenchmarkId.UNAVAILABLE,
        ):
            raise ValueError("macro_rates stores only published benchmarks")
        if self.tenor_days != BENCHMARK_TENOR_DAYS[self.benchmark_id]:
            raise ValueError(
                f"{self.benchmark_id.value} tenor_days must be "
                f"{BENCHMARK_TENOR_DAYS[self.benchmark_id]}"
            )
        if self.effective_date < self.observation_date:
            raise ValueError("effective_date cannot precede observation_date")
        if self.verification_status == VerificationStatus.VERIFIED and is_blank_or_sentinel(
            self.source_reference
        ):
            raise ValueError("VERIFIED rate observations require a non-sentinel source_reference")
        if self.benchmark_id == RateBenchmarkId.FBIL_ON_MIBOR:
            expected = fbil_expected_methodology(self.observation_date)
            if self.methodology_version != expected:
                raise ValueError(
                    f"FBIL observation on {self.observation_date.isoformat()} must use "
                    f"methodology_version '{expected}'"
                )
            earliest = fbil_earliest_publication_utc(self.observation_date)
            if self.publication_ts_utc < earliest:
                raise ValueError(
                    "FBIL publication_ts_utc precedes the official publication time "
                    f"({earliest.isoformat()}); rejecting lookahead-contaminated record"
                )
        return self


class RateProvenance(BaseModel):
    """Auditable provenance attached to every discounted quantitative result.

    Two independent qualities are recorded and must not be conflated:
    - *source provenance*: ``verification_status`` (VERIFIED published record or not);
    - *maturity suitability*: ``is_term_matched`` for ``contract_days`` (benchmark-specific).
    A result is VALID only when both hold; otherwise it is DEGRADED with explicit warnings.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    benchmark_id: RateBenchmarkId
    policy: RatePolicy
    rate_cc: float
    raw_yield_pct: Decimal | None
    day_count_basis: str = "ACT/365F"
    compounding: str = "CONTINUOUS"
    observation_date: date | None
    effective_date: date | None
    publication_ts_utc: datetime | None
    methodology_version: str | None
    is_fallback_repeat: bool = False
    is_term_matched: bool
    is_term_proxy: bool
    tenor_mismatch_days: int | None
    is_synthetic_or_manual: bool
    is_research_override: bool = False
    verification_status: VerificationStatus
    source_reference: str
    contract_days: int = Field(ge=0)

    @property
    def is_verified(self) -> bool:
        """True only for VERIFIED published benchmark observations."""
        return self.verification_status == VerificationStatus.VERIFIED

    @model_validator(mode="after")
    def _validate_term_flags(self) -> "RateProvenance":
        if self.benchmark_id in BENCHMARK_TENOR_DAYS:
            matched = is_benchmark_term_matched(self.benchmark_id, self.contract_days)
            mismatch = abs(self.contract_days - BENCHMARK_TENOR_DAYS[self.benchmark_id])
            if (
                self.is_term_matched != matched
                or self.is_term_proxy == matched
                or self.tenor_mismatch_days != mismatch
            ):
                raise ValueError(
                    "term flags inconsistent with benchmark tenor and contract_days; "
                    "a term proxy can never be labelled maturity-matched"
                )
        elif self.is_term_matched or self.is_term_proxy or self.tenor_mismatch_days is not None:
            raise ValueError(
                f"{self.benchmark_id.value} has no benchmark tenor and cannot be term-matched"
            )
        if self.is_research_override and self.is_verified:
            raise ValueError("is_research_override applies only to UNVERIFIED observations")
        return self

    def quality_warnings(self) -> tuple[RateQualityWarning, ...]:
        """Ordered DEGRADED reasons; empty only for VERIFIED and maturity-matched rates."""
        warnings: list[RateQualityWarning] = []
        if not self.is_verified:
            warnings.append(RateQualityWarning.UNVERIFIED_RATE_PROVENANCE)
            if self.is_research_override:
                warnings.append(RateQualityWarning.RESEARCH_OVERRIDE_UNVERIFIED_RATE)
        if not self.is_term_matched:
            # Benchmark term proxies, and USER_EXPLICIT_CONSTANT (no tenor, so maturity
            # suitability is never established).
            warnings.append(RateQualityWarning.RATE_TERM_MISMATCH)
        return tuple(warnings)


class Greeks(BaseModel):
    """Standardized, unambiguously scaled Greeks (ADR-007 §3).

    ``theta_daily`` = ``theta_annual / 365`` (INR per calendar day passing),
    ``vega_1pct`` = ``0.01 * vega_unit`` (INR per +1 vol point),
    ``rho_1pct`` = ``0.01 * rho_unit`` (INR per +100 bps).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: QuantStatus
    delta: float | None = None
    gamma: float | None = None
    theta_annual: float | None = None
    theta_daily: float | None = None
    vega_unit: float | None = None
    vega_1pct: float | None = None
    rho_unit: float | None = None
    rho_1pct: float | None = None
    delta_reference: str | None = None
    rho_convention: str | None = None
    reason: str | None = None
    warnings: tuple[RateQualityWarning, ...] = ()


class OptionValuation(BaseModel):
    """Single-contract theoretical value with Greeks and full provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: QuantStatus
    model: PricingModel
    contract_type: ContractType
    theoretical_price: float | None
    intrinsic_value: float | None
    time_to_expiry_years: float | None
    volatility: float | None
    greeks: Greeks
    rate_provenance: RateProvenance | None = None
    calculation_version: str = CALCULATION_VERSION
    reason: str | None = None
    warnings: tuple[RateQualityWarning, ...] = ()


class ImpliedVolResult(BaseModel):
    """Bracketed Brent implied-volatility solve outcome (decimal annualized σ)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: QuantStatus
    model: PricingModel
    contract_type: ContractType
    implied_vol: float | None = None
    market_price: float | None = None
    price_source: PriceSource | None = None
    iterations: int | None = None
    price_residual: float | None = None
    lower_bound: float | None = None
    upper_bound: float | None = None
    time_to_expiry_years: float | None = None
    rate_provenance: RateProvenance | None = None
    calculation_version: str = CALCULATION_VERSION
    reason: str | None = None
    warnings: tuple[RateQualityWarning, ...] = ()
