"""Data capability tiers, provenance profiles, entitlements, and fail-closed gates."""

from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.core.exceptions import CapabilityError
from backend.app.domain.enums import (
    CapabilityTier,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
)

_TIER_RANK: dict[CapabilityTier, int] = {
    CapabilityTier.OHLCV: 1,
    CapabilityTier.L1: 2,
    CapabilityTier.L2: 3,
    CapabilityTier.L3: 4,
}


class FeatureCapability(StrEnum):
    """Capabilities gated strictly by DataCapabilityProfile."""

    COARSE_VOLUME_PROFILE = "COARSE_VOLUME_PROFILE"
    SPREAD_QUOTE_MONITORING = "SPREAD_QUOTE_MONITORING"
    TICK_EXACT_VOLUME_PROFILE = "TICK_EXACT_VOLUME_PROFILE"
    FOOTPRINT = "FOOTPRINT"
    DELTA_CVD = "DELTA_CVD"
    LARGE_TRADES = "LARGE_TRADES"
    PROXY_ABSORPTION_EXHAUSTION = "PROXY_ABSORPTION_EXHAUSTION"
    L2_ORDERBOOK_ANALYTICS = "L2_ORDERBOOK_ANALYTICS"
    SNAPSHOT_LIQUIDITY_HEATMAP = "SNAPSHOT_LIQUIDITY_HEATMAP"
    DEPTH_BACKED_ABSORPTION = "DEPTH_BACKED_ABSORPTION"
    L3_BOOK_RECONSTRUCTION = "L3_BOOK_RECONSTRUCTION"
    L3_QUEUE_ANALYSIS = "L3_QUEUE_ANALYSIS"
    L3_ORDER_EVENT_REPLAY = "L3_ORDER_EVENT_REPLAY"
    EVENT_DERIVED_HEATMAP = "EVENT_DERIVED_HEATMAP"
    OPTION_CHAIN_SNAPSHOTS = "OPTION_CHAIN_SNAPSHOTS"


_FEATURE_MIN_TIER: dict[FeatureCapability, CapabilityTier] = {
    FeatureCapability.COARSE_VOLUME_PROFILE: CapabilityTier.OHLCV,
    FeatureCapability.SPREAD_QUOTE_MONITORING: CapabilityTier.L1,
    FeatureCapability.TICK_EXACT_VOLUME_PROFILE: CapabilityTier.L1,
    FeatureCapability.FOOTPRINT: CapabilityTier.L1,
    FeatureCapability.DELTA_CVD: CapabilityTier.L1,
    FeatureCapability.LARGE_TRADES: CapabilityTier.L1,
    FeatureCapability.PROXY_ABSORPTION_EXHAUSTION: CapabilityTier.L1,
    FeatureCapability.L2_ORDERBOOK_ANALYTICS: CapabilityTier.L2,
    FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP: CapabilityTier.L2,
    FeatureCapability.DEPTH_BACKED_ABSORPTION: CapabilityTier.L2,
    FeatureCapability.L3_BOOK_RECONSTRUCTION: CapabilityTier.L3,
    FeatureCapability.L3_QUEUE_ANALYSIS: CapabilityTier.L3,
    FeatureCapability.L3_ORDER_EVENT_REPLAY: CapabilityTier.L3,
    FeatureCapability.EVENT_DERIVED_HEATMAP: CapabilityTier.L3,
    FeatureCapability.OPTION_CHAIN_SNAPSHOTS: CapabilityTier.OHLCV,
}

_TRADE_PRINT_FEATURES = frozenset(
    {
        FeatureCapability.TICK_EXACT_VOLUME_PROFILE,
        FeatureCapability.FOOTPRINT,
        FeatureCapability.DELTA_CVD,
        FeatureCapability.LARGE_TRADES,
        FeatureCapability.PROXY_ABSORPTION_EXHAUSTION,
        FeatureCapability.DEPTH_BACKED_ABSORPTION,
    }
)

_L2_DEPTH_FEATURES = frozenset(
    {
        FeatureCapability.L2_ORDERBOOK_ANALYTICS,
        FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP,
        FeatureCapability.DEPTH_BACKED_ABSORPTION,
    }
)

_L3_ORDER_EVENT_FEATURES = frozenset(
    {
        FeatureCapability.L3_BOOK_RECONSTRUCTION,
        FeatureCapability.L3_QUEUE_ANALYSIS,
        FeatureCapability.L3_ORDER_EVENT_REPLAY,
        FeatureCapability.EVENT_DERIVED_HEATMAP,
    }
)


