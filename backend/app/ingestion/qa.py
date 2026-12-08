"""Deterministic stream-isolated Data-Quality Framework for market-data ingestion."""

import hashlib
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.domain.market_data import (
    BBOQuoteRecord,
    DataQualityFlag,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)


class QualityIssueSpec(BaseModel):
    """Structured quality event ready for persistence in data_quality_events."""

    model_config = ConfigDict(frozen=True)

    source_id: UUID
    dataset_type: str | None = None
    canonical_symbol: str | None = None
    event_ts_utc: datetime
    event_type: Literal[
        "OUT_OF_ORDER",
        "DUPLICATE",
        "SEQ_GAP",
        "CROSSED_BOOK",
        "STALE_QUOTE",
    ]
    severity: Literal["INFO", "WARN", "ERROR", "CRITICAL"]
    description: str


class DataQualityReport(BaseModel):
    """Aggregate QA metrics, per-record flags, and detected anomalies for an ingested batch."""

    model_config = ConfigDict(frozen=True)

    row_count: int = Field(ge=0)
    out_of_order_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    sequence_gap_count: int = Field(default=0, ge=0)
    crossed_book_count: int = Field(default=0, ge=0)
    stale_quote_count: int = Field(default=0, ge=0)
    quality_flag_mask: int = Field(default=0, ge=0)
    per_record_flags: list[int] = Field(default_factory=list)
    issues: list[QualityIssueSpec] = Field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        """Return True if zero anomalies were detected."""
        return (
            self.out_of_order_count == 0
            and self.duplicate_count == 0
            and self.sequence_gap_count == 0
            and self.crossed_book_count == 0
            and self.stale_quote_count == 0
        )

    def to_summary_dict(self) -> dict[str, Any]:
        """Serialize summary counters for ingestion_batches.quality_summary."""
        return {
            "row_count": self.row_count,
            "is_clean": self.is_clean,
            "out_of_order_count": self.out_of_order_count,
            "duplicate_count": self.duplicate_count,
            "sequence_gap_count": self.sequence_gap_count,
            "crossed_book_count": self.crossed_book_count,
            "stale_quote_count": self.stale_quote_count,
            "quality_flag_mask": self.quality_flag_mask,
            "affected_record_count": sum(1 for flag in self.per_record_flags if flag != 0),
        }


def compute_sha256_bytes(payload: bytes) -> str:
    """Compute SHA-256 hex digest of deterministic serialized bytes."""
    return hashlib.sha256(payload).hexdigest()


def compute_sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file on disk."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_stream_monotonic_and_duplicates(
    *,
    stream_keys: Sequence[tuple[Any, ...]],
    stream_symbols: Sequence[str],
    timestamps: Sequence[datetime],
    dedup_keys: Sequence[tuple[Any, ...]],
    source_id: UUID,
    dataset_type: str,
    per_record_flags: list[int],
) -> tuple[int, int, int, list[QualityIssueSpec]]:
    """Evaluate monotonic UTC timestamps and duplicates independently per logical stream."""
    out_of_order = 0
    duplicates = 0
    mask = 0
    issues: list[QualityIssueSpec] = []
    seen_keys: set[tuple[Any, ...]] = set()
    prev_ts_by_stream: dict[tuple[Any, ...], datetime] = {}

    for idx, (stream_key, sym, ts, dedup_key) in enumerate(
        zip(stream_keys, stream_symbols, timestamps, dedup_keys, strict=True)
    ):
        prev_ts = prev_ts_by_stream.get(stream_key)
        if prev_ts is not None and ts < prev_ts:
            out_of_order += 1
            flag = int(DataQualityFlag.OUT_OF_ORDER)
            mask |= flag
            per_record_flags[idx] |= flag
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    dataset_type=dataset_type,
                    canonical_symbol=sym,
                    event_ts_utc=ts,
                    event_type="OUT_OF_ORDER",
                    severity="WARN",
                    description=(
                        f"Stream {stream_key} timestamp {ts.isoformat()} precedes "
                        f"previous timestamp {prev_ts.isoformat()}"
                    ),
                )
            )
        if dedup_key in seen_keys:
            duplicates += 1
            flag = int(DataQualityFlag.DUPLICATE)
            mask |= flag
            per_record_flags[idx] |= flag
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    dataset_type=dataset_type,
                    canonical_symbol=sym,
                    event_ts_utc=ts,
                    event_type="DUPLICATE",
                    severity="WARN",
                    description=(
                        f"Duplicate event detected for stream {stream_key}, key={dedup_key}"
                    ),
                )
            )
        else:
            seen_keys.add(dedup_key)
        if prev_ts is None or ts > prev_ts:
            prev_ts_by_stream[stream_key] = ts

    return out_of_order, duplicates, mask, issues


