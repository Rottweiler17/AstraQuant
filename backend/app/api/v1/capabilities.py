"""Read-only Capability Coverage API endpoint enforcing fail-closed & seq-gap visibility."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    ProviderEntitlementModel,
)
from backend.app.db.session import get_db
from backend.app.domain.capabilities import (
    DataCapabilityProfile,
    FeatureCapability,
    ProviderEntitlement,
)
from backend.app.domain.enums import (
    CapabilityTier,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
)

router = APIRouter(tags=["capabilities"])


class FeatureSupportStatusView(BaseModel):
    """Explicit support status for a single feature against a capability profile."""

    model_config = ConfigDict(frozen=True)

    feature: str
    status: Literal["AVAILABLE_OBSERVED", "AVAILABLE_INFERRED", "UNAVAILABLE"]
    reason: str | None = None


class SourceCapabilityCoverageView(BaseModel):
    """Registered source showing distinct capability verification, contractual approval & gaps."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    provider_name: str
    capability_tier: CapabilityTier
    default_granularity: str
    is_synthetic: bool
    venue: str
    segment: str
    trade_data_available: bool
    bbo_quotes_available: bool
    aggressor_side_available: bool
    aggressor_classification_mode: Literal["OBSERVED", "INFERRED", "UNAVAILABLE"]
    depth_levels: int
    snapshot_cadence_ms: int | None
    order_event_stream_available: bool
    option_chain_available: bool
    supported_option_chain_cadences_sec: list[int]
    capability_verification_status: str
    contractual_approval_status: str
    entitlement_active: bool
    permitted_storage: bool
    permitted_display: bool
    permitted_simulation: bool
    redistribution_allowed: bool
    has_unresolved_sequence_gaps: bool
    unresolved_sequence_gap_symbols: list[str]
    unresolved_sequence_gap_streams: list[dict[str, str]]
    effective_from: date
    features: list[FeatureSupportStatusView]


class CapabilityCoverageResponse(BaseModel):
    """Response payload for the Capability Coverage dashboard."""

    model_config = ConfigDict(frozen=True)

    sources: list[SourceCapabilityCoverageView]
    ts_utc: datetime


def _build_feature_matrix(profile: DataCapabilityProfile) -> list[FeatureSupportStatusView]:
    inferred_when_native_absent = {
        FeatureCapability.FOOTPRINT,
        FeatureCapability.DELTA_CVD,
        FeatureCapability.PROXY_ABSORPTION_EXHAUSTION,
    }
    matrix: list[FeatureSupportStatusView] = []
    for feature in FeatureCapability:
        supported, reason = profile.supports(feature)
        if not supported:
            matrix.append(
                FeatureSupportStatusView(
                    feature=feature.value, status="UNAVAILABLE", reason=reason
                )
            )
        elif feature == FeatureCapability.COARSE_VOLUME_PROFILE or (
            feature in inferred_when_native_absent and not profile.aggressor_side_available
        ):
            matrix.append(
                FeatureSupportStatusView(
                    feature=feature.value,
                    status="AVAILABLE_INFERRED",
                    reason=(
                        "Bar-level coarse approximation"
                        if feature == FeatureCapability.COARSE_VOLUME_PROFILE
                        else "Quote-based aggressor classification labelled INFERRED (UNKNOWN kept)"
                    ),
                )
            )
        else:
            matrix.append(
                FeatureSupportStatusView(
                    feature=feature.value,
                    status="AVAILABLE_OBSERVED",
                    reason=None,
                )
            )
    return matrix


