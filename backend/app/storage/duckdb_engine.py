"""Embedded DuckDB analytical query layer over partitioned Parquet archives."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import duckdb
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import IngestionBatchModel
from backend.app.domain.capabilities import DataCapabilityProfile, FeatureCapability
from backend.app.storage.parquet_store import (
    DatasetType,
    ParquetArchiveStore,
    ParquetBatchWriteResult,
)


def _validate_dataset_capability(
    profile: DataCapabilityProfile,
    dataset_type: DatasetType,
    *,
    cadence_sec: int | None = None,
) -> None:
    """Enforce fail-closed capability checks before scanning Parquet datasets."""
    if dataset_type == DatasetType.TICK_TRADES:
        profile.require(FeatureCapability.TICK_EXACT_VOLUME_PROFILE)
    elif dataset_type == DatasetType.BBO_QUOTES:
        profile.require(FeatureCapability.SPREAD_QUOTE_MONITORING)
    elif dataset_type == DatasetType.L2_ORDERBOOK_SNAPSHOTS:
        profile.require(FeatureCapability.L2_ORDERBOOK_ANALYTICS)
    elif dataset_type == DatasetType.L3_ORDERBOOK_EVENTS:
        profile.require(FeatureCapability.L3_ORDER_EVENT_REPLAY)
    elif dataset_type == DatasetType.OPTION_CHAIN_SUBMINUTE:
        profile.require_option_chain(cadence_sec=cadence_sec)


class DuckDBQueryEngine:
    """Parameterized analytical query engine backed exclusively by committed Parquet manifests."""

    def __init__(
        self,
        store: ParquetArchiveStore,
        session: Session | None = None,
        *,
        published_batches: Sequence[ParquetBatchWriteResult] | None = None,
    ) -> None:
        self._store = store
        self._session = session
        self._published_batches = list(published_batches) if published_batches is not None else None

    def _committed_files_for(self, dataset_type: DatasetType) -> list[str]:
        """Resolve committed-only Parquet file paths; never falls back to directory globs."""
        prefix = f"{dataset_type.value}/"
        files: list[str] = []
        if self._session is not None:
            rows = self._session.execute(
                select(IngestionBatchModel.storage_uri, IngestionBatchModel.file_manifest).where(
                    IngestionBatchModel.storage_backend == "PARQUET",
                    IngestionBatchModel.publication_status == "COMMITTED",
                )
            ).all()
            for storage_uri, manifest in rows:
                uri_matches = str(storage_uri).startswith(f"manifest://{prefix}")
                if not isinstance(manifest, list):
                    continue
                for entry in manifest:
                    if not isinstance(entry, dict):
                        continue
                    rel = str(entry.get("relative_path", ""))
                    if rel.startswith(prefix) or (uri_matches and rel):
                        path = self._store.resolve_safe_path(rel)
                        if path.exists() and path.is_file():
                            files.append(path.as_posix())
        elif self._published_batches is not None:
            for batch in self._published_batches:
                if batch.dataset_type == dataset_type:
                    for part in batch.files:
                        path = self._store.resolve_safe_path(part.relative_path)
                        if path.exists() and path.is_file():
                            files.append(path.as_posix())
        return sorted(set(files))

    def summarize_all_datasets(self) -> list[dict[str, Any]]:
        """Return aggregate row counts and timestamp bounds per committed Parquet dataset type."""
        summaries: list[dict[str, Any]] = []
        with duckdb.connect(database=":memory:") as conn:
            for dataset_type in DatasetType:
                committed_files = self._committed_files_for(dataset_type)
                if not committed_files:
                    summaries.append(
                        {
                            "dataset_type": dataset_type.value,
                            "file_count": 0,
                            "row_count": 0,
                            "min_ts_exchange_ns": None,
                            "max_ts_exchange_ns": None,
                        }
                    )
                    continue
                row = conn.execute(
                    "SELECT COUNT(*), MIN(ts_exchange_ns), MAX(ts_exchange_ns) "
                    "FROM read_parquet($1, hive_partitioning=true)",
                    [committed_files],
                ).fetchone()
                summaries.append(
                    {
                        "dataset_type": dataset_type.value,
                        "file_count": len(committed_files),
                        "row_count": int(row[0]) if row is not None else 0,
                        "min_ts_exchange_ns": int(row[1]) if row and row[1] is not None else None,
                        "max_ts_exchange_ns": int(row[2]) if row and row[2] is not None else None,
                    }
                )
        return summaries

    def query_dataset_preview(
        self,
        *,
        dataset_type: DatasetType,
        profile: DataCapabilityProfile,
        source_id: UUID | None = None,
        canonical_symbol: str | None = None,
        cadence_sec: int | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Query a bounded preview of committed Parquet files after capability validation."""
        _validate_dataset_capability(profile, dataset_type, cadence_sec=cadence_sec)
        bounded_limit = max(1, min(limit, 500))
        committed_files = self._committed_files_for(dataset_type)
        if not committed_files:
            return []

        clauses: list[str] = []
        params: list[Any] = [committed_files]
        idx = 2
        if source_id is not None:
            clauses.append(f"source_id = ${idx}")
            params.append(str(source_id))
            idx += 1
        if canonical_symbol is not None:
            clauses.append(f"canonical_symbol = ${idx}")
            params.append(canonical_symbol)
            idx += 1
        if dataset_type == DatasetType.OPTION_CHAIN_SUBMINUTE:
            if cadence_sec is not None:
                clauses.append(f"cadence_sec = ${idx}")
                params.append(cadence_sec)
                idx += 1
            else:
                allowed = list(profile.supported_option_chain_cadences_sec)
                placeholders = ", ".join(f"${idx + i}" for i in range(len(allowed)))
                clauses.append(f"cadence_sec IN ({placeholders})")
                params.extend(allowed)
                idx += len(allowed)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        if dataset_type == DatasetType.L3_ORDERBOOK_EVENTS:
            order_sql = "ORDER BY sequence_number ASC, ts_exchange_ns ASC, ts_receipt_ns ASC"
        elif dataset_type == DatasetType.TICK_TRADES:
            order_sql = (
                "ORDER BY (exchange_seq_id IS NULL) ASC, exchange_seq_id ASC, "
                "ts_exchange_ns ASC, ts_receipt_ns ASC"
            )
        else:
            order_sql = "ORDER BY ts_exchange_ns ASC, ts_receipt_ns ASC"

        params.append(bounded_limit)
        sql = (
            "SELECT * FROM read_parquet($1, hive_partitioning=true) "
            f"{where_sql} {order_sql} LIMIT ${idx}"
        )

        with duckdb.connect(database=":memory:") as conn:
            cursor = conn.execute(sql, params)
            columns = [desc[0] for desc in (cursor.description or [])]
            rows = cursor.fetchall()
            return [dict(zip(columns, r, strict=True)) for r in rows]

    def summarize_tick_provenance(
        self,
        *,
        profile: DataCapabilityProfile,
        source_id: UUID,
    ) -> dict[str, int]:
        """Count BUY, SELL, UNKNOWN, observed, and inferred trades over committed Parquet."""
        _validate_dataset_capability(profile, DatasetType.TICK_TRADES)
        committed_files = self._committed_files_for(DatasetType.TICK_TRADES)
        if not committed_files:
            return {
                "total": 0,
                "buy": 0,
                "sell": 0,
                "unknown": 0,
                "observed": 0,
                "inferred": 0,
            }
        sql = (
            "SELECT "
            "COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN aggressor_label = 'BUY' THEN 1 ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN aggressor_label = 'SELL' THEN 1 ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN aggressor_label = 'UNKNOWN' THEN 1 ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN aggressor_is_inferred = FALSE "
            "AND aggressor_label != 'UNKNOWN' THEN 1 ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN aggressor_is_inferred = TRUE THEN 1 ELSE 0 END), 0) "
            "FROM read_parquet($1, hive_partitioning=true) WHERE source_id = $2"
        )
        with duckdb.connect(database=":memory:") as conn:
            row = conn.execute(sql, [committed_files, str(source_id)]).fetchone()
            if row is None:
                return {"total": 0, "buy": 0, "sell": 0, "unknown": 0, "observed": 0, "inferred": 0}
            return {
                "total": int(row[0]),
                "buy": int(row[1]),
                "sell": int(row[2]),
                "unknown": int(row[3]),
                "observed": int(row[4]),
                "inferred": int(row[5]),
            }

    def query_option_chain_subminute(
        self,
        *,
        canonical_symbol: str | None = None,
        cadence_sec: int | None = None,
        source_id: UUID | None = None,
        profile: DataCapabilityProfile | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Query committed sub-minute (< 60s) option chain snapshots from Parquet via DuckDB."""
        if profile is not None:
            profile.require_option_chain(cadence_sec=cadence_sec)
        committed_files = self._committed_files_for(DatasetType.OPTION_CHAIN_SUBMINUTE)
        if not committed_files:
            return []
        clauses: list[str] = []
        params: list[Any] = [committed_files]
        idx = 2
        if canonical_symbol is not None:
            clauses.append(f"canonical_symbol = ${idx}")
            params.append(canonical_symbol)
            idx += 1
        if cadence_sec is not None:
            clauses.append(f"cadence_sec = ${idx}")
            params.append(cadence_sec)
            idx += 1
        elif profile is not None:
            allowed = list(profile.supported_option_chain_cadences_sec)
            placeholders = ", ".join(f"${idx + i}" for i in range(len(allowed)))
            clauses.append(f"cadence_sec IN ({placeholders})")
            params.extend(allowed)
            idx += len(allowed)
        if source_id is not None:
            clauses.append(f"source_id = ${idx}")
            params.append(str(source_id))
            idx += 1
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        bounded_limit = max(1, min(limit, 1000))
        params.append(bounded_limit)
        sql = (
            "SELECT * FROM read_parquet($1, hive_partitioning=true) "
            f"{where_sql} ORDER BY ts_exchange_ns ASC LIMIT ${idx}"
        )
        with duckdb.connect(database=":memory:") as conn:
            cursor = conn.execute(sql, params)
            columns = [desc[0] for desc in (cursor.description or [])]
            rows = cursor.fetchall()
            return [dict(zip(columns, r, strict=True)) for r in rows]
