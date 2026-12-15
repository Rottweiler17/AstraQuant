"""Point-in-time, entitlement-gated discount-rate selection (ADR-006, Sprint 3B.1).

Rules enforced here:
- No silent substitution: the caller picks one ``RatePolicy``; a missing RBI T-Bill never falls back
  to FBIL MIBOR (or vice versa), and nothing falls back to a hard-coded constant.
- No lookahead: only observations with ``publication_ts_utc <= pricing_ts_utc`` are eligible.
- FBIL hard gate: FBIL O/N MIBOR requires an APPROVED, active entitlement *and* a recorded
  executed license ``agreement_reference`` (review condition R5).
- Staleness: observations older than ``max_staleness_days`` fail closed (``UNAVAILABLE``).
- Verification (review R1, 2026-12-15): only VERIFIED observations are eligible by default.
  UNVERIFIED observations are usable only through the separately named, default-off
  ``allow_unverified_research_override``; the resulting provenance is UNVERIFIED and downstream
  valuations are DEGRADED, never VALID.
- Term matching (review R2): benchmark-specific. The 91-day T-Bill is term-matched within +/-7 days
  of 91 (one weekly auction cycle). Overnight MIBOR is term-matched only for a 1-day contract;
  every multi-day maturity priced off O/N MIBOR is an explicit term proxy.
"""

import math
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import MacroRateObservationModel
from backend.app.domain.capabilities import ProviderEntitlement
from backend.app.domain.enums import VerificationStatus
from backend.app.domain.quant import (
    BENCHMARK_TENOR_DAYS,
    MacroRateObservation,
    RateBenchmarkId,
    RatePolicy,
    RateProvenance,
    is_benchmark_term_matched,
    is_blank_or_sentinel,
)

_IST_OFFSET = timedelta(hours=5, minutes=30)
_POLICY_BENCHMARK: dict[RatePolicy, RateBenchmarkId] = {
    RatePolicy.RBI_TBILL_91D_LATEST_PUBLISHED: RateBenchmarkId.RBI_TBILL_91D,
    RatePolicy.FBIL_ON_MIBOR_LATEST_PUBLISHED: RateBenchmarkId.FBIL_ON_MIBOR,
}
_EXPLICIT_RATE_ABS_LIMIT = 1.0


def simple_yield_to_continuous(raw_yield_pct: Decimal, tenor_days: int) -> float:
    """Convert an ACT/365 simple money-market yield (percent) to a continuous rate.

    ``r_cc = (365 / d) * ln(1 + y * d / 365)`` with ``y`` in decimal (review note R7).
    """
    if tenor_days <= 0:
        raise ValueError("tenor_days must be positive")
    y = float(raw_yield_pct) / 100.0
    growth = y * tenor_days / 365.0
    if growth <= -1.0:
        raise ValueError("simple yield implies non-positive growth factor")
    return (365.0 / tenor_days) * math.log1p(growth)


def _require_utc(ts: datetime, name: str) -> datetime:
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise CapabilityError(f"{name} must be timezone-aware UTC", code="INVALID_INPUT")
    return ts.astimezone(UTC)


def _ist_date(ts_utc: datetime) -> date:
    return (ts_utc + _IST_OFFSET).date()


def require_fbil_license(entitlement: ProviderEntitlement | None, as_of: date) -> None:
    """Fail closed unless an executed FBIL Benchmarks License is registered and active."""
    if entitlement is None:
        raise CapabilityError(
            "FBIL O/N MIBOR use requires an executed FBIL Benchmarks License Agreement",
            code="ENTITLEMENT_REQUIRED",
            feature=RateBenchmarkId.FBIL_ON_MIBOR.value,
        )
    entitlement.require_active_approved(as_of)
    if is_blank_or_sentinel(entitlement.agreement_reference):
        raise CapabilityError(
            "FBIL entitlement is APPROVED but has no executed license agreement_reference",
            code="ENTITLEMENT_REQUIRED",
            feature=RateBenchmarkId.FBIL_ON_MIBOR.value,
        )


