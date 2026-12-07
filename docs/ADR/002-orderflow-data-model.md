# ADR-002: Hybrid Order-Flow Data Model & Fidelity Separation

- **Status:** Proposed (Sprint 0)
- **Date:** 2026-12-07
- **Deciders:** AstraQuant Architecture Team

---

## Context

Complete order-flow research—footprint charts, bid/ask delta, CVD, absorption, exhaustion, large trades, liquidity heatmaps, order-book analytics, and volume profiles (POC, VAH, VAL, HVN, LVN)—places competing demands on storage and compute:
- High-frequency tick trades and L2 order-book snapshots across NIFTY/BANKNIFTY futures and active option strikes can generate tens of millions of rows per month, which bloat standard row-oriented relational tables and slow down OLTP metadata queries.
- Meanwhile, the Next.js frontend requires sub-second retrieval of OHLCV bars, pre-aggregated footprint bars, and session profiles, while quantitative researchers need fast vectorized scans over multi-month tick/L2 histories.
- Additionally, different order-flow datasets have fundamentally different observability (e.g., native exchange aggressor vs. Lee-Ready heuristic; 20-level L2 depth vs. trade-only L1 vs. OHLCV).

## Decision

1. **Hybrid Storage Split:**
   - **Apache Parquet + Embedded DuckDB (via Polars/PyArrow):** Authoritative archive for raw/canonical `tick_trades` and `l2_orderbook_snapshots`, partitioned by `venue/symbol/year/month/day`. DuckDB executes vectorized SQL directly over Parquet without requiring a separate distributed cluster.
   - **PostgreSQL + TimescaleDB:** Stores canonical `ohlcv_bars`, pre-computed `footprint_bars`, `option_chain_snapshots`, `data_sources`, and relational metadata for fast API/UI serving.

2. **Uniform Fidelity & Provenance Model on Every Order-Flow Artifact:**
   - Every computed `footprint_bars` row and analytical response records:
     - `aggressor_inferred: bool` and `inference_method` (`OBSERVED`, `QUOTE_RULE`, `LEE_READY`, `TICK_RULE`)
     - `profile_fidelity` (`EXACT_TICK` vs `INFERRED_COARSE`)
     - `absorption_mode` (`FULL_DEPTH_BACKED` vs `PROXY_NO_DEPTH`)
   - Liquidity Heatmaps and Order-Book Imbalance (`OBI`) strictly require `L2_MBP` or `L3_MBO` records and are **never** backfilled or approximated from OHLCV or trade-only streams.

## Consequences

- **Positive:** Keeps PostgreSQL lean and fast for UI queries; provides high-speed columnar research via DuckDB/Polars with minimal infrastructure (no Kafka, ClickHouse, or Redis needed initially); prevents misinterpreting heuristic order flow as exchange-observed flow.
- **Negative:** Requires maintaining schema alignment between Parquet files and PostgreSQL `ingestion_batches` metadata, plus a deterministic cache/pre-aggregation step for UI footprint bars.
- **Mitigation:** Centralize Parquet read/write and `ingestion_batches` registration in a single storage module validated by integration tests.
