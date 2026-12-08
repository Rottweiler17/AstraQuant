"""Read-only Sprint 3A NSE contract master, discovery, linkage & option-chain scanner APIs."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.db.session import get_db
from backend.app.domain.contracts import (
    ContractDiscoveryResult,
    ContractSpecificationRule,
    ExpiryCalendarEntry,
    FuturesContractSpec,
    LotSizeRevision,
    MonthlyTickDetermination,
    OptionChainScanResult,
    StrikeSchemeRule,
    TickSizeRule,
    UnderlyingIndexSpec,
)
from backend.app.services.contract_discovery import ContractDiscoveryService
from backend.app.services.option_chain_scanner import OptionChainScannerService
from backend.app.storage.parquet_store import ParquetArchiveStore

router = APIRouter(prefix="/contracts", tags=["contracts"])

_discovery = ContractDiscoveryService()
_scanner = OptionChainScannerService(_discovery)


class ContractRulesSummaryView(BaseModel):
    """Effective-dated exchange contract specification, lot-size, tick, strike & expiry rules."""

    model_config = ConfigDict(frozen=True)

    as_of_date: date
    underlying: UnderlyingIndexSpec
    active_spec_rule: ContractSpecificationRule | None
    active_lot_size: LotSizeRevision | None
    monthly_fut_tick_determination: MonthlyTickDetermination | None
    active_tick_rules: list[TickSizeRule]
    active_strike_schemes: list[StrikeSchemeRule]
    lot_size_history: list[LotSizeRevision]
    expiry_calendar: list[ExpiryCalendarEntry]
    unavailable_reasons: list[str]


@router.get("/underlyings", response_model=list[UnderlyingIndexSpec])
def list_underlyings(
    db: Annotated[Session, Depends(get_db)],
    venue: Annotated[str, Query()] = "NSE",
) -> list[UnderlyingIndexSpec]:
    """List supported underlying indices registered in the Instrument Master."""
    return _discovery.list_underlyings(db, venue=venue)


@router.get("/discover", response_model=ContractDiscoveryResult)
def discover_contracts(
    db: Annotated[Session, Depends(get_db)],
    base_symbol: Annotated[str, Query()] = "NIFTY",
    venue: Annotated[str, Query()] = "NSE",
    as_of_date: Annotated[date | None, Query()] = None,
    expiry_date: Annotated[date | None, Query()] = None,
    expiry_cycle: Annotated[str | None, Query()] = None,
    strikes_above: Annotated[int, Query(ge=0, le=50)] = 2,
    strikes_below: Annotated[int, Query(ge=0, le=50)] = 2,
    reference_price: Annotated[Decimal | None, Query()] = None,
    include_expired: Annotated[bool, Query()] = True,
) -> ContractDiscoveryResult:
    """Discover point-in-time futures, expiries, ATM +/- N CE/PE options & linkages."""
    return _discovery.discover_contracts(
        db,
        base_symbol=base_symbol,
        venue=venue,
        as_of_date=as_of_date,
        expiry_date=expiry_date,
        expiry_cycle=expiry_cycle,
        strikes_above=strikes_above,
        strikes_below=strikes_below,
        reference_price=reference_price,
        include_expired=include_expired,
    )


@router.get("/futures", response_model=list[FuturesContractSpec])
def discover_futures(
    db: Annotated[Session, Depends(get_db)],
    base_symbol: Annotated[str, Query()] = "NIFTY",
    venue: Annotated[str, Query()] = "NSE",
    as_of_date: Annotated[date | None, Query()] = None,
    include_expired: Annotated[bool, Query()] = True,
) -> list[FuturesContractSpec]:
    """List current, next, far, and historical expired futures contracts as of date."""
    return _discovery.discover_contracts(
        db,
        base_symbol=base_symbol,
        venue=venue,
        as_of_date=as_of_date,
        include_expired=include_expired,
    ).futures_contracts


@router.get("/rules", response_model=ContractRulesSummaryView)
def get_contract_rules(
    db: Annotated[Session, Depends(get_db)],
    base_symbol: Annotated[str, Query()] = "NIFTY",
    venue: Annotated[str, Query()] = "NSE",
    as_of_date: Annotated[date | None, Query()] = None,
    expiry_date: Annotated[date | None, Query()] = None,
    expiry_cycle: Annotated[str | None, Query()] = None,
) -> ContractRulesSummaryView:
    """Return effective-dated NSE specification, lot-size, tick, strike & expiry metadata."""
    res = _discovery.discover_contracts(
        db,
        base_symbol=base_symbol,
        venue=venue,
        as_of_date=as_of_date,
        expiry_date=expiry_date,
        expiry_cycle=expiry_cycle,
    )
    return ContractRulesSummaryView(
        as_of_date=res.as_of_date,
        underlying=res.underlying,
        active_spec_rule=res.active_spec_rule,
        active_lot_size=res.active_lot_size,
        monthly_fut_tick_determination=res.monthly_fut_tick_determination,
        active_tick_rules=res.active_tick_rules,
        active_strike_schemes=res.active_strike_schemes,
        lot_size_history=res.lot_size_history,
        expiry_calendar=res.expiry_calendar,
        unavailable_reasons=res.unavailable_reasons,
    )


@router.get("/option-chain/scan", response_model=OptionChainScanResult)
def scan_option_chain(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    base_symbol: Annotated[str, Query()] = "NIFTY",
    venue: Annotated[str, Query()] = "NSE",
    expiry_date: Annotated[date | None, Query()] = None,
    cadence_sec: Annotated[int, Query(gt=0)] = 60,
    strikes_around_atm: Annotated[int | None, Query(ge=0, le=50)] = None,
    reference_price: Annotated[Decimal | None, Query()] = None,
    source_id: Annotated[UUID | None, Query()] = None,
    as_of_date: Annotated[date | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> OptionChainScanResult:
    """Scan persisted 1m/5m/sub-minute option-chain snapshots with strict provenance."""
    store = ParquetArchiveStore(Path(settings.parquet_root_dir))
    return _scanner.scan(
        db,
        base_symbol=base_symbol,
        venue=venue,
        expiry_date=expiry_date,
        cadence_sec=cadence_sec,
        strikes_around_atm=strikes_around_atm,
        reference_price=reference_price,
        source_id=source_id,
        as_of_date=as_of_date,
        parquet_store=store,
        limit=limit,
    )
