"""Read-only Instrument Master Explorer API endpoint."""

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    DerivativesContractModel,
    ExchangeSessionModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    LotSizeHistoryModel,
)
from backend.app.db.session import get_db

router = APIRouter(tags=["instruments"])


class InstrumentView(BaseModel):
    """Canonical instrument with derivatives contract and snapshot metadata."""

    model_config = ConfigDict(frozen=True)

    instrument_id: str
    canonical_symbol: str
    venue: str
    segment: str
    asset_class: str
    base_symbol: str
    quote_currency: str
    tick_size: str
    is_active: bool
    contract_type: str | None = None
    expiry_date: date | None = None
    expiry_cycle: str | None = None
    strike_price: str | None = None
    lot_size: int | None = None
    is_synthetic: bool = False


class LotSizeHistoryView(BaseModel):
    """Point-in-time lot size record."""

    model_config = ConfigDict(frozen=True)

    venue: str
    base_symbol: str
    effective_from: date
    effective_to: date | None
    lot_size: int
    source_circular_ref: str | None


class ExchangeSessionView(BaseModel):
    """Exchange trading session calendar entry."""

    model_config = ConfigDict(frozen=True)

    venue: str
    session_date: date
    session_type: str
    regular_start_utc: datetime | None
    regular_end_utc: datetime | None
    notes: str | None


class InstrumentExplorerResponse(BaseModel):
    """Response payload for Instrument Master Explorer."""

    model_config = ConfigDict(frozen=True)

    instruments: list[InstrumentView]
    lot_size_history: list[LotSizeHistoryView]
    exchange_sessions: list[ExchangeSessionView]
    ts_utc: datetime


@router.get("/instruments", response_model=InstrumentExplorerResponse)
def list_instruments(
    db: Annotated[Session, Depends(get_db)],
    venue: Annotated[str | None, Query()] = None,
    asset_class: Annotated[str | None, Query()] = None,
    base_symbol: Annotated[str | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> InstrumentExplorerResponse:
    """List canonical instruments, derivatives specs, lot-size history, and sessions."""
    stmt = select(InstrumentModel).order_by(InstrumentModel.canonical_symbol.asc())
    if venue:
        stmt = stmt.where(InstrumentModel.venue == venue.upper())
    if asset_class:
        stmt = stmt.where(InstrumentModel.asset_class == asset_class.upper())
    if base_symbol:
        stmt = stmt.where(InstrumentModel.base_symbol == base_symbol.upper())
    if is_active is not None:
        stmt = stmt.where(InstrumentModel.is_active == is_active)

    instruments = db.execute(stmt).scalars().all()
    contracts_map = {
        c.instrument_id: c
        for c in db.execute(select(DerivativesContractModel)).scalars().all()
    }
    snapshots_map = {
        s.instrument_id: s
        for s in db.execute(
            select(InstrumentSnapshotModel).order_by(InstrumentSnapshotModel.as_of_date.asc())
        )
        .scalars()
        .all()
    }

    inst_views: list[InstrumentView] = []
    for inst in instruments:
        deriv = contracts_map.get(inst.instrument_id)
        snap = snapshots_map.get(inst.instrument_id)
        inst_views.append(
            InstrumentView(
                instrument_id=str(inst.instrument_id),
                canonical_symbol=inst.canonical_symbol,
                venue=inst.venue,
                segment=inst.segment,
                asset_class=inst.asset_class,
                base_symbol=inst.base_symbol,
                quote_currency=inst.quote_currency,
                tick_size=str(inst.tick_size),
                is_active=inst.is_active,
                contract_type=deriv.contract_type if deriv else None,
                expiry_date=deriv.expiry_date if deriv else None,
                expiry_cycle=deriv.expiry_cycle if deriv else None,
                strike_price=str(deriv.strike_price)
                if deriv and deriv.strike_price is not None
                else None,
                lot_size=snap.lot_size if snap else None,
                is_synthetic=bool(snap.metadata_json.get("is_synthetic", False))
                if snap
                else False,
            )
        )

    lot_rows = db.execute(
        select(LotSizeHistoryModel).order_by(
            LotSizeHistoryModel.base_symbol.asc(), LotSizeHistoryModel.effective_from.desc()
        )
    ).scalars().all()
    lot_views = [
        LotSizeHistoryView(
            venue=r.venue,
            base_symbol=r.base_symbol,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            lot_size=r.lot_size,
            source_circular_ref=r.source_circular_ref,
        )
        for r in lot_rows
    ]

    session_rows = db.execute(
        select(ExchangeSessionModel).order_by(ExchangeSessionModel.session_date.desc()).limit(30)
    ).scalars().all()
    session_views = [
        ExchangeSessionView(
            venue=r.venue,
            session_date=r.session_date,
            session_type=r.session_type,
            regular_start_utc=r.regular_start_utc,
            regular_end_utc=r.regular_end_utc,
            notes=r.notes,
        )
        for r in session_rows
    ]

    return InstrumentExplorerResponse(
        instruments=inst_views,
        lot_size_history=lot_views,
        exchange_sessions=session_views,
        ts_utc=datetime.now(UTC),
    )
