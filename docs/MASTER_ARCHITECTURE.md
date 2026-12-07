# AstraQuant — Master Architecture

**Status:** Draft (Sprint 0 — Awaiting Review & Approval)  
**Scope:** Research-First, Virtual-Trading-Only Quantitative & Order-Flow Platform  
**Initial Market Focus:** Indian Index Derivatives — NSE NIFTY & BANKNIFTY Futures and Options (NFO)  
**Future Extensibility:** Global Equities, Forex, Commodities, and Crypto

---

## 1. Executive Summary & Architectural Principles

AstraQuant is a **strictly research-first, virtual-trading-only** quantitative and microstructure research platform. It is designed to ingest, validate, store, analyze, and replay financial market data to support order-flow research, statistical modeling, derivatives pricing, event studies, backtesting, machine learning, and virtual portfolio evaluation.

### Core Non-Negotiable Constraints

1. **No Live Execution or Broker Order Routing:** AstraQuant contains no order-management-system (OMS) connectivity to live brokers, no execution gateways, and no credential storage for live trading accounts. All positions and fills exist exclusively in an isolated virtual ledger.
2. **Observed vs. Inferred Data Separation:** Every dataset, derived bar, and analytical signal carries explicit provenance metadata distinguishing **directly observed exchange data** (e.g., exchange-tagged aggressor flags, true L2/L3 order-book snapshots) from **inferred or approximated values** (e.g., Lee-Ready tick/quote-rule aggressor classification, OHLCV-approximated volume profiles).
3. **Capability-Gated Features:** Analytical modules and UI components inspect the active dataset's `CapabilityProfile` before executing. If a data source lacks L2 depth or true trade prints, dependent features (such as a liquidity heatmap or true sweep detection) degrade transparently or remain disabled—never fabricated.
4. **Minimal Viable Infrastructure:** Start as a clean, modular Python backend + Next.js frontend + PostgreSQL/TimescaleDB + Parquet/DuckDB. Redis is **not** deployed in early sprints and is introduced only when justified by measured concurrency, pub/sub, or job-queue requirements.
5. **Deterministic Reproducibility:** Every research run, backtest, and agentic experiment records immutable references to dataset snapshots, parameter hashes, and code revisions, and passes deterministic validation checks before results are accepted.

---

## 2. High-Level System Architecture

```text
+-----------------------------------------------------------------------------------+
|                              FRONTEND (Next.js / TS)                              |
|  Next.js App Router | Tailwind CSS | TradingView Lightweight Charts | Canvas/WebGL|
|  - Multi-asset & Option Chain Explorer  - Order-Flow Footprint & Heatmap Views     |
|  - Quant Lab (Stats, Greeks, VaR, MC)   - Virtual Portfolio & Backtest Inspector   |
+-----------------------------------------+-----------------------------------------+
                                          | REST / JSON + Arrow/Binary Streams
                                          v
+-----------------------------------------------------------------------------------+
|                        BACKEND API & SERVICES (Python / FastAPI)                  |
|                                                                                   |
|  +---------------------------+  +----------------------------------------------+  |
|  | Market Data & Provenance  |  | Order-Flow Analytics Engine                  |  |
|  | - Ingestion & QA          |  | - Footprint, Delta, CVD (Observed/Inferred)  |  |
|  | - Capability Gating       |  | - Volume Profile (POC, VAH, VAL, HVN, LVN)   |  |
|  | - Instrument Master (NFO) |  | - Absorption, Exhaustion, L2 Book, Heatmap   |  |
|  +---------------------------+  +----------------------------------------------+  |
|                                                                                   |
|  +---------------------------+  +----------------------------------------------+  |
|  | Quantitative & Options    |  | Research, Backtest & ML Engine               |  |
|  | - Stats, Reg, Factors     |  | - Event Studies & Walk-Forward Validation    |  |
|  | - Hurst, Monte Carlo      |  | - Purged CV & Multiple-Testing Controls      |  |
|  | - Black-Scholes, VaR, ES  |  | - scikit-learn, XGBoost, LightGBM            |  |
|  +---------------------------+  +----------------------------------------------+  |
|                                                                                   |
|  +---------------------------+  +----------------------------------------------+  |
|  | Agentic Research          |  | Virtual Portfolio & Performance Ledger       |  |
|  | Orchestrator              |  | - Isolated Virtual Positions & MTM           |  |
|  | - Hypothesis/Spec Gen     |  | - Indian F&O Cost/Margin/Slippage Sim        |  |
|  | - Deterministic Validator |  | - Attribution, Sharpe, Drawdown Analytics    |
|  +---------------------------+  +----------------------------------------------+  |
+-------------------+---------------------------------------------+-----------------+
                    |                                             |
                    v                                             v
+---------------------------------------+     +-------------------------------------+
|   RELATIONAL & TIME-SERIES STORE      |     |    ANALYTICAL TICK & DEPTH ARCHIVE  |
|   PostgreSQL + TimescaleDB            |     |    Parquet + DuckDB (Embedded)      |
|   - Instrument Master & Calendars     |     |   - Partitioned TBT / L1 / L2 Dumps |
|   - Provenance & Entitlements         |     |   - Option Chain Historical Snaps   |
|   - Canonical OHLCV & Pre-Aggregates  |     |   - Zero-Copy Vectorized Scans     |
|   - Experiments & Virtual Ledger      |     |   - Polars / NumPy / PyArrow I/O    |
+---------------------------------------+     +-------------------------------------+
```

