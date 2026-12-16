# AstraQuant — Master Architecture (Authoritative)

**Document Status:** Authoritative Single Source of Truth (Consolidated Sprint 0 — Awaiting Architect Sign-Off)  
**Scope:** Research-First, Virtual-Trading-Only Quantitative, Order-Flow & Derivatives Research Platform  
**Initial Market Focus:** Indian Index Derivatives — NSE `NIFTY` and `BANKNIFTY` Futures and Options (`NFO`)  
**Future Extensibility:** Global Equities, Forex, Commodities, and Crypto  

> **Authority Notice:** Per [ADR-004](ADR/004-architecture-authority-and-consolidation.md), this document (`docs/MASTER_ARCHITECTURE.md`) is the **sole authoritative architecture specification** for AstraQuant. The earlier root draft (`Master_Architecture.md`) has been moved to [ORIGINAL_FULL_IMPLEMENTATION_PLAN.md](archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md) as non-authoritative historical reference.

> **Owner decisions (2026-12-16, `DECISION_REGISTER.md`):** this document remains the implementation authority, including for terminal navigation (§5.3; final reconciliation deferred, D3). The owner-approved [PRODUCT_VISION.md](PRODUCT_VISION.md) is a **non-authoritative** long-term product vision (D5); it does not change the invariants in §1. ADR-003 (virtual-only) is accepted as binding for the current development phase (D2): no broker order execution is authorized in current sprints, and any future broker connectivity requires its own ADR and approvals.

---

## 1. Product Vision & Non-Negotiable Operating Restrictions

AstraQuant is a **strictly research-first, virtual-trading-only** quantitative and microstructure research platform combining market-data normalization, futures and options analytics, order flow and auction market theory, systematic strategy research, statistical/ML modeling, multi-agent research orchestration with deterministic validation, historical replay, backtesting, virtual position simulation, and audit trails.

### Non-Negotiable Invariants
1. **Research & Virtual Trading Only:** Zero live order placement, modification, cancellation, or execution; zero broker order-management API integration; zero live trading credentials or hidden live-execution modes.
2. **Market-Data Auth Isolated from Execution:** Read-only market-data adapters (once verified and licensed) remain strictly decoupled from any execution permissions.
3. **Observed vs. Inferred Separation:** Never describe an inferred microstructure event (e.g., heuristic aggressor side, coarse profile, price-volume proxy absorption) as confirmed exchange-observed activity. Unknown-side trade volume must remain explicitly visible (`UNKNOWN`) and never silently coerced into buy or sell flow.
4. **Fail Closed on Capability Gaps:** Every dataset carries a `DataCapabilityProfile` across four distinct capability tiers (`OHLCV`, `L1`, `L2`, `L3`). Unsupported features must fail closed (`CapabilityError` / HTTP `422`) and render as `UNAVAILABLE`—never fabricated.
5. **Deterministic Validation Gate:** AI agents and ML models cannot bypass deterministic data-quality, capability, point-in-time leakage, or risk checks.
6. **Realistic Cost & Execution Modeling:** All backtests and virtual simulations must incorporate bid/ask spread awareness, configurable slippage, and India F&O statutory charges—never assuming frictionless fills at Last Traded Price (LTP).
7. **Missing or Stale Data Invalidates Downstream Decisions:** Sequence gaps, stale quotes, or crossed books must surface visible warnings and suspend affected event detection and new virtual entries.
8. **Minimal Viable Infrastructure:** Start with a modular FastAPI backend, Next.js frontend, PostgreSQL + TimescaleDB, and Parquet + DuckDB. Redis, Kafka, Rust components, and microservices are explicitly deferred until justified by measured bottlenecks.

---

## 2. Architecture Consolidation Summary (Conflict Resolution)

This consolidated specification reconciles the earlier root draft (`Master_Architecture.md`, archived at [ORIGINAL_FULL_IMPLEMENTATION_PLAN.md](archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md)) with `docs/MASTER_ARCHITECTURE.md` per [ADR-004](ADR/004-architecture-authority-and-consolidation.md):