class RateSelectionService:
    """Resolve an auditable continuous discount rate for a pricing instant."""

    def __init__(self, *, max_staleness_days: int = 14) -> None:
        if max_staleness_days <= 0:
            raise ValueError("max_staleness_days must be positive")
        self.max_staleness_days = max_staleness_days

    def select(
        self,
        policy: RatePolicy,
        *,
        pricing_ts_utc: datetime,
        contract_days: int,
        observations: Sequence[MacroRateObservation] = (),
        entitlement: ProviderEntitlement | None = None,
        explicit_rate_cc: float | None = None,
        explicit_reference: str | None = None,
        allow_unverified_research_override: bool = False,
    ) -> RateProvenance:
        """Return ``RateProvenance`` or raise ``CapabilityError`` (HTTP 422) — never a default."""
        pricing_ts = _require_utc(pricing_ts_utc, "pricing_ts_utc")
        if contract_days < 0:
            raise CapabilityError("contract_days cannot be negative", code="INVALID_INPUT")

        if policy == RatePolicy.USER_EXPLICIT_CONSTANT:
            return self._explicit(explicit_rate_cc, explicit_reference, contract_days)

        benchmark = _POLICY_BENCHMARK[policy]
        as_of = _ist_date(pricing_ts)
        if benchmark == RateBenchmarkId.FBIL_ON_MIBOR:
            require_fbil_license(entitlement, as_of)
        elif entitlement is None:
            raise CapabilityError(
                f"{benchmark.value} use requires an APPROVED provider entitlement",
                code="ENTITLEMENT_REQUIRED",
                feature=benchmark.value,
            )

        published = [
            obs
            for obs in observations
            if obs.benchmark_id == benchmark
            and obs.publication_ts_utc <= pricing_ts
            and obs.effective_date <= as_of
        ]
        eligible = (
            published
            if allow_unverified_research_override
            else [o for o in published if o.verification_status == VerificationStatus.VERIFIED]
        )
        if published and not eligible:
            raise CapabilityError(
                f"Only UNVERIFIED {benchmark.value} observations are published at or before "
                f"{pricing_ts.isoformat()}; VERIFIED provenance is required",
                code="RATE_BENCHMARK_UNVERIFIED",
                feature=benchmark.value,
                details={"unverified_count": len(published)},
            )
        if not eligible:
            raise CapabilityError(
                f"No published {benchmark.value} observation at or before {pricing_ts.isoformat()}",
                code="RATE_BENCHMARK_UNAVAILABLE",
                feature=benchmark.value,
            )
        latest = max(eligible, key=lambda o: (o.publication_ts_utc, o.observation_date))
        age_days = (as_of - latest.observation_date).days
        if age_days > self.max_staleness_days:
            raise CapabilityError(
                f"Latest {benchmark.value} observation is {age_days} days old "
                f"(max {self.max_staleness_days})",
                code="RATE_BENCHMARK_STALE",
                feature=benchmark.value,
                details={"observation_date": latest.observation_date.isoformat()},
            )

        assert entitlement is not None  # guaranteed by the gates above
        entitlement.require_active_approved(as_of, source_id=latest.source_id)

        tenor = BENCHMARK_TENOR_DAYS[benchmark]
        mismatch = abs(contract_days - tenor)
        term_matched = is_benchmark_term_matched(benchmark, contract_days)
        override_used = latest.verification_status != VerificationStatus.VERIFIED
        return RateProvenance(
            benchmark_id=benchmark,
            policy=policy,
            rate_cc=simple_yield_to_continuous(latest.raw_yield_pct, latest.tenor_days),
            raw_yield_pct=latest.raw_yield_pct,
            compounding="CONTINUOUS",
            observation_date=latest.observation_date,
            effective_date=latest.effective_date,
            publication_ts_utc=latest.publication_ts_utc,
            methodology_version=latest.methodology_version,
            is_fallback_repeat=latest.is_fallback_repeat,
            is_term_matched=term_matched,
            is_term_proxy=not term_matched,
            tenor_mismatch_days=mismatch,
            is_synthetic_or_manual=False,
            is_research_override=override_used,
            verification_status=latest.verification_status,
            source_reference=latest.source_reference,
            contract_days=contract_days,
        )

    @staticmethod
    def _explicit(
        rate_cc: float | None, reference: str | None, contract_days: int
    ) -> RateProvenance:
        if (
            rate_cc is None
            or not math.isfinite(rate_cc)
            or abs(rate_cc) >= _EXPLICIT_RATE_ABS_LIMIT
        ):
            raise CapabilityError(
                "USER_EXPLICIT_CONSTANT requires a finite explicit_rate_cc with |r| < 1.0",
                code="INVALID_INPUT",
                feature=RateBenchmarkId.USER_EXPLICIT_CONSTANT.value,
            )
        return RateProvenance(
            benchmark_id=RateBenchmarkId.USER_EXPLICIT_CONSTANT,
            policy=RatePolicy.USER_EXPLICIT_CONSTANT,
            rate_cc=rate_cc,
            raw_yield_pct=None,
            observation_date=None,
            effective_date=None,
            publication_ts_utc=None,
            methodology_version=None,
            is_term_matched=False,
            is_term_proxy=False,
            tenor_mismatch_days=None,
            is_synthetic_or_manual=True,
            verification_status=VerificationStatus.UNVERIFIED,
            source_reference=(reference or "").strip() or "USER_EXPLICIT_CONSTANT",
            contract_days=contract_days,
        )


