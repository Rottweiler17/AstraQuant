"""Read-only market-data query endpoints enforcing capability & entitlement gates."""

from datetime import UTC, date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    InstrumentModel,
    OhlcvBarModel,
    OptionChainSnapshotModel,
    ProviderEntitlementModel,
)
from backend.app.db.session import get_db
from backend.app.domain.capabilities import DataCapabilityProfile, ProviderEntitlement
from backend.app.domain.enums import (
    CapabilityTier,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
)
from backend.app.storage.duckdb_engine import DuckDBQueryEngine
from backend.app.storage.parquet_store import DatasetType, ParquetArchiveStore

router = APIRouter(prefix="/market-data", tags=["market-data"])


class OhlcvBarView(BaseModel):
    """Canonical OHLCV bar response with source provenance."""

    model_config = ConfigDict(frozen=True)

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None
    canonical_symbol: str
    timeframe: str
    open: str
    high: str
    low: str
    close: str
    volume: int
    open_interest: int | None
    source_id: str
    provider_name: str
    is_synthetic: bool


class OptionChainRowView(BaseModel):
    """Option-chain snapshot row preserving expiry, strike, CE/PE, cadence, and provenance."""

    model_config = ConfigDict(frozen=True)

    ts_exchange_utc: datetime
    ts_receipt_utc: datetime | None
    canonical_symbol: str
    cadence_sec: int
    expiry_date: str
    strike_price: str
    contract_type: str
    underlying_spot: str
    bid_px: str | None
    ask_px: str | None
    last_px: str | None
    volume: int | None
    open_interest: int | None
    source_id: str
    provider_name: str
    is_synthetic: bool
    storage_backend: str


