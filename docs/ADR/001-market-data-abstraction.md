# ADR-001: Provider-Agnostic Market Data Abstraction & Capability Gating

- **Status:** Proposed (Sprint 0)
- **Date:** 2026-12-07
- **Deciders:** AstraQuant Architecture Team

---

## Context

AstraQuant starts with Indian index derivatives (`NSE` `NIFTY` and `BANKNIFTY` futures and options) and will expand later to global equities, forex, commodities, and crypto. Market data across these domains arrives from heterogeneous sources: official exchange historical dumps (e.g., NSE TBT), commercial historical APIs, local Parquet archives, and strictly bounded read-only vendor/broker streams.

Tightly coupling analytics or UI code to any single broker or vendor schema causes two severe failures:
1. Vendor lock-in and brittle refactoring when expanding to new asset classes or switching data providers.
2. Silent feature fabrication—where downstream analytics assume a broker API supplies full historical trades or L2 depth when it only supplies 1-minute OHLCV or throttled 5-level snapshots.

## Decision

1. **Canonical Domain Model & Ports (`MarketDataPort`):**
   - All ingestion adapters normalize external feeds into canonical AstraQuant schemas (`CanonicalInstrument`, `CanonicalOHLCV`, `CanonicalTrade`, `CanonicalL2Snapshot`, `CanonicalOptionChainSnap`) before storage or analysis.
   - Instruments use a venue-qualified canonical identifier (`{venue}:{asset_class}:{base_symbol}[:{expiry}[:{strike}:{opt_type}]]`).
   - Session calendars, tick sizes, lot-size histories, and fee schedules are injected per venue rather than hardcoded.

2. **Mandatory `DataSource` & `CapabilityProfile` Metadata:**
   - Every ingested batch references a `data_sources` record declaring `fidelity_tier` (`L3_MBO`, `L2_MBP`, `L1_TRADE`, `OHLCV_1S`, `OHLCV_1M`, `OHLCV_1D`), `aggressor_native` (`bool`), `depth_levels_max` (`int`), `snapshot_cadence_ms`, and `redistribution_allowed`.
   - Analytical endpoints and research runners query the `CapabilityProfile` at runtime and **fail closed** (HTTP `422` / explicit `CapabilityError`) when asked to compute metrics unsupported by the selected dataset.

3. **Explicit Observed vs. Inferred Tagging:**
   - Every derived or heuristic field (`aggressor_is_inferred`, `greeks_inferred`, `profile_fidelity`) is persisted and surfaced to the API and UI.

## Consequences

- **Positive:** Prevents vendor/broker lock-in; guarantees multi-asset extensibility; eliminates false precision in order-flow research; enforces licensing compliance automatically.
- **Negative:** Adds initial boilerplate for canonical mappers and capability checks in Sprint 1–2 before any charts are rendered.
- **Mitigation:** Keep initial canonical Pydantic schemas minimal and focused strictly on NSE NFO + OHLCV/L1/L2 primitives.
