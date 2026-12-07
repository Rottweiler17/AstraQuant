# TASKS.md — AstraQuant Implementation Roadmap & Sprint Tracker

**Current Phase:** Sprint 0 — Archival, Requirements Audit & Specification Alignment  
**Gate Status:** **STOPPED FOR ARCHITECT AUTHORIZATION** *(Do not implement Sprint 1 code until reviewed and approved.)*  
**Authoritative Architecture:** [docs/MASTER_ARCHITECTURE.md](docs/MASTER_ARCHITECTURE.md)

---

## Sprint 0: Project Foundation, Consolidation, Audit & ADRs *(Completed — Awaiting Architect Sign-Off)*

- [x] Consolidate root `Master_Architecture.md` with `docs/MASTER_ARCHITECTURE.md` (concise master + detailed sibling specs)
- [x] Archive original root `Master_Architecture.md` (1,229 lines) to `docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md` with historical-reference header
- [x] Conduct full requirements-preservation audit and create `docs/REQUIREMENTS_TRACEABILITY_REPORT.md`
- [x] Remediate missing non-conflicting requirements into `ORDERFLOW_SPECIFICATION.md`, `DATA_REQUIREMENTS.md`, `DATABASE_SCHEMA.md`, `RESEARCH_METHODOLOGY.md`, and `DATA_ENTITLEMENTS_AND_COMPLIANCE.md`
- [x] Designate `docs/MASTER_ARCHITECTURE.md` as authoritative and link specs + archive in `README.md` and `ADR-004`
- [x] Standardize vendor-independent four-tier capability model (`OHLCV`, `L1`, `L2`, `L3`) separating `L2` snapshots from `L3` order events
- [x] Lock configurable option-chain snapshot architecture (`1m` baseline; `5m` and sub-minute schema support)
- [x] Lock technology stack & deferrals in `ADR-005` (`Python 3.12`, `uv`, `uv.lock`, Next.js/TS/Lightweight Charts custom primitives initially, PostgreSQL/TimescaleDB + Parquet/DuckDB; Redis/Kafka/microservices/Rust/MLflow/LLM runtime deferred)
- [x] Align `TASKS.md` and `docs/IMPLEMENTATION_ROADMAP.md` (Sprints 0–9) with strict Sprint 1 boundaries
- [x] Keep `docs/REFERENCE_REGISTER.md` intact
- [x] Update `docs/ARCHITECT_HANDOFF_REPORT.md`
- [x] Apply final Sprint 0 corrections: portable relative Markdown links, `L1` trade-print vs BBO-only footprint clarification (`INFERRED` + `UNKNOWN` preserved), and explicit `§3` traceability row
- [ ] **GATE:** Principal Architect formal authorization to start Sprint 1.

---

## Remaining Unresolved Decisions & Blockers (Do Not Mark Completed Until Verified)

1. **Market-Data Provider Verification & Licensing (Blocker for Sprint 2+ Real Data):**
   - No broker or commercial vendor is committed yet. Actual capabilities (`OHLCV` vs `L1` vs `L2` snapshots vs `L3` order events), historical coverage, API limits, and licensing/redistribution rights remain **UNVERIFIED**.
   - Until `L2`/`L3` historical feeds are licensed and verified, `L2` heatmaps, `OBI`, queue reconstruction, and historical order-event replay remain `UNAVAILABLE`.
2. **NSE Historical Reference & Statutory Seeds (Blocker for Sprint 3 & Sprint 6):**
   - Official NSE circulars for `NIFTY` and `BANKNIFTY` `lot_size_history` and expiry-day changes must be verified and recorded in `docs/REFERENCE_REGISTER.md`.
   - Historical RBI T-Bill/MIBOR risk-free rate series (Sprint 3) and historical India F&O statutory fee schedules (Sprint 6) remain to be sourced.
3. **LLM Runtime Selection (Deferred):**
   - Explicitly deferred until Sprint 8 (Agentic Research Orchestrator).

---

## Sprint 1: Core Backend Foundation, Database & Domain Contracts *(Locked Until Sprint 0 Authorization)*
*(Depends on: Sprint 0 approval. Explicitly excludes broker execution, live trading, strategy signals, order-flow math, ML models, LLM agents, unverified market-data integrations, and frontend build.)*

