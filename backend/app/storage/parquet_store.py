"""Partitioned Parquet analytical storage with path-traversal protection & immutability."""

import contextlib
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from backend.app.core.exceptions import ImmutableBatchConflictError
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)


class DatasetType(StrEnum):
    """Supported analytical Parquet dataset partitions."""

    TICK_TRADES = "tick_trades"
    BBO_QUOTES = "bbo_quotes"
    L2_ORDERBOOK_SNAPSHOTS = "l2_orderbook_snapshots"
    L3_ORDERBOOK_EVENTS = "l3_orderbook_events"
    OPTION_CHAIN_SUBMINUTE = "option_chain_subminute"


@dataclass(frozen=True)
class ParquetPartitionFile:
    """Single immutable partition file written as part of a Parquet batch."""

    relative_path: str
    day_key: str
    row_count: int
    sha256: str

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialize partition entry for ingestion_batches.file_manifest."""
        return {
            "relative_path": self.relative_path,
            "day_key": self.day_key,
            "row_count": self.row_count,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class ParquetBatchWriteResult:
    """Complete multi-partition manifest and aggregate SHA-256 for an immutable batch."""

    dataset_type: DatasetType
    batch_id: UUID
    files: list[ParquetPartitionFile]
    total_row_count: int
    aggregate_sha256: str
    newly_promoted_paths: tuple[Path, ...] = ()

    def to_manifest_list(self) -> list[dict[str, Any]]:
        """Serialize sorted file manifest list."""
        return [f.to_manifest_dict() for f in self.files]


_SAFE_SEGMENT_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")


def _validate_partition_token(token: str, field_name: str) -> str:
    cleaned = token.strip()
    if not cleaned or any(ch not in _SAFE_SEGMENT_CHARS for ch in cleaned):
        raise ValueError(f"Unsafe partition token for {field_name}: '{token}'")
    return cleaned


def _dt_to_epoch_ns(dt: datetime) -> int:
    utc_dt = dt.astimezone(UTC)
    sec = int(utc_dt.timestamp())
    return sec * 1_000_000_000 + utc_dt.microsecond * 1_000


def compute_file_sha256(path: Path) -> str:
    """Compute hex SHA-256 digest of a file on disk."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_file(path: Path) -> str:
    return compute_file_sha256(path)


