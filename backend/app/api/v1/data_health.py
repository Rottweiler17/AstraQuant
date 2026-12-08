"""Read-only Data Health API endpoint combining PostgreSQL metadata and DuckDB Parquet stats."""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.db.models import DataQualityEventModel, DataSourceModel, IngestionBatchModel
from backend.app.db.session import check_database_health, get_db
from backend.app.ingestion.pipeline import detect_orphaned_parquet_batches
from backend.app.storage.duckdb_engine import DuckDBQueryEngine
from backend.app.storage.parquet_store import ParquetArchiveStore

router = APIRouter(tags=["data-health"])


class IngestionBatchView(BaseModel):
    """Serialized ingestion batch with source provenance, file manifest, and SHA-256 checksum."""

    model_config = ConfigDict(frozen=True)

    batch_id: str
    source_id: str
    provider_name: str
    capability_tier: str
    is_synthetic: bool
    storage_backend: str
    storage_uri: str
    data_start_utc: datetime
    data_end_utc: datetime
    row_count: int
    checksum_sha256: str
    publication_status: str = "COMMITTED"
    file_manifest: list[dict[str, Any]]
    quality_summary: dict[str, Any]
    ingested_at_utc: datetime


class QualityEventView(BaseModel):
    """Serialized data-quality event record with stream & resynchronization history."""

    model_config = ConfigDict(frozen=True)

    quality_event_id: str
    source_id: str
    provider_name: str
    is_synthetic: bool
    dataset_type: str | None = None
    canonical_symbol: str | None
    event_ts_utc: datetime
    event_type: str
    severity: str
    description: str
    recovery_status: str
    resolved_ts_utc: datetime | None
    resync_ref: str | None


class ParquetDatasetSummaryView(BaseModel):
    """DuckDB-computed Parquet archive summary per dataset_type."""

    model_config = ConfigDict(frozen=True)

    dataset_type: str
    file_count: int
    row_count: int
    min_ts_exchange_ns: int | None
    max_ts_exchange_ns: int | None


class OrphanedParquetFileView(BaseModel):
    """Uncommitted, incomplete-staging, or quarantined Parquet artifact status."""

    model_config = ConfigDict(frozen=True)

    relative_path: str
    dataset_type: str
    batch_id_hint: str | None = None
    status: str
    sha256: str
    size_bytes: int


class DataHealthResponse(BaseModel):
    """Unified Data Health dashboard payload."""

    model_config = ConfigDict(frozen=True)

    status: str
    database: dict[str, Any]
    total_batches: int
    total_quality_events: int
    contains_synthetic_data: bool
    orphaned_batch_count: int = 0
    incomplete_batch_count: int = 0
    missing_committed_file_count: int = 0
    orphaned_files: list[OrphanedParquetFileView] = []
    batches: list[IngestionBatchView]
    quality_events: list[QualityEventView]
    parquet_datasets: list[ParquetDatasetSummaryView]
    ts_utc: datetime


@router.get("/data-health", response_model=DataHealthResponse)
def get_data_health(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DataHealthResponse:
    """Return ingestion batch checksums, QA events, and DuckDB Parquet partition health."""
    db_health = check_database_health()

    batch_rows = db.execute(
        select(IngestionBatchModel, DataSourceModel)
        .join(DataSourceModel, IngestionBatchModel.source_id == DataSourceModel.source_id)
        .order_by(desc(IngestionBatchModel.ingested_at_utc))
        .limit(100)
    ).all()

    batches = [
        IngestionBatchView(
            batch_id=str(b.batch_id),
            source_id=str(b.source_id),
            provider_name=s.provider_name,
            capability_tier=s.capability_tier,
            is_synthetic=s.is_synthetic,
            storage_backend=b.storage_backend,
            storage_uri=b.storage_uri,
            data_start_utc=b.data_start_utc,
            data_end_utc=b.data_end_utc,
            row_count=b.row_count,
            checksum_sha256=b.checksum_sha256,
            publication_status=b.publication_status,
            file_manifest=b.file_manifest,
            quality_summary=b.quality_summary,
            ingested_at_utc=b.ingested_at_utc,
        )
        for b, s in batch_rows
    ]

    qa_rows = db.execute(
        select(DataQualityEventModel, DataSourceModel)
        .join(DataSourceModel, DataQualityEventModel.source_id == DataSourceModel.source_id)
        .order_by(desc(DataQualityEventModel.event_ts_utc))
        .limit(100)
    ).all()

    quality_events = [
        QualityEventView(
            quality_event_id=str(q.quality_event_id),
            source_id=str(q.source_id),
            provider_name=s.provider_name,
            is_synthetic=s.is_synthetic,
            dataset_type=q.dataset_type,
            canonical_symbol=q.canonical_symbol,
            event_ts_utc=q.event_ts_utc,
            event_type=q.event_type,
            severity=q.severity,
            description=q.description,
            recovery_status=q.recovery_status,
            resolved_ts_utc=q.resolved_ts_utc,
            resync_ref=q.resync_ref,
        )
        for q, s in qa_rows
    ]

    store = ParquetArchiveStore(settings.parquet_root_dir)
    duck = DuckDBQueryEngine(store, session=db)
    parquet_datasets = [
        ParquetDatasetSummaryView(**item) for item in duck.summarize_all_datasets()
    ]
    reconcile_report = detect_orphaned_parquet_batches(session=db, parquet_store=store)
    orphan_views = [
        OrphanedParquetFileView(
            relative_path=o.relative_path,
            dataset_type=o.dataset_type,
            batch_id_hint=o.batch_id_hint,
            status=o.status,
            sha256=o.sha256,
            size_bytes=o.size_bytes,
        )
        for o in reconcile_report.orphaned_files
    ]

    contains_synthetic = any(b.is_synthetic for b in batches)
    overall_status = (
        "ok"
        if db_health.get("status") == "ok" and not reconcile_report.has_active_inconsistency
        else "degraded"
    )

    return DataHealthResponse(
        status=overall_status,
        database=db_health,
        total_batches=len(batches),
        total_quality_events=len(quality_events),
        contains_synthetic_data=contains_synthetic,
        orphaned_batch_count=len(orphan_views),
        incomplete_batch_count=reconcile_report.incomplete_batch_count,
        missing_committed_file_count=len(reconcile_report.missing_committed_files),
        orphaned_files=orphan_views,
        batches=batches,
        quality_events=quality_events,
        parquet_datasets=parquet_datasets,
        ts_utc=datetime.now(UTC),
    )