class DatasetPreviewResponse(BaseModel):
    """Capability-gated Parquet preview response."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    provider_name: str
    capability_tier: str
    is_synthetic: bool
    dataset_type: str
    row_count: int
    rows: list[dict[str, Any]]


def _require_source_display_entitlement(
    db: Session, source_id: UUID, as_of: date
) -> ProviderEntitlement:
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


def _open_sequence_gap_streams(db: Session, source_id: UUID) -> tuple[str, ...]:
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


def _build_domain_profile(
    prof_row: DataCapabilityProfileModel, gap_streams: tuple[str, ...]
) -> DataCapabilityProfile:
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


def _require_option_chain_read_access(
    db: Session, source_id: UUID, cadence_sec: int, as_of: date
) -> DataCapabilityProfile:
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
    profile = _build_domain_profile(prof_row, _open_sequence_gap_streams(db, source_id))
    profile.require_option_chain(cadence_sec=cadence_sec)
    _require_source_display_entitlement(db, source_id, as_of)
    return profile


@router.get("/ohlcv", response_model=list[OhlcvBarView])
def query_ohlcv(
    db: Annotated[Session, Depends(get_db)],
    canonical_symbol: Annotated[str | None, Query()] = None,
    timeframe: Annotated[str, Query()] = "1m",
    source_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[OhlcvBarView]:
    """Query canonical OHLCV bars after enforcing contractual display entitlements."""
    today = datetime.now(UTC).date()
    if source_id is not None:
        _require_source_display_entitlement(db, source_id, today)

    stmt = (
        select(OhlcvBarModel, InstrumentModel, DataSourceModel)
        .join(InstrumentModel, OhlcvBarModel.instrument_id == InstrumentModel.instrument_id)
        .join(DataSourceModel, OhlcvBarModel.source_id == DataSourceModel.source_id)
        .where(OhlcvBarModel.timeframe == timeframe)
        .order_by(OhlcvBarModel.ts_exchange_utc.asc())
        .limit(limit)
    )
    if canonical_symbol:
        stmt = stmt.where(InstrumentModel.canonical_symbol == canonical_symbol)
    if source_id is not None:
        stmt = stmt.where(OhlcvBarModel.source_id == source_id)

    rows = db.execute(stmt).all()
    checked_sources: set[UUID] = set()
    for bar, _inst, _src in rows:
        if bar.source_id not in checked_sources:
            _require_source_display_entitlement(db, bar.source_id, today)
            checked_sources.add(bar.source_id)

    return [
        OhlcvBarView(
            ts_exchange_utc=bar.ts_exchange_utc,
            ts_receipt_utc=bar.ts_receipt_utc,
            canonical_symbol=inst.canonical_symbol,
            timeframe=bar.timeframe,
            open=str(bar.open),
            high=str(bar.high),
            low=str(bar.low),
            close=str(bar.close),
            volume=bar.volume,
            open_interest=bar.open_interest,
            source_id=str(bar.source_id),
            provider_name=src.provider_name,
            is_synthetic=src.is_synthetic,
        )
        for bar, inst, src in rows
    ]


@router.get("/option-chain", response_model=list[OptionChainRowView])
def query_option_chain(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cadence_sec: Annotated[int, Query(gt=0, le=3600)] = 60,
    contract_type: Annotated[str | None, Query()] = None,
    source_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[OptionChainRowView]:
    """Query option-chain snapshots after capability & display entitlement checks."""
    today = datetime.now(UTC).date()
    source_profile: DataCapabilityProfile | None = None
    if source_id is not None:
        source_profile = _require_option_chain_read_access(db, source_id, cadence_sec, today)

    if cadence_sec < 60:
        sources_map = {
            str(s.source_id): s for s in db.execute(select(DataSourceModel)).scalars().all()
        }
        duck = DuckDBQueryEngine(ParquetArchiveStore(settings.parquet_root_dir), session=db)
        pq_rows = duck.query_option_chain_subminute(
            cadence_sec=cadence_sec,
            source_id=source_id,
            profile=source_profile,
            limit=limit,
        )
        checked_sources: set[UUID] = set()
        results: list[OptionChainRowView] = []
        for r in pq_rows:
            row_src_id = UUID(str(r["source_id"]))
            if source_id is not None and row_src_id != source_id:
                continue
            if contract_type and r["contract_type"] != contract_type.upper():
                continue
            if row_src_id not in checked_sources:
                _require_option_chain_read_access(db, row_src_id, cadence_sec, today)
                checked_sources.add(row_src_id)
            src = sources_map.get(str(row_src_id))
            ts_ex = datetime.fromtimestamp(int(r["ts_exchange_ns"]) / 1_000_000_000, tz=UTC)
            ts_rx = (
                datetime.fromtimestamp(int(r["ts_receipt_ns"]) / 1_000_000_000, tz=UTC)
                if r.get("ts_receipt_ns") is not None
                else None
            )
            results.append(
                OptionChainRowView(
                    ts_exchange_utc=ts_ex,
                    ts_receipt_utc=ts_rx,
                    canonical_symbol=str(r["canonical_symbol"]),
                    cadence_sec=int(r["cadence_sec"]),
                    expiry_date=str(r["expiry_date"]),
                    strike_price=str(r["strike_price"]),
                    contract_type=str(r["contract_type"]),
                    underlying_spot=str(r["underlying_spot"]),
                    bid_px=str(r["bid_px"]) if r.get("bid_px") is not None else None,
                    ask_px=str(r["ask_px"]) if r.get("ask_px") is not None else None,
                    last_px=str(r["last_px"]) if r.get("last_px") is not None else None,
                    volume=int(r["volume"]) if r.get("volume") is not None else None,
                    open_interest=(
                        int(r["open_interest"]) if r.get("open_interest") is not None else None
                    ),
                    source_id=str(row_src_id),
                    provider_name=src.provider_name if src else "UNKNOWN",
                    is_synthetic=src.is_synthetic if src else False,
                    storage_backend="PARQUET",
                )
            )
        return results

    stmt = (
        select(OptionChainSnapshotModel, InstrumentModel, DataSourceModel)
        .join(
            InstrumentModel,
            OptionChainSnapshotModel.instrument_id == InstrumentModel.instrument_id,
        )
        .join(DataSourceModel, OptionChainSnapshotModel.source_id == DataSourceModel.source_id)
        .where(OptionChainSnapshotModel.cadence_sec == cadence_sec)
        .order_by(OptionChainSnapshotModel.ts_exchange_utc.asc())
        .limit(limit)
    )
    if contract_type:
        stmt = stmt.where(OptionChainSnapshotModel.contract_type == contract_type.upper())
    if source_id is not None:
        stmt = stmt.where(OptionChainSnapshotModel.source_id == source_id)

    db_rows = db.execute(stmt).all()
    checked_db_sources: set[UUID] = set()
    for row, _inst, _src in db_rows:
        if row.source_id not in checked_db_sources:
            _require_option_chain_read_access(db, row.source_id, cadence_sec, today)
            checked_db_sources.add(row.source_id)

    return [
        OptionChainRowView(
            ts_exchange_utc=row.ts_exchange_utc,
            ts_receipt_utc=row.ts_receipt_utc,
            canonical_symbol=inst.canonical_symbol,
            cadence_sec=row.cadence_sec,
            expiry_date=row.expiry_date.isoformat(),
            strike_price=str(row.strike_price),
            contract_type=row.contract_type,
            underlying_spot=str(row.underlying_spot),
            bid_px=str(row.bid_px) if row.bid_px is not None else None,
            ask_px=str(row.ask_px) if row.ask_px is not None else None,
            last_px=str(row.last_px) if row.last_px is not None else None,
            volume=row.volume,
            open_interest=row.open_interest,
            source_id=str(row.source_id),
            provider_name=src.provider_name,
            is_synthetic=src.is_synthetic,
            storage_backend="TIMESCALEDB",
        )
        for row, inst, src in db_rows
    ]


@router.get("/datasets/{source_id}/preview", response_model=DatasetPreviewResponse)
def preview_parquet_dataset(
    source_id: UUID,
    dataset_type: DatasetType,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cadence_sec: Annotated[int | None, Query(gt=0, le=3600)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
) -> DatasetPreviewResponse:
    """Entitlement-gated and capability-gated DuckDB preview over partitioned Parquet."""
    row = db.execute(
        select(DataSourceModel, DataCapabilityProfileModel)
        .join(
            DataCapabilityProfileModel,
            DataSourceModel.source_id == DataCapabilityProfileModel.source_id,
        )
        .where(DataSourceModel.source_id == source_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Data source '{source_id}' not found")

    today = datetime.now(UTC).date()
    _require_source_display_entitlement(db, source_id, today)

    source, prof_row = row
    gap_streams = _open_sequence_gap_streams(db, source_id)
    profile = _build_domain_profile(prof_row, gap_streams)

    duck = DuckDBQueryEngine(ParquetArchiveStore(settings.parquet_root_dir), session=db)
    rows = duck.query_dataset_preview(
        dataset_type=dataset_type,
        profile=profile,
        source_id=source_id,
        cadence_sec=cadence_sec,
        limit=limit,
    )
    return DatasetPreviewResponse(
        source_id=str(source_id),
        provider_name=source.provider_name,
        capability_tier=profile.capability_tier.value,
        is_synthetic=source.is_synthetic,
        dataset_type=dataset_type.value,
        row_count=len(rows),
        rows=rows,
    )