| Area | Resolution Adopted |
| :--- | :--- |
| **Provider Commitment** | **Vendor-independent `MarketDataPort`.** No single retail broker (such as Kite Connect) is committed as the initial provider until actual capabilities, historical coverage, API limits, and licensing are verified. |
| **Capability Tiers** | Standardized on four explicit tiers: **`OHLCV`**, **`L1`**, **`L2`**, and **`L3`**, strictly separating **L2 depth snapshots** from **L3 order-by-order (`MBO`) events**. |
| **Option-Chain Cadence** | Configurable snapshot cadence with **`1m` baseline**, schema support for **`5m` and sub-minute** snapshots, preserving instrument, expiry, strike, `CE`/`PE`, timestamp, and source provenance. |
| **Python & Frontend Tech** | **Python 3.12** + **`uv`** (`pyproject.toml` + `uv.lock`); **Next.js + TypeScript + Tailwind CSS + TradingView Lightweight Charts** using **custom chart primitives initially** (Canvas/WebGL only if later profiling justifies it). |
| **Storage Split** | **PostgreSQL + TimescaleDB** for metadata, instruments, capabilities/entitlements, canonical bars, option summaries, experiments, and virtual ledger; **Parquet + DuckDB** for dense ticks, L2 depth snapshots, L3 order events, and sub-minute chains. |
| **Sprint 1 Scope** | Restricted strictly to backend/DB/Pydantic/Alembic/Docker/Pytest foundation (no frontend build, no order-flow math, no broker adapters, no ML/LLM agents in Sprint 1). |

---

## 3. High-Level System Architecture

```text
+-----------------------------------------------------------------------------------+
|                        ANALYTICS & RESEARCH TERMINAL (Next.js / TS)               |
|  Next.js App Router | Tailwind CSS | TradingView Lightweight Charts + Primitives  |
|  - Provenance, Capability Tier, Freshness & Calculation Version Badges Everywhere |
+-----------------------------------------+-----------------------------------------+
                                          | Read-Only REST + Typed WS Streams
                                          v
+-----------------------------------------------------------------------------------+
|                        BACKEND API & SERVICES (Python 3.12 / FastAPI)             |
|                                                                                   |
|  +---------------------------+  +----------------------------------------------+  |
|  | Market Data Normaliser    |  | Order-Flow & Microstructure Engine           |  |
|  | - Vendor-Independent Port |  | - Trade/Book Normalizer & Sequence Validator |  |
|  | - Instrument Master (NFO) |  | - Aggressor Classifier (w/ UNKNOWN support)  |  |
|  | - Capability & QA Gates   |  | - Footprint, Delta/CVD, Volume Profile (AMT) |  |
|  | - Option-Chain Baseline   |  | - Absorption, Exhaustion, Large Trades       |  |
|  +---------------------------+  | - L2 Depth Analytics & L2/L3 Liquidity Heatmap|  |
|                                 +----------------------------------------------+  |
|                                                                                   |
|  +---------------------------+  +----------------------------------------------+  |
|  | Market Intelligence &     |  | Quant Research, Event Study & ML Engine      |  |
|  | Derivatives Engine        |  | - Stats, Regressions, Factor Models          |  |
|  | - Regime & Hurst (R/S,DFA)|  | - Event Studies (CAR/CAV, MFE/MAE)           |  |
|  | - Black-76/BSM, IV, Greeks|  | - Walk-Forward & Purged/Embargoed CV         |  |
|  | - F&O Divergence Analysis |  | - scikit-learn, XGBoost, LightGBM            |  |
|  | - Monte Carlo, VaR, ES    |  | - Agentic Proposer + Deterministic Validator |  |
|  +---------------------------+  +----------------------------------------------+  |
|                                                                                   |
|  +-----------------------------------------------------------------------------+  |
|  | Isolated Virtual Trading & Performance Ledger (VIRTUAL_ONLY)                |  |
|  | - Signal Lifecycle Gate -> Risk Gate -> Bid/Ask & Slippage Fill Sim         |  |
|  | - India NFO Statutory Cost Model -> Virtual Positions, MTM, Attribution     |  |
|  +-----------------------------------------------------------------------------+  |
+-------------------+---------------------------------------------+-----------------+
                    |                                             |
                    v                                             v
+---------------------------------------+     +-------------------------------------+
|   POSTGRESQL + TIMESCALEDB            |     |    PARQUET + DUCKDB (EMBEDDED)      |
|   - Instrument Master & Snapshots     |     |   - Immutable Raw/Canonical Ticks   |
|   - DataCapabilityProfile & Licenses  |     |   - L2 Depth Snapshots              |
|   - Canonical OHLCV & Option Chains   |     |   - L3 Order Events (when licensed) |
|   - Derived Profiles, Events & Runs   |     |   - Sub-Minute Option Chains        |
|   - Virtual Portfolio & Audit Ledger  |     |   - Zero-Copy Polars/DuckDB Scans   |
+---------------------------------------+     +-------------------------------------+
```