class ParquetArchiveStore:
    """Writes and locates immutable partitioned Parquet files beneath a configured root."""

    def __init__(self, root_dir: Path) -> None:
        self._root_dir = root_dir.resolve()
        self._root_dir.mkdir(parents=True, exist_ok=True)

    @property
    def root_dir(self) -> Path:
        """Return resolved Parquet archive root directory."""
        return self._root_dir

    def resolve_safe_path(self, *parts: str) -> Path:
        """Resolve a subpath under root_dir, failing closed on path traversal."""
        candidate = self._root_dir
        for part in parts:
            candidate = candidate / part
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self._root_dir):
            raise ValueError(f"Path traversal blocked outside Parquet root: {resolved}")
        return resolved

    def partition_dir(
        self,
        dataset_type: DatasetType,
        venue: str,
        base_symbol: str,
        partition_dt: datetime,
    ) -> Path:
        """Build Hive partition path: dataset/venue=.../symbol=.../year=.../month=.../day=..."""
        safe_venue = _validate_partition_token(venue.upper(), "venue")
        safe_symbol = _validate_partition_token(base_symbol.upper(), "base_symbol")
        utc_dt = partition_dt.astimezone(UTC)
        return self.resolve_safe_path(
            dataset_type.value,
            f"venue={safe_venue}",
            f"symbol={safe_symbol}",
            f"year={utc_dt.year:04d}",
            f"month={utc_dt.month:02d}",
            f"day={utc_dt.day:02d}",
        )

    def write_tick_trades(
        self,
        *,
        records: Sequence[TickTradeRecord],
        venue: str,
        base_symbol: str,
        batch_id: UUID,
        record_flags: Sequence[int] | None = None,
    ) -> ParquetBatchWriteResult:
        """Write L1/L2/L3 trade prints to date-partitioned Parquet preserving UNKNOWN side."""
        if not records:
            return self._empty_result(DatasetType.TICK_TRADES, batch_id)
        flags = record_flags if record_flags is not None else [r.quality_flags for r in records]
        rows: list[dict[str, Any]] = [
            {
                "ts_exchange_ns": _dt_to_epoch_ns(r.ts_exchange_utc),
                "ts_receipt_ns": (
                    _dt_to_epoch_ns(r.ts_receipt_utc) if r.ts_receipt_utc is not None else None
                ),
                "exchange_seq_id": r.exchange_seq_id,
                "trade_id": r.trade_id,
                "canonical_symbol": r.canonical_symbol,
                "price": float(r.price),
                "qty": int(r.qty),
                "aggressor_side": (
                    1
                    if r.aggressor_side.value == "BUY"
                    else (-1 if r.aggressor_side.value == "SELL" else 0)
                ),
                "aggressor_label": r.aggressor_side.value,
                "aggressor_is_inferred": bool(r.aggressor_is_inferred),
                "classification_method": (
                    r.classification_method.value if r.classification_method else None
                ),
                "confidence": float(r.confidence) if r.confidence is not None else None,
                "reference_bid": r.reference_bid,
                "reference_ask": r.reference_ask,
                "source_id": str(r.source_id),
                "raw_source_ref": r.raw_source_ref,
                "quality_flags": int(flag),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r, flag in zip(records, flags, strict=True)
        ]
        schema = pa.schema(
            [
                ("ts_exchange_ns", pa.int64()),
                ("ts_receipt_ns", pa.int64()),
                ("exchange_seq_id", pa.int64()),
                ("trade_id", pa.string()),
                ("canonical_symbol", pa.string()),
                ("price", pa.float64()),
                ("qty", pa.int64()),
                ("aggressor_side", pa.int8()),
                ("aggressor_label", pa.string()),
                ("aggressor_is_inferred", pa.bool_()),
                ("classification_method", pa.string()),
                ("confidence", pa.float32()),
                ("reference_bid", pa.float64()),
                ("reference_ask", pa.float64()),
                ("source_id", pa.string()),
                ("raw_source_ref", pa.string()),
                ("quality_flags", pa.uint32()),
            ]
        )
        return self._write_partitioned_rows(
            rows=rows,
            schema=schema,
            dataset_type=DatasetType.TICK_TRADES,
            venue=venue,
            base_symbol=base_symbol,
            batch_id=batch_id,
        )

    def write_bbo_quotes(
        self,
        *,
        records: Sequence[BBOQuoteRecord],
        venue: str,
        base_symbol: str,
        batch_id: UUID,
        record_flags: Sequence[int] | None = None,
    ) -> ParquetBatchWriteResult:
        """Write L1 BBO-only quotes to partitioned Parquet."""
        if not records:
            return self._empty_result(DatasetType.BBO_QUOTES, batch_id)
        flags = record_flags if record_flags is not None else [r.quality_flags for r in records]
        rows: list[dict[str, Any]] = [
            {
                "ts_exchange_ns": _dt_to_epoch_ns(r.ts_exchange_utc),
                "ts_receipt_ns": (
                    _dt_to_epoch_ns(r.ts_receipt_utc) if r.ts_receipt_utc is not None else None
                ),
                "canonical_symbol": r.canonical_symbol,
                "bid_px": float(r.bid_px),
                "bid_qty": int(r.bid_qty),
                "ask_px": float(r.ask_px),
                "ask_qty": int(r.ask_qty),
                "source_id": str(r.source_id),
                "raw_source_ref": r.raw_source_ref,
                "quality_flags": int(flag),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r, flag in zip(records, flags, strict=True)
        ]
        schema = pa.schema(
            [
                ("ts_exchange_ns", pa.int64()),
                ("ts_receipt_ns", pa.int64()),
                ("canonical_symbol", pa.string()),
                ("bid_px", pa.float64()),
                ("bid_qty", pa.int64()),
                ("ask_px", pa.float64()),
                ("ask_qty", pa.int64()),
                ("source_id", pa.string()),
                ("raw_source_ref", pa.string()),
                ("quality_flags", pa.uint32()),
            ]
        )
        return self._write_partitioned_rows(
            rows=rows,
            schema=schema,
            dataset_type=DatasetType.BBO_QUOTES,
            venue=venue,
            base_symbol=base_symbol,
            batch_id=batch_id,
        )

    def write_l2_snapshots(
        self,
        *,
        records: Sequence[L2DepthSnapshotRecord],
        venue: str,
        base_symbol: str,
        batch_id: UUID,
        record_flags: Sequence[int] | None = None,
    ) -> ParquetBatchWriteResult:
        """Write L2 MBP snapshots to partitioned Parquet (distinct from L3 MBO events)."""
        if not records:
            return self._empty_result(DatasetType.L2_ORDERBOOK_SNAPSHOTS, batch_id)
        flags = record_flags if record_flags is not None else [r.quality_flags for r in records]
        rows: list[dict[str, Any]] = [
            {
                "ts_exchange_ns": _dt_to_epoch_ns(r.ts_exchange_utc),
                "ts_receipt_ns": (
                    _dt_to_epoch_ns(r.ts_receipt_utc) if r.ts_receipt_utc is not None else None
                ),
                "canonical_symbol": r.canonical_symbol,
                "snapshot_type": r.snapshot_type,
                "depth_levels": int(r.depth_levels),
                "snapshot_cadence_ms": int(r.snapshot_cadence_ms),
                "bid_prices": [float(x) for x in r.bid_prices],
                "bid_qtys": [int(x) for x in r.bid_qtys],
                "ask_prices": [float(x) for x in r.ask_prices],
                "ask_qtys": [int(x) for x in r.ask_qtys],
                "checksum": r.checksum,
                "source_id": str(r.source_id),
                "raw_source_ref": r.raw_source_ref,
                "quality_flags": int(flag),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r, flag in zip(records, flags, strict=True)
        ]
        schema = pa.schema(
            [
                ("ts_exchange_ns", pa.int64()),
                ("ts_receipt_ns", pa.int64()),
                ("canonical_symbol", pa.string()),
                ("snapshot_type", pa.string()),
                ("depth_levels", pa.int16()),
                ("snapshot_cadence_ms", pa.int32()),
                ("bid_prices", pa.list_(pa.float64())),
                ("bid_qtys", pa.list_(pa.int64())),
                ("ask_prices", pa.list_(pa.float64())),
                ("ask_qtys", pa.list_(pa.int64())),
                ("checksum", pa.string()),
                ("source_id", pa.string()),
                ("raw_source_ref", pa.string()),
                ("quality_flags", pa.uint32()),
            ]
        )
        return self._write_partitioned_rows(
            rows=rows,
            schema=schema,
            dataset_type=DatasetType.L2_ORDERBOOK_SNAPSHOTS,
            venue=venue,
            base_symbol=base_symbol,
            batch_id=batch_id,
        )

    def write_l3_events(
        self,
        *,
        records: Sequence[L3OrderEventRecord],
        venue: str,
        base_symbol: str,
        batch_id: UUID,
        record_flags: Sequence[int] | None = None,
    ) -> ParquetBatchWriteResult:
        """Write L3 sequenced MBO events to partitioned Parquet."""
        if not records:
            return self._empty_result(DatasetType.L3_ORDERBOOK_EVENTS, batch_id)
        flags = record_flags if record_flags is not None else [r.quality_flags for r in records]
        rows: list[dict[str, Any]] = [
            {
                "ts_exchange_ns": _dt_to_epoch_ns(r.ts_exchange_utc),
                "ts_receipt_ns": (
                    _dt_to_epoch_ns(r.ts_receipt_utc) if r.ts_receipt_utc is not None else None
                ),
                "sequence_number": int(r.sequence_number),
                "canonical_symbol": r.canonical_symbol,
                "event_type": r.event_type,
                "side": 1 if r.side == "BUY" else -1,
                "side_label": r.side,
                "price": float(r.price),
                "qty": int(r.qty),
                "order_id": r.order_id,
                "source_id": str(r.source_id),
                "raw_source_ref": r.raw_source_ref,
                "quality_flags": int(flag),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r, flag in zip(records, flags, strict=True)
        ]
        schema = pa.schema(
            [
                ("ts_exchange_ns", pa.int64()),
                ("ts_receipt_ns", pa.int64()),
                ("sequence_number", pa.int64()),
                ("canonical_symbol", pa.string()),
                ("event_type", pa.string()),
                ("side", pa.int8()),
                ("side_label", pa.string()),
                ("price", pa.float64()),
                ("qty", pa.int64()),
                ("order_id", pa.string()),
                ("source_id", pa.string()),
                ("raw_source_ref", pa.string()),
                ("quality_flags", pa.uint32()),
            ]
        )
        return self._write_partitioned_rows(
            rows=rows,
            schema=schema,
            dataset_type=DatasetType.L3_ORDERBOOK_EVENTS,
            venue=venue,
            base_symbol=base_symbol,
            batch_id=batch_id,
        )

    def write_option_chain_subminute(
        self,
        *,
        records: Sequence[OptionChainSnapshotRecord],
        venue: str,
        base_symbol: str,
        batch_id: UUID,
    ) -> ParquetBatchWriteResult:
        """Write sub-minute (< 60s) option-chain snapshots to partitioned Parquet."""
        if not records:
            return self._empty_result(DatasetType.OPTION_CHAIN_SUBMINUTE, batch_id)
        rows: list[dict[str, Any]] = [
            {
                "ts_exchange_ns": _dt_to_epoch_ns(r.ts_exchange_utc),
                "ts_receipt_ns": (
                    _dt_to_epoch_ns(r.ts_receipt_utc) if r.ts_receipt_utc is not None else None
                ),
                "instrument_id": str(r.instrument_id),
                "underlying_id": str(r.underlying_id),
                "canonical_symbol": r.canonical_symbol,
                "source_id": str(r.source_id),
                "cadence_sec": int(r.cadence_sec),
                "expiry_date": r.expiry_date.isoformat(),
                "strike_price": float(r.strike_price),
                "contract_type": r.contract_type,
                "underlying_spot": float(r.underlying_spot),
                "synthetic_fut": float(r.synthetic_fut) if r.synthetic_fut is not None else None,
                "bid_px": float(r.bid_px) if r.bid_px is not None else None,
                "ask_px": float(r.ask_px) if r.ask_px is not None else None,
                "last_px": float(r.last_px) if r.last_px is not None else None,
                "volume": r.volume,
                "open_interest": r.open_interest,
                "greeks_inferred": bool(r.greeks_inferred),
                "calculation_version": r.calculation_version,
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r in records
        ]
        schema = pa.schema(
            [
                ("ts_exchange_ns", pa.int64()),
                ("ts_receipt_ns", pa.int64()),
                ("instrument_id", pa.string()),
                ("underlying_id", pa.string()),
                ("canonical_symbol", pa.string()),
                ("source_id", pa.string()),
                ("cadence_sec", pa.int32()),
                ("expiry_date", pa.string()),
                ("strike_price", pa.float64()),
                ("contract_type", pa.string()),
                ("underlying_spot", pa.float64()),
                ("synthetic_fut", pa.float64()),
                ("bid_px", pa.float64()),
                ("ask_px", pa.float64()),
                ("last_px", pa.float64()),
                ("volume", pa.int64()),
                ("open_interest", pa.int64()),
                ("greeks_inferred", pa.bool_()),
                ("calculation_version", pa.string()),
            ]
        )
        return self._write_partitioned_rows(
            rows=rows,
            schema=schema,
            dataset_type=DatasetType.OPTION_CHAIN_SUBMINUTE,
            venue=venue,
            base_symbol=base_symbol,
            batch_id=batch_id,
        )

    def _empty_result(
        self, dataset_type: DatasetType, batch_id: UUID
    ) -> ParquetBatchWriteResult:
        agg = hashlib.sha256(b"[]").hexdigest()
        return ParquetBatchWriteResult(
            dataset_type=dataset_type,
            batch_id=batch_id,
            files=[],
            total_row_count=0,
            aggregate_sha256=agg,
        )

    def _sort_partition_table(
        self,
        *,
        day_rows: list[dict[str, Any]],
        dataset_type: DatasetType,
        schema: pa.Schema,
    ) -> pa.Table:
        """Order partition rows deterministically, preserving exchange sequences when present."""
        prepared: list[dict[str, Any]] = []
        for idx, row in enumerate(day_rows):
            item = dict(row)
            item["_arrival_idx"] = idx
            if dataset_type == DatasetType.TICK_TRADES:
                item["_seq_is_null"] = item.get("exchange_seq_id") is None
            prepared.append(item)

        if dataset_type == DatasetType.L3_ORDERBOOK_EVENTS:
            sort_cols = [
                "sequence_number",
                "ts_exchange_ns",
                "ts_receipt_ns",
                "canonical_symbol",
                "order_id",
                "event_type",
                "_arrival_idx",
            ]
        elif dataset_type == DatasetType.TICK_TRADES:
            sort_cols = [
                "_seq_is_null",
                "exchange_seq_id",
                "ts_exchange_ns",
                "ts_receipt_ns",
                "canonical_symbol",
                "trade_id",
                "_arrival_idx",
            ]
        elif dataset_type == DatasetType.BBO_QUOTES:
            sort_cols = [
                "ts_exchange_ns",
                "ts_receipt_ns",
                "canonical_symbol",
                "bid_px",
                "ask_px",
                "_arrival_idx",
            ]
        elif dataset_type == DatasetType.L2_ORDERBOOK_SNAPSHOTS:
            sort_cols = [
                "ts_exchange_ns",
                "ts_receipt_ns",
                "canonical_symbol",
                "snapshot_type",
                "_arrival_idx",
            ]
        else:
            sort_cols = [
                "ts_exchange_ns",
                "ts_receipt_ns",
                "cadence_sec",
                "canonical_symbol",
                "contract_type",
                "strike_price",
                "_arrival_idx",
            ]

        df = pl.DataFrame(prepared).sort(sort_cols, nulls_last=True, maintain_order=True)
        drop_cols = [c for c in ("_arrival_idx", "_seq_is_null") if c in df.columns]
        df = df.drop(drop_cols)
        return df.to_arrow().cast(schema)

    def _write_partitioned_rows(
        self,
        *,
        rows: list[dict[str, Any]],
        schema: pa.Schema,
        dataset_type: DatasetType,
        venue: str,
        base_symbol: str,
        batch_id: UUID,
    ) -> ParquetBatchWriteResult:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            day_key = str(row.pop("day_key"))
            grouped.setdefault(day_key, []).append(row)

        staged_items: list[tuple[str, Path, Path, Path, int, str]] = []
        created_dirs: list[Path] = []
        promoted_new_files: list[Path] = []
        preexisting_identical_targets: set[Path] = set()

        try:
            # Phase 1: Stage & hash every partition file before inspecting/promoting targets.
            for day_key, day_rows in sorted(grouped.items()):
                day_dt = datetime.fromisoformat(f"{day_key}T00:00:00+00:00")
                part_dir = self.partition_dir(dataset_type, venue, base_symbol, day_dt)
                if not part_dir.exists():
                    part_dir.mkdir(parents=True, exist_ok=True)
                    created_dirs.append(part_dir)
                rel_dir = str(part_dir.relative_to(self._root_dir))
                target_file = self.resolve_safe_path(rel_dir, f"part-{batch_id}.parquet")
                staging_file = self.resolve_safe_path(
                    rel_dir, f".staging-{batch_id}-{uuid4().hex}.parquet"
                )

                table = self._sort_partition_table(
                    day_rows=day_rows, dataset_type=dataset_type, schema=schema
                )
                pq.write_table(table, staging_file, compression="zstd")
                new_sha = _sha256_file(staging_file)
                staged_items.append(
                    (day_key, part_dir, target_file, staging_file, len(day_rows), new_sha)
                )

            # Phase 2: Preflight every target before promoting any partition.
            for _day_key, _part_dir, target_file, _staging_file, _rc, new_sha in staged_items:
                if target_file.exists():
                    existing_sha = _sha256_file(target_file)
                    if existing_sha != new_sha:
                        raise ImmutableBatchConflictError(
                            f"Immutable Parquet batch conflict for '{target_file}': "
                            f"existing sha256={existing_sha} != new sha256={new_sha}"
                        )
                    preexisting_identical_targets.add(target_file)

            # Phase 3: Promote all new partitions (identical existing ones stay untouched).
            partition_files: list[ParquetPartitionFile] = []
            for day_key, _part_dir, target_file, staging_file, row_count, new_sha in staged_items:
                if target_file in preexisting_identical_targets:
                    staging_file.unlink(missing_ok=True)
                else:
                    if target_file.exists():
                        existing_sha = _sha256_file(target_file)
                        if existing_sha != new_sha:
                            raise ImmutableBatchConflictError(
                                f"Immutable Parquet batch conflict for '{target_file}': "
                                f"existing sha256={existing_sha} != new sha256={new_sha}"
                            )
                        staging_file.unlink(missing_ok=True)
                    else:
                        staging_file.replace(target_file)
                        promoted_new_files.append(target_file)

                partition_files.append(
                    ParquetPartitionFile(
                        relative_path=target_file.relative_to(self._root_dir).as_posix(),
                        day_key=day_key,
                        row_count=row_count,
                        sha256=_sha256_file(target_file),
                    )
                )
        except Exception:
            for promoted in promoted_new_files:
                promoted.unlink(missing_ok=True)
            for _d, _pd, _tf, staging_file, _rc, _sha in staged_items:
                staging_file.unlink(missing_ok=True)
            for created_dir in reversed(created_dirs):
                with contextlib.suppress(OSError):
                    created_dir.rmdir()
            raise
        finally:
            for _d, _pd, _tf, staging_file, _rc, _sha in staged_items:
                staging_file.unlink(missing_ok=True)

        partition_files.sort(key=lambda item: item.relative_path)
        manifest_payload = json.dumps(
            [f.to_manifest_dict() for f in partition_files],
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        aggregate_sha256 = hashlib.sha256(manifest_payload).hexdigest()
        total_rows = sum(f.row_count for f in partition_files)

        return ParquetBatchWriteResult(
            dataset_type=dataset_type,
            batch_id=batch_id,
            files=partition_files,
            total_row_count=total_rows,
            aggregate_sha256=aggregate_sha256,
            newly_promoted_paths=tuple(promoted_new_files),
        )

    def list_active_parquet_files(self) -> list[tuple[DatasetType, Path, str]]:
        """List all promoted .parquet files in dataset partitions (excluding staging/quarantine)."""
        found: list[tuple[DatasetType, Path, str]] = []
        for dataset_type in DatasetType:
            base = self.resolve_safe_path(dataset_type.value)
            if not base.exists():
                continue
            for path in sorted(base.rglob("*.parquet")):
                if path.name.startswith(".staging-") or not path.is_file():
                    continue
                resolved = path.resolve()
                if not resolved.is_relative_to(self._root_dir):
                    continue
                rel_posix = resolved.relative_to(self._root_dir).as_posix()
                found.append((dataset_type, resolved, rel_posix))
        return found

    def list_staging_files(self) -> list[Path]:
        """List any leftover temporary .staging-*.parquet files under dataset directories."""
        found: list[Path] = []
        for dataset_type in DatasetType:
            base = self.resolve_safe_path(dataset_type.value)
            if not base.exists():
                continue
            for path in sorted(base.rglob(".staging-*.parquet")):
                if path.is_file():
                    found.append(path.resolve())
        return found

    def list_quarantined_parquet_files(self) -> list[tuple[str, Path, str]]:
        """List quarantined orphan .parquet files under _quarantine/."""
        q_root = self.resolve_safe_path("_quarantine")
        if not q_root.exists():
            return []
        found: list[tuple[str, Path, str]] = []
        for path in sorted(q_root.rglob("*.parquet")):
            if not path.is_file():
                continue
            resolved = path.resolve()
            rel_from_q = resolved.relative_to(q_root).as_posix()
            ds_type = rel_from_q.split("/", 1)[0] if "/" in rel_from_q else "unknown"
            rel_from_root = resolved.relative_to(self._root_dir).as_posix()
            found.append((ds_type, resolved, rel_from_root))
        return found

    def quarantine_orphan_file(self, relative_path: str) -> Path:
        """Move an uncommitted orphan Parquet file out of active partitions into _quarantine/."""
        src = self.resolve_safe_path(relative_path)
        dst = self.resolve_safe_path("_quarantine", relative_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            if compute_file_sha256(dst) == compute_file_sha256(src):
                src.unlink()
                return dst
            stem = dst.stem
            dst = dst.with_name(f"{stem}.orphan-{uuid4().hex[:8]}{dst.suffix}")
        src.replace(dst)
        return dst

    def has_parquet_files(self, dataset_type: DatasetType) -> bool:
        """Return True if at least one Parquet file exists for the given dataset_type."""
        base = self.resolve_safe_path(dataset_type.value)
        if not base.exists():
            return False
        return any(
            p.is_file() and not p.name.startswith(".staging-") for p in base.rglob("*.parquet")
        )