def _check_sequence_continuity(
    *,
    stream_keys: Sequence[tuple[Any, ...]],
    stream_symbols: Sequence[str],
    timestamps: Sequence[datetime],
    sequence_numbers: Sequence[int | None],
    source_id: UUID,
    dataset_type: str,
    per_record_flags: list[int],
    severity: Literal["ERROR", "CRITICAL"],
    label: str,
) -> tuple[int, int, list[QualityIssueSpec]]:
    """Detect sequence gaps independently per stream, separate from timestamp ordering."""
    seq_gaps = 0
    mask = 0
    issues: list[QualityIssueSpec] = []
    last_seq_by_stream: dict[tuple[Any, ...], int] = {}

    for idx, (stream_key, sym, ts, seq_num) in enumerate(
        zip(stream_keys, stream_symbols, timestamps, sequence_numbers, strict=True)
    ):
        if seq_num is None:
            continue
        prev_seq = last_seq_by_stream.get(stream_key)
        if prev_seq is not None and seq_num > prev_seq + 1:
            seq_gaps += 1
            flag = int(DataQualityFlag.SEQUENCE_GAP)
            mask |= flag
            per_record_flags[idx] |= flag
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    dataset_type=dataset_type,
                    canonical_symbol=sym,
                    event_ts_utc=ts,
                    event_type="SEQ_GAP",
                    severity=severity,
                    description=(
                        f"{label} sequence gap for {sym}: expected {prev_seq + 1}, got {seq_num}"
                    ),
                )
            )
        if prev_seq is None or seq_num > prev_seq:
            last_seq_by_stream[stream_key] = seq_num

    return seq_gaps, mask, issues


def run_ohlcv_qa(records: Sequence[OHLCVRecord], source_id: UUID) -> DataQualityReport:
    """Validate stream-isolated monotonic UTC timestamps and duplicates on OHLCV bars."""
    per_record_flags = [int(r.quality_flags) for r in records]
    stream_keys = [(str(r.instrument_id), r.timeframe) for r in records]
    stream_symbols = [r.canonical_symbol for r in records]
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(str(r.instrument_id), r.timeframe, r.ts_exchange_utc) for r in records]
    ooo, dup, mask, issues = _check_stream_monotonic_and_duplicates(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        dedup_keys=keys,
        source_id=source_id,
        dataset_type="ohlcv_bars",
        per_record_flags=per_record_flags,
    )
    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        quality_flag_mask=mask,
        per_record_flags=per_record_flags,
        issues=issues,
    )


def run_option_chain_qa(
    records: Sequence[OptionChainSnapshotRecord],
    source_id: UUID,
    *,
    dataset_type: str = "option_chain_snapshots",
) -> DataQualityReport:
    """Validate stream-isolated monotonic UTC, duplicates, and crossed bid/ask on option chains."""
    per_record_flags = [0 for _ in records]
    stream_keys = [(str(r.instrument_id), r.cadence_sec) for r in records]
    stream_symbols = [r.canonical_symbol for r in records]
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(str(r.instrument_id), r.cadence_sec, r.ts_exchange_utc) for r in records]
    ooo, dup, mask, issues = _check_stream_monotonic_and_duplicates(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        dedup_keys=keys,
        source_id=source_id,
        dataset_type=dataset_type,
        per_record_flags=per_record_flags,
    )
    crossed = 0
    for idx, r in enumerate(records):
        if r.bid_px is not None and r.ask_px is not None and r.bid_px >= r.ask_px:
            crossed += 1
            flag = int(DataQualityFlag.CROSSED_BOOK)
            mask |= flag
            per_record_flags[idx] |= flag
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    dataset_type=dataset_type,
                    canonical_symbol=r.canonical_symbol,
                    event_ts_utc=r.ts_exchange_utc,
                    event_type="CROSSED_BOOK",
                    severity="WARN",
                    description=(
                        f"Crossed/locked option quote for {r.canonical_symbol}: "
                        f"bid={r.bid_px} >= ask={r.ask_px}"
                    ),
                )
            )
    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        crossed_book_count=crossed,
        quality_flag_mask=mask,
        per_record_flags=per_record_flags,
        issues=issues,
    )


