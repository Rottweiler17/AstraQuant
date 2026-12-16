# AstraQuant — Implementation Roadmap

**Status:**
- **Sprint 0:** Approved.
- **Sprint 1:** Approved.
- **Sprint 2:** Approved.
- **Sprint 3A:** Approved.
- **Sprint 3B:** Slices 3B.1–3B.4 implemented and approved (3B.4 after correction R12). Slice 3B.5 (read-only `/api/v1/quant` endpoints and the `/quant` terminal view) **APPROVED and CLOSED** by the project owner (decision D1, 2026-12-16), including corrections R13, R14 and R15.
- **Sprint 4:** Slicing 4.1–4.5 accepted (owner decision D-S6, 2026-12-16); implementation **not authorized** (waiting for the multi-agent governance setup). See [DECISION_REGISTER.md](DECISION_REGISTER.md).
- **Sprint 5+:** Not authorized.

**Product vision:** [PRODUCT_VISION.md](PRODUCT_VISION.md) is non-authoritative (decision D5). This roadmap, `MASTER_ARCHITECTURE.md`, the ADRs and approved specifications govern implementation.

**Authoritative Architecture:** [MASTER_ARCHITECTURE.md](MASTER_ARCHITECTURE.md)  
**Guiding Principle:** Build cleanly in strictly bounded vertical slices. Never implement UI, unverified provider integrations, order-flow math, strategies, or ML ahead of verified contracts, capability guards, and tests.

---

## Sprint Dependency Overview

`Sprint 0` $\to$ `Sprint 1` $\to$ `Sprint 2` $\to$ `Sprint 3` $\to$ `Sprint 4` $\to$ `Sprint 5` $\to$ `Sprint 6` $\to$ `Sprint 7` $\to$ `Sprint 8` $\to$ `Sprint 9`

---

## Sprint 0: Governance, Architecture Consolidation & Design Sign-Off *(Approved)*
- **Deliverables:** Authoritative `docs/MASTER_ARCHITECTURE.md`, `AGENTS.md`, `TASKS.md`, `README.md`, `.gitignore`, `docs/` specifications, ADRs 001–005, and `docs/ARCHITECT_HANDOFF_REPORT.md`.
- **Exit Gate (Architect Approval Required):**
  - Approve consolidated architecture, capability tiers (`OHLCV`, `L1`, `L2`, `L3`), `1m` option-chain baseline, tech stack (ADRs 001–005), and Sprint 1 boundaries.

---

## Sprint 1: Backend Foundation, Database & Domain Contracts *(Approved — Strictly Bounded Baseline)*
- **Depends On:** Sprint 0 sign-off.
- **Allowed Scope ONLY:**
  - Repository and application scaffolding (`pyproject.toml`, `uv.lock` for Python 3.12, `backend/` package layout).
  - FastAPI application skeleton and health endpoints (`/api/v1/health`).
  - Pydantic v2 domain contracts (`InstrumentId`, `CapabilityTier` [`OHLCV`/`L1`/`L2`/`L3`], `DataCapabilityProfile`, `ProviderEntitlement`, `VirtualExecutionMode = "VIRTUAL_ONLY"`, `OptionChainCadence`).
  - Docker Compose setup for **PostgreSQL + TimescaleDB**.
  - Alembic initial migrations (core instrument, snapshot, lot-size history, session, capability, entitlement, ingestion batch, and virtual-ledger schema foundations).
  - Configuration management and structured JSON logging.
  - Pytest foundation, including **tests for fail-closed capability enforcement** and **tests proving virtual-only isolation**.
- **Explicitly Prohibited in Sprint 1:** Broker order execution, live trading, strategy signals, order-flow calculations, ML models, LLM agents, frontend UI, and unverified market data integrations.

---

## Sprint 2: Vendor-Independent Data Layer, Parquet/DuckDB & Frontend Shell *(Approved)*
- **Depends On:** Sprint 1.
- **Scope:**
  - Vendor-independent `MarketDataPort` and deterministic file/Parquet ingestion pipeline (`OHLCV`, `1m` baseline option-chain snapshots with `5m`/sub-minute schema support, and verified `L1`/`L2`/`L3` fixtures) with fail-closed `ProviderEntitlement` checks and explicit `option_chain_available` + `supported_option_chain_cadences_sec` verification (never inferred from tier) on storage and read display.
  - Stream-isolated Data-Quality framework (monotonic UTC timestamps per stream, isolated `per_record_flags`, persisted `dataset_type` stream identity on sequence-gap detection with stream-scoped `L1`/`L2`/`L3` invalidation until explicit `record_stream_resynchronization`, crossed/stale book detection, SHA-256 batch checksums).
  - Exchange-sequence-preserving atomic Hive-partitioned Parquet storage (`sequence_number` for `L3`, `exchange_seq_id` for sequenced trades; 3-phase multi-date staging/preflight/rollback) with `file_manifest` tracking and parameterized `DuckDB` query layer over synthetic deterministic test fixtures.
  - Next.js + TypeScript + Tailwind CSS shell displaying Data Health (manifests & recovery status), Capability Coverage (distinct capability verification vs. contractual approval, option-chain cadences, and stream-scoped unresolved gap alerts), and Instrument Master Explorer.

