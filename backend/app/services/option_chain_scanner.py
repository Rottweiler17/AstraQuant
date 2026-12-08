"""Capability-gated Sprint 3A Option-Chain Scanner service (zero Greeks/IV/signals)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    DerivativesContractModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    OptionChainSnapshotModel,
)
from backend.app.domain.contracts import (
    LotSizeRevision,
    OptionChainScanResult,
    OptionChainScanRow,
)
from backend.app.domain.enums import AssetClass, ExpiryCycle, VerificationStatus
from backend.app.services.capability_gates import require_option_chain_read_access
from backend.app.services.contract_discovery import ContractDiscoveryService, _as_of_utc_end
from backend.app.storage.duckdb_engine import DuckDBQueryEngine
from backend.app.storage.parquet_store import ParquetArchiveStore

_IST = ZoneInfo("Asia/Kolkata")


def _assess_source_quality(
    session: Session, *, source_id: UUID, dataset_type: str
) -> tuple[Literal["CLEAN", "DEGRADED", "STALE", "GAP_AFFECTED"], str]:
    events = (
        session.execute(
            select(DataQualityEventModel)
            .where(
                DataQualityEventModel.source_id == source_id,
                DataQualityEventModel.dataset_type == dataset_type,
                DataQualityEventModel.recovery_status == "OPEN",
            )
            .order_by(DataQualityEventModel.event_ts_utc.desc())
        )
        .scalars()
        .all()
    )
    if not events:
        return "CLEAN", "No open data-quality alerts"
    event_types = {e.event_type for e in events}
    if "SEQ_GAP" in event_types:
        return "GAP_AFFECTED", f"OPEN SEQ_GAP on {dataset_type}"
    if "STALE_DATA" in event_types:
        return "STALE", f"OPEN STALE_DATA alert on {dataset_type}"
    return "DEGRADED", f"Open QA events: {', '.join(sorted(event_types))}"


class OptionChainScannerService:
    """Scans persisted 1m/5m/sub-minute option-chain snapshots with strict provenance."""

    def __init__(self, discovery: ContractDiscoveryService | None = None) -> None:
        self._discovery = discovery or ContractDiscoveryService()

    def scan(
        self,
        session: Session,
        *,
        base_symbol: str,
        venue: str = "NSE",
        expiry_date: date | None = None,
        cadence_sec: int = 60,
        strikes_around_atm: int | None = None,
        reference_price: Decimal | None = None,
        source_id: UUID | None = None,
        as_of_date: date | None = None,
        parquet_store: ParquetArchiveStore | None = None,
        limit: int = 200,
    ) -> OptionChainScanResult:
        """Return verified, capability-gated option-chain snapshots preserving CE/PE separation."""
        today = datetime.now(UTC).date()
        normalized_symbol = base_symbol.strip().upper()
        normalized_venue = venue.strip().upper()

        underlying_row = session.execute(
            select(InstrumentModel).where(
                InstrumentModel.venue == normalized_venue,
                InstrumentModel.base_symbol == normalized_symbol,
                InstrumentModel.asset_class == AssetClass.INDEX.value,
            )
        ).scalar_one_or_none()
        if underlying_row is None:
            raise CapabilityError(
                f"Underlying '{normalized_venue}:{normalized_symbol}' not found",
                code="UNDERLYING_NOT_FOUND",
            )

        selected_strikes_filter: set[Decimal] | None = None
        effective_expiry = expiry_date
        if strikes_around_atm is not None:
            discovery = self._discovery.discover_contracts(
                session,
                base_symbol=normalized_symbol,
                venue=normalized_venue,
                as_of_date=as_of_date,
                expiry_date=expiry_date,
                strikes_above=strikes_around_atm,
                strikes_below=strikes_around_atm,
                reference_price=reference_price,
            )
            effective_expiry = discovery.selected_option_expiry
            selected_strikes_filter = set(discovery.atm_resolution.selected_strikes)
            if not selected_strikes_filter:
                return OptionChainScanResult(
                    underlying_symbol=underlying_row.canonical_symbol,
                    expiry_date=effective_expiry,
                    cadence_sec=cadence_sec,
                    total_rows=0,
                    unavailable_reason=(
                        "; ".join(discovery.unavailable_reasons)
                        or "No strikes available in master for ATM selection"
                    ),
                    rows=[],
                )

        if source_id is not None:
            src_row, prof, _ = require_option_chain_read_access(
                session, source_id, cadence_sec, today
            )
            authorized_sources = [(src_row, prof)]
        else:
            candidate_ids = session.execute(
                select(DataCapabilityProfileModel.source_id).where(
                    DataCapabilityProfileModel.option_chain_available.is_(True)
                )
            ).scalars().all()
            authorized_sources = []
            for cand_id in candidate_ids:
                try:
                    src_row, prof, _ = require_option_chain_read_access(
                        session, cand_id, cadence_sec, today
                    )
                    authorized_sources.append((src_row, prof))
                except CapabilityError:
                    continue
            if not authorized_sources:
                raise CapabilityError(
                    f"No verified and entitled data source supports option-chain cadence "
                    f"{cadence_sec}s",
                    code="OPTION_CHAIN_CADENCE_UNAVAILABLE",
                    feature="OPTION_CHAIN_SNAPSHOTS",
                    details={"requested_cadence_sec": cadence_sec},
                )

        authorized_by_id = {src.source_id: (src, prof) for src, prof in authorized_sources}
        contract_meta_cache: dict[str, tuple[UUID | None, str | None]] = {}
        lot_cache: dict[
            tuple[str, str | None, date, date], LotSizeRevision | None
        ] = {}

        def _resolve_for_contract(
            canonical_sym: str, obs_date: date, row_exp: date
        ) -> tuple[LotSizeRevision | None, ExpiryCycle | None]:
            if canonical_sym not in contract_meta_cache:
                row = session.execute(
                    select(InstrumentModel.instrument_id, DerivativesContractModel.expiry_cycle)
                    .outerjoin(
                        DerivativesContractModel,
                        DerivativesContractModel.instrument_id == InstrumentModel.instrument_id,
                    )
                    .where(InstrumentModel.canonical_symbol == canonical_sym)
                ).first()
                contract_meta_cache[canonical_sym] = (row[0], row[1]) if row else (None, None)

            inst_id, exp_cycle = contract_meta_cache[canonical_sym]
            cache_key = (canonical_sym, exp_cycle, row_exp, obs_date)
            if cache_key not in lot_cache:
                master_snap: InstrumentSnapshotModel | None = None
                if inst_id is not None:
                    master_snap = session.execute(
                        select(InstrumentSnapshotModel)
                        .where(
                            InstrumentSnapshotModel.instrument_id == inst_id,
                            InstrumentSnapshotModel.as_of_date <= obs_date,
                        )
                        .order_by(InstrumentSnapshotModel.as_of_date.desc())
                        .limit(1)
                    ).scalar_one_or_none()
                lot_cache[cache_key] = self._discovery.resolve_contract_lot_size(
                    session,
                    venue=normalized_venue,
                    base_symbol=normalized_symbol,
                    as_of_date=obs_date,
                    expiry_cycle=exp_cycle,
                    expiry_date=row_exp,
                    master_snapshot=master_snap,
                )
            rev = lot_cache[cache_key]
            parsed_cycle = ExpiryCycle(exp_cycle) if exp_cycle is not None else None
            return rev, parsed_cycle

        rows: list[OptionChainScanRow] = []
        bounded_limit = max(1, min(limit, 500))

        if cadence_sec < 60:
            if parquet_store is None:
                return OptionChainScanResult(
                    underlying_symbol=underlying_row.canonical_symbol,
                    expiry_date=effective_expiry,
                    cadence_sec=cadence_sec,
                    source_id=source_id,
                    source_name=(
                        authorized_sources[0][0].provider_name
                        if len(authorized_sources) == 1
                        else None
                    ),
                    total_rows=0,
                    unavailable_reason="Sub-minute Parquet archive store not configured",
                    rows=[],
                )
            engine = DuckDBQueryEngine(parquet_store, session=session)
            for auth_src, auth_prof in authorized_sources:
                qa_status, qa_notes = _assess_source_quality(
                    session, source_id=auth_src.source_id, dataset_type="OPTION_CHAIN_SUBMINUTE"
                )
                raw_rows = engine.query_option_chain_subminute(
                    source_id=auth_src.source_id,
                    cadence_sec=cadence_sec,
                    profile=auth_prof,
                    limit=bounded_limit,
                )
                for r in raw_rows:
                    canon = str(r["canonical_symbol"])
                    parts = canon.split(":")
                    if len(parts) >= 3 and parts[2] != normalized_symbol:
                        continue
                    row_exp = date.fromisoformat(str(r["expiry_date"]))
                    if effective_expiry is not None and row_exp != effective_expiry:
                        continue
                    row_strike = Decimal(str(r["strike_price"]))
                    if (
                        selected_strikes_filter is not None
                        and row_strike not in selected_strikes_filter
                    ):
                        continue
                    ts_exch = datetime.fromtimestamp(int(r["ts_exchange_ns"]) / 1e9, tz=UTC)
                    if as_of_date is not None and ts_exch > _as_of_utc_end(as_of_date):
                        continue
                    ts_rcpt = (
                        datetime.fromtimestamp(int(r["ts_receipt_ns"]) / 1e9, tz=UTC)
                        if r.get("ts_receipt_ns") is not None
                        else None
                    )
                    lot_rev, exp_cycle = _resolve_for_contract(
                        canon, ts_exch.astimezone(_IST).date(), row_exp
                    )
                    rows.append(
                        OptionChainScanRow(
                            ts_exchange_utc=ts_exch,
                            ts_receipt_utc=ts_rcpt,
                            underlying_symbol=underlying_row.canonical_symbol,
                            canonical_symbol=canon,
                            expiry_date=row_exp,
                            strike_price=row_strike,
                            contract_type=r["contract_type"],
                            underlying_spot=Decimal(str(r["underlying_spot"])),
                            bid_px=(
                                Decimal(str(r["bid_px"])) if r.get("bid_px") is not None else None
                            ),
                            ask_px=(
                                Decimal(str(r["ask_px"])) if r.get("ask_px") is not None else None
                            ),
                            last_px=(
                                Decimal(str(r["last_px"]))
                                if r.get("last_px") is not None
                                else None
                            ),
                            volume=int(r["volume"]) if r.get("volume") is not None else None,
                            open_interest=(
                                int(r["open_interest"])
                                if r.get("open_interest") is not None
                                else None
                            ),
                            source_id=auth_src.source_id,
                            source_name=auth_src.provider_name,
                            cadence_sec=int(r["cadence_sec"]),
                            data_quality_status=qa_status,
                            quality_notes=qa_notes,
                            historical_lot_size=lot_rev.lot_size if lot_rev else None,
                            lot_size_source=lot_rev.lot_size_source if lot_rev else "UNVERIFIED",
                            expiry_cycle=exp_cycle,
                            verification_status=(
                                lot_rev.verification_status
                                if lot_rev
                                else VerificationStatus.UNVERIFIED
                            ),
                            is_synthetic=auth_src.is_synthetic,
                        )
                    )
        else:
            stmt = (
                select(OptionChainSnapshotModel, InstrumentModel, DataSourceModel)
                .join(
                    InstrumentModel,
                    OptionChainSnapshotModel.instrument_id == InstrumentModel.instrument_id,
                )
                .join(
                    DataSourceModel,
                    OptionChainSnapshotModel.source_id == DataSourceModel.source_id,
                )
                .where(
                    OptionChainSnapshotModel.underlying_id == underlying_row.instrument_id,
                    OptionChainSnapshotModel.cadence_sec == cadence_sec,
                    OptionChainSnapshotModel.source_id.in_(list(authorized_by_id.keys())),
                )
                .order_by(
                    OptionChainSnapshotModel.ts_exchange_utc.asc(),
                    OptionChainSnapshotModel.strike_price.asc(),
                    OptionChainSnapshotModel.contract_type.asc(),
                )
                .limit(bounded_limit)
            )
            if effective_expiry is not None:
                stmt = stmt.where(OptionChainSnapshotModel.expiry_date == effective_expiry)
            if selected_strikes_filter is not None:
                stmt = stmt.where(
                    OptionChainSnapshotModel.strike_price.in_(list(selected_strikes_filter))
                )
            if as_of_date is not None:
                cutoff = _as_of_utc_end(as_of_date)
                stmt = stmt.where(OptionChainSnapshotModel.ts_exchange_utc <= cutoff)

            qa_cache: dict[
                UUID, tuple[Literal["CLEAN", "DEGRADED", "STALE", "GAP_AFFECTED"], str]
            ] = {}
            for snap, inst, src in session.execute(stmt).all():
                if src.source_id not in qa_cache:
                    qa_cache[src.source_id] = _assess_source_quality(
                        session,
                        source_id=src.source_id,
                        dataset_type="OPTION_CHAIN_BASELINE",
                    )
                qa_status, qa_notes = qa_cache[src.source_id]
                lot_rev, exp_cycle = _resolve_for_contract(
                    inst.canonical_symbol,
                    snap.ts_exchange_utc.astimezone(_IST).date(),
                    snap.expiry_date,
                )
                rows.append(
                    OptionChainScanRow(
                        ts_exchange_utc=snap.ts_exchange_utc,
                        ts_receipt_utc=snap.ts_receipt_utc,
                        underlying_symbol=underlying_row.canonical_symbol,
                        canonical_symbol=inst.canonical_symbol,
                        expiry_date=snap.expiry_date,
                        strike_price=snap.strike_price,
                        contract_type="CE" if snap.contract_type == "CE" else "PE",
                        underlying_spot=snap.underlying_spot,
                        bid_px=snap.bid_px,
                        ask_px=snap.ask_px,
                        last_px=snap.last_px,
                        volume=snap.volume,
                        open_interest=snap.open_interest,
                        source_id=src.source_id,
                        source_name=src.provider_name,
                        cadence_sec=snap.cadence_sec,
                        data_quality_status=qa_status,
                        quality_notes=qa_notes,
                        historical_lot_size=lot_rev.lot_size if lot_rev else None,
                        lot_size_source=lot_rev.lot_size_source if lot_rev else "UNVERIFIED",
                        expiry_cycle=exp_cycle,
                        verification_status=(
                            lot_rev.verification_status
                            if lot_rev
                            else VerificationStatus.UNVERIFIED
                        ),
                        is_synthetic=src.is_synthetic,
                    )
                )

        rows.sort(
            key=lambda r: (
                r.ts_exchange_utc,
                r.expiry_date,
                r.strike_price,
                r.contract_type,
            )
        )
        return OptionChainScanResult(
            underlying_symbol=underlying_row.canonical_symbol,
            expiry_date=effective_expiry,
            cadence_sec=cadence_sec,
            source_id=source_id,
            source_name=(
                authorized_sources[0][0].provider_name if len(authorized_sources) == 1 else None
            ),
            total_rows=len(rows[:bounded_limit]),
            unavailable_reason=(
                None if rows else "No committed option-chain snapshots matched query"
            ),
            rows=rows[:bounded_limit],
        )