@router.get("/data-capabilities", response_model=CapabilityCoverageResponse)
def get_data_capabilities(
    db: Annotated[Session, Depends(get_db)],
) -> CapabilityCoverageResponse:
    """Return registered sources, capability verification, contractual approval, and gaps."""
    rows = db.execute(
        select(DataSourceModel, DataCapabilityProfileModel)
        .join(
            DataCapabilityProfileModel,
            DataSourceModel.source_id == DataCapabilityProfileModel.source_id,
        )
        .order_by(DataSourceModel.provider_name.asc())
    ).all()

    entitlements_by_source = {
        ent.source_id: ent
        for ent in db.execute(select(ProviderEntitlementModel)).scalars().all()
    }

    open_gaps = db.execute(
        select(DataQualityEventModel).where(
            DataQualityEventModel.event_type == "SEQ_GAP",
            DataQualityEventModel.recovery_status == "OPEN",
        )
    ).scalars().all()
    gaps_by_source: dict[object, list[str]] = {}
    gap_streams_by_source: dict[object, list[dict[str, str]]] = {}
    gap_datasets_by_source: dict[object, set[str]] = {}
    for gap in open_gaps:
        sym = gap.canonical_symbol or "<STREAM_UNSPECIFIED>"
        ds = gap.dataset_type or "<STREAM_UNSPECIFIED>"
        gaps_by_source.setdefault(gap.source_id, [])
        if sym not in gaps_by_source[gap.source_id]:
            gaps_by_source[gap.source_id].append(sym)
        gap_datasets_by_source.setdefault(gap.source_id, set()).add(ds)
        entry = {"dataset_type": ds, "canonical_symbol": sym}
        gap_streams_by_source.setdefault(gap.source_id, [])
        if entry not in gap_streams_by_source[gap.source_id]:
            gap_streams_by_source[gap.source_id].append(entry)

    today = datetime.now(UTC).date()
    views: list[SourceCapabilityCoverageView] = []
    for source, prof_row in rows:
        gap_symbols = sorted(gaps_by_source.get(source.source_id, []))
        gap_datasets = tuple(sorted(gap_datasets_by_source.get(source.source_id, set())))
        gap_stream_entries = sorted(
            gap_streams_by_source.get(source.source_id, []),
            key=lambda x: (x["dataset_type"], x["canonical_symbol"]),
        )
        has_gaps = len(gap_stream_entries) > 0

        profile = DataCapabilityProfile(
            profile_id=prof_row.profile_id,
            source_id=prof_row.source_id,
            venue=prof_row.venue,
            segment=prof_row.segment,
            instrument_id=prof_row.instrument_id,
            capability_tier=CapabilityTier(prof_row.capability_tier),
            trade_data_available=prof_row.trade_data_available,
            bbo_quotes_available=prof_row.bbo_quotes_available,
            aggressor_side_available=prof_row.aggressor_side_available,
            depth_levels=prof_row.depth_levels,
            snapshot_cadence_ms=prof_row.snapshot_cadence_ms,
            order_event_stream_available=prof_row.order_event_stream_avail,
            option_chain_available=prof_row.option_chain_available,
            supported_option_chain_cadences_sec=tuple(
                int(c) for c in (prof_row.supported_option_chain_cadences_sec or [])
            ),
            historical_depth_available=prof_row.historical_depth_available,
            historical_trade_available=prof_row.historical_trade_available,
            has_sequence_gaps=has_gaps,
            unresolved_gap_streams=gap_datasets,
            effective_from=prof_row.effective_from,
            effective_to=prof_row.effective_to,
            entitlement_status=EntitlementVerificationStatus(prof_row.entitlement_status),
        )
        ent_row = entitlements_by_source.get(source.source_id)
        entitlement_active = False
        contractual_status = "MISSING"
        if ent_row is not None:
            contractual_status = ent_row.approval_status
            ent_domain = ProviderEntitlement(
                entitlement_id=ent_row.entitlement_id,
                source_id=ent_row.source_id,
                data_product=ent_row.data_product,
                permitted_use=ent_row.permitted_use,
                permitted_storage=ent_row.permitted_storage,
                permitted_display=ent_row.permitted_display,
                permitted_simulation=ent_row.permitted_simulation,
                redistribution_allowed=ent_row.redistribution_allowed,
                retention_limit_days=ent_row.retention_limit_days,
                agreement_reference=ent_row.agreement_reference,
                approval_status=EntitlementApprovalStatus(ent_row.approval_status),
                effective_from=ent_row.effective_from,
                effective_to=ent_row.effective_to,
            )
            entitlement_active = (
                ent_domain.approval_status == EntitlementApprovalStatus.APPROVED
                and ent_domain.is_active_on(today)
            )

        views.append(
            SourceCapabilityCoverageView(
                source_id=str(source.source_id),
                provider_name=source.provider_name,
                capability_tier=profile.capability_tier,
                default_granularity=source.default_granularity,
                is_synthetic=source.is_synthetic,
                venue=profile.venue,
                segment=profile.segment,
                trade_data_available=profile.trade_data_available,
                bbo_quotes_available=profile.bbo_quotes_available,
                aggressor_side_available=profile.aggressor_side_available,
                aggressor_classification_mode=profile.aggressor_classification_mode,
                depth_levels=profile.depth_levels,
                snapshot_cadence_ms=profile.snapshot_cadence_ms,
                order_event_stream_available=profile.order_event_stream_available,
                option_chain_available=profile.option_chain_available,
                supported_option_chain_cadences_sec=list(
                    profile.supported_option_chain_cadences_sec
                ),
                capability_verification_status=profile.entitlement_status.value,
                contractual_approval_status=contractual_status,
                entitlement_active=entitlement_active,
                permitted_storage=ent_row.permitted_storage if ent_row else False,
                permitted_display=ent_row.permitted_display if ent_row else False,
                permitted_simulation=ent_row.permitted_simulation if ent_row else False,
                redistribution_allowed=ent_row.redistribution_allowed if ent_row else False,
                has_unresolved_sequence_gaps=has_gaps,
                unresolved_sequence_gap_symbols=gap_symbols,
                unresolved_sequence_gap_streams=gap_stream_entries,
                effective_from=profile.effective_from,
                features=_build_feature_matrix(profile),
            )
        )

    return CapabilityCoverageResponse(sources=views, ts_utc=datetime.now(UTC))