- [ ] Initialize Python 3.12 project with `uv`, `pyproject.toml`, and committed `uv.lock`
- [ ] Scaffold modular `backend/` package structure, configuration (`pydantic-settings`), and structured JSON logging
- [ ] Create FastAPI application with `/api/v1/health` endpoints
- [ ] Implement Pydantic v2 domain contracts (`InstrumentId`, `CapabilityTier` [`OHLCV`, `L1`, `L2`, `L3`], `DataCapabilityProfile`, `ProviderEntitlement`, `VirtualOnly` ledger constraints, `CapabilityError`)
- [ ] Create `docker-compose.yml` for PostgreSQL + TimescaleDB
- [ ] Configure Alembic and create initial database migrations (Instrument Master, snapshots, lot-size history, sessions, capability profiles, entitlements, ingestion batches, quality events)
- [ ] Set up Pytest foundation
- [ ] Write automated tests for fail-closed capability enforcement (`CapabilityError` / HTTP `422`)
- [ ] Write automated tests proving virtual-only isolation (zero broker execution modules/endpoints)

---

## Downstream Backlog (Sprints 2–9)

### Sprint 2: Vendor-Independent Data Layer, Parquet/DuckDB & Frontend Shell
*(Depends on: Sprint 1; verified provider adapters gated until provider check completes)*
- [ ] Implement vendor-independent `MarketDataPort`, timestamp normalization, QA validator, and Parquet/DuckDB archive
- [ ] Create deterministic synthetic test fixtures
- [ ] Initialize Next.js + TypeScript + Tailwind CSS shell (Data Health & Capability Coverage)

### Sprint 3: Futures/Options Coverage & Quantitative Core
*(Depends on: Sprint 2 + verified NSE reference seeds)*
- [ ] NIFTY/BANKNIFTY futures & options contract discovery, `1m` baseline option-chain snapshots (`5m`/sub-minute ready), F&O linkage
- [ ] Black-76/BSM pricer, IV solver, Greeks, stats (ADF/KPSS, OLS/HAC, factors), Hurst (R/S + DFA), Monte Carlo, VaR/ES

### Sprint 4: Order-Flow Core (`L1`+) — Footprint, Volume Profile & Delta/CVD
*(Depends on: Sprint 2 & Sprint 3; tick-exact mode gated to verified `L1`+ data)*
- [ ] `services/orderflow/` normalizers, aggressor classifier (`BUY`/`SELL`/`UNKNOWN` preserved), Footprint, Delta/CVD, Volume Profile (`POC`/`VAH`/`VAL`/`HVN`/`LVN`)
- [ ] TradingView Lightweight Charts + custom chart primitives initially

### Sprint 5: Advanced Order Flow, `L2`/`L3` Book Analytics & Replay
*(Depends on: Sprint 4 + verified `L2` snapshot or `L3` MBO data access)*
- [ ] Large trades, statistical Absorption/Exhaustion, `L2` spread/`OBI`/microprice/snapshot heatmap, `L3` book reconstruction/sequence-gap invalidation/event heatmap, replay

### Sprint 6: Event Studies, Strategy Research & Backtesting
*(Depends on: Sprint 3 & Sprint 4/5)*
- [ ] Event studies (MFE/MAE/CAR/CAV), signal lifecycle, point-in-time backtester with India F&O statutory fee & bid/ask slippage simulator

### Sprint 7: Virtual Trading Engine & Performance Analytics (`VIRTUAL_ONLY`)
*(Depends on: Sprint 6)*
- [ ] Isolated virtual orders/fills/positions ledger, risk limits, stale-quote blocking, kill switches, attribution analytics

### Sprint 8: ML Pipeline & Agentic Research Orchestrator
*(Depends on: Sprint 6 & Sprint 7; LLM runtime selected here)*
- [ ] Purged/embargoed K-Fold & Walk-Forward ML (`scikit-learn`, `XGBoost`, `LightGBM`), `ExperimentSpec` + deterministic validator + DSR/FDR controls

### Sprint 9: Multi-Asset Extensibility, Profiling & Hardening
*(Depends on: Sprint 8)*
- [ ] Global equities/FX/commodities/crypto adapters; Canvas/WebGL, Redis, Rust, or MLflow only if profiling justifies; security & entitlement audit
