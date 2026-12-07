"""Deterministic Data-Quality Framework for market-data ingestion."""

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
    """Aggregate QA metrics and detected anomalies for an ingested batch."""

    model_config = ConfigDict(frozen=True)

    row_count: int = Field(ge=0)
    out_of_order_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    sequence_gap_count: int = Field(default=0, ge=0)
    crossed_book_count: int = Field(default=0, ge=0)
    stale_quote_count: int = Field(default=0, ge=0)
    quality_flag_mask: int = Field(default=0, ge=0)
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


def _check_monotonic_and_duplicates(
    *,
    timestamps: Sequence[datetime],
    dedup_keys: Sequence[tuple[Any, ...]],
    source_id: UUID,
) -> tuple[int, int, int, list[QualityIssueSpec]]:
    out_of_order = 0
    duplicates = 0
    mask = 0
    issues: list[QualityIssueSpec] = []
    seen_keys: set[tuple[Any, ...]] = set()
    prev_ts: datetime | None = None

    for ts, key in zip(timestamps, dedup_keys, strict=True):
        if prev_ts is not None and ts < prev_ts:
            out_of_order += 1
            mask |= int(DataQualityFlag.OUT_OF_ORDER)
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    event_ts_utc=ts,
                    event_type="OUT_OF_ORDER",
                    severity="WARN",
                    description=(
                        f"Timestamp {ts.isoformat()} precedes previous timestamp "
                        f"{prev_ts.isoformat()}"
                    ),
                )
            )
        if key in seen_keys:
            duplicates += 1
            mask |= int(DataQualityFlag.DUPLICATE)
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    event_ts_utc=ts,
                    event_type="DUPLICATE",
                    severity="WARN",
                    description=f"Duplicate event detected for key={key}",
                )
            )
        else:
            seen_keys.add(key)
        if prev_ts is None or ts > prev_ts:
            prev_ts = ts

    return out_of_order, duplicates, mask, issues


def run_ohlcv_qa(records: Sequence[OHLCVRecord], source_id: UUID) -> DataQualityReport:
    """Validate monotonic UTC timestamps and duplicates on OHLCV bars."""
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(str(r.instrument_id), r.timeframe, r.ts_exchange_utc) for r in records]
    ooo, dup, mask, issues = _check_monotonic_and_duplicates(
        timestamps=timestamps, dedup_keys=keys, source_id=source_id
    )
    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        quality_flag_mask=mask,
        issues=issues,
    )


def run_option_chain_qa(
    records: Sequence[OptionChainSnapshotRecord], source_id: UUID
) -> DataQualityReport:
    """Validate monotonic UTC timestamps, duplicates, and crossed bid/ask on option chains."""
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(str(r.instrument_id), r.cadence_sec, r.ts_exchange_utc) for r in records]
    ooo, dup, mask, issues = _check_monotonic_and_duplicates(
        timestamps=timestamps, dedup_keys=keys, source_id=source_id
    )
    crossed = 0
    for r in records:
        if r.bid_px is not None and r.ask_px is not None and r.bid_px >= r.ask_px:
            crossed += 1
            mask |= int(DataQualityFlag.CROSSED_BOOK)
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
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
        issues=issues,
    )


def run_trade_qa(records: Sequence[TickTradeRecord], source_id: UUID) -> DataQualityReport:
    """Validate monotonic UTC timestamps, duplicates, and sequence gaps on trade prints."""
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [
        (r.canonical_symbol, r.ts_exchange_utc, r.exchange_seq_id, r.trade_id, r.price, r.qty)
        for r in records
    ]
    ooo, dup, mask, issues = _check_monotonic_and_duplicates(
        timestamps=timestamps, dedup_keys=keys, source_id=source_id
    )
    seq_gaps = 0
    last_seq_by_symbol: dict[str, int] = {}
    for r in records:
        if r.exchange_seq_id is not None:
            prev_seq = last_seq_by_symbol.get(r.canonical_symbol)
            if prev_seq is not None and r.exchange_seq_id > prev_seq + 1:
                seq_gaps += 1
                mask |= int(DataQualityFlag.SEQUENCE_GAP)
                issues.append(
                    QualityIssueSpec(
                        source_id=source_id,
                        event_ts_utc=r.ts_exchange_utc,
                        event_type="SEQ_GAP",
                        severity="ERROR",
                        description=(
                            f"Trade sequence gap for {r.canonical_symbol}: "
                            f"expected {prev_seq + 1}, got {r.exchange_seq_id}"
                        ),
                    )
                )
            last_seq_by_symbol[r.canonical_symbol] = r.exchange_seq_id

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        sequence_gap_count=seq_gaps,
        quality_flag_mask=mask,
        issues=issues,
    )


