"""Read-only Capability Coverage API endpoint enforcing fail-closed visibility."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataSourceModel,
    ProviderEntitlementModel,
)
from backend.app.db.session import get_db
from backend.app.domain.capabilities import DataCapabilityProfile, FeatureCapability
from backend.app.domain.enums import CapabilityTier, EntitlementVerificationStatus

router = APIRouter(tags=["capabilities"])


class FeatureSupportStatusView(BaseModel):
    """Explicit support status for a single feature against a capability profile."""

    model_config = ConfigDict(frozen=True)

    feature: str
    status: Literal["AVAILABLE_OBSERVED", "AVAILABLE_INFERRED", "UNAVAILABLE"]
    reason: str | None = None


class SourceCapabilityCoverageView(BaseModel):
    """Registered data source with its capability tier, entitlement, and feature matrix."""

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
    entitlement_status: str
    approval_status: str | None
    permitted_simulation: bool
    redistribution_allowed: bool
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
    """Return registered sources, capability profiles, entitlements, and feature coverage."""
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

    views: list[SourceCapabilityCoverageView] = []
    for source, prof_row in rows:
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
            historical_depth_available=prof_row.historical_depth_available,
            historical_trade_available=prof_row.historical_trade_available,
            effective_from=prof_row.effective_from,
            effective_to=prof_row.effective_to,
            entitlement_status=EntitlementVerificationStatus(prof_row.entitlement_status),
        )
        ent = entitlements_by_source.get(source.source_id)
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
                entitlement_status=profile.entitlement_status.value,
                approval_status=ent.approval_status if ent else None,
                permitted_simulation=ent.permitted_simulation if ent else False,
                redistribution_allowed=ent.redistribution_allowed if ent else False,
                effective_from=profile.effective_from,
                features=_build_feature_matrix(profile),
            )
        )

    return CapabilityCoverageResponse(sources=views, ts_utc=datetime.now(UTC))