---

## Sprint 3: Futures & Options Coverage + Quantitative Core *(3A Approved; 3B Slices 3B.1–3B.5 Approved)*
- **Depends On:** Sprint 2.
- **Scope:**
  - NSE `NIFTY` / `BANKNIFTY` futures & options contract discovery, expiry mapping, ATM $\pm N$ strike selection, and futures/options linkage.
  - Quantitative modules: descriptive stats, ADF/KPSS, OLS/HAC regressions, factor models, Hurst exponent (R/S + DFA + bootstrap CI), Monte Carlo (GBM + block bootstrap).
  - Black-76/Black-Scholes European index option pricer, synthetic forward solver, IV solver, analytical Greeks, VaR/Expected Shortfall (Kupiec/Christoffersen tests).

---

## Sprint 4: Core Order Flow, Volume Profile & Footprint
- **Depends On:** Sprint 3 (and verified `L1`+ data for non-coarse features).
- **Scope:**
  - `services/orderflow/` classification (`BUY`/`SELL`/`UNKNOWN` preserved; `is_inferred` tagged), Footprint builder, diagonal/stacked imbalances, Bid/Ask Delta, session & anchored CVD, CVD divergence.
  - Volume Profile (Session, Developing, Fixed Range, Composite, Weekly, Monthly): POC, VAH, VAL (70% default), HVN, LVN, Initial Balance, VA Migration (`EXACT_TICK` vs `INFERRED_COARSE`).
  - TradingView Lightweight Charts integration with **custom chart primitives initially** + explicit capability/provenance badges.
- **Accepted slicing (D-S6, 2026-12-16; not yet authorized for implementation):**
  - 4.1 Mathematical specification (`SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md`, independently reviewed before engine code — D-S3), classification, footprint, delta and CVD engines on synthetic fixtures.
  - 4.2 Volume profile engine (`EXACT_TICK` and `INFERRED_COARSE`).
  - 4.3 Persistence decision review and read-only API; compute on read, no migration unless separately approved (D-S4).
  - 4.4 Frontend integration with Lightweight Charts (dependency, version and licence review first — D-S5).
  - 4.5 Real-data adapter only after a provider and its licensing are approved (D-S1).
- **Binding constraints:** order-match-derived aggressor side is `INFERRED` with its own method, never `OBSERVED` (D-S2); `ORDERFLOW_SPECIFICATION.md` conditionally accepted as baseline, conventions not silently changed (D4); only views required by authorized scope are added, with `MASTER_ARCHITECTURE.md` §5.3 as authority (D3).

---

## Sprint 5: Advanced Order Flow, L2/L3 Analytics & Replay
- **Depends On:** Sprint 4 + **verified/licensed `L2` or `L3` data access** (otherwise capability-gated `UNAVAILABLE`).
- **Scope:**
  - Large trade & cluster detector; Absorption & Exhaustion statistical event detectors + `order_flow_events` ledger.
  - `L2` depth analytics (spread, $k$-level `OBI`, microprice, book slope, **snapshot-based liquidity heatmap**).
  - `L3` book reconstruction, queue persistence, add/cancel tracking, **event-derived heatmap**, and sequence-recovery replay (enabled strictly for `L3` feeds).

---

## Sprint 6: Event Studies, Strategy Research & Backtesting
- **Depends On:** Sprint 3–5.
- **Scope:**
  - Event-study engine (forward returns, MFE/MAE, time-to-target/invalidation, regime/time-of-day splits).
  - Point-in-time (`as_of`) backtesting engine, signal lifecycle pipeline (`DETECTED` $\to$ `EXITED`), walk-forward validation, and India NFO transaction cost/slippage modeling.

---

## Sprint 7: Virtual Trading Engine & Performance Analytics
- **Depends On:** Sprint 6.
- **Scope:**
  - Isolated Virtual Trading Engine (`VIRTUAL_ONLY`): bid/ask-aware simulated fills (ask entry / bid exit for long options), stops, trailing stops, time exits, lot-size validation, daily loss/drawdown limits, stale-data entry blocking, research & virtual kill switches.
  - Performance analytics, MTM, Greeks exposure, Sharpe/Sortino/Calmar, attribution UI.

---

## Sprint 8: ML Pipeline & Agentic Research Orchestrator
- **Depends On:** Sprint 6–7 (and deferred LLM runtime selection).
- **Scope:**
  - Purged & Embargoed K-Fold ML pipelines (`scikit-learn`, `XGBoost`, `LightGBM`), DSR/FDR multiple-testing guards.
  - Agentic `ExperimentSpec` proposer + Deterministic Pre-Flight/Post-Flight Validation Gate logged in `research_experiments`.

---

## Sprint 9: Multi-Asset Extensibility, Profiling & Hardening
- **Depends On:** Sprint 8.
- **Scope:**
  - Generalized venue calendars, session rules, and fee models for global equities, forex, commodities, and crypto.
  - Profiling review: evaluate Canvas/WebGL chart upgrade and Redis/caching introduction **only if** empirical benchmarks justify them.
