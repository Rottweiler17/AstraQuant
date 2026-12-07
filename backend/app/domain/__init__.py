"""Canonical Sprint 1 & Sprint 2 domain contracts."""

from backend.app.core.exceptions import CapabilityError
from backend.app.domain.capabilities import (
    DataCapabilityProfile,
    FeatureCapability,
    ProviderEntitlement,
)
from backend.app.domain.enums import (
    AggressorClassification,
    AggressorInferenceMethod,
    AssetClass,
    CapabilityTier,
    ContractType,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    ExecutionMode,
    ExpiryCycle,
)
from backend.app.domain.instruments import InstrumentId, OptionChainCadence
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    DataQualityFlag,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)
from backend.app.domain.virtual import VirtualOnly, assert_virtual_only

__all__ = [
    "AggressorClassification",
    "AggressorInferenceMethod",
    "AssetClass",
    "BBOQuoteRecord",
    "CapabilityError",
    "CapabilityTier",
    "ContractType",
    "DataCapabilityProfile",
    "DataQualityFlag",
    "EntitlementApprovalStatus",
    "EntitlementVerificationStatus",
    "ExecutionMode",
    "ExpiryCycle",
    "FeatureCapability",
    "InstrumentId",
    "L2DepthSnapshotRecord",
    "L3OrderEventRecord",
    "OHLCVRecord",
    "OptionChainCadence",
    "OptionChainSnapshotRecord",
    "ProviderEntitlement",
    "TickTradeRecord",
    "VirtualOnly",
    "assert_virtual_only",
]
