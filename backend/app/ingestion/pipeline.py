"""Deterministic ingestion pipeline connecting MarketDataPort, QA, TimescaleDB & Parquet."""

import contextlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import polars as pl
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.exceptions import CapabilityError, ImmutableBatchConflictError
from backend.app.db.models import (
    DataCapabilityProfileModel,
    DataQualityEventModel,
    DataSourceModel,
    DerivativesContractModel,
    ExchangeSessionModel,
    IngestionBatchModel,
    InstrumentModel,
    InstrumentSnapshotModel,
    LotSizeHistoryModel,
    OhlcvBarModel,
    OptionChainSnapshotModel,
    ProviderEntitlementModel,
)
from backend.app.domain.capabilities import FeatureCapability, ProviderEntitlement
from backend.app.domain.enums import (
    AssetClass,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
)
from backend.app.ingestion.fixtures import (
    SyntheticMarketDataAdapter,
    build_synthetic_instruments,
    build_synthetic_l1_bbo_only_fixture,
    build_synthetic_l1_trades_fixture,
    build_synthetic_l2_fixture,
    build_synthetic_l3_fixture,
    build_synthetic_ohlcv_fixture,
    synthetic_uuid,
)
from backend.app.ingestion.port import MarketDataPort
from backend.app.ingestion.qa import (
    DataQualityReport,
    compute_sha256_bytes,
    run_bbo_qa,
    run_l2_qa,
    run_l3_qa,
    run_ohlcv_qa,
    run_option_chain_qa,
    run_trade_qa,
)
from backend.app.storage.parquet_store import (
    DatasetType,
    ParquetArchiveStore,
    compute_file_sha256,
)

_RESYNC_NS = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BatchIngestResult:
    """Summary of an executed ingestion batch."""

    batch_id: UUID
    dataset_kind: str
    storage_backend: str
    row_count: int
    checksum_sha256: str
    file_manifest: list[dict[str, Any]]
    quality_report: DataQualityReport


@dataclass(frozen=True)
class OrphanedParquetFile:
    """Audit descriptor for an uncommitted, incomplete-staging, or quarantined Parquet file."""

    relative_path: str
    dataset_type: str
    batch_id_hint: str | None
    status: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class BatchReconciliationReport:
    """Result of comparing committed ingestion_batches against physical Parquet storage."""

    committed_file_count: int
    incomplete_batch_count: int
    missing_committed_files: list[str]
    orphaned_files: list[OrphanedParquetFile]
    quarantined_count: int
    cleaned_staging_count: int

    @property
    def has_active_inconsistency(self) -> bool:
        """Return True if uncommitted orphans, staging files, incomplete or missing files exist."""
        if self.incomplete_batch_count > 0 or self.missing_committed_files:
            return True
        return any(
            o.status in ("UNCOMMITTED_ORPHAN", "INCOMPLETE_STAGING") for o in self.orphaned_files
        )


def _extract_batch_id_hint(filename: str) -> str | None:
    if filename.startswith("part-") and filename.endswith(".parquet"):
        candidate = filename[5:-8]
        with contextlib.suppress(ValueError):
            return str(UUID(candidate))
    return None


def _read_parquet_source_id_hint(path: Path) -> UUID | None:
    with contextlib.suppress(Exception):
        df = pl.read_parquet(path, columns=["source_id"], n_rows=1)
        if df.height > 0:
            raw = df["source_id"][0]
            if raw:
                return UUID(str(raw))
    return None


def detect_orphaned_parquet_batches(
    session: Session, parquet_store: ParquetArchiveStore
) -> BatchReconciliationReport:
    """Inspect committed DB manifests vs. physical Parquet files without mutating disk."""
    all_pq_batches = (
        session.execute(
            select(IngestionBatchModel).where(IngestionBatchModel.storage_backend == "PARQUET")
        )
        .scalars()
        .all()
    )
    committed_paths: set[str] = set()
    incomplete_count = 0
    for batch in all_pq_batches:
        if batch.publication_status == "COMMITTED":
            for entry in batch.file_manifest or []:
                rel = str(entry.get("relative_path", ""))
                if rel:
                    committed_paths.add(rel)
        else:
            incomplete_count += 1

    missing_committed: list[str] = []
    for rel in sorted(committed_paths):
        path = parquet_store.resolve_safe_path(rel)
        if not path.exists() or not path.is_file():
            missing_committed.append(rel)

    orphans: list[OrphanedParquetFile] = []
    for ds_type, abs_path, rel_posix in parquet_store.list_active_parquet_files():
        if rel_posix not in committed_paths:
            orphans.append(
                OrphanedParquetFile(
                    relative_path=rel_posix,
                    dataset_type=ds_type.value,
                    batch_id_hint=_extract_batch_id_hint(abs_path.name),
                    status="UNCOMMITTED_ORPHAN",
                    sha256=compute_file_sha256(abs_path),
                    size_bytes=abs_path.stat().st_size,
                )
            )

    for st_path in parquet_store.list_staging_files():
        rel_st = st_path.relative_to(parquet_store.root_dir).as_posix()
        ds_hint = rel_st.split("/", 1)[0] if "/" in rel_st else "unknown"
        orphans.append(
            OrphanedParquetFile(
                relative_path=rel_st,
                dataset_type=ds_hint,
                batch_id_hint=None,
                status="INCOMPLETE_STAGING",
                sha256=compute_file_sha256(st_path),
                size_bytes=st_path.stat().st_size,
            )
        )

    for q_ds, q_path, q_rel in parquet_store.list_quarantined_parquet_files():
        orphans.append(
            OrphanedParquetFile(
                relative_path=q_rel,
                dataset_type=q_ds,
                batch_id_hint=_extract_batch_id_hint(q_path.name),
                status="QUARANTINED_ORPHAN",
                sha256=compute_file_sha256(q_path),
                size_bytes=q_path.stat().st_size,
            )
        )

    return BatchReconciliationReport(
        committed_file_count=len(committed_paths),
        incomplete_batch_count=incomplete_count,
        missing_committed_files=missing_committed,
        orphaned_files=orphans,
        quarantined_count=sum(1 for o in orphans if o.status == "QUARANTINED_ORPHAN"),
        cleaned_staging_count=0,
    )


