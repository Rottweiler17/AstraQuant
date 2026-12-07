# ADR-001: Vendor-Independent Market Data Abstraction & Four-Tier Capability Gating

- **Status:** Accepted (Updated in Sprint 0 Architect Review)
- **Date:** 2026-12-07
- **Deciders:** Principal Architect & AstraQuant Engineering

---

## Context

AstraQuant starts with Indian index derivatives (`NSE` `NIFTY` and `BANKNIFTY` futures and options) and will expand later to global equities, forex, commodities, and crypto. Market data across these domains arrives from heterogeneous sources: historical Parquet/CSV archives, licensed exchange feeds, authorized commercial vendors, and strictly read-only data APIs.

Tightly coupling analytics or UI code to any single broker or vendor schema causes vendor lock-in and silent feature fabrication—where downstream analytics assume historical trades, aggressor flags, or L2/L3 depth exist when the source only provides OHLCV bars or throttled depth snapshots.

## Decision

1. **Vendor-Independent `MarketDataPort` & Canonical Models:**
   - All ingestion adapters normalize external feeds into canonical AstraQuant schemas (`CanonicalInstrument`, `CanonicalOHLCV`, `CanonicalTrade`, `CanonicalL2Snapshot`, `CanonicalL3OrderEvent`, `CanonicalOptionChainSnapshot`) before storage or analysis.
   - No specific broker or commercial vendor is committed until its actual capabilities, historical coverage, API limits, and licensing terms are verified.
   - Instruments use canonical venue-qualified identifiers (`{venue}:{asset_class}:{base_symbol}[:{expiry}[:{strike}:{opt_type}]]`), with `instrument_snapshots` and `lot_size_history` preserving historical identity.

2. **Four Distinct Capability Tiers (`OHLCV`, `L1`, `L2`, `L3`):**
   - **`OHLCV`:** Aggregated price/volume bars (`1s`, `1m`, `5m`, `1d`). Supports coarse bar-approximated Volume Profile (`INFERRED_COARSE`); **disables** footprint, delta/CVD, L2 analytics, and heatmaps.
   - **`L1`:** Individual trade prints (`L1` trades) and/or Best Bid/Ask (`BBO`) quotes. **Individual trade prints are required for genuine footprint construction, delta, CVD, and tick-exact Volume Profile; BBO quotes alone do not provide trade volume or a genuine footprint** (BBO-only supports spread/quote monitoring only). When trade prints are classified via BBO quotes without native exchange aggressor flags, quote-based aggressor classification must be labelled **`INFERRED`** and **`UNKNOWN`** classifications must always be preserved. **Disables** L2 depth imbalance, liquidity heatmaps, and order-event replay.
   - **`L2`:** Market-by-Price (`MBP`) multi-level depth snapshots ($k$ levels) + trades. Supports spread, $k$-level OBI, microprice, book slope, and **snapshot-based liquidity heatmaps**; **disables** order-by-order queue reconstruction, true inter-snapshot add/cancel tracking, and L3 event replay.
   - **`L3`:** Sequenced Market-by-Order (`MBO`) event stream (`NEW`/`MOD`/`CANCEL`/`TRADE`). Supports book reconstruction, queue/liquidity persistence analysis, observed aggressor matching, and event-derived heatmap replay (subject to zero sequence gaps).

3. **Fail-Closed Runtime Enforcement & Provenance:**
   - Every analytical endpoint validates the dataset's `DataCapabilityProfile` before computation and fails closed (`CapabilityError` / HTTP `422`) when unsupported capabilities are requested.
   - Every derived metric persists explicit `is_inferred`, `inference_method`, and `calculation_version` metadata.

## Consequences

- **Positive:** Prevents vendor/broker lock-in; guarantees clear separation between `L2` depth snapshots and `L3` order-by-order events; eliminates false precision and unsupported claims.
- **Negative:** Requires maintaining capability profiles and fail-closed guards across all endpoints from Sprint 1 onward.
- **Mitigation:** Enforced via Pydantic domain contracts and mandatory Pytest capability-gating tests starting in Sprint 1.
