# AstraQuant — Sprint 4 Architecture & Data Readiness (Basic Order Flow)

**Date:** 2026-12-16
**Status:** Readiness assessment only. **Sprint 4 implementation is not authorized**; nothing below has been implemented. Owner decisions D-S1–D-S6 (2026-12-16) are recorded in §7 and `DECISION_REGISTER.md`. Companion: `PRODUCT_VISION_RECONCILIATION.md`.
**Sources:** `IMPLEMENTATION_ROADMAP.md` (Sprint 4), `ORDERFLOW_SPECIFICATION.md`, ADR-001/002/005, `DATA_REQUIREMENTS.md`, `DATA_ENTITLEMENTS_AND_COMPLIANCE.md`, `DATABASE_SCHEMA.md` §2.3, the owner's blueprint §5 and §8, and the repository code at the 3B.5 baseline.

---

## 1. Sprint 4 scope as currently documented

`IMPLEMENTATION_ROADMAP.md` Sprint 4 ("Core Order Flow, Volume Profile & Footprint"; blueprint: "Basic order flow"):
1. `services/orderflow/` aggressor classification (`BUY`/`SELL`/`UNKNOWN` preserved, `is_inferred` tagged), footprint builder, diagonal and stacked imbalances, bid/ask delta, session and anchored CVD, CVD divergence.
2. Volume profile (session, developing, fixed range, composite, weekly, monthly): POC, VAH, VAL (70 % default), HVN, LVN, initial balance, value-area migration, with `EXACT_TICK` vs `INFERRED_COARSE` fidelity.
3. TradingView Lightweight Charts with custom primitives and capability/provenance badges.

Out of Sprint 4 (Sprint 5): large-trade and cluster detection, absorption and exhaustion detectors, L2 depth analytics and heatmaps, L3 reconstruction and replay.

---

## 2. What the 3B.5 baseline already provides

| Need | Present in the repository | Notes |
| :--- | :--- | :--- |
| Canonical trade record with aggressor provenance | `TickTradeRecord` (`domain/market_data.py`): `exchange_seq_id`, `trade_id`, `aggressor_side`, `aggressor_is_inferred`, `classification_method`, validator | Ready |
| BBO, L2 and L3 records | `BBOQuoteRecord`, `L2DepthSnapshotRecord` (validated shape), `L3OrderEventRecord` | Ready |
| Storage of dense trades | Parquet `tick_trades` dataset with manifest, checksums, atomic staging (`storage/parquet_store.py`); DuckDB read layer with capability check (`storage/duckdb_engine.py`) | Ready; no order-flow query functions yet |
| Capability gates for every Sprint 4 feature | `FeatureCapability.FOOTPRINT`, `DELTA_CVD`, `TICK_EXACT_VOLUME_PROFILE`, `COARSE_VOLUME_PROFILE` with minimum tiers; `DataCapabilityProfile.require()` | Ready |
| Entitlement gates | `ProviderEntitlement.require_storage_allowed / require_display_allowed / require_simulation_allowed` | Ready |
| Data quality | Stream-isolated QA, sequence-gap invalidation and resynchronization (`ingestion/qa.py`) | Ready |
| Tick size, lot size, sessions | `tick_size_history`, `lot_size_history`, `exchange_sessions` (effective-dated, Sprint 3A) | Ready; order-flow must read them, not constants |
| Synthetic fixtures | `SyntheticMarketDataAdapter`: L1 trades + BBO with `INFERRED_QUOTE_RULE` and `UNKNOWN`, L2 5-level, L3 sequenced MBO, all `is_synthetic=True` | Ready for engine tests |
| Derived-result tables | **Not migrated.** `footprint_bars`, `cvd_series`, `volume_profiles` exist only as planned DDL in `DATABASE_SCHEMA.md` §2.3 | Needs migration `0013` (authorization required) |
| Order-flow services and API | **None.** No `services/orderflow/`, no `/api/v1/orderflow/*` or `/api/v1/volume-profile` routes | To build |
| Charting | **Lightweight Charts not installed** (`frontend/package.json` has only next, react, react-dom). Approved in ADR-005, but adding the package is a new dependency | Needs explicit go-ahead |

---

## 3. Data readiness

### 3.1 Current state
**No real market-data source is registered.** Every source in the repository and its tests is synthetic (`is_synthetic=True`), and no provider entitlement for real NSE trades, quotes or depth has been approved. Consequently, Sprint 4 engines can be built and verified only on synthetic, deterministic fixtures; any real-data output would correctly return `UNAVAILABLE` until a source is verified and entitled.

### 3.2 What each Sprint 4 feature needs