def reconcile_orphaned_parquet_batches(
    session: Session,
    parquet_store: ParquetArchiveStore,
    *,
    quarantine_orphans: bool = True,
) -> BatchReconciliationReport:
    """Identify and safely quarantine uncommitted orphan files without touching committed data."""
    # Mark any stale STAGED batches in DB as ORPHANED
    staged_batches = (
        session.execute(
            select(IngestionBatchModel).where(IngestionBatchModel.publication_status == "STAGED")
        )
        .scalars()
        .all()
    )
    for sb in staged_batches:
        sb.publication_status = "ORPHANED"

    # Clean abandoned staging files strictly; never touch committed files
    cleaned_staging = 0
    for st_path in parquet_store.list_staging_files():
        with contextlib.suppress(OSError):
            st_path.unlink(missing_ok=True)
            cleaned_staging += 1

    # Double-check committed set before touching any active file
    committed_manifests: Any = (
        session.execute(
            select(IngestionBatchModel.file_manifest).where(
                IngestionBatchModel.storage_backend == "PARQUET",
                IngestionBatchModel.publication_status == "COMMITTED",
            )
        )
        .scalars()
        .all()
    )
    committed_paths: set[str] = {
        str(entry.get("relative_path", ""))
        for manifest in committed_manifests
        for entry in (manifest or [])
        if isinstance(entry, dict) and entry.get("relative_path")
    }

    quarantined_now = 0
    for ds_type, abs_path, rel_posix in parquet_store.list_active_parquet_files():
        if rel_posix in committed_paths:
            continue
        src_hint = _read_parquet_source_id_hint(abs_path)
        sha = compute_file_sha256(abs_path)
        if quarantine_orphans:
            parquet_store.quarantine_orphan_file(rel_posix)
            quarantined_now += 1
        if src_hint is not None and session.get(DataSourceModel, src_hint) is not None:
            ev_id = uuid5(_RESYNC_NS, f"orphan.{rel_posix}.{sha}")
            if session.get(DataQualityEventModel, ev_id) is None:
                session.add(
                    DataQualityEventModel(
                        quality_event_id=ev_id,
                        source_id=src_hint,
                        dataset_type=ds_type.value,
                        event_ts_utc=datetime.now(UTC),
                        event_type="ORPHANED_BATCH",
                        severity="WARN",
                        description=(
                            f"Uncommitted Parquet file '{rel_posix}' (sha256={sha[:16]}) "
                            f"reconciled as {'QUARANTINED' if quarantine_orphans else 'OPEN'}"
                        ),
                        recovery_status="QUARANTINED" if quarantine_orphans else "OPEN",
                    )
                )

    session.commit()
    post_report = detect_orphaned_parquet_batches(session, parquet_store)
    return BatchReconciliationReport(
        committed_file_count=post_report.committed_file_count,
        incomplete_batch_count=post_report.incomplete_batch_count,
        missing_committed_files=post_report.missing_committed_files,
        orphaned_files=post_report.orphaned_files,
        quarantined_count=quarantined_now or post_report.quarantined_count,
        cleaned_staging_count=cleaned_staging,
    )


def _upsert_stmt(
    session: Session, model: type[Any], values: list[dict[str, Any]], pk_cols: list[str]
) -> Any:
    """Build dialect-aware ON CONFLICT DO NOTHING insert for idempotent deterministic loads."""
    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
    if dialect == "postgresql":
        return (
            postgresql.insert(model)
            .values(values)
            .on_conflict_do_nothing(index_elements=pk_cols)
        )
    return sqlite.insert(model).values(values).on_conflict_do_nothing(index_elements=pk_cols)


