# AstraQuant — Implementation Roadmap

**Status:** Draft (Sprint 0 — STOP Gate Active Pending Review)  
**Guiding Principle:** Build the foundation cleanly in thin, verifiable vertical slices. Never build UI or ML features ahead of verified data contracts and tests.

---

## Sprint 0: Governance, Architecture & Design Sign-Off *(Current Stage)*
- **Deliverables:** `AGENTS.md`, `TASKS.md`, `README.md`, `.gitignore`, full `docs/` architecture, order-flow, data, schema, methodology, compliance specs, and ADRs 001–003.
- **Exit Gate (Human Approval Required):**
  - Review and approve architecture, schema, and engineering rules.
  - Resolve open technical & market-data sourcing decisions (listed in `TASKS.md`).

---

## Sprint 1: Core Scaffold, Storage Layer & Instrument Master
- **Scope:**
  - Monorepo scaffold (`backend/`, `frontend/`, `docker-compose.yml`, Alembic, Pytest).
  - PostgreSQL + TimescaleDB container setup and initial Alembic migration (`instruments`, `derivatives_contracts`, `lot_size_history`, `exchange_sessions`, `data_sources`, `ingestion_batches`).
  - Canonical Pydantic domain models (`InstrumentId`, `CapabilityProfile`, `DataFidelityTier`).
  - NSE NIFTY & BANKNIFTY reference loader (official lot-size history, expiry calendar, tick size).
  - Health-check FastAPI app and Pytest unit/integration test suite.
- **Non-Goals:** No order-flow math, no broker connections, no strategy code.

---

## Sprint 2: Data Ingestion, Parquet/DuckDB Archive & QA Pipeline
- **Scope:**
  - Provider-agnostic `MarketDataPort` and batch file/Parquet ingestion pipeline (`OHLCV`, `L1_TRADE`, `L2_MBP`, `OPTION_CHAIN_SNAP`).
  - Deterministic Data Quality Validator (monotonic timestamps, tick alignment, crossed-book checks, session filtering, SHA-256 batch checksums).
  - DuckDB query service over partitioned Parquet files.
  - Synthetic deterministic test fixtures (for unit/integration tests without depending on live vendor keys).
  - Next.js + Tailwind shell connected to Instrument & Data Coverage Explorer API.

---

## Sprint 3: Quantitative & Derivatives Research Core
- **Scope:**
  - Descriptive statistics, stationarity tests (ADF/KPSS), OLS/HAC regressions, factor regression module.
  - Hurst exponent (R/S + DFA + bootstrap CI) & variance ratio tests.
  - Black-Scholes / Black-76 European index option pricer, synthetic futures solver, Brent/Newton IV solver, analytical Greeks, volatility smile/surface builder.
  - Historical, Parametric, and Monte Carlo VaR & Expected Shortfall + Kupiec/Christoffersen tests.
  - Comprehensive Pytest numerical verification suite.

---

## Sprint 4: Order-Flow Engine (Tier 1 & 2) & Visualization
- **Scope:**
  - Aggressor classification (Observed pass-through + Quote Rule / Lee-Ready / Tick Rule with mandatory `aggressor_is_inferred` flag).
  - Footprint bar builder, diagonal/stacked imbalances, Bid/Ask Delta, CVD (with session reset policies).
  - Volume Profile engine: POC, VAH, VAL (70% expansion), smoothed HVN/LVN detection (exact tick mode + `INFERRED_COARSE` OHLCV mode).
  - Large trade & sweep detector; Absorption & Exhaustion detectors (full L2 mode + clearly labeled L1 proxy mode).
  - Frontend integration: TradingView Lightweight Charts + synchronized custom Canvas overlay for footprint cells & volume profile, with explicit fidelity badges.

---

## Sprint 5: L2 Order-Book Analytics, Liquidity Heatmap & Replay
- **Scope:**
  - Order-Book Imbalance (OBI), weighted microprice, depth slope, resting wall persistence.
  - Liquidity Heatmap rasterizer strictly gated to `L2_MBP` / `L3_MBO` datasets.
  - Deterministic Session Replay engine (step/play historical ticks & depth snapshots at controlled speeds for research inspection).

---

## Sprint 6: Event Studies, Backtesting & Virtual Portfolio Ledger
- **Scope:**
  - Event study engine (CAR/CAV windows around macro/expiry/order-flow events).
  - Point-in-time (`as_of`) backtesting engine with India NFO cost & margin simulator (STT, stamp duty, exchange/SEBI fees, GST, spread/slippage).
  - Isolated Virtual Portfolio Ledger (`virtual_portfolios`, `virtual_orders`, `virtual_fills`, `virtual_positions`) + MTM, Greeks exposure, Sharpe/Sortino/Calmar/Drawdown analytics.
  - Hard CI/runtime assertions verifying virtual-only isolation ([ADR-003](file:///d:/Trading/AstraQuant/docs/ADR/003-virtual-trading-only.md)).

---

## Sprint 7: ML Pipeline & Agentic Research Orchestrator
- **Scope:**
  - Feature extraction pipelines with Purged/Embargoed K-Fold CV & Walk-Forward splits (`scikit-learn`, `XGBoost`, `LightGBM`).
  - `ExperimentSpec` schema + Deterministic Pre-Flight & Post-Flight Validators (leakage checks, capability checks, DSR/FDR multiple-testing guards).
  - Agentic research orchestration loop logging every experiment immutably in `research_experiments`.

---

## Sprint 8: Multi-Asset Extensibility & Performance Hardening
- **Scope:**
  - Generalized `MarketCalendar` and `FeeAndMarginModel` adapters for global equities, forex, commodities, and 24/7 crypto venues.
  - Evaluate whether Redis is empirically justified for async task orchestration or live-replay WebSocket fan-out.
