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
- Individual issues are persisted to `data_quality_events` with `source_id`, `canonical_symbol`, `event_ts_utc`, `event_type`, `severity`, `description`, and `recovery_status`.

---

## 3. Sequence-Gap Invalidation & Explicit Resynchronization

1. **Detection & Persistence:** Any `SEQ_GAP` detected in `L3` or sequenced trade streams persists a `DataQualityEventModel` row with `event_type = 'SEQ_GAP'` and `recovery_status = 'OPEN'`.
2. **Fail-Closed Capability State:** `/api/v1/data-capabilities` and `/api/v1/market-data/datasets/{source_id}/preview` inspect `data_quality_events` for any `OPEN` `SEQ_GAP`. While present, `has_sequence_gaps = True` invalidates `L3` (and `L2`) book capabilities, returning `UNAVAILABLE` / HTTP `422`.
3. **No Implicit Recovery:** Ingesting subsequent clean events or batches **never** closes an `OPEN` `SEQ_GAP` or restores `L3` availability.
4. **Explicit Resynchronization:** Only `record_stream_resynchronization()` (`backend/app/ingestion/pipeline.py`) marks matching `OPEN` `SEQ_GAP` rows `recovery_status = 'RESYNCHRONIZED'` (recording `resolved_ts_utc` and `resync_ref`) while inserting a `RESYNC_COMPLETED` audit row—preserving the complete original QA event and recovery history.

---

## 4. Batch Checksums

- PostgreSQL batches compute deterministic `SHA-256` digests over canonically serialized JSON records (`compute_sha256_bytes`).
- Parquet batches compute per-partition file `SHA-256` digests and a deterministic aggregate `SHA-256` over the sorted `file_manifest`.