| Feature | Minimum data | Fidelity label |
| :--- | :--- | :--- |
| Footprint, delta, CVD | Individual trade prints (`L1` trades, `L2`+trades, or `L3`) + an aggressor source (native flag, order-match, or BBO for quote rule) | `OBSERVED` or `INFERRED_*`; `UNKNOWN` volume kept |
| Tick-exact volume profile | Individual trade prints (side not needed) | `EXACT_TICK` |
| Coarse volume profile | `OHLCV` bars | `INFERRED_COARSE` |
| BBO-only feed | Not sufficient for any of the above (spread monitoring only) | Fails closed |

### 3.3 Candidate data paths (to be verified; none is committed)

| Path | What it is reported to provide | Tier | Open questions before any adapter |
| :--- | :--- | :--- | :--- |
| **A. NSE Data & Analytics — Historical Order & Trade Data, FAO segment** ([spec v1.19](https://nsearchives.nseindia.com//web/mediaattachment/2026-09/NSE_Hist_Order_Trade_Data_1.19_20260902144045.pdf)) | Daily files of order entries, modifications and cancellations and of trades (FUTIDX/OPTIDX/FUTSTK/OPTSTK), trades carrying buy and sell order numbers; time in "jiffies" (65 536 per second, about 15 µs); quantities in lots; pre-open vs regular market flag. A daily "trim" version, and "full" versions (with trade numbers) after 30 days for trades and 90 days for orders. | Historical `L3`-like | Licence terms, storage/derived-analytics/display rights and price ([NSE pricing file](https://nsearchives.nseindia.com//web/mediaattachment/2026-03/NSE_Pricing_file_-_Domestic_clients_20260309171343.pdf)); no explicit aggressor flag (see D-S2); lots-to-units conversion via `lot_size_history`; jiffy-to-UTC conversion; file sizes for NIFTY/BANKNIFTY options. |
| **B. NSE real-time tick-by-tick (TBT) feed** ([real-time subscription](https://www.nseindia.com/market-data/real-time-data-subscription)) | Exchange real-time order/trade broadcast for members and licensed vendors | Live `L3` | Eligibility, cost, infrastructure; live feeds are beyond Sprint 4. |
| **C. Authorized commercial vendors** | Varies by licence: OHLCV, option chains, possibly tick trades | Unknown | Full checklist in `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` §2.2 (true fills vs sampled, native vs inferred side, archival rights). |
| **D. Retail broker WebSocket (e.g. Kite Connect "full" mode)** ([docs](https://kite.trade/docs/connect/v3/websocket/)) | Per-instrument ticks with last traded price and quantity, cumulative volume, total buy/sell quantity, 5-level depth with order counts, exchange timestamp. The documentation does not state that every trade is streamed. | Sampled `L1` + 5-level `L2` snapshots | Not individual prints unless proven; trades reconstructed from volume differences would be inference and cannot give a genuine footprint. Live-only (no historical ticks). Broker terms and AstraQuant's exclusion of broker execution permissions (ADR-003) apply. |
| **E. OHLCV only** | Bars | `OHLCV` | Supports only `INFERRED_COARSE` volume profile. |

**Assessment.** Path A is the only identified path that could support genuine historical footprint, delta and CVD research for NIFTY/BANKNIFTY F&O, subject to licence verification. Path D cannot be treated as trade prints. The owner must choose a path and complete entitlement verification before any real-data adapter is written (DECISION D-S1).

---

## 4. Proposed Sprint 4 architecture (for approval)

### 4.1 Module layout (from `ORDERFLOW_SPECIFICATION.md` §2.1, reduced to Sprint 4)
```text
backend/app/services/orderflow/
├── classification.py   # aggressor side: OBSERVED passthrough, quote rule, tick rule, Lee-Ready; UNKNOWN kept
├── footprint.py        # price-step binning (Decimal / integer ticks), bid/ask/unknown volume, delta, imbalances
├── cvd.py              # bar delta, session CVD (session from exchange_sessions), anchored CVD, divergence flags
├── volume_profile.py   # POC, value area (two-level expansion), HVN/LVN, IB, VA migration; EXACT_TICK / INFERRED_COARSE
└── facade.py           # capability + entitlement + data-quality gates, point-in-time loading, provenance
```
- Pure functions over canonical records; no FastAPI or SQLAlchemy in engines (same pattern as `services/quant/`).
- Every result carries `capability_tier`, `aggressor_inferred`, `inference_method`, `classification_quality`, `source_coverage`, `calculation_version` and an input hash.
- Prices binned in integer ticks from `tick_size_history` as of the trade time; quantities in units via `lot_size_history` when the source reports lots.
- Session boundaries from `exchange_sessions` (no 09:15 constant; see reconciliation C5). Pre-open trades excluded from continuous bars unless requested.
- Never mix contracts, strikes or expiries in one series without an explicit, versioned roll rule.
- Sequence gaps or unresolved QA flags in the window → result `DEGRADED` or `UNAVAILABLE`, never silently filled.

### 4.2 Persistence
Migration `0013` creating `footprint_bars`, `cvd_series`, `volume_profiles` from `DATABASE_SCHEMA.md` §2.3 (TimescaleDB hypertables, JSONB levels). Alternative: compute on read in Sprint 4 and persist in Sprint 5. **DECISION D-S4.**

### 4.3 API
Read-only `GET` routes, consistent with the 3B.5 conventions (query-size guard, no-store headers, sanitized 422 envelope):
`/api/v1/orderflow/footprint`, `/api/v1/orderflow/delta`, `/api/v1/orderflow/cvd`, `/api/v1/volume-profile`, `/api/v1/volume-profile/levels` (names from `MASTER_ARCHITECTURE.md` §5.1). Prefix-based guards in `main.py` currently cover only `/api/v1/quant`; extending them to these prefixes is part of Sprint 4.

### 4.4 Frontend
Footprint, Volume Profile and CVD/Delta views using Lightweight Charts custom primitives, each showing source, tier, freshness, observed/inferred badge, calculation version and `UNAVAILABLE` states (`AGENTS.md` §3).

### 4.5 Proposed slicing
| Slice | Content |
| :--- | :--- |
| 4.1 | Order-flow mathematical specification + classification, footprint, delta/CVD engines on synthetic fixtures (no DB, no API) |
| 4.2 | Volume profile engine (`EXACT_TICK` and `INFERRED_COARSE`) |
| 4.3 | Persistence migration (if approved) + read-only API |
| 4.4 | Frontend views with Lightweight Charts |
| 4.5 | Real-data adapter for the approved provider (only after entitlement is registered) |

---

## 5. Decisions needed before Sprint 4 starts

| ID | Decision | Recommendation |
| :--- | :--- | :--- |
| D-S1 | Data path for real trade prints (A–E above) and who verifies the licence | Evaluate Path A first; build on synthetic data meanwhile |
| D-S2 | How to label aggressor side derived from order matching (trade's buy and sell order numbers matched to their entry times: the later order is the aggressor). The current enum has only `OBSERVED` and three `INFERRED_*` rules. | New explicit method value (e.g. `DERIVED_ORDER_MATCH`) with documented caveats for modified orders and auctions; not plain `OBSERVED` |
| D-S3 | Approve `ORDERFLOW_SPECIFICATION.md` (still Draft) with Sprint 4 clarifications: session source, tick binning, lot conversion, VA tie-breaks | Approve after a short order-flow mathematical specification (slice 4.1) |
| D-S4 | Persist derived results in Sprint 4 (migration 0013) or compute on read | Compute on read first; persist when the API is approved |
| D-S5 | Add `lightweight-charts` to the frontend | Yes (already approved in ADR-005), as part of slice 4.4 |
| D-S6 | Sprint 4 slicing (§4.5) | As proposed |

---

## 6. Documentation to write before or during Sprint 4

1. `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md`: classification rules and precedence, footprint binning, imbalance formulas, CVD anchoring, POC/VA/HVN/LVN algorithms with tie-breaks and incomplete profiles, coarse allocation of bar volume across price levels, worked numeric examples.
2. `SPRINT4_IMPLEMENTATION_PLAN.md` and `SPRINT4_TEST_STRATEGY.md` (acceptance targets from `ORDERFLOW_SPECIFICATION.md` §4).
3. `SPRINT4_API_CONTRACTS.md` for the order-flow and volume-profile routes.
4. ADR-008: aggressor classification from exchange order-match data (D-S2).
5. ADR-009 (if Path A is chosen): NSE historical order/trade data ingestion, timestamp and lot conversion, licence constraints.
6. Data-provider evaluation record for the chosen path (checklist in `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` §2.2).

---

## 7. Owner decision outcomes (2026-12-16)

| ID | Outcome |
| :--- | :--- |
| D-S1 | Evaluate **NSE Historical Order & Trade Data** first. No purchase, live adapter, ingestion or commercial use until licensing, storage, display, derived-analytics and research permissions are all verified. Synthetic fixtures allowed for engineering and mathematical tests. |
| D-S2 | Order-match-derived aggressor side gets **its own classification method and is labelled `INFERRED`**, never `OBSERVED`. Assumptions and limitations (order modifications, auctions, missing events, sequence gaps) must be documented. (Supersedes the "new explicit method value … not plain `OBSERVED`" recommendation in §5 by making `INFERRED` mandatory.) |
| D-S3 | `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` must be completed and **independently reviewed before** engine implementation. |
| D-S4 | **Compute on read.** No migration `0013` in the initial slices; persistence reconsidered only on measured performance and separate authorization. |
| D-S5 | Lightweight Charts **approved for slice 4.4**, subject to dependency, version and licence review. |
| D-S6 | Slicing **4.1–4.5 accepted** as proposed in §4.5 (4.3 without migration unless separately approved; 4.5 only after provider and licence approval). |

Sprint 4 implementation remains **not authorized**; work stops pending the owner's multi-agent governance setup.
