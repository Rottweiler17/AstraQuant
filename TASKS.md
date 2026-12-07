# TASKS.md — AstraQuant Implementation Roadmap & Sprint Tracker

**Current Phase:** Sprint 0 — Architecture, Governance & Specification Review  
**Gate Status:** **STOPPED FOR REVIEW** *(Do not implement Sprint 1 code until Sprint 0 documentation is reviewed and approved.)*

---

## Sprint 0: Project Foundation & Documentation *(Completed — Awaiting Approval)*

- [x] Inspect empty repository state (`d:\Trading\AstraQuant`)
- [x] Create `AGENTS.md`, `TASKS.md`, `README.md`, `.gitignore`
- [x] Create `docs/MASTER_ARCHITECTURE.md`
- [x] Create `docs/ORDERFLOW_SPECIFICATION.md`
- [x] Create `docs/DATA_REQUIREMENTS.md`
- [x] Create `docs/DATABASE_SCHEMA.md`
- [x] Create `docs/RESEARCH_METHODOLOGY.md`
- [x] Create `docs/DATA_ENTITLEMENTS_AND_COMPLIANCE.md`
- [x] Create `docs/IMPLEMENTATION_ROADMAP.md`
- [x] Create `docs/REFERENCE_REGISTER.md`
- [x] Create `docs/ADR/001-market-data-abstraction.md`
- [x] Create `docs/ADR/002-orderflow-data-model.md`
- [x] Create `docs/ADR/003-virtual-trading-only.md`
- [ ] **GATE:** Human Principal review & sign-off on documentation and open decisions below.

---

## Open Technical Decisions (To Resolve Before Sprint 1)

1. **Primary Historical Data Source for NSE NIFTY/BANKNIFTY:**
   - Which licensed vendor or exchange archive will supply initial historical data? (Determines whether Sprint 2–4 starts at `OHLCV_1M` + `OPTION_CHAIN_SNAP`, `L1_TRADE`, or `L2_MBP` / NSE TBT `L3_MBO`).
2. **Option Chain Snapshot Frequency & Storage Target:**
   - Confirm whether historical option chains will arrive at `1m`, `5m`, or sub-minute intervals and whether full multi-strike ticks live strictly in Parquet or summary snapshots in TimescaleDB.
3. **Backend Package & Environment Manager:**
   - Confirm standard Python tooling (`uv` vs `poetry` vs `pip` + `pyproject.toml`) and target Python version (`3.11` or `3.12`).
4. **Frontend Monorepo Layout & Charting Layer:**
   - Confirm `frontend/` Next.js App Router structure and custom Canvas/WebGL strategy alongside TradingView Lightweight Charts for footprint & heatmap panels.
5. **Agentic Orchestrator Model Interface:**
   - Confirm how the Sprint 7 Agentic Proposer will interface with local/API LLM providers while keeping deterministic validation strictly local in Python.

---

## Market-Data & Licensing Blockers

- **NSE TBT (`L3_MBO`) / Deep Historical L2 (`L2_MBP`):** Full order-by-order historical NSE derivatives archives require formal licensing/commercial vendor procurement; until sourced, L2 Heatmap, Order-Book Imbalance, and Depth-Backed Absorption will remain capability-gated (`DISABLED`) on bar-only datasets.
- **Historical Lot-Size & Expiry Shift Seed Table:** Official NSE circular dates for `NIFTY` and `BANKNIFTY` lot-size revisions and weekly/monthly expiry day changes must be verified and recorded in `REFERENCE_REGISTER.md` before seeding `lot_size_history`.
- **Risk-Free Rate & Statutory Fee Schedule:** Verified historical RBI T-Bill/MIBOR rates and historical NSE/SEBI/STT/stamp-duty effective dates are required before Sprint 3 (IV/Greeks) and Sprint 6 (Virtual Cost Simulator).

---

## Upcoming Backlog (Locked Until Sprint 0 Approval)

### Sprint 1: Core Scaffold, Database & Instrument Master
- [ ] Initialize Git repository and Python `pyproject.toml` + `backend/` layout
- [ ] Create `docker-compose.yml` (PostgreSQL + TimescaleDB)
- [ ] Configure Alembic and create initial migration (`instruments`, `derivatives_contracts`, `lot_size_history`, `exchange_sessions`, `data_sources`, `ingestion_batches`)
- [ ] Implement Pydantic domain models (`InstrumentId`, `DataFidelityTier`, `CapabilityProfile`) and Fail-Closed guards
- [ ] Implement FastAPI health/instrument endpoints + Pytest suite

### Sprint 2: Ingestion Pipeline, Parquet/DuckDB & Frontend Shell
- [ ] Implement `MarketDataPort` + deterministic CSV/Parquet ingestion & QA validator
- [ ] Implement DuckDB query layer over partitioned Parquet
- [ ] Create synthetic deterministic test fixtures for CI
- [ ] Initialize `frontend/` (Next.js, TypeScript, Tailwind CSS) Data Coverage Explorer

### Sprint 3: Quantitative & Derivatives Research Core
- [ ] Implement stats, ADF/KPSS, OLS/HAC, factor regression modules
- [ ] Implement Hurst exponent (R/S + DFA + bootstrap CI) & Monte Carlo engine
- [ ] Implement Black-76/Black-Scholes pricer, IV solver, Greeks, VaR/Expected Shortfall

### Sprint 4: Order-Flow Engine (Tier 1 & 2) & Visualization
- [ ] Implement Aggressor Classification (`OBSERVED` + Quote/Lee-Ready/Tick rules with `is_inferred` tags)
- [ ] Implement Footprint, Delta, CVD, Volume Profile (POC, VAH, VAL, HVN, LVN), Large Trades, Absorption & Exhaustion
- [ ] Integrate TradingView Lightweight Charts + synchronized Canvas footprint/profile overlay

### Sprint 5: L2 Order-Book Analytics, Heatmap & Replay
- [ ] Implement OBI, microprice, book slope, Liquidity Heatmap (strictly `L2_MBP`/`L3_MBO` gated)
- [ ] Implement deterministic Session Replay engine

### Sprint 6: Event Studies, Backtesting & Virtual Portfolio Ledger
- [ ] Implement Event Study engine & point-in-time Backtester with India NFO cost simulator
- [ ] Implement Virtual Portfolio Ledger (`VIRTUAL_ONLY`) and performance analytics UI

### Sprint 7: ML Pipeline & Agentic Research Orchestrator
- [ ] Implement Purged K-Fold / Walk-Forward ML pipelines (`scikit-learn`, `XGBoost`, `LightGBM`)
- [ ] Implement `ExperimentSpec` + Deterministic Validation Gate + DSR/FDR controls

### Sprint 8: Multi-Asset Extensibility & Scaling Review
- [ ] Add global equities, FX, commodities, and crypto calendar/fee adapters
- [ ] Evaluate Redis justification based on measured async/WS workload
