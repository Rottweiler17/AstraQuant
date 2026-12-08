"""Shared capability profile and provider entitlement enforcement gates for services/APIs."""

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    ProviderEntitlementModel,
)
from backend.app.domain.capabilities import DataCapabilityProfile, ProviderEntitlement
from backend.app.domain.enums import (
    CapabilityTier,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
)


def open_sequence_gap_streams(db: Session, source_id: UUID) -> tuple[str, ...]:
    """Return sorted dataset stream names that currently have OPEN SEQ_GAP events."""
    gap_rows = (
        db.execute(
            select(DataQualityEventModel.dataset_type).where(
                DataQualityEventModel.source_id == source_id,
                DataQualityEventModel.event_type == "SEQ_GAP",
                DataQualityEventModel.recovery_status == "OPEN",
            )
        )
        .scalars()
        .all()
    )
    return tuple(sorted({ds or "<STREAM_UNSPECIFIED>" for ds in gap_rows}))


def build_domain_profile(
    prof_row: DataCapabilityProfileModel, gap_streams: tuple[str, ...]
) -> DataCapabilityProfile:
    """Convert ORM capability row into validated frozen DataCapabilityProfile domain model."""
    return DataCapabilityProfile(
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
        has_sequence_gaps=bool(gap_streams),
        unresolved_gap_streams=gap_streams,
        effective_from=prof_row.effective_from,
        effective_to=prof_row.effective_to,
        entitlement_status=EntitlementVerificationStatus(prof_row.entitlement_status),
    )


def require_source_display_entitlement(
    db: Session, source_id: UUID, as_of: date
) -> ProviderEntitlement:
    """Enforce contractual display entitlement for a source on as_of date; fail closed."""
    ent_row = db.execute(
        select(ProviderEntitlementModel).where(ProviderEntitlementModel.source_id == source_id)
    ).scalar_one_or_none()
    if ent_row is None:
        raise CapabilityError(
            f"No ProviderEntitlement registered for source '{source_id}'",
            code="ENTITLEMENT_NOT_REGISTERED",
        )
    entitlement = ProviderEntitlement(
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
    entitlement.require_display_allowed(as_of, source_id=source_id)
    return entitlement


def require_option_chain_read_access(
    db: Session, source_id: UUID, cadence_sec: int, as_of: date
) -> tuple[DataSourceModel, DataCapabilityProfile, ProviderEntitlement]:
    """Validate source existence, technical option-chain cadence capability, and entitlement."""
    source_row = db.get(DataSourceModel, source_id)
    if source_row is None:
        raise CapabilityError(
            f"DataSource '{source_id}' does not exist",
            code="DATA_SOURCE_NOT_FOUND",
        )
    prof_row = db.execute(
        select(DataCapabilityProfileModel).where(
            DataCapabilityProfileModel.source_id == source_id
        )
    ).scalar_one_or_none()
    if prof_row is None:
        raise CapabilityError(
            f"No DataCapabilityProfile registered for source '{source_id}'",
            code="CAPABILITY_PROFILE_MISSING",
        )
    profile = build_domain_profile(prof_row, open_sequence_gap_streams(db, source_id))
    profile.require_option_chain(cadence_sec=cadence_sec)
    entitlement = require_source_display_entitlement(db, source_id, as_of)
    return source_row, profile, entitlement
