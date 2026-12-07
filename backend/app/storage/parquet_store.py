"""Partitioned Parquet analytical storage with path-traversal protection."""

from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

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


class ParquetArchiveStore:
    """Writes and locates partitioned Parquet files safely beneath a configured root."""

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
    ) -> list[Path]:
        """Write L1/L2/L3 trade prints to date-partitioned Parquet preserving UNKNOWN side."""
        if not records:
            return []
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
                "quality_flags": int(r.quality_flags),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r in records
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
    ) -> list[Path]:
        """Write L1 BBO-only quotes to partitioned Parquet."""
        if not records:
            return []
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
                "quality_flags": int(r.quality_flags),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r in records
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
    ) -> list[Path]:
        """Write L2 MBP snapshots to partitioned Parquet (distinct from L3 MBO events)."""
        if not records:
            return []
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
                "quality_flags": int(r.quality_flags),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r in records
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
    ) -> list[Path]:
        """Write L3 sequenced MBO events to partitioned Parquet."""
        if not records:
            return []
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
                "quality_flags": int(r.quality_flags),
                "day_key": r.ts_exchange_utc.astimezone(UTC).date().isoformat(),
            }
            for r in records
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
    ) -> list[Path]:
        """Write sub-minute (< 60s) option-chain snapshots to partitioned Parquet."""
        if not records:
            return []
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

    def _write_partitioned_rows(
        self,
        *,
        rows: list[dict[str, Any]],
        schema: pa.Schema,
        dataset_type: DatasetType,
        venue: str,
        base_symbol: str,
        batch_id: UUID,
    ) -> list[Path]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            day_key = str(row.pop("day_key"))
            grouped.setdefault(day_key, []).append(row)

        written_paths: list[Path] = []
        for day_key, day_rows in sorted(grouped.items()):
            day_dt = datetime.fromisoformat(f"{day_key}T00:00:00+00:00")
            part_dir = self.partition_dir(dataset_type, venue, base_symbol, day_dt)
            part_dir.mkdir(parents=True, exist_ok=True)
            target_file = self.resolve_safe_path(
                str(part_dir.relative_to(self._root_dir)),
                f"part-{batch_id}.parquet",
            )
            # Build via Polars for vectorized columnar sorting prior to Arrow serialization
            df = pl.DataFrame(day_rows).sort("ts_exchange_ns")
            table = df.to_arrow().cast(schema)
            pq.write_table(table, target_file, compression="zstd")
            written_paths.append(target_file)
        return written_paths

    def has_parquet_files(self, dataset_type: DatasetType) -> bool:
        """Return True if at least one Parquet file exists for the given dataset_type."""
        base = self.resolve_safe_path(dataset_type.value)
        if not base.exists():
            return False
        return any(base.rglob("*.parquet"))