def record_stream_resynchronization(
    session: Session,
    *,
    source_id: UUID,
    dataset_type: DatasetType | str,
    canonical_symbol: str,
    resync_ts_utc: datetime,
    resync_ref: str,
    description: str = "Explicit stream resynchronization completed",
) -> int:
    """Resolve OPEN SEQ_GAP events for an exact (source, dataset_type, symbol) stream."""
    if resync_ts_utc.tzinfo is None:
        raise ValueError("resync_ts_utc must be timezone-aware UTC")
    utc_ts = resync_ts_utc.astimezone(UTC)
    stream_name = (
        dataset_type.value if isinstance(dataset_type, DatasetType) else str(dataset_type).strip()
    )
    if not stream_name:
        raise ValueError("dataset_type must be non-empty for stream-isolated resynchronization")

    open_gaps = (
        session.execute(
            select(DataQualityEventModel).where(
                DataQualityEventModel.source_id == source_id,
                DataQualityEventModel.dataset_type == stream_name,
                DataQualityEventModel.canonical_symbol == canonical_symbol,
                DataQualityEventModel.event_type == "SEQ_GAP",
                DataQualityEventModel.recovery_status == "OPEN",
            )
        )
        .scalars()
        .all()
    )
    for gap_row in open_gaps:
        gap_row.recovery_status = "RESYNCHRONIZED"
        gap_row.resolved_ts_utc = utc_ts
        gap_row.resync_ref = resync_ref

    resync_event_id = uuid5(
        _RESYNC_NS,
        f"resync.{source_id}.{stream_name}.{canonical_symbol}.{utc_ts.isoformat()}.{resync_ref}",
    )
    if session.get(DataQualityEventModel, resync_event_id) is None:
        session.add(
            DataQualityEventModel(
                quality_event_id=resync_event_id,
                source_id=source_id,
                dataset_type=stream_name,
                canonical_symbol=canonical_symbol,
                event_ts_utc=utc_ts,
                event_type="RESYNC_COMPLETED",
                severity="INFO",
                description=(
                    f"{description} [stream={stream_name}] "
                    f"(ref={resync_ref}, resolved_gaps={len(open_gaps)})"
                ),
                recovery_status="RESYNCHRONIZED",
                resolved_ts_utc=utc_ts,
                resync_ref=resync_ref,
            )
        )
    session.commit()
    return len(open_gaps)


