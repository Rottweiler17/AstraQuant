# ADR-002: Hybrid Order-Flow Data Model & Fidelity Separation

- **Status:** Accepted (Updated in Sprint 0 Architect Review)
- **Date:** 2026-12-07
- **Deciders:** Principal Architect & AstraQuant Engineering

---

## Context

Complete order-flow research—footprint charts, bid/ask delta, CVD, absorption, exhaustion, large trades, liquidity heatmaps, order-book analytics, and volume profiles (POC, VAH, VAL, HVN, LVN)—places competing demands on storage and compute:
- High-frequency trade prints, `L2` depth snapshots, `L3` order-by-order events, and sub-minute option chains generate dense multi-million-row archives that bloat relational OLTP tables.
- Meanwhile, research terminals need fast retrieval of `OHLCV` bars, baseline `1m` option chains, pre-computed footprint/profile summaries, and event records.
- Feeds vary across `OHLCV`, `L1`, `L2`, and `L3` tiers, requiring strict distinction between observed vs. inferred metrics and snapshot vs. event-derived heatmaps.

## Decision

1. **Hybrid Storage Split:**
   - **Apache Parquet + Embedded DuckDB (via Polars/PyArrow):** Authoritative immutable archive for `tick_trades`, `l2_orderbook_snapshots`, `l3_orderbook_events`, and dense sub-minute option chains, partitioned by `venue/symbol/year/month/day`.
   - **PostgreSQL + TimescaleDB:** Stores canonical `ohlcv_bars`, baseline `1m`/`5m` `option_chain_snapshots`, `footprint_bars`, `volume_profiles`, `cvd_series`, `order_flow_events`, `data_capability_profiles`, `provider_entitlements`, `data_quality_events`, and relational metadata.

2. **Uniform Provenance & Fidelity Preservation:**
   - Trade classifications preserve `BUY` / `SELL` / **`UNKNOWN`** without silently coercing unknown volume into buy/sell.
   - Every footprint, volume profile, CVD, and event output records `data_capability_level` (`OHLCV`, `L1`, `L2`, `L3`), `aggressor_inferred`, `inference_method`, and `calculation_version`.
   - `L2` snapshot heatmaps and `L3` event-derived heatmaps are strictly separated and labeled; sequence gaps immediately invalidate reconstructed `L3`/`L2` book state until resynchronized.

3. **Option-Chain Baseline & Extensibility:**
   - `1m` snapshots serve as the initial research baseline, with schema support (`cadence_sec`) for `5m` and sub-minute snapshots preserving `instrument_id`, `expiry_date`, `strike_price`, `contract_type` (`CE`/`PE`), `ts_exchange_utc`, `ts_receipt_utc`, and `source_id`.

## Consequences

- **Positive:** Keeps PostgreSQL fast for UI/metadata queries while DuckDB/Polars scan dense Parquet archives with minimal infrastructure; preserves complete provenance and prevents snapshot/event confusion.
- **Negative:** Requires synchronized batch metadata (`ingestion_batches`) linking Parquet partitions to PostgreSQL provenance records.
- **Mitigation:** Centralize Parquet registration and QA checks in a single storage module validated by Pytest integration tests.
