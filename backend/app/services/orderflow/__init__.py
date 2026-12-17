"""Sprint 4 slice 4.1 order-flow engines (pure functions; no FastAPI, SQLAlchemy or I/O).

Implements ``docs/SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md`` revision 3 (approved by the
owner, DEC-2026-12-17-S41): exact price grid (§4), aggressor classification (§3), footprint and
imbalances (§5), bar delta and CVD (§6). Volume profile is slice 4.2 and is not implemented here.
Inputs are synthetic fixtures until a licensed provider is approved (D-S1).
"""

from backend.app.services.orderflow.classification import (
    ClassificationParams,
    ClassificationResult,
    ClassifiedTrade,
    classify_trades,
)
from backend.app.services.orderflow.cvd import CVDPoint, CVDResult, compute_cvd
from backend.app.services.orderflow.footprint import (
    FootprintBar,
    FootprintParams,
    FootprintResult,
    build_footprint,
)
from backend.app.services.orderflow.grid import level_for, to_minor_units
from backend.app.services.orderflow.models import (
    CALCULATION_VERSION,
    OFStatus,
    OrderActivity,
    OrderEvent,
    OrderFlowInputError,
    OrderFlowTrade,
    Quote,
    Reason,
    SessionSpec,
    normalize_trades,
)

__all__ = [
    "CALCULATION_VERSION",
    "CVDPoint",
    "CVDResult",
    "ClassificationParams",
    "ClassificationResult",
    "ClassifiedTrade",
    "FootprintBar",
    "FootprintParams",
    "FootprintResult",
    "OFStatus",
    "OrderActivity",
    "OrderEvent",
    "OrderFlowInputError",
    "OrderFlowTrade",
    "Quote",
    "Reason",
    "SessionSpec",
    "build_footprint",
    "classify_trades",
    "compute_cvd",
    "level_for",
    "normalize_trades",
    "to_minor_units",
]