---

## 4. Core Domain Subsystems

### 4.1 Multi-Asset Instrument Master & Snapshots
- **Supported Instrument Types:** `INDEX`, `EQUITY`, `FUTURE`, `OPTION`, `CURRENCY`, `COMMODITY`, `CRYPTO`.
- **Initial NSE NFO Coverage:**
  - Underlying Indices: `NIFTY`, `BANKNIFTY`.
  - Futures: Current and next-expiry `NIFTY` and `BANKNIFTY` futures (plus expired historical contracts).
  - Options: `NIFTY` and `BANKNIFTY` `CE` and `PE` across configurable expiries and ATM $\pm N$ strikes.
- **Required Instrument Metadata:** Exchange, segment, canonical symbol, provider/exchange token, underlying ID, instrument type, expiry date, strike price, option type (`CE`/`PE`), historical lot size, tick size, contract multiplier, currency, trading calendar, and validity dates.
- **No Hardcoding:** Never hardcode expiry dates, lot sizes, or tick sizes. Archive `instrument_snapshots` and `lot_size_history` to preserve point-in-time historical contract identity.

### 4.2 Vendor-Independent Market Data & Four-Tier Capability Model
All external sources connect via `MarketDataPort` adapters and normalize timestamps (`ts_exchange_utc` and `ts_receipt_utc`), sequence numbers (if supplied), provider ID, raw-source reference, and quality status.

| Capability Tier | Data Observed | Supported Capabilities | Explicitly Unsupported (`UNAVAILABLE`) |
| :--- | :--- | :--- | :--- |
| **`OHLCV`** | Aggregated candles (`1s`/`1m`/`1d`), volume, optional OI | Price structure, coarse bar-interpolated Volume Profile (`INFERRED_COARSE`), stats/regime/backtest on bars | Footprint, true Delta/CVD, large trade prints, sweeps, L2 OBI, heatmaps, queue analysis |
| **`L1`** | Individual trade prints and/or Best Bid/Ask (`BBO`) quotes (`L1` trades vs. BBO-only) | With **individual trade prints**: tick-exact Volume Profile; Footprint, Delta/CVD, Large Trades (quote-based aggressor classification must be labelled **`INFERRED`** unless natively supplied, preserving **`UNKNOWN`**), price-volume proxy absorption/exhaustion. **BBO quotes alone** support spread/quote analytics only (no trade volume or genuine footprint). | L2 depth imbalance, multi-level liquidity heatmap, resting liquidity pulling/adding, queue reconstruction (and footprint/CVD/volume profile disabled when trade prints are absent) |
| **`L2`** | Market-by-Price (`MBP`) multi-level depth snapshots ($k$ levels) + trades | Everything in `L1` + Spread, $k$-level Depth Imbalance (`OBI`), Microprice, Book Slope, **Snapshot-Based Liquidity Heatmap**, depth-backed absorption (if cadence sufficient) | Order-by-order queue reconstruction, exact inter-snapshot add/cancel tracking, individual order lifetime |
| **`L3`** | Sequenced Market-by-Order (`MBO`) events (`NEW`/`MOD`/`CANCEL`/`TRADE`) | Full book reconstruction, true order-level aggressor side, liquidity additions/cancellations/pulling, queue persistence, event-derived heatmap replay | Unavailable if feed has sequence gaps or incomplete licensing |