class IngestionPipeline:
    """Orchestrates capability-gated, entitlement-verified, QA-checked deterministic ingestion."""

    def __init__(self, session: Session, parquet_store: ParquetArchiveStore) -> None:
        self._session = session
        self._parquet_store = parquet_store

    def register_source_and_entitlement(
        self,
        *,
        adapter: MarketDataPort,
        entitlement: ProviderEntitlement,
    ) -> None:
        """Persist DataSource, DataCapabilityProfile, and ProviderEntitlement idempotently."""
        profile = adapter.capability_profile
        entitlement.validate_matches_source(profile.source_id)

        existing_source = self._session.get(DataSourceModel, profile.source_id)
        if existing_source is None:
            self._session.add(
                DataSourceModel(
                    source_id=profile.source_id,
                    provider_name=adapter.provider_name,
                    capability_tier=profile.capability_tier.value,
                    default_granularity=(
                        "MBO"
                        if profile.order_event_stream_available
                        else (
                            f"MBP_{profile.depth_levels}"
                            if profile.depth_levels >= 2
                            else ("TICK" if profile.trade_data_available else "1m")
                        )
                    ),
                    is_synthetic=adapter.is_synthetic,
                    notes=(
                        "Deterministic synthetic test source (non-commercial)."
                        if adapter.is_synthetic
                        else f"External source ({adapter.provider_name}); see entitlement."
                    ),
                )
            )
            self._session.flush()
        if self._session.get(DataCapabilityProfileModel, profile.profile_id) is None:
            self._session.add(
                DataCapabilityProfileModel(
                    profile_id=profile.profile_id,
                    source_id=profile.source_id,
                    venue=profile.venue,
                    segment=profile.segment,
                    instrument_id=profile.instrument_id,
                    capability_tier=profile.capability_tier.value,
                    trade_data_available=profile.trade_data_available,
                    bbo_quotes_available=profile.bbo_quotes_available,
                    aggressor_side_available=profile.aggressor_side_available,
                    depth_levels=profile.depth_levels,
                    snapshot_cadence_ms=profile.snapshot_cadence_ms,
                    order_event_stream_avail=profile.order_event_stream_available,
                    option_chain_available=profile.option_chain_available,
                    supported_option_chain_cadences_sec=list(
                        profile.supported_option_chain_cadences_sec
                    ),
                    historical_depth_available=profile.historical_depth_available,
                    historical_trade_available=profile.historical_trade_available,
                    effective_from=profile.effective_from,
                    effective_to=profile.effective_to,
                    entitlement_status=profile.entitlement_status.value,
                )
            )
        if self._session.get(ProviderEntitlementModel, entitlement.entitlement_id) is None:
            self._session.add(
                ProviderEntitlementModel(
                    entitlement_id=entitlement.entitlement_id,
                    source_id=entitlement.source_id,
                    data_product=entitlement.data_product,
                    permitted_use=entitlement.permitted_use,
                    permitted_storage=entitlement.permitted_storage,
                    permitted_display=entitlement.permitted_display,
                    permitted_simulation=entitlement.permitted_simulation,
                    redistribution_allowed=entitlement.redistribution_allowed,
                    retention_limit_days=entitlement.retention_limit_days,
                    agreement_reference=entitlement.agreement_reference,
                    approval_status=entitlement.approval_status.value,
                    effective_from=entitlement.effective_from,
                    effective_to=entitlement.effective_to,
                )
            )
        self._session.commit()

    def _resolve_entitlement(
        self, source_id: UUID, explicit_entitlement: ProviderEntitlement | None
    ) -> ProviderEntitlement:
        if explicit_entitlement is not None:
            explicit_entitlement.validate_matches_source(source_id)
            return explicit_entitlement
        row = self._session.execute(
            select(ProviderEntitlementModel).where(
                ProviderEntitlementModel.source_id == source_id
            )
        ).scalar_one_or_none()
        if row is None:
            raise CapabilityError(
                f"No ProviderEntitlement registered for source '{source_id}'",
                code="ENTITLEMENT_NOT_REGISTERED",
            )
        return ProviderEntitlement(
            entitlement_id=row.entitlement_id,
            source_id=row.source_id,
            data_product=row.data_product,
            permitted_use=row.permitted_use,
            permitted_storage=row.permitted_storage,
            permitted_display=row.permitted_display,
            permitted_simulation=row.permitted_simulation,
            redistribution_allowed=row.redistribution_allowed,
            retention_limit_days=row.retention_limit_days,
            agreement_reference=row.agreement_reference,
            approval_status=EntitlementApprovalStatus(row.approval_status),
            effective_from=row.effective_from,
            effective_to=row.effective_to,
        )

    def _record_batch_and_issues(
        self,
        *,
        batch_id: UUID,
        source_id: UUID,
        storage_backend: str,
        storage_uri: str,
        data_start_utc: datetime,
        data_end_utc: datetime,
        checksum_sha256: str,
        file_manifest: list[dict[str, Any]],
        qa: DataQualityReport,
    ) -> None:
        existing = self._session.get(IngestionBatchModel, batch_id)
        if existing is not None:
            if (
                existing.publication_status != "COMMITTED"
                or existing.checksum_sha256 != checksum_sha256
                or existing.row_count != qa.row_count
            ):
                raise ImmutableBatchConflictError(
                    f"Immutable batch '{batch_id}' already exists with status="
                    f"{existing.publication_status} (existing sha256={existing.checksum_sha256}, "
                    f"new={checksum_sha256})"
                )
            return

        self._session.add(
            IngestionBatchModel(
                batch_id=batch_id,
                source_id=source_id,
                storage_backend=storage_backend,
                storage_uri=storage_uri,
                data_start_utc=data_start_utc,
                data_end_utc=data_end_utc,
                row_count=qa.row_count,
                checksum_sha256=checksum_sha256,
                publication_status="COMMITTED",
                file_manifest=file_manifest,
                quality_summary=qa.to_summary_dict(),
            )
        )
        for idx, issue in enumerate(qa.issues):
            ev_id = synthetic_uuid(f"qa.{batch_id}.{idx}")
            if self._session.get(DataQualityEventModel, ev_id) is None:
                self._session.add(
                    DataQualityEventModel(
                        quality_event_id=ev_id,
                        source_id=issue.source_id,
                        dataset_type=issue.dataset_type,
                        canonical_symbol=issue.canonical_symbol,
                        event_ts_utc=issue.event_ts_utc,
                        event_type=issue.event_type,
                        severity=issue.severity,
                        description=issue.description,
                        recovery_status="OPEN",
                    )
                )
        self._session.flush()

    def _open_verification_session(self) -> Session:
        """Open a fresh Session bound to the underlying Engine for commit verification."""
        bind = self._session.get_bind()
        if isinstance(bind, Engine):
            return Session(bind)
        return Session(bind.engine)

    def _reconcile_failed_commit_outcome(
        self, newly_promoted_by_batch: dict[UUID, list[Path]]
    ) -> None:
        """Verify server commit state on a fresh connection before removing promoted files."""
        if not newly_promoted_by_batch:
            return
        try:
            verify_session = self._open_verification_session()
        except (SQLAlchemyError, OSError) as exc:
            logger.warning(
                "Commit outcome verification unavailable; preserving promoted Parquet files for "
                "startup reconciliation",
                extra={"error": str(exc), "batches": [str(b) for b in newly_promoted_by_batch]},
            )
            return

        try:
            with verify_session:
                committed_rows = verify_session.execute(
                    select(
                        IngestionBatchModel.batch_id,
                        IngestionBatchModel.file_manifest,
                    ).where(
                        IngestionBatchModel.storage_backend == "PARQUET",
                        IngestionBatchModel.publication_status == "COMMITTED",
                    )
                ).all()
                committed_batch_ids: set[UUID] = {row[0] for row in committed_rows}
                committed_rel_paths: set[str] = set()
                for _bid, manifest in committed_rows:
                    if not isinstance(manifest, list):
                        continue
                    for entry in manifest:
                        if isinstance(entry, dict) and entry.get("relative_path"):
                            committed_rel_paths.add(str(entry["relative_path"]))

                for batch_id, paths in newly_promoted_by_batch.items():
                    if batch_id in committed_batch_ids:
                        logger.warning(
                            "Commit confirmed on server after exception; preserving committed "
                            "Parquet files",
                            extra={"batch_id": str(batch_id), "file_count": len(paths)},
                        )
                        continue
                    for path in paths:
                        try:
                            rel = (
                                path.resolve()
                                .relative_to(self._parquet_store.root_dir)
                                .as_posix()
                            )
                        except ValueError:
                            rel = ""
                        if rel and rel in committed_rel_paths:
                            continue
                        with contextlib.suppress(OSError):
                            path.unlink(missing_ok=True)
        except (SQLAlchemyError, OSError) as exc:
            logger.warning(
                "Commit outcome query failed; preserving promoted Parquet files for startup "
                "reconciliation",
                extra={"error": str(exc), "batches": [str(b) for b in newly_promoted_by_batch]},
            )

    def ingest_adapter(
        self,
        *,
        adapter: MarketDataPort,
        entitlement: ProviderEntitlement | None = None,
        as_of_date: date | None = None,
        venue: str = "NSE",
        base_symbol: str = "NIFTY",
        batch_seed: str = "default",
    ) -> list[BatchIngestResult]:
        """Ingest all supported datasets after capability and contractual storage checks."""
        profile = adapter.capability_profile
        if profile.entitlement_status != EntitlementVerificationStatus.VERIFIED:
            profile.require(FeatureCapability.COARSE_VOLUME_PROFILE)

        resolved_entitlement = self._resolve_entitlement(profile.source_id, entitlement)
        check_date = as_of_date or datetime.now(UTC).date()
        resolved_entitlement.require_storage_allowed(check_date, source_id=profile.source_id)

        newly_promoted_by_batch: dict[UUID, list[Path]] = {}
        try:
            results = self._execute_ingest_stages(
                adapter=adapter,
                venue=venue,
                base_symbol=base_symbol,
                batch_seed=batch_seed,
                newly_promoted_by_batch=newly_promoted_by_batch,
            )
            self._session.commit()
        except Exception:
            if self._session.in_transaction():
                with contextlib.suppress(SQLAlchemyError):
                    self._session.rollback()
            self._reconcile_failed_commit_outcome(newly_promoted_by_batch)
            raise
        return results

    def _execute_ingest_stages(
        self,
        *,
        adapter: MarketDataPort,
        venue: str,
        base_symbol: str,
        batch_seed: str,
        newly_promoted_by_batch: dict[UUID, list[Path]],
    ) -> list[BatchIngestResult]:
        profile = adapter.capability_profile
        results: list[BatchIngestResult] = []

        # 1. OHLCV bars -> PostgreSQL / TimescaleDB
        ohlcv_rows = adapter.load_ohlcv()
        if ohlcv_rows:
            qa = run_ohlcv_qa(ohlcv_rows, profile.source_id)
            serialized = json.dumps(
                [r.model_dump(mode="json") for r in ohlcv_rows], sort_keys=True
            ).encode("utf-8")
            checksum = compute_sha256_bytes(serialized)
            batch_id = synthetic_uuid(f"batch.ohlcv.{profile.source_id}.{batch_seed}")
            db_values = [
                {
                    "ts_exchange_utc": r.ts_exchange_utc,
                    "ts_receipt_utc": r.ts_receipt_utc,
                    "instrument_id": r.instrument_id,
                    "timeframe": r.timeframe,
                    "source_id": r.source_id,
                    "raw_source_ref": r.raw_source_ref,
                    "open": r.open,
                    "high": r.high,
                    "low": r.low,
                    "close": r.close,
                    "volume": r.volume,
                    "open_interest": r.open_interest,
                    "vwap": r.vwap,
                    "quality_flags": qa.per_record_flags[idx],
                }
                for idx, r in enumerate(ohlcv_rows)
            ]
            manifest = [
                {
                    "relative_path": "table://ohlcv_bars",
                    "row_count": len(ohlcv_rows),
                    "sha256": checksum,
                }
            ]
            self._session.execute(
                _upsert_stmt(
                    self._session,
                    OhlcvBarModel,
                    db_values,
                    ["instrument_id", "timeframe", "ts_exchange_utc", "source_id"],
                )
            )
            self._record_batch_and_issues(
                batch_id=batch_id,
                source_id=profile.source_id,
                storage_backend="TIMESCALEDB",
                storage_uri="table://ohlcv_bars",
                data_start_utc=min(r.ts_exchange_utc for r in ohlcv_rows),
                data_end_utc=max(r.ts_exchange_utc for r in ohlcv_rows),
                checksum_sha256=checksum,
                file_manifest=manifest,
                qa=qa,
            )
            results.append(
                BatchIngestResult(
                    batch_id=batch_id,
                    dataset_kind="ohlcv_bars",
                    storage_backend="TIMESCALEDB",
                    row_count=len(ohlcv_rows),
                    checksum_sha256=checksum,
                    file_manifest=manifest,
                    quality_report=qa,
                )
            )

        # 2. Option-chain snapshots (>= 60s -> TimescaleDB, < 60s -> Parquet)
        chain_rows = adapter.load_option_chain()
        if chain_rows:
            for cadence in sorted({r.cadence_sec for r in chain_rows}):
                profile.require_option_chain(cadence_sec=cadence)
            ts_rows = [r for r in chain_rows if r.cadence_sec >= 60]
            pq_rows = [r for r in chain_rows if r.cadence_sec < 60]

            if ts_rows:
                qa_ts = run_option_chain_qa(ts_rows, profile.source_id)
                serialized = json.dumps(
                    [r.model_dump(mode="json") for r in ts_rows], sort_keys=True
                ).encode("utf-8")
                checksum = compute_sha256_bytes(serialized)
                batch_id = synthetic_uuid(f"batch.optchain.ts.{profile.source_id}.{batch_seed}")
                manifest = [
                    {
                        "relative_path": "table://option_chain_snapshots",
                        "row_count": len(ts_rows),
                        "sha256": checksum,
                    }
                ]
                self._session.execute(
                    _upsert_stmt(
                        self._session,
                        OptionChainSnapshotModel,
                        [
                            {
                                "ts_exchange_utc": r.ts_exchange_utc,
                                "ts_receipt_utc": r.ts_receipt_utc,
                                "instrument_id": r.instrument_id,
                                "underlying_id": r.underlying_id,
                                "source_id": r.source_id,
                                "cadence_sec": r.cadence_sec,
                                "expiry_date": r.expiry_date,
                                "strike_price": r.strike_price,
                                "contract_type": r.contract_type,
                                "underlying_spot": r.underlying_spot,
                                "synthetic_fut": r.synthetic_fut,
                                "bid_px": r.bid_px,
                                "ask_px": r.ask_px,
                                "last_px": r.last_px,
                                "volume": r.volume,
                                "open_interest": r.open_interest,
                                "iv": r.iv,
                                "delta": r.delta,
                                "gamma": r.gamma,
                                "theta": r.theta,
                                "vega": r.vega,
                                "rho": r.rho,
                                "greeks_inferred": r.greeks_inferred,
                                "calculation_version": r.calculation_version,
                            }
                            for r in ts_rows
                        ],
                        ["instrument_id", "cadence_sec", "ts_exchange_utc", "source_id"],
                    )
                )
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="TIMESCALEDB",
                    storage_uri="table://option_chain_snapshots",
                    data_start_utc=min(r.ts_exchange_utc for r in ts_rows),
                    data_end_utc=max(r.ts_exchange_utc for r in ts_rows),
                    checksum_sha256=checksum,
                    file_manifest=manifest,
                    qa=qa_ts,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="option_chain_snapshots",
                        storage_backend="TIMESCALEDB",
                        row_count=len(ts_rows),
                        checksum_sha256=checksum,
                        file_manifest=manifest,
                        quality_report=qa_ts,
                    )
                )

            if pq_rows:
                qa_pq = run_option_chain_qa(
                    pq_rows, profile.source_id, dataset_type="option_chain_subminute"
                )
                batch_id = synthetic_uuid(f"batch.optchain.pq.{profile.source_id}.{batch_seed}")
                write_res = self._parquet_store.write_option_chain_subminute(
                    records=pq_rows, venue=venue, base_symbol=base_symbol, batch_id=batch_id
                )
                if write_res.newly_promoted_paths:
                    newly_promoted_by_batch.setdefault(batch_id, []).extend(
                        write_res.newly_promoted_paths
                    )
                manifest = write_res.to_manifest_list()
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=f"manifest://option_chain_subminute/{batch_id}",
                    data_start_utc=min(r.ts_exchange_utc for r in pq_rows),
                    data_end_utc=max(r.ts_exchange_utc for r in pq_rows),
                    checksum_sha256=write_res.aggregate_sha256,
                    file_manifest=manifest,
                    qa=qa_pq,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="option_chain_subminute",
                        storage_backend="PARQUET",
                        row_count=write_res.total_row_count,
                        checksum_sha256=write_res.aggregate_sha256,
                        file_manifest=manifest,
                        quality_report=qa_pq,
                    )
                )

        # 3. L1+ Trade prints -> Parquet
        if profile.supports(FeatureCapability.TICK_EXACT_VOLUME_PROFILE)[0]:
            trades = adapter.load_trades()
            if trades:
                qa = run_trade_qa(trades, profile.source_id)
                batch_id = synthetic_uuid(f"batch.trades.{profile.source_id}.{batch_seed}")
                write_res = self._parquet_store.write_tick_trades(
                    records=trades,
                    venue=venue,
                    base_symbol=base_symbol,
                    batch_id=batch_id,
                    record_flags=qa.per_record_flags,
                )
                if write_res.newly_promoted_paths:
                    newly_promoted_by_batch.setdefault(batch_id, []).extend(
                        write_res.newly_promoted_paths
                    )
                manifest = write_res.to_manifest_list()
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=f"manifest://tick_trades/{batch_id}",
                    data_start_utc=min(r.ts_exchange_utc for r in trades),
                    data_end_utc=max(r.ts_exchange_utc for r in trades),
                    checksum_sha256=write_res.aggregate_sha256,
                    file_manifest=manifest,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="tick_trades",
                        storage_backend="PARQUET",
                        row_count=write_res.total_row_count,
                        checksum_sha256=write_res.aggregate_sha256,
                        file_manifest=manifest,
                        quality_report=qa,
                    )
                )

        # 4. L1+ BBO quotes -> Parquet
        if profile.supports(FeatureCapability.SPREAD_QUOTE_MONITORING)[0]:
            bbo = adapter.load_bbo_quotes()
            if bbo:
                qa = run_bbo_qa(bbo, profile.source_id)
                batch_id = synthetic_uuid(f"batch.bbo.{profile.source_id}.{batch_seed}")
                write_res = self._parquet_store.write_bbo_quotes(
                    records=bbo,
                    venue=venue,
                    base_symbol=base_symbol,
                    batch_id=batch_id,
                    record_flags=qa.per_record_flags,
                )
                if write_res.newly_promoted_paths:
                    newly_promoted_by_batch.setdefault(batch_id, []).extend(
                        write_res.newly_promoted_paths
                    )
                manifest = write_res.to_manifest_list()
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=f"manifest://bbo_quotes/{batch_id}",
                    data_start_utc=min(r.ts_exchange_utc for r in bbo),
                    data_end_utc=max(r.ts_exchange_utc for r in bbo),
                    checksum_sha256=write_res.aggregate_sha256,
                    file_manifest=manifest,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="bbo_quotes",
                        storage_backend="PARQUET",
                        row_count=write_res.total_row_count,
                        checksum_sha256=write_res.aggregate_sha256,
                        file_manifest=manifest,
                        quality_report=qa,
                    )
                )

        # 5. L2 MBP snapshots -> Parquet
        if profile.supports(FeatureCapability.L2_ORDERBOOK_ANALYTICS)[0]:
            l2_snaps = adapter.load_l2_snapshots()
            if l2_snaps:
                qa = run_l2_qa(l2_snaps, profile.source_id)
                batch_id = synthetic_uuid(f"batch.l2.{profile.source_id}.{batch_seed}")
                write_res = self._parquet_store.write_l2_snapshots(
                    records=l2_snaps,
                    venue=venue,
                    base_symbol=base_symbol,
                    batch_id=batch_id,
                    record_flags=qa.per_record_flags,
                )
                if write_res.newly_promoted_paths:
                    newly_promoted_by_batch.setdefault(batch_id, []).extend(
                        write_res.newly_promoted_paths
                    )
                manifest = write_res.to_manifest_list()
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=f"manifest://l2_orderbook_snapshots/{batch_id}",
                    data_start_utc=min(r.ts_exchange_utc for r in l2_snaps),
                    data_end_utc=max(r.ts_exchange_utc for r in l2_snaps),
                    checksum_sha256=write_res.aggregate_sha256,
                    file_manifest=manifest,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="l2_orderbook_snapshots",
                        storage_backend="PARQUET",
                        row_count=write_res.total_row_count,
                        checksum_sha256=write_res.aggregate_sha256,
                        file_manifest=manifest,
                        quality_report=qa,
                    )
                )

        # 6. L3 MBO order events -> Parquet
        if profile.supports(FeatureCapability.L3_ORDER_EVENT_REPLAY)[0]:
            l3_events = adapter.load_l3_events()
            if l3_events:
                qa = run_l3_qa(l3_events, profile.source_id)
                batch_id = synthetic_uuid(f"batch.l3.{profile.source_id}.{batch_seed}")
                write_res = self._parquet_store.write_l3_events(
                    records=l3_events,
                    venue=venue,
                    base_symbol=base_symbol,
                    batch_id=batch_id,
                    record_flags=qa.per_record_flags,
                )
                if write_res.newly_promoted_paths:
                    newly_promoted_by_batch.setdefault(batch_id, []).extend(
                        write_res.newly_promoted_paths
                    )
                manifest = write_res.to_manifest_list()
                self._record_batch_and_issues(
                    batch_id=batch_id,
                    source_id=profile.source_id,
                    storage_backend="PARQUET",
                    storage_uri=f"manifest://l3_orderbook_events/{batch_id}",
                    data_start_utc=min(r.ts_exchange_utc for r in l3_events),
                    data_end_utc=max(r.ts_exchange_utc for r in l3_events),
                    checksum_sha256=write_res.aggregate_sha256,
                    file_manifest=manifest,
                    qa=qa,
                )
                results.append(
                    BatchIngestResult(
                        batch_id=batch_id,
                        dataset_kind="l3_orderbook_events",
                        storage_backend="PARQUET",
                        row_count=write_res.total_row_count,
                        checksum_sha256=write_res.aggregate_sha256,
                        file_manifest=manifest,
                        quality_report=qa,
                    )
                )

        return results