def run_bbo_qa(
    records: Sequence[BBOQuoteRecord], source_id: UUID, *, max_staleness_ms: int = 5000
) -> DataQualityReport:
    """Validate monotonic UTC, duplicates, crossed/locked BBO, and stale quote gaps."""
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(r.canonical_symbol, r.ts_exchange_utc, r.bid_px, r.ask_px) for r in records]
    ooo, dup, mask, issues = _check_monotonic_and_duplicates(
        timestamps=timestamps, dedup_keys=keys, source_id=source_id
    )
    crossed = 0
    stale = 0
    prev_by_sym: dict[str, datetime] = {}
    for r in records:
        if r.bid_px >= r.ask_px:
            crossed += 1
            mask |= int(DataQualityFlag.CROSSED_BOOK)
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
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
                mask |= int(DataQualityFlag.STALE_QUOTE)
                issues.append(
                    QualityIssueSpec(
                        source_id=source_id,
                        event_ts_utc=r.ts_exchange_utc,
                        event_type="STALE_QUOTE",
                        severity="WARN",
                        description=(
                            f"Stale quote gap for {r.canonical_symbol}: "
                            f"{gap_ms:.0f}ms > {max_staleness_ms}ms"
                        ),
                    )
                )
        prev_by_sym[r.canonical_symbol] = r.ts_exchange_utc

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        crossed_book_count=crossed,
        stale_quote_count=stale,
        quality_flag_mask=mask,
        issues=issues,
    )


def run_l2_qa(
    records: Sequence[L2DepthSnapshotRecord], source_id: UUID, *, max_staleness_ms: int = 5000
) -> DataQualityReport:
    """Validate monotonic UTC, duplicates, crossed L2 top-of-book, and stale snapshot gaps."""
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(r.canonical_symbol, r.ts_exchange_utc, r.snapshot_type) for r in records]
    ooo, dup, mask, issues = _check_monotonic_and_duplicates(
        timestamps=timestamps, dedup_keys=keys, source_id=source_id
    )
    crossed = 0
    stale = 0
    prev_by_sym: dict[str, datetime] = {}
    for r in records:
        if r.bid_prices[0] >= r.ask_prices[0]:
            crossed += 1
            mask |= int(DataQualityFlag.CROSSED_BOOK)
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    event_ts_utc=r.ts_exchange_utc,
                    event_type="CROSSED_BOOK",
                    severity="ERROR",
                    description=(
                        f"Crossed L2 snapshot for {r.canonical_symbol}: "
                        f"best_bid={r.bid_prices[0]} >= best_ask={r.ask_prices[0]}"
                    ),
                )
            )
        prev_ts = prev_by_sym.get(r.canonical_symbol)
        if prev_ts is not None:
            gap_ms = (r.ts_exchange_utc - prev_ts).total_seconds() * 1000.0
            if gap_ms > max_staleness_ms:
                stale += 1
                mask |= int(DataQualityFlag.STALE_QUOTE)
                issues.append(
                    QualityIssueSpec(
                        source_id=source_id,
                        event_ts_utc=r.ts_exchange_utc,
                        event_type="STALE_QUOTE",
                        severity="WARN",
                        description=(
                            f"Stale L2 snapshot gap for {r.canonical_symbol}: "
                            f"{gap_ms:.0f}ms > {max_staleness_ms}ms"
                        ),
                    )
                )
        prev_by_sym[r.canonical_symbol] = r.ts_exchange_utc

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        crossed_book_count=crossed,
        stale_quote_count=stale,
        quality_flag_mask=mask,
        issues=issues,
    )


def run_l3_qa(records: Sequence[L3OrderEventRecord], source_id: UUID) -> DataQualityReport:
    """Validate monotonic UTC timestamps, duplicates, and sequence gaps on L3 MBO events."""
    timestamps = [r.ts_exchange_utc for r in records]
    keys = [(r.canonical_symbol, r.sequence_number, r.order_id, r.event_type) for r in records]
    ooo, dup, mask, issues = _check_monotonic_and_duplicates(
        timestamps=timestamps, dedup_keys=keys, source_id=source_id
    )
    seq_gaps = 0
    last_seq_by_symbol: dict[str, int] = {}
    for r in records:
        prev_seq = last_seq_by_symbol.get(r.canonical_symbol)
        if prev_seq is not None and r.sequence_number > prev_seq + 1:
            seq_gaps += 1
            mask |= int(DataQualityFlag.SEQUENCE_GAP)
            issues.append(
                QualityIssueSpec(
                    source_id=source_id,
                    event_ts_utc=r.ts_exchange_utc,
                    event_type="SEQ_GAP",
                    severity="CRITICAL",
                    description=(
                        f"L3 MBO sequence gap for {r.canonical_symbol}: "
                        f"expected {prev_seq + 1}, got {r.sequence_number}"
                    ),
                )
            )
        last_seq_by_symbol[r.canonical_symbol] = r.sequence_number

    return DataQualityReport(
        row_count=len(records),
        out_of_order_count=ooo,
        duplicate_count=dup,
        sequence_gap_count=seq_gaps,
        quality_flag_mask=mask,
        issues=issues,
    )
