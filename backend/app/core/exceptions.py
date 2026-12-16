"""Domain and API exception types."""

from typing import Any


class CapabilityError(Exception):
    """Raised when an operation violates a DataCapabilityProfile or ProviderEntitlement."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "CAPABILITY_NOT_SUPPORTED_BY_DATA_SOURCE",
        required_tier: str | None = None,
        actual_tier: str | None = None,
        feature: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.required_tier = required_tier
        self.actual_tier = actual_tier
        self.feature = feature
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        """Serialize error details for HTTP 422 responses and audit logging."""
        return {
            "error": self.code,
            "message": self.message,
            "feature": self.feature,
            "required_tier": self.required_tier,
            "actual_tier": self.actual_tier,
            "status": "UNAVAILABLE",
            "details": self.details,
        }


class VirtualExecutionProhibitedError(Exception):
    """Raised if any component attempts non-virtual or live execution."""


class ImmutableBatchConflictError(ValueError):
    """Raised when an ingestion batch retry has conflicting content for an immutable batch_id."""


class QuantRequestError(Exception):
    """Invalid or unsupported quant API request (HTTP 422, status ``INVALID_INPUT``)."""

    def __init__(
        self, message: str, *, code: str = "INVALID_INPUT", details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": self.code,
            "message": self.message,
            "status": "INVALID_INPUT",
            "details": self.details,
        }