### 4.3 Option-Chain Architecture
- **Configurable Cadence:** Supports `1m` (initial research baseline), `5m`, and sub-minute snapshots where data access permits.
- **Required Fields:** `ts_exchange_utc`, `ts_receipt_utc`, `instrument_id`, `underlying_id`, `expiry_date`, `strike_price`, `contract_type` (`CE`/`PE`), `source_id`, `cadence`, underlying spot / synthetic futures reference, bid/ask/last prices, volume, open interest, implied volatility, and Greeks (with `greeks_inferred` provenance flag).
- **Storage Alignment:** Baseline `1m`/`5m` option chains are indexed in TimescaleDB (`option_chain_snapshots`); dense sub-minute multi-strike chains are archived in partitioned Parquet and queried via DuckDB.

### 4.4 Order-Flow & Microstructure Module (`services/orderflow/`)
Recommended modular layout:
```text
services/orderflow/
├── ingestion/        # trade_normalizer, book_normalizer, sequence_validator, data_quality
├── classification/   # aggressor_classifier (BUY/SELL/UNKNOWN), trade_size_classifier
├── footprint/        # footprint_builder, imbalance_detector, delta_calculator
├── volume_profile/   # profile_builder, value_area (70% default), poc, hvn_lvn
├── cvd/              # cvd_calculator (session/anchored), divergence_detector
├── absorption/       # absorption_detector, exhaustion_detector
├── liquidity/        # depth_analyzer, liquidity_tracker, heatmap_builder
├── large_trades/     # trade_anomaly_detector, cluster_detector
├── events/           # event_classifier, event_registry
└── tests/
```
- **Contract Rules:**
  - Every footprint bar references source trades/events, records `calculation_version` and `classification_quality`, and retains `unknown_volume`.
  - Volume Profiles support Session, Developing, Fixed Range, Composite, Previous Session, Weekly, and Monthly scopes plus Initial Balance and Value Area Migration—never mixing distinct contracts/expiries without an explicit roll rule.
  - Absorption and Exhaustion are statistical event records storing evidence features, thresholds, capability level, confidence, invalidation conditions, and forward outcomes—never claims of "confirmed institutional intent."
  - Snapshot-derived and event-derived heatmaps are strictly differentiated.

### 4.5 Futures & Options Combined Analysis
Futures and options are analyzed independently and linked:
1. Track futures flow, depth, and basis alongside individual `CE`/`PE` option premiums, Greeks, and IV.
2. Never assume option volume or OI alone identifies buyer vs. seller direction.
3. Never collapse multiple strikes/expiries into a single undifferentiated order-flow stream.
4. Detect divergences between underlying futures order flow and option IV/premium behavior.

### 4.6 Market Intelligence, Quant Research, Event Studies & ML
- **Market Intelligence:** Hurst exponent (R/S + DFA with bootstrap CIs as a research feature, never a standalone buy/sell signal), volatility regimes, trend/range classification, factor models, Black-76/Black-Scholes Greeks & IV, Monte Carlo (GBM & block bootstrap), VaR & Expected Shortfall (Kupiec/Christoffersen tests), Bayesian updates.
- **Event Studies:** Measure forward returns, MFE, MAE, time-to-target, time-to-invalidation, win rate, expected return, confidence intervals, regime/time-of-day splits, and post-cost performance across horizons for order-flow and market events.
- **Strategy & ML Pipeline:** Configurable strategies (VAH/VAL rejection, POC acceptance/rejection, ORB+order flow, absorption reversal, CVD divergence, stacked imbalance, sweep/failed auction, F&O confirmation, mean reversion, vol expansion) following deterministic lifecycle:
  `DETECTED → DATA_VALIDATED → CONTEXT_EVALUATED → RULES_VALIDATED → MODEL_EVALUATED → RISK_APPROVED → VIRTUAL_ENTRY → ACTIVE → EXITED`
  (rejections record explicit reasons).
- **Agentic Orchestration:** Agents propose `ExperimentSpec` payloads; deterministic Python validators enforce capability checks, zero lookahead (`feature_ts <= decision_ts`), purged/embargoed CV, DSR/FDR multiple-testing adjustments, and seeded reproducibility.

