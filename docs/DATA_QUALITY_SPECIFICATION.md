# AstraQuant — Data Quality Specification

**Status:** Implemented (Sprint 2 — Aligned with Principal Architect Review)  
**Implementation Module:** `backend/app/ingestion/qa.py` & `backend/app/ingestion/pipeline.py`

---

## 1. Stream-Isolated Quality Evaluation

Data-quality checks operate independently per **logical stream** so interleaved multi-instrument batches never trigger false `OUT_OF_ORDER` alarms:

| Dataset | Stream Identity Key | Timestamp & Duplicate Checks | Continuity / Integrity Checks |
| :--- | :--- | :--- | :--- |
| **`OHLCVRecord`** | `(instrument_id, timeframe)` | Monotonic UTC + duplicate bar key | OHLC bounds (`high >= open/close/low`) |
| **`OptionChainSnapshotRecord`** | `(instrument_id, cadence_sec)` | Monotonic UTC + duplicate snapshot key | Crossed/locked option quotes (`bid_px >= ask_px`) |
| **`TickTradeRecord`** | `(canonical_symbol,)` | Monotonic UTC + duplicate trade key | Separate `_check_sequence_continuity()` on `exchange_seq_id` |
| **`BBOQuoteRecord`** | `(canonical_symbol,)` | Monotonic UTC + duplicate quote key | Crossed BBO (`bid_px >= ask_px`) + stale quote gap (`> max_staleness_ms`) |
| **`L2DepthSnapshotRecord`** | `(canonical_symbol, snapshot_type)` | Monotonic UTC + duplicate snapshot key | Crossed top-of-book (`bid[0] >= ask[0]`) + stale snapshot gap |
| **`L3OrderEventRecord`** | `(canonical_symbol,)` | Monotonic UTC + duplicate event key | Separate `_check_sequence_continuity()` on `sequence_number` |

---

## 2. Per-Record Flag Isolation

- `DataQualityReport` outputs both aggregate batch counters (`quality_summary`) and **`per_record_flags: list[int]`**.
- Quality bitmasks (`DataQualityFlag`: `OUT_OF_ORDER`, `DUPLICATE`, `SEQUENCE_GAP`, `CROSSED_BOOK`, `STALE_QUOTE`) are applied **only to the individual affected records**—clean records in the same batch retain `quality_flags = 0`.
- Individual issues are persisted to `data_quality_events` with `source_id`, `dataset_type`, `canonical_symbol`, `event_ts_utc`, `event_type`, `severity`, `description`, and `recovery_status`.

---

## 3. Stream-Scoped Sequence-Gap Invalidation & Explicit Resynchronization

1. **Detection & Stream Identity Persistence:** Any `SEQ_GAP` detected in `L3` (`l3_orderbook_events`) or sequenced `L1` trade (`tick_trades`) streams persists a `DataQualityEventModel` row with `event_type = 'SEQ_GAP'`, `dataset_type`, `canonical_symbol`, and `recovery_status = 'OPEN'`.
2. **Stream-Isolated Invalidation:** `/api/v1/data-capabilities` and `/api/v1/market-data/datasets/{source_id}/preview` populate `DataCapabilityProfile.unresolved_gap_streams` per `dataset_type`:
   - An `OPEN` `l3_orderbook_events` gap invalidates only `L3` features and `l3_orderbook_events` reads.
   - An `OPEN` `tick_trades` gap invalidates only trade-print features (`FOOTPRINT`, `DELTA_CVD`, `TICK_EXACT_VOLUME_PROFILE`, `LARGE_TRADES`, absorption proxies) and `tick_trades` reads—never invalidating unrelated `L2` depth or `L3` book state.
3. **No Implicit Recovery:** Ingesting subsequent clean events or batches **never** closes an `OPEN` `SEQ_GAP` or restores affected stream capabilities.
4. **Stream-Scoped Explicit Resynchronization:** `record_stream_resynchronization(..., source_id, dataset_type, canonical_symbol, resync_ts_utc, resync_ref)` updates only `OPEN` `SEQ_GAP` rows matching the exact `(source_id, dataset_type, canonical_symbol)` stream and appends a `RESYNC_COMPLETED` audit row. Resynchronizing an `L3` stream never clears an `OPEN` `L1` trade gap, and all original QA events + recovery audit records remain intact.

---

## 4. Batch Checksums & Ambiguous Commit Recovery

- PostgreSQL batches compute deterministic `SHA-256` digests over canonically serialized JSON records (`compute_sha256_bytes`).
- Parquet batches compute per-partition file `SHA-256` digests and a deterministic aggregate `SHA-256` over the sorted `file_manifest`.
- On commit exceptions (`IngestionPipeline.ingest_adapter()`), fresh-session verification distinguishes confirmed server commits (preserving Parquet files) from confirmed rollbacks (cleaning only failed unreferenced files) and unreachable-DB ambiguous outcomes (preserving files outside DuckDB visibility until `reconcile_orphaned_parquet_batches` quarantines any uncommitted orphans and logs an `ORPHANED_BATCH` QA audit event).