class DataCapabilityProfile(BaseModel):
    """Runtime capability declaration governing what a dataset legally and technically supports."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: UUID
    source_id: UUID
    venue: str = Field(min_length=2, max_length=32)
    segment: str = Field(min_length=1, max_length=32)
    instrument_id: UUID | None = None
    capability_tier: CapabilityTier
    trade_data_available: bool = False
    bbo_quotes_available: bool = False
    aggressor_side_available: bool = False
    depth_levels: int = Field(default=0, ge=0)
    snapshot_cadence_ms: int | None = Field(default=None, ge=0)
    order_event_stream_available: bool = False
    option_chain_available: bool = False
    supported_option_chain_cadences_sec: tuple[int, ...] = ()
    historical_depth_available: bool = False
    historical_trade_available: bool = False
    has_sequence_gaps: bool = False
    unresolved_gap_streams: tuple[str, ...] = ()
    effective_from: date
    effective_to: date | None = None
    entitlement_status: EntitlementVerificationStatus = (
        EntitlementVerificationStatus.PENDING_VERIFICATION
    )

    @model_validator(mode="after")
    def validate_tier_consistency(self) -> "DataCapabilityProfile":
        """Prevent contradictory capability declarations across tiers and option-chain cadences."""
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to cannot be earlier than effective_from")

        if any(c <= 0 for c in self.supported_option_chain_cadences_sec):
            raise ValueError("supported_option_chain_cadences_sec values must be > 0")
        normalized_cadences = tuple(sorted(set(self.supported_option_chain_cadences_sec)))
        object.__setattr__(self, "supported_option_chain_cadences_sec", normalized_cadences)
        if self.option_chain_available and not normalized_cadences:
            raise ValueError(
                "option_chain_available=True requires non-empty supported_option_chain_cadences_sec"
            )
        if not self.option_chain_available and normalized_cadences:
            raise ValueError(
                "supported_option_chain_cadences_sec requires option_chain_available=True"
            )

        if self.capability_tier == CapabilityTier.OHLCV and (
            self.trade_data_available
            or self.aggressor_side_available
            or self.depth_levels > 0
            or self.order_event_stream_available
        ):
            raise ValueError(
                "OHLCV tier cannot declare trade prints, aggressor side, depth, or L3 events"
            )

        if self.capability_tier == CapabilityTier.L1:
            if self.depth_levels > 1:
                raise ValueError("L1 tier supports at most BBO (depth_levels <= 1); use L2 for MBP")
            if self.order_event_stream_available:
                raise ValueError("L1 tier cannot declare L3 order_event_stream_available")
            if not (self.trade_data_available or self.bbo_quotes_available):
                raise ValueError(
                    "L1 tier requires trade_data_available and/or bbo_quotes_available"
                )

        if self.capability_tier == CapabilityTier.L2:
            if self.depth_levels < 2:
                raise ValueError("L2 tier requires multi-level depth snapshots (depth_levels >= 2)")
            if self.order_event_stream_available:
                raise ValueError("L2 depth snapshots cannot claim L3 order_event_stream_available")

        if self.capability_tier == CapabilityTier.L3 and not self.order_event_stream_available:
            raise ValueError("L3 tier requires order_event_stream_available=True")

        if self.aggressor_side_available and not self.trade_data_available:
            raise ValueError("aggressor_side_available requires trade_data_available=True")

        return self

    @property
    def aggressor_classification_mode(self) -> Literal["OBSERVED", "INFERRED", "UNAVAILABLE"]:
        """Report whether aggressor side is natively observed, inferred, or unavailable."""
        if not self.trade_data_available:
            return "UNAVAILABLE"
        return "OBSERVED" if self.aggressor_side_available else "INFERRED"

    def _effective_gap_streams(self) -> set[str]:
        if self.unresolved_gap_streams:
            return set(self.unresolved_gap_streams)
        if self.has_sequence_gaps:
            return {"l2_orderbook_snapshots", "l3_orderbook_events"}
        return set()

    def supports_option_chain(self, cadence_sec: int | None = None) -> tuple[bool, str | None]:
        """Validate explicit option-chain capability without inferring from tier."""
        if self.entitlement_status != EntitlementVerificationStatus.VERIFIED:
            return (
                False,
                f"DataCapabilityProfile entitlement_status is '{self.entitlement_status.value}', "
                "must be 'VERIFIED'",
            )
        if not self.option_chain_available:
            return False, "Option-chain snapshot capability is not verified for this data source"
        if cadence_sec is not None and cadence_sec not in self.supported_option_chain_cadences_sec:
            return (
                False,
                f"Option-chain cadence {cadence_sec}s is unsupported by source profile "
                f"(supported={list(self.supported_option_chain_cadences_sec)})",
            )
        return True, None

    def require_option_chain(self, cadence_sec: int | None = None) -> None:
        """Fail closed unless explicit option-chain capability (and cadence) is VERIFIED."""
        ok, reason = self.supports_option_chain(cadence_sec=cadence_sec)
        if not ok:
            raise CapabilityError(
                reason or "Option-chain snapshot capability unsupported",
                feature=FeatureCapability.OPTION_CHAIN_SNAPSHOTS.value,
                required_tier=self.capability_tier.value,
                actual_tier=self.capability_tier.value,
                details={
                    "entitlement_status": self.entitlement_status.value,
                    "option_chain_available": self.option_chain_available,
                    "supported_option_chain_cadences_sec": list(
                        self.supported_option_chain_cadences_sec
                    ),
                    "requested_cadence_sec": cadence_sec,
                },
            )

    def supports(
        self, feature: FeatureCapability, *, require_historical: bool = False
    ) -> tuple[bool, str | None]:
        """Return (is_supported, rejection_reason) without raising."""
        if self.entitlement_status != EntitlementVerificationStatus.VERIFIED:
            return (
                False,
                f"DataCapabilityProfile entitlement_status is '{self.entitlement_status.value}', "
                "must be 'VERIFIED'",
            )

        if feature == FeatureCapability.OPTION_CHAIN_SNAPSHOTS:
            return self.supports_option_chain()

        required_tier = _FEATURE_MIN_TIER[feature]
        if _TIER_RANK[self.capability_tier] < _TIER_RANK[required_tier]:
            return (
                False,
                f"Feature '{feature.value}' requires tier '{required_tier.value}', "
                f"but dataset tier is '{self.capability_tier.value}'",
            )

        gap_streams = self._effective_gap_streams()

        if feature == FeatureCapability.SPREAD_QUOTE_MONITORING and not self.bbo_quotes_available:
            return False, "BBO quotes are required for spread/quote monitoring"

        if feature in _TRADE_PRINT_FEATURES:
            if not self.trade_data_available:
                return (
                    False,
                    f"Feature '{feature.value}' requires individual trade prints; BBO quotes "
                    "or OHLCV bars alone do not provide trade volume or genuine footprint",
                )
            if require_historical and not self.historical_trade_available:
                return False, f"Feature '{feature.value}' requires historical trade data coverage"
            if "tick_trades" in gap_streams or "<STREAM_UNSPECIFIED>" in gap_streams:
                return (
                    False,
                    "L1 trade-print stream invalidated by unresolved sequence gap until explicit "
                    "resynchronization",
                )

        if feature in _L2_DEPTH_FEATURES:
            if self.depth_levels < 2:
                return False, f"Feature '{feature.value}' requires L2 multi-level depth snapshots"
            if require_historical and not self.historical_depth_available:
                return False, f"Feature '{feature.value}' requires historical depth data coverage"
            if "l2_orderbook_snapshots" in gap_streams or "<STREAM_UNSPECIFIED>" in gap_streams:
                return (
                    False,
                    "L2 depth book state invalidated by unresolved sequence gap until explicit "
                    "resynchronization",
                )

        if feature in _L3_ORDER_EVENT_FEATURES:
            if not self.order_event_stream_available:
                return False, f"Feature '{feature.value}' requires sequenced L3 MBO order events"
            if "l3_orderbook_events" in gap_streams or "<STREAM_UNSPECIFIED>" in gap_streams:
                return (
                    False,
                    "L3 order-book state invalidated by unresolved sequence gap until explicit "
                    "resynchronization",
                )

        return True, None

    def require(self, feature: FeatureCapability, *, require_historical: bool = False) -> None:
        """Fail closed by raising CapabilityError if the dataset lacks the requested capability."""
        ok, reason = self.supports(feature, require_historical=require_historical)
        if not ok:
            raise CapabilityError(
                reason or f"Feature '{feature.value}' is unsupported",
                feature=feature.value,
                required_tier=_FEATURE_MIN_TIER[feature].value,
                actual_tier=self.capability_tier.value,
                details={
                    "entitlement_status": self.entitlement_status.value,
                    "trade_data_available": self.trade_data_available,
                    "bbo_quotes_available": self.bbo_quotes_available,
                    "depth_levels": self.depth_levels,
                    "order_event_stream_available": self.order_event_stream_available,
                    "option_chain_available": self.option_chain_available,
                    "supported_option_chain_cadences_sec": list(
                        self.supported_option_chain_cadences_sec
                    ),
                    "has_sequence_gaps": self.has_sequence_gaps,
                    "unresolved_gap_streams": list(self.unresolved_gap_streams),
                },
            )


class ProviderEntitlement(BaseModel):
    """Contractual permissions and restrictions for a market-data source."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entitlement_id: UUID
    source_id: UUID
    data_product: str = Field(min_length=1, max_length=128)
    permitted_use: str = Field(min_length=1, max_length=128)
    permitted_storage: bool = True
    permitted_display: bool = True
    permitted_simulation: bool = False
    redistribution_allowed: bool = False
    retention_limit_days: int | None = Field(default=None, gt=0)
    agreement_reference: str | None = None
    approval_status: EntitlementApprovalStatus = EntitlementApprovalStatus.PENDING_REVIEW
    effective_from: date
    effective_to: date | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> "ProviderEntitlement":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to cannot be earlier than effective_from")
        return self

    def is_active_on(self, as_of: date) -> bool:
        """Return True if entitlement effective window covers as_of."""
        if as_of < self.effective_from:
            return False
        return not (self.effective_to is not None and as_of > self.effective_to)

    def validate_matches_source(self, source_id: UUID) -> None:
        """Fail closed if entitlement source_id does not match target data source."""
        if self.source_id != source_id:
            raise CapabilityError(
                f"ProviderEntitlement source_id '{self.source_id}' does not match "
                f"data source '{source_id}'",
                code="ENTITLEMENT_SOURCE_MISMATCH",
                details={
                    "entitlement_source_id": str(self.source_id),
                    "target_source_id": str(source_id),
                },
            )

    def require_active_approved(self, as_of: date, *, source_id: UUID | None = None) -> None:
        """Verify source match, APPROVED contractual status, and active date window."""
        if source_id is not None:
            self.validate_matches_source(source_id)
        if self.approval_status != EntitlementApprovalStatus.APPROVED:
            raise CapabilityError(
                f"Provider entitlement approval_status is '{self.approval_status.value}'; "
                "must be 'APPROVED'",
                code="ENTITLEMENT_NOT_APPROVED",
                details={"approval_status": self.approval_status.value},
            )
        if not self.is_active_on(as_of):
            raise CapabilityError(
                f"Provider entitlement is expired or not active on {as_of.isoformat()}",
                code="ENTITLEMENT_EXPIRED_OR_INACTIVE",
                details={
                    "effective_from": self.effective_from.isoformat(),
                    "effective_to": self.effective_to.isoformat() if self.effective_to else None,
                    "as_of": as_of.isoformat(),
                },
            )

    def require_storage_allowed(self, as_of: date, *, source_id: UUID) -> None:
        """Block writing data to PostgreSQL or Parquet unless storage is contractually permitted."""
        self.require_active_approved(as_of, source_id=source_id)
        if not self.permitted_storage:
            raise CapabilityError(
                "Provider entitlement does not permit storing market data",
                code="ENTITLEMENT_STORAGE_PROHIBITED",
            )

    def require_display_allowed(self, as_of: date, *, source_id: UUID) -> None:
        """Block returning restricted data through read APIs unless display is permitted."""
        self.require_active_approved(as_of, source_id=source_id)
        if not self.permitted_display:
            raise CapabilityError(
                "Provider entitlement does not permit displaying or serving market data",
                code="ENTITLEMENT_DISPLAY_PROHIBITED",
            )

    def require_simulation_allowed(self, as_of: date, *, source_id: UUID | None = None) -> None:
        """Block virtual trading/simulation unless entitlement is APPROVED and active."""
        self.require_active_approved(as_of, source_id=source_id)
        if not self.permitted_simulation:
            raise CapabilityError(
                "Provider entitlement does not permit simulation/virtual trading",
                code="ENTITLEMENT_SIMULATION_PROHIBITED",
            )

    def require_redistribution_allowed(self) -> None:
        """Fail closed on raw data export/redistribution when prohibited by license."""
        if not self.redistribution_allowed:
            raise CapabilityError(
                "Redistribution or bulk raw export is prohibited by provider entitlement",
                code="ENTITLEMENT_REDISTRIBUTION_PROHIBITED",
            )
