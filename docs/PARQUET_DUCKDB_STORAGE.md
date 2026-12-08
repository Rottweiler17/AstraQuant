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

## 3. Multi-Date Batches, Manifests & Immutability

1. **Multi-Day Splitting:** `_write_partitioned_rows()` groups incoming records by UTC trading date (`day_key`) and writes one sorted Parquet partition file per date.
2. **Complete Batch Manifest (`file_manifest`):** Every partition produces a `ParquetPartitionFile` entry (`relative_path`, `day_key`, `row_count`, `sha256`). All entries are sorted by `relative_path` and stored in `ingestion_batches.file_manifest`, with `row_count` equal to the sum across all partitions and `checksum_sha256` computed as the `SHA-256` of the canonical manifest JSON.
3. **Immutable Write Protection:**
   - Each partition is first written to a temporary staging file and hashed.
   - If the target `part-{batch_id}.parquet` does not exist, the staging file is atomically promoted.
   - If the target file already exists and has an **identical** `SHA-256`, the retry is treated as idempotent without overwriting.
   - If the target file already exists with **different** content, `ImmutableBatchConflictError` is raised and the existing file is never overwritten.
   - `IngestionPipeline._record_batch_and_issues()` similarly validates matching `checksum_sha256` and `row_count` on `batch_id` retries.

---

## 4. Parameterized, Capability-Gated DuckDB Queries

`DuckDBQueryEngine` executes embedded `:memory:` DuckDB SQL over `read_parquet($1, hive_partitioning=true)` using positional `$1..$n` parameters (zero string interpolation of user inputs).
- Before returning `tick_trades`, `bbo_quotes`, `l2_orderbook_snapshots`, or `l3_orderbook_events`, `DuckDBQueryEngine` validates `DataCapabilityProfile` (failing closed with `CapabilityError` on insufficient tier, missing trade prints, or unresolved sequence gaps).
- `summarize_tick_provenance()` explicitly counts `BUY`, `SELL`, `UNKNOWN`, `observed`, and `inferred` records without coercing `UNKNOWN` volume.