def run_trade_qa(records: Sequence[TickTradeRecord], source_id: UUID) -> DataQualityReport:
    """Validate per-symbol monotonic UTC, duplicates, and sequence continuity on trade prints."""
    per_record_flags = [int(r.quality_flags) for r in records]
    stream_keys = [(r.canonical_symbol,) for r in records]
    stream_symbols = [r.canonical_symbol for r in records]
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [
        (r.canonical_symbol, r.ts_exchange_utc, r.exchange_seq_id, r.trade_id, r.price, r.qty)
        for r in records
    ]
    ooo, dup, mask, issues = _check_stream_monotonic_and_duplicates(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        dedup_keys=keys,
        source_id=source_id,
        dataset_type="tick_trades",
        per_record_flags=per_record_flags,
    )
    seq_gaps, seq_mask, seq_issues = _check_sequence_continuity(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        sequence_numbers=[r.exchange_seq_id for r in records],
        source_id=source_id,
        dataset_type="tick_trades",
        per_record_flags=per_record_flags,
        severity="ERROR",
        label="Trade",
    )
    mask |= seq_mask
    issues.extend(seq_issues)

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        sequence_gap_count=seq_gaps,
        quality_flag_mask=mask,
        per_record_flags=per_record_flags,
        issues=issues,
    )


def run_bbo_qa(
    records: Sequence[BBOQuoteRecord], source_id: UUID, *, max_staleness_ms: int = 5000
) -> DataQualityReport:
    """Validate per-symbol monotonic UTC, duplicates, crossed BBO, and stale quote gaps."""
    per_record_flags = [int(r.quality_flags) for r in records]
    stream_keys = [(r.canonical_symbol,) for r in records]
    stream_symbols = [r.canonical_symbol for r in records]
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(r.canonical_symbol, r.ts_exchange_utc, r.bid_px, r.ask_px) for r in records]
    ooo, dup, mask, issues = _check_stream_monotonic_and_duplicates(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        dedup_keys=keys,
        source_id=source_id,
        dataset_type="bbo_quotes",
        per_record_flags=per_record_flags,
    )
    crossed = 0
    stale = 0
    prev_by_sym: dict[str, datetime] = {}
    for idx, r in enumerate(records):
        if r.bid_px >= r.ask_px:
            crossed += 1
            flag = int(DataQualityFlag.CROSSED_BOOK)
            mask |= flag
            per_record_flags[idx] |= flag
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    dataset_type="bbo_quotes",
                    canonical_symbol=r.canonical_symbol,
                    event_ts_utc=r.ts_exchange_utc,
                    event_type="CROSSED_BOOK",
                    severity="ERROR",
                    description=(
                        f"Crossed/locked BBO for {r.canonical_symbol}: "
                        f"bid={r.bid_px} >= ask={r.ask_px}"
                    ),
                )
            )
        prev_ts = prev_by_sym.get(r.canonical_symbol)
        if prev_ts is not None:
            gap_ms = (r.ts_exchange_utc - prev_ts).total_seconds() * 1000.0
            if gap_ms > max_staleness_ms:
                stale += 1
                flag = int(DataQualityFlag.STALE_QUOTE)
                mask |= flag
                per_record_flags[idx] |= flag
                issues.append(
                    QualityIssueSpec(
                        source_id=source_id,
                        dataset_type="bbo_quotes",
                        canonical_symbol=r.canonical_symbol,
                        event_ts_utc=r.ts_exchange_utc,
                        event_type="STALE_QUOTE",
                        severity="WARN",
                        description=(
                            f"Stale quote gap for {r.canonical_symbol}: "
                            f"{gap_ms:.0f}ms > {max_staleness_ms}ms"
                        ),
                    )
                )
        if prev_ts is None or r.ts_exchange_utc > prev_ts:
            prev_by_sym[r.canonical_symbol] = r.ts_exchange_utc

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        crossed_book_count=crossed,
        stale_quote_count=stale,
        quality_flag_mask=mask,
        per_record_flags=per_record_flags,
        issues=issues,
    )


