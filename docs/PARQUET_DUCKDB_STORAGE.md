# AstraQuant — Partitioned Parquet & Embedded DuckDB Storage

**Status:** Implemented (Sprint 2 — Aligned with Principal Architect Review)  
**Implementation Modules:** `backend/app/storage/parquet_store.py` & `backend/app/storage/duckdb_engine.py`

---

## 1. Hybrid Storage Boundary

- **PostgreSQL + TimescaleDB:** Stores relational metadata (`instruments`, `derivatives_contracts`, `lot_size_history`, `exchange_sessions`), capability/entitlement registry (`data_sources`, `data_capability_profiles`, `provider_entitlements`), batch & QA audit trails (`ingestion_batches`, `data_quality_events`), canonical `ohlcv_bars`, and `>= 60s` baseline `1m`/`5m` `option_chain_snapshots`.
- **Apache Parquet + Embedded DuckDB:** Stores dense analytical datasets (`tick_trades`, `bbo_quotes`, `l2_orderbook_snapshots`, `l3_orderbook_events`, and `< 60s` `option_chain_subminute`) with ZSTD compression and zero-copy vectorized reads.

---

## 2. Hive Partition Layout & Path Safety

Partition path format beneath `ASTRAQUANT_PARQUET_ROOT_DIR`:

```text
{root_dir}/{dataset_type}/venue={VENUE}/symbol={BASE_SYMBOL}/year={YYYY}/month={MM}/day={DD}/part-{batch_id}.parquet
```

- `ParquetArchiveStore.resolve_safe_path()` enforces `resolved.is_relative_to(root_dir)` on every read and write, blocking `..` or absolute path-traversal attempts.
- Venue and symbol partition tokens are strictly validated (`[A-Za-z0-9_-]`).

---

## 3. Authoritative Ordering, Atomic Multi-Date Batches & Immutability

1. **Authoritative Exchange Sequence Ordering (`_sort_partition_table()`):**
   - `l3_orderbook_events`: Ordered strictly by exchange `sequence_number ASC` first (with `ts_exchange_ns`, `ts_receipt_ns`, `canonical_symbol`, `order_id`, `event_type` as tie-breakers)—never reordered by `ts_exchange_ns` ahead of sequence numbers when timestamp anomalies occur (anomalies remain logged in QA).
   - `tick_trades`: Sequenced trades (`exchange_seq_id IS NOT NULL`) sort primarily by `exchange_seq_id ASC`; unsequenced trades follow deterministically by `ts_exchange_ns ASC`, `ts_receipt_ns ASC`, `canonical_symbol`, `trade_id`, and stable arrival order.
   - `bbo_quotes`, `l2_orderbook_snapshots`, `option_chain_subminute`: Deterministic ordering by `ts_exchange_ns ASC`, `ts_receipt_ns ASC`, and canonical contract/stream keys with stable tie-breaking, guaranteeing byte-identical retries.
2. **Atomic Three-Phase Multi-Date Batch Writes:**
   - **Phase 1 (Stage & Hash All):** Every UTC date partition (`day_key`) in the batch is written to an isolated `.staging-{batch_id}-*.parquet` file and SHA-256 hashed before any target file is touched.
   - **Phase 2 (Preflight All Targets):** Every target `part-{batch_id}.parquet` is verified before promotion. Any conflicting SHA-256 on *any* partition raises `ImmutableBatchConflictError` before *any* partition in the batch is promoted.
   - **Phase 3 (Promote & Rollback Safety):** Only non-existing targets are atomically promoted (`staging.replace(target)`); matching-SHA targets remain untouched (idempotent retry). Any failure triggers rollback cleanup of newly promoted files for that failed batch plus all staging files—zero partial multi-date batches can persist.
3. **Complete Batch Manifest (`file_manifest`):** Every partition produces a `ParquetPartitionFile` entry (`relative_path`, `day_key`, `row_count`, `sha256`). All entries are sorted by `relative_path` and stored in `ingestion_batches.file_manifest`, with total `row_count` summed across partitions and aggregate `checksum_sha256` derived from canonical manifest JSON.

