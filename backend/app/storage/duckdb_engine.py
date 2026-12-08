"""Embedded DuckDB analytical query layer over partitioned Parquet archives."""

from typing import Any
from uuid import UUID

import duckdb

from backend.app.domain.capabilities import DataCapabilityProfile, FeatureCapability
from backend.app.storage.parquet_store import DatasetType, ParquetArchiveStore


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
    """Parameterized analytical query engine backed by embedded DuckDB over Parquet."""

    def __init__(self, store: ParquetArchiveStore) -> None:
        self._store = store

    def _glob_for(self, dataset_type: DatasetType) -> str | None:
        if not self._store.has_parquet_files(dataset_type):
            return None
        base = self._store.resolve_safe_path(dataset_type.value)
        return (base / "**" / "*.parquet").as_posix()

    def summarize_all_datasets(self) -> list[dict[str, Any]]:
        """Return aggregate row counts and timestamp bounds per Parquet dataset type."""
        summaries: list[dict[str, Any]] = []
        with duckdb.connect(database=":memory:") as conn:
            for dataset_type in DatasetType:
                glob_path = self._glob_for(dataset_type)
                if glob_path is None:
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
                base = self._store.resolve_safe_path(dataset_type.value)
                file_count = sum(1 for _ in base.rglob("*.parquet"))
                row = conn.execute(
                    "SELECT COUNT(*), MIN(ts_exchange_ns), MAX(ts_exchange_ns) "
                    "FROM read_parquet($1, hive_partitioning=true)",
                    [glob_path],
                ).fetchone()
                summaries.append(
                    {
                        "dataset_type": dataset_type.value,
                        "file_count": file_count,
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
        """Query a bounded preview of a Parquet dataset after capability validation."""
        _validate_dataset_capability(profile, dataset_type, cadence_sec=cadence_sec)
        bounded_limit = max(1, min(limit, 500))
        glob_path = self._glob_for(dataset_type)
        if glob_path is None:
            return []

        clauses: list[str] = []
        params: list[Any] = [glob_path]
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
        """Count BUY, SELL, UNKNOWN, observed, and inferred trades via DuckDB."""
        _validate_dataset_capability(profile, DatasetType.TICK_TRADES)
        glob_path = self._glob_for(DatasetType.TICK_TRADES)
        if glob_path is None:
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
            row = conn.execute(sql, [glob_path, str(source_id)]).fetchone()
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
        """Query sub-minute (< 60s) option chain snapshots from Parquet via DuckDB."""
        if profile is not None:
            profile.require_option_chain(cadence_sec=cadence_sec)
        glob_path = self._glob_for(DatasetType.OPTION_CHAIN_SUBMINUTE)
        if glob_path is None:
            return []
        clauses: list[str] = []
        params: list[Any] = [glob_path]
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