def run_l2_qa(
    records: Sequence[L2DepthSnapshotRecord], source_id: UUID, *, max_staleness_ms: int = 5000
) -> DataQualityReport:
    """Validate per-symbol/type monotonic UTC, duplicates, crossed L2 top, and stale gaps."""
    per_record_flags = [int(r.quality_flags) for r in records]
    stream_keys = [(r.canonical_symbol, r.snapshot_type) for r in records]
    stream_symbols = [r.canonical_symbol for r in records]
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(r.canonical_symbol, r.ts_exchange_utc, r.snapshot_type) for r in records]
    ooo, dup, mask, issues = _check_stream_monotonic_and_duplicates(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        dedup_keys=keys,
        source_id=source_id,
        dataset_type="l2_orderbook_snapshots",
        per_record_flags=per_record_flags,
    )
    crossed = 0
    stale = 0
    prev_by_stream: dict[tuple[str, str], datetime] = {}
    for idx, r in enumerate(records):
        if r.bid_prices[0] >= r.ask_prices[0]:
            crossed += 1
            flag = int(DataQualityFlag.CROSSED_BOOK)
            mask |= flag
            per_record_flags[idx] |= flag
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    dataset_type="l2_orderbook_snapshots",
                    canonical_symbol=r.canonical_symbol,
                    event_ts_utc=r.ts_exchange_utc,
                    event_type="CROSSED_BOOK",
                    severity="ERROR",
                    description=(
                        f"Crossed L2 snapshot for {r.canonical_symbol}: "
                        f"best_bid={r.bid_prices[0]} >= best_ask={r.ask_prices[0]}"
                    ),
                )
            )
        skey = (r.canonical_symbol, r.snapshot_type)
        prev_ts = prev_by_stream.get(skey)
        if prev_ts is not None:
            gap_ms = (r.ts_exchange_utc - prev_ts).total_seconds() * 1000.0
            if gap_ms > max_staleness_ms:
                stale += 1
                flag = int(DataQualityFlag.STALE_QUOTE)
                mask |= flag
                per_record_flags[idx] |= flag
                issues.append(
                    QualityIssueSpec(
                        source_id=source_id,
                        dataset_type="l2_orderbook_snapshots",
                        canonical_symbol=r.canonical_symbol,
                        event_ts_utc=r.ts_exchange_utc,
                        event_type="STALE_QUOTE",
                        severity="WARN",
                        description=(
                            f"Stale L2 snapshot gap for {r.canonical_symbol}: "
                            f"{gap_ms:.0f}ms > {max_staleness_ms}ms"
                        ),
                    )
                )
        if prev_ts is None or r.ts_exchange_utc > prev_ts:
            prev_by_stream[skey] = r.ts_exchange_utc

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        crossed_book_count=crossed,
        stale_quote_count=stale,
        quality_flag_mask=mask,
        per_record_flags=per_record_flags,
        issues=issues,
    )


def run_l3_qa(records: Sequence[L3OrderEventRecord], source_id: UUID) -> DataQualityReport:
    """Validate per-symbol monotonic UTC, duplicates, and sequence continuity on L3 MBO events."""
    per_record_flags = [int(r.quality_flags) for r in records]
    stream_keys = [(r.canonical_symbol,) for r in records]
    stream_symbols = [r.canonical_symbol for r in records]
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(r.canonical_symbol, r.sequence_number, r.order_id, r.event_type) for r in records]
    ooo, dup, mask, issues = _check_stream_monotonic_and_duplicates(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        dedup_keys=keys,
        source_id=source_id,
        dataset_type="l3_orderbook_events",
        per_record_flags=per_record_flags,
    )
    seq_gaps, seq_mask, seq_issues = _check_sequence_continuity(
        stream_keys=stream_keys,
        stream_symbols=stream_symbols,
        timestamps=timestamps,
        sequence_numbers=[r.sequence_number for r in records],
        source_id=source_id,
        dataset_type="l3_orderbook_events",
        per_record_flags=per_record_flags,
        severity="CRITICAL",
        label="L3 MBO",
    )
    mask |= seq_mask
    issues.extend(seq_issues)

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        sequence_gap_count=seq_gaps,
        quality_flag_mask=mask,
        per_record_flags=per_record_flags,
        issues=issues,
    )
