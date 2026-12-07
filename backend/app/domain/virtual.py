"""Virtual-only isolation contracts and runtime guards (ADR-003)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from backend.app.core.exceptions import VirtualExecutionProhibitedError
from backend.app.domain.enums import ExecutionMode


class VirtualOnly(BaseModel):
    """Immutable guard model enforcing strictly virtual-only execution boundaries."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_mode: Literal[ExecutionMode.VIRTUAL_ONLY] = ExecutionMode.VIRTUAL_ONLY
    allow_live_execution: Literal[False] = False
    broker_oms_enabled: Literal[False] = False

    @model_validator(mode="after")
    def validate_isolation(self) -> "VirtualOnly":
        """Double-check virtual-only invariants."""
        if self.execution_mode != ExecutionMode.VIRTUAL_ONLY:
            raise VirtualExecutionProhibitedError(
                f"Execution mode '{self.execution_mode}' is prohibited; "
                "only VIRTUAL_ONLY is allowed."
            )
        if self.allow_live_execution or self.broker_oms_enabled:
            raise VirtualExecutionProhibitedError(
                "Live execution and broker OMS integrations are strictly prohibited."
            )
        return self


def assert_virtual_only(mode: str) -> VirtualOnly:
    """Validate that an arbitrary execution mode string strictly equals VIRTUAL_ONLY."""
    if mode != ExecutionMode.VIRTUAL_ONLY.value:
        raise VirtualExecutionProhibitedError(
            f"Execution mode '{mode}' is strictly prohibited; AstraQuant is VIRTUAL_ONLY."
        )
    return VirtualOnly()