def seed_synthetic_workspace(
    session: Session, parquet_store: ParquetArchiveStore
) -> list[BatchIngestResult]:
    """Seed deterministic synthetic instruments and OHLCV/L1/L2/L3 fixtures idempotently."""
    for spec in build_synthetic_instruments():
        if session.get(InstrumentModel, spec.instrument_id) is None:
            session.add(
                InstrumentModel(
                    instrument_id=spec.instrument_id,
                    canonical_symbol=spec.identifier.canonical_symbol,
                    venue=spec.identifier.venue,
                    segment=spec.segment,
                    asset_class=spec.identifier.asset_class.value,
                    base_symbol=spec.identifier.base_symbol,
                    quote_currency="INR",
                    tick_size=spec.tick_size,
                    is_active=True,
                )
            )
            session.flush()
            session.add(
                InstrumentSnapshotModel(
                    snapshot_id=synthetic_uuid(f"snap.{spec.instrument_id}"),
                    instrument_id=spec.instrument_id,
                    as_of_date=date(2026, 12, 7),
                    provider_id="SYNTHETIC_MASTER_SEED",
                    provider_token=f"SYNTH-{spec.identifier.base_symbol}",
                    lot_size=spec.lot_size,
                    tick_size=spec.tick_size,
                    metadata_json={"is_synthetic": True},
                )
            )
        if (
            spec.identifier.asset_class in (AssetClass.FUTURE, AssetClass.OPTION)
            and spec.underlying_id is not None
            and spec.contract_type is not None
            and spec.expiry_cycle is not None
            and spec.identifier.expiry_date is not None
            and session.get(DerivativesContractModel, spec.instrument_id) is None
        ):
            session.add(
                DerivativesContractModel(
                    instrument_id=spec.instrument_id,
                    underlying_id=spec.underlying_id,
                    contract_type=spec.contract_type.value,
                    expiry_date=spec.identifier.expiry_date,
                    expiry_cycle=spec.expiry_cycle.value,
                    strike_price=spec.identifier.strike_price,
                    exercise_style="EUROPEAN",
                    listing_date=date(2026, 10, 1),
                    is_expired=False,
                )
            )

    for sym, lot in (("NIFTY", 75), ("BANKNIFTY", 30)):
        existing_lot = session.execute(
            select(LotSizeHistoryModel).where(
                LotSizeHistoryModel.venue == "NSE",
                LotSizeHistoryModel.base_symbol == sym,
                LotSizeHistoryModel.effective_from == date(2026, 1, 1),
            )
        ).scalar_one_or_none()
        if existing_lot is None:
            session.add(
                LotSizeHistoryModel(
                    venue="NSE",
                    base_symbol=sym,
                    effective_from=date(2026, 1, 1),
                    lot_size=lot,
                    source_circular_ref="SYNTHETIC_PLACEHOLDER_PENDING_NSE_CIRCULAR",
                )
            )

    existing_sess = session.execute(
        select(ExchangeSessionModel).where(
            ExchangeSessionModel.venue == "NSE",
            ExchangeSessionModel.session_date == date(2026, 12, 7),
        )
    ).scalar_one_or_none()
    if existing_sess is None:
        session.add(
            ExchangeSessionModel(
                venue="NSE",
                session_date=date(2026, 12, 7),
                session_type="REGULAR",
                preopen_start_utc=datetime(2026, 12, 7, 3, 30, tzinfo=UTC),
                regular_start_utc=datetime(2026, 12, 7, 3, 45, tzinfo=UTC),
                regular_end_utc=datetime(2026, 12, 7, 10, 0, tzinfo=UTC),
                notes="Synthetic IST 09:15-15:30 converted to UTC",
            )
        )
    session.commit()

    pipeline = IngestionPipeline(session=session, parquet_store=parquet_store)
    adapters: list[SyntheticMarketDataAdapter] = [
        build_synthetic_ohlcv_fixture(),
        build_synthetic_l1_bbo_only_fixture(),
        build_synthetic_l1_trades_fixture(),
        build_synthetic_l2_fixture(),
        build_synthetic_l3_fixture(),
    ]
    all_results: list[BatchIngestResult] = []
    for adapter in adapters:
        pipeline.register_source_and_entitlement(adapter=adapter, entitlement=adapter.entitlement)
        all_results.extend(
            pipeline.ingest_adapter(
                adapter=adapter,
                entitlement=adapter.entitlement,
                as_of_date=date(2026, 12, 7),
                venue="NSE",
                base_symbol="NIFTY",
                batch_seed="v1",
            )
        )
    session.commit()
    return all_results
