"""Canonical domain enumerations for AstraQuant."""

from enum import StrEnum


class AssetClass(StrEnum):
    """Supported multi-asset instrument classes."""

    INDEX = "INDEX"
    EQUITY = "EQUITY"
    FUTURE = "FUTURE"
    OPTION = "OPTION"
    CURRENCY = "CURRENCY"
    COMMODITY = "COMMODITY"
    CRYPTO = "CRYPTO"


class ContractType(StrEnum):
    """Derivatives contract classifications."""

    FUT = "FUT"
    CE = "CE"
    PE = "PE"


class ExpiryCycle(StrEnum):
    """Derivatives contract expiry cycle."""

    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"


class CapabilityTier(StrEnum):
    """Four distinct market-data capability tiers."""

    OHLCV = "OHLCV"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class AggressorClassification(StrEnum):
    """Trade initiator direction preserving UNKNOWN."""

    BUY = "BUY"
    SELL = "SELL"
    UNKNOWN = "UNKNOWN"


class AggressorInferenceMethod(StrEnum):
    """Provenance method for trade aggressor side."""

    OBSERVED = "OBSERVED"
    INFERRED_QUOTE_RULE = "INFERRED_QUOTE_RULE"
    INFERRED_LEE_READY = "INFERRED_LEE_READY"
    INFERRED_TICK_RULE = "INFERRED_TICK_RULE"
    # Sprint 4 (DEC-2026-12-17-S41, DC-1; ADR-008): aggressor inferred from exchange order-match
    # data. Always INFERRED, never OBSERVED (D-S2).
    INFERRED_ORDER_MATCH = "INFERRED_ORDER_MATCH"
    # No aggressor source applied to the trade; its side is always UNKNOWN.
    NONE = "NONE"


class EntitlementVerificationStatus(StrEnum):
    """Verification status of a provider's DataCapabilityProfile."""

    VERIFIED = "VERIFIED"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    REVOKED = "REVOKED"


class EntitlementApprovalStatus(StrEnum):
    """Legal/licensing approval status of a ProviderEntitlement."""

    APPROVED = "APPROVED"
    PENDING_REVIEW = "PENDING_REVIEW"
    DENIED = "DENIED"


class ExecutionMode(StrEnum):
    """Execution mode locked exclusively to virtual simulation."""

    VIRTUAL_ONLY = "VIRTUAL_ONLY"


class VerificationStatus(StrEnum):
    """Reference/provenance verification status for regulatory rules and contracts."""

    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"


class FuturesSeriesRole(StrEnum):
    """Relative maturity role of a futures contract at an as-of timestamp."""

    CURRENT = "CURRENT"
    NEXT = "NEXT"
    FAR = "FAR"
    EXPIRED = "EXPIRED"