### 4.7 Virtual Trading Engine (`VIRTUAL_ONLY`)
- Supports virtual entries/exits, stop-loss, target, trailing stop, time-based exit, position sizing, lot-size validation, max exposure, daily loss limit, max drawdown, session-end exit, and immutable trade ledger (`virtual_portfolios`, `virtual_orders`, `virtual_fills`, `virtual_positions`).
- **Execution Simulation Realism:** Long options simulate entry at ask and exit at bid (when BBO available) plus configurable slippage and India F&O statutory charges. Stale or gapped quotes block new virtual entries.

---

## 5. API Surface, Reliability & Terminal Views

### 5.1 Read-Only REST & WebSocket Interface (Zero Execution Endpoints)
- **REST Endpoints (Read-Only Analytics & Research):**
  - `/api/v1/health`, `/api/v1/instruments`, `/api/v1/data-capabilities`, `/api/v1/data-quality`
  - `/api/v1/orderflow/footprint`, `/delta`, `/cvd`, `/absorption`, `/exhaustion`, `/large-trades`, `/heatmap`, `/orderbook`, `/events`
  - `/api/v1/volume-profile`, `/api/v1/volume-profile/levels`
  - `/api/v1/options/chain`, `/api/v1/research/event-studies`, `/api/v1/virtual-portfolios`
- **Prohibited Endpoints:** `/orders`, `/place-order`, `/modify-order`, `/cancel-order` or any broker execution route must **never** exist.
- **WebSocket Channels (Later Sprints — Read/Replay/Virtual Updates Only):** `/ws/v1/market`, `/ws/v1/orderflow`, `/ws/v1/footprint`, `/ws/v1/heatmap`, `/ws/v1/signals`, `/ws/v1/positions`, `/ws/v1/system-events`.

### 5.2 Reliability & Safety Controls
- Provider disconnect detection & WebSocket reconnect (when live authorized feeds are integrated later).
- Duplicate event detection, sequence gap detection, out-of-order handling, clock/timestamp validation.
- Invalid/crossed book detection, stale-quote detection, measurable missing-trade detection.
- Sequence gaps immediately invalidate affected L3/L2 book state until valid resynchronization.
- Immutable raw data storage, calculation versioning, research kill switch, and virtual trading kill switch.

### 5.3 Frontend Research Terminal Views (Phased Across Sprints 2–8)
Dark-mode Next.js + TypeScript + Tailwind CSS terminal using TradingView Lightweight Charts and custom chart primitives initially (Canvas/WebGL only if profiling requires):
1. Market Overview | 2. Futures & Options Scanner | 3. Options Chain | 4. Footprint Terminal | 5. Volume Profile | 6. Liquidity Heatmap | 7. CVD & Delta Analytics | 8. Absorption & Exhaustion Events | 9. Large Trade Monitor | 10. Market Structure | 11. Strategy Lab | 12. Quant Research | 13. ML Experiments | 14. Event Studies | 15. Backtesting | 16. Virtual Positions | 17. Performance Analytics | 18. Data Health | 19. Configuration & Audit.

Every view must display: **data source**, **capability tier (`OHLCV`/`L1`/`L2`/`L3`)**, **last update time**, **freshness**, **missing-data warnings**, **observed vs. inferred badge**, **calculation version**, and **unavailable-feature status**.

---

## 6. Approved Technology Stack & Deferrals

Per [ADR-005](ADR/005-technology-stack-and-deferrals.md):
- **Python Runtime & Packaging:** Python 3.12 managed by `uv` (`pyproject.toml` + committed `uv.lock`).
- **Backend:** FastAPI, Pydantic v2, structured JSON logging, Alembic, Pytest.
- **Data & Compute:** PostgreSQL + TimescaleDB, Apache Parquet + DuckDB, Polars, NumPy, Pandas, SciPy, Statsmodels, scikit-learn, XGBoost, LightGBM.
- **Frontend:** Next.js, TypeScript (`strict: true`), Tailwind CSS, TradingView Lightweight Charts with custom chart primitives initially (Canvas/WebGL only if justified by profiling).
- **Infrastructure:** Docker Compose, Git.
- **Explicitly Deferred:** Redis, Kafka, Rust components, MLflow, microservices, and Sprint 8 LLM runtime selection.