def record_macro_rate(
    session: Session, observation: MacroRateObservation, entitlement: ProviderEntitlement
) -> MacroRateObservationModel:
    """Persist a published benchmark observation after storage-entitlement checks.

    Idempotent on ``(benchmark_id, observation_date, methodology_version)``; a conflicting
    retry with different values fails closed instead of overwriting history.
    """
    as_of = observation.publication_ts_utc.date()
    if observation.benchmark_id == RateBenchmarkId.FBIL_ON_MIBOR:
        require_fbil_license(entitlement, as_of)
    entitlement.require_storage_allowed(as_of, source_id=observation.source_id)

    rate_cc = Decimal(
        repr(simple_yield_to_continuous(observation.raw_yield_pct, observation.tenor_days))
    ).quantize(Decimal("1e-12"))
    publication_utc = observation.publication_ts_utc.astimezone(UTC)
    existing = session.scalars(
        select(MacroRateObservationModel).where(
            MacroRateObservationModel.benchmark_id == observation.benchmark_id.value,
            MacroRateObservationModel.observation_date == observation.observation_date,
            MacroRateObservationModel.methodology_version == observation.methodology_version,
        )
    ).one_or_none()
    if existing is not None:
        stored_pub = existing.publication_ts_utc
        if stored_pub.tzinfo is None:  # SQLite drops tzinfo; values are stored as UTC
            stored_pub = stored_pub.replace(tzinfo=UTC)
        stored: dict[str, object] = {
            "source_id": existing.source_id,
            "benchmark_id": existing.benchmark_id,
            "raw_yield_pct": Decimal(existing.raw_yield_pct),
            "rate_cc": Decimal(existing.rate_cc),
            "tenor_days": existing.tenor_days,
            "observation_date": existing.observation_date,
            "effective_date": existing.effective_date,
            "publication_ts_utc": stored_pub.astimezone(UTC),
            "methodology_version": existing.methodology_version,
            "is_fallback_repeat": bool(existing.is_fallback_repeat),
            "source_reference": existing.source_reference,
            "verification_status": existing.verification_status,
        }
        incoming: dict[str, object] = {
            "source_id": observation.source_id,
            "benchmark_id": observation.benchmark_id.value,
            "raw_yield_pct": observation.raw_yield_pct,
            "rate_cc": rate_cc,
            "tenor_days": observation.tenor_days,
            "observation_date": observation.observation_date,
            "effective_date": observation.effective_date,
            "publication_ts_utc": publication_utc,
            "methodology_version": observation.methodology_version,
            "is_fallback_repeat": observation.is_fallback_repeat,
            "source_reference": observation.source_reference,
            "verification_status": observation.verification_status.value,
        }
        conflicts = sorted(k for k in incoming if incoming[k] != stored[k])
        if conflicts:
            raise CapabilityError(
                "Conflicting macro_rates retry for an immutable benchmark observation",
                code="IMMUTABLE_RATE_CONFLICT",
                details={
                    "observation_date": observation.observation_date.isoformat(),
                    "conflicting_fields": conflicts,
                },
            )
        return existing

    row = MacroRateObservationModel(
        source_id=observation.source_id,
        benchmark_id=observation.benchmark_id.value,
        raw_yield_pct=observation.raw_yield_pct,
        rate_cc=rate_cc,
        tenor_days=observation.tenor_days,
        observation_date=observation.observation_date,
        effective_date=observation.effective_date,
        publication_ts_utc=publication_utc,
        methodology_version=observation.methodology_version,
        is_fallback_repeat=observation.is_fallback_repeat,
        source_reference=observation.source_reference,
        verification_status=observation.verification_status.value,
    )
    session.add(row)
    session.flush()
    return row


def load_published_rates(
    session: Session, benchmark_id: RateBenchmarkId, published_at_or_before: datetime
) -> list[MacroRateObservation]:
    """Load point-in-time observations published at or before the given UTC instant."""
    cutoff = _require_utc(published_at_or_before, "published_at_or_before")
    rows = session.scalars(
        select(MacroRateObservationModel)
        .where(MacroRateObservationModel.benchmark_id == benchmark_id.value)
        .order_by(MacroRateObservationModel.publication_ts_utc)
    ).all()
    result: list[MacroRateObservation] = []
    for row in rows:
        published = row.publication_ts_utc
        if published.tzinfo is None:  # SQLite drops tzinfo; values are stored as UTC
            published = published.replace(tzinfo=UTC)
        if published > cutoff:  # compared in Python: SQLite cannot compare tz-aware values
            continue
        result.append(
            MacroRateObservation(
                source_id=row.source_id,
                benchmark_id=RateBenchmarkId(row.benchmark_id),
                raw_yield_pct=Decimal(row.raw_yield_pct),
                tenor_days=row.tenor_days,
                observation_date=row.observation_date,
                effective_date=row.effective_date,
                publication_ts_utc=published,
                methodology_version=row.methodology_version,
                is_fallback_repeat=row.is_fallback_repeat,
                source_reference=row.source_reference,
                verification_status=VerificationStatus(row.verification_status),
            )
        )
    return result