---

## 3. Component Architecture & Responsibilities

### 3.1 Data Ingestion, Provenance & Capability Layer
- **Provider-Agnostic Ports (`MarketDataPort`):** Decouples internal canonical schemas from external file formats or authorized APIs (see [ADR-001](file:///d:/Trading/AstraQuant/docs/ADR/001-market-data-abstraction.md)).
- **Quality Assurance Pipeline:** Validates monotonic timestamps, tick-size alignment, non-negative volumes, crossed/locked book anomalies, lot-size consistency, and missing session windows before persisting data.
- **Entitlement & Provenance Tagging:** Every ingested batch is bound to a `data_source_id`, `fidelity_tier` (`L3_MBO`, `L2_MBP`, `L1_TRADE`, `OHLCV`), and `entitlement_profile` (redistribution rules, retention limits, historical vs. delayed vs. live).

### 3.2 Hybrid Storage Tier
- **PostgreSQL + TimescaleDB:**
  - Stores structured relational metadata: `instruments`, `derivatives_contracts`, `lot_size_history`, `exchange_sessions`, `data_sources`, `research_experiments`, `virtual_portfolios`, `virtual_orders`, `virtual_fills`, and `virtual_positions`.
  - Stores indexed time-series hypertables for canonical OHLCV bars (`1s`, `1m`, `5m`, `15m`, `1d`), pre-computed footprint summaries, and option chain summary snapshots.
  - Managed strictly via **Alembic** migrations.
- **Parquet + DuckDB:**
  - Stores dense high-frequency datasets: tick trades, L1 quotes, L2 order-book depth snapshots, and full multi-strike option chain ticks, partitioned by `exchange/asset_class/underlying/year/month/day`.
  - **DuckDB** runs embedded within Python research workers to execute columnar SQL and vectorized scans directly over Parquet without duplicating terabytes into PostgreSQL.
- **Redis (Deferred / Justified-Only):**
  - Not part of Sprint 1–3. May be introduced later strictly for ephemeral live WebSocket fan-out or distributed task coordination if single-process async queues prove insufficient.

### 3.3 Order-Flow Analytics Engine
- Processes canonical trade and depth records using **Polars** and **NumPy** for high-throughput vectorized computation.
- Enforces strict capability gating as specified in [ORDERFLOW_SPECIFICATION.md](file:///d:/Trading/AstraQuant/docs/ORDERFLOW_SPECIFICATION.md) and [ADR-002](file:///d:/Trading/AstraQuant/docs/ADR/002-orderflow-data-model.md):
  - **Tier A (`L3_MBO` / `L2_MBP` + tagged trades):** Full footprint, observed delta/CVD, L2 imbalance, replenishment/absorption, liquidity heatmap, volume profile.
  - **Tier B (`L1_TRADE` without depth or aggressor flags):** Volume profile from ticks, inferred delta/CVD via Lee-Ready / tick rule (explicitly flagged `is_inferred=True`), basic absorption price-volume proxy; L2 heatmap disabled.
  - **Tier C (`OHLCV` only):** Bar-level volume profile approximations only; footprint, CVD, large trades, and heatmaps disabled.

### 3.4 Quantitative & Derivatives Research Engine
- Built on **NumPy, SciPy, Statsmodels, Polars, Pandas**:
  - **Statistics & Econometrics:** Distribution diagnostics, stationarity tests (ADF, KPSS), autocorrelation, OLS/GLS/HAC regressions, multi-factor regressions.
  - **Fractal & Regime Analytics:** Hurst exponent (R/S and Detrended Fluctuation Analysis), variance ratio, volatility clustering metrics.
  - **Derivatives & Volatility:** European index option pricing via Black-Scholes-Merton (using synthetic futures / forward price to handle NSE index futures-spot basis cleanly), numerical implied volatility solver, Greeks ($\Delta, \Gamma, \Theta, \mathcal{V}, \rho$), volatility skew & term-structure surfaces.
  - **Risk & Simulation:** Historical, parametric, and Monte Carlo Value at Risk (VaR) and Expected Shortfall (ES / CVaR), block-bootstrap path simulation.

### 3.5 Backtesting, Event Studies & ML Pipeline
- **Event Studies:** Measures abnormal returns, volatility expansion, and order-flow shifts around scheduled/unscheduled market events (RBI policy, expiry days, large-trade spikes, absorption events).
- **Backtesting Engine:** Event-driven or vectorized simulation operating exclusively on **point-in-time (`as_of`)** data snapshots to prevent lookahead bias. Includes Indian F&O cost modeling (brokerage placeholder, STT, NSE transaction charges, SEBI fees, stamp duty, GST, spread crossing, and configurable slippage).
- **ML Pipeline:** Feature store integration with **scikit-learn, XGBoost, LightGBM**, utilizing purged/embargoed K-Fold cross-validation, walk-forward splits, and multiple-hypothesis testing adjustments.

### 3.6 Agentic Research Orchestrator with Deterministic Validation
- **Separation of Proposal and Verification:**
  - **Agentic Layer:** Generates structured research hypotheses, feature definitions, and experiment specifications (`ExperimentSpec` Pydantic models).
  - **Deterministic Validator:** Pure-Python validation gate that checks:
    1. All requested features are supported by the target dataset's `CapabilityProfile`.
    2. Zero future-data leakage (feature timestamps $\le$ decision timestamp).
    3. Adequate sample size, out-of-sample holdout integrity, and multiple-testing penalty thresholds.
    4. Exact numerical reproducibility of metrics via seeded deterministic runners.
  - Any experiment failing deterministic validation is rejected and flagged—agents cannot override quantitative results or report unverified metrics.

### 3.7 Virtual Portfolio & Performance Analytics Ledger
- Strictly isolated virtual accounting engine ([ADR-003](file:///d:/Trading/AstraQuant/docs/ADR/003-virtual-trading-only.md)):
  - Tracks virtual positions across NIFTY/BANKNIFTY futures and multi-leg option structures.
  - Computes virtual margin utilization, mark-to-market (MTM) PnL, realized/unrealized PnL, Greeks exposure, drawdown curves, Sharpe/Sortino/Calmar ratios, and trade attribution.

### 3.8 Frontend Visualization Layer
- **Next.js (App Router) + TypeScript + Tailwind CSS:**
  - **TradingView Lightweight Charts:** Primary time-series canvas for candlesticks, synthetic index/futures overlays, CVD curves, and backtest equity curves.
  - **Custom High-Density Canvas/WebGL Overlays:** Necessary because TradingView Lightweight Charts does not natively render per-price-level bid×ask footprint cell matrices, L2 order-book liquidity heatmaps, or horizontal volume-profile histograms without custom primitive plugins or synchronized canvas layers.
  - Explicit UI badges displaying data fidelity (`OBSERVED` vs `INFERRED` vs `UNAVAILABLE`) on every order-flow panel.

---

## 4. Multi-Asset Extensibility Model

While Sprint 1–7 prioritize **NSE NIFTY and BANKNIFTY futures and options**, every core entity abstracts venue-specific behavior:
- **Canonical `InstrumentId`:** `{venue}:{asset_class}:{symbol}` (e.g., `NSE:FUTIDX:NIFTY:2026-12-31`, `NSE:OPTIDX:BANKNIFTY:2026-12-31:52000:CE`).
- **Pluggable `MarketCalendar` & `SessionSchedule`:** Encapsulates IST 09:15–15:30 regular sessions, pre-open auctions, holiday calendars, and future 24/7 crypto or US/EU equity sessions.
- **Pluggable `FeeAndMarginModel` & `TickLotSchedule`:** Handles Indian F&O historical lot-size revisions and STT/stamp-duty rules cleanly without hardcoding them into analytics modules.

---

## 5. Security, Compliance & Deployment Boundary

- **Local-First Docker Compose Stack:** PostgreSQL/TimescaleDB + FastAPI backend + Next.js frontend. No unnecessary cloud services, Kubernetes, or message brokers in initial phases.
- **No Sensitive Execution Secrets:** No broker trading keys or fund-transfer permissions exist in the codebase or environment configuration.
- **Data Licensing Respect:** See [DATA_ENTITLEMENTS_AND_COMPLIANCE.md](file:///d:/Trading/AstraQuant/docs/DATA_ENTITLEMENTS_AND_COMPLIANCE.md) for strict controls preventing unauthorized redistribution or unsupported feature claims.