---

## 4. Committed-Only DuckDB Queries, Commit Boundary & Orphan Reconciliation

1. **Committed-Batch Visibility (`ingestion_batches.publication_status`):**
   - Parquet batches transition through an auditable commit lifecycle (`STAGED`, `COMMITTED`, `ROLLED_BACK`, `ORPHANED`).
   - Inside `IngestionPipeline.ingest_adapter()`, PostgreSQL records (`ingestion_batches` with `publication_status = 'COMMITTED'` and full `file_manifest`) commit inside a single database transaction.
   - **Ambiguous Commit Outcome Handling:** If `session.commit()` raises (for example due to a lost server acknowledgement or network drop), `ingest_adapter()` **never blindly deletes newly promoted Parquet files**. When appropriate, it rolls back the local uncommitted SQLAlchemy transaction and opens a **fresh independent database session** to verify the authoritative server commit state:
     - If the fresh session confirms `publication_status == 'COMMITTED'`, every referenced Parquet file is preserved intact.
     - If the fresh session confirms the batch did NOT commit, only unreferenced files newly promoted by that failed attempt are removed (never touching files referenced by any committed manifest).
     - If PostgreSQL is unavailable or commit state remains ambiguous, promoted Parquet files are left in place on disk (hidden from DuckDB queries) for startup reconciliation (`reconcile_orphaned_parquet_batches`) to identify and quarantine if uncommitted.
2. **No Directory Globs in DuckDB (`DuckDBQueryEngine`):**
   - `DuckDBQueryEngine` NEVER discovers Parquet files via directory globs (`**/*.parquet`). Instead it resolves the exact explicit `relative_path` list from `ingestion_batches` rows where `storage_backend = 'PARQUET'` and `publication_status = 'COMMITTED'` (or explicitly injected `published_batches` in pure unit tests), validates every path via `resolve_safe_path()`, and passes `[committed_files]` into parameterized `read_parquet($1, hive_partitioning=true)`.
   - Rolled-back transactions or crashed writes whose files exist on disk without a `COMMITTED` manifest row are therefore never queryable.
3. **Startup / On-Demand Orphan Reconciliation (`reconcile_orphaned_parquet_batches`):**
   - `detect_orphaned_parquet_batches()` (read-only) and `reconcile_orphaned_parquet_batches()` (invoked during FastAPI `lifespan` startup and available directly) compare physical active `.parquet` and `.staging-*` files against `COMMITTED` DB manifests.
   - Valid committed files are never modified or deleted. Uncommitted active orphan files are moved out of active partitions into `_quarantine/`, abandoned `.staging-*` files are cleaned, `STAGED` rows are marked `ORPHANED`, an `ORPHANED_BATCH` audit event is recorded, and `/api/v1/data-health` exposes `orphaned_batch_count`, `incomplete_batch_count`, `missing_committed_file_count`, and `orphaned_files`.
4. **Parameterized, Capability-Gated Analytical Queries:**
   - Before returning `tick_trades`, `bbo_quotes`, `l2_orderbook_snapshots`, `l3_orderbook_events`, or `option_chain_subminute`, `DuckDBQueryEngine` enforces `DataCapabilityProfile` (including explicit `require_option_chain(cadence_sec=...)`, filtering SQL to `supported_option_chain_cadences_sec`, and stream-scoped sequence-gap checks), failing closed with `CapabilityError` on unverified/revoked capabilities or unsupported cadences.
   - DuckDB preview queries preserve exchange sequence ordering (`ORDER BY sequence_number ASC` for `l3_orderbook_events` and `ORDER BY (exchange_seq_id IS NULL) ASC, exchange_seq_id ASC` for `tick_trades`).
   - `summarize_tick_provenance()` explicitly counts `BUY`, `SELL`, `UNKNOWN`, `observed`, and `inferred` records without coercing `UNKNOWN` volume.
