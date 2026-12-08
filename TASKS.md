# TASKS.md — AstraQuant Implementation Roadmap & Sprint Tracker

**Current Phase:** Sprint 3B PLANNING ONLY *(Sprint 3A Approved; Sprint 3B Architecture/Math/Rate/Test Plan Submitted for Review — Zero Implementation Code Written)*  
**Gate Status:** **STOPPED AFTER SPRINT 3B PLANNING** *(Do not write Sprint 3B production code, install dependencies, or create migrations until Principal Architect signs off Sprint 3B planning deliverables.)*  
**Authoritative Architecture:** [docs/MASTER_ARCHITECTURE.md](docs/MASTER_ARCHITECTURE.md)

---

## Sprint 0: Project Foundation, Consolidation, Audit & ADRs *(Approved)*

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
- [x] **GATE:** Principal Architect formal authorization to start Sprint 1.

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

## Sprint 1: Core Backend Foundation, Database & Domain Contracts *(Approved)*
*(Explicitly excludes broker execution, live trading, strategy signals, order-flow math, ML models, LLM agents, unverified market-data integrations, and frontend build.)*

- [x] Initialize Python 3.12 project with `uv`, `pyproject.toml`, `.python-version`, and committed `uv.lock`
- [x] Scaffold modular `backend/` package structure, configuration (`pydantic-settings`), `.env.example`, and structured JSON logging with secret redaction
- [x] Create FastAPI application with `/api/v1/health` and `/api/v1/health/ready` endpoints
- [x] Implement Pydantic v2 domain contracts (`InstrumentId`, `CapabilityTier` [`OHLCV`, `L1`, `L2`, `L3`], `DataCapabilityProfile`, `ProviderEntitlement`, `VirtualOnly`, `CapabilityError`, `OptionChainCadence`)
- [x] Create `docker-compose.yml` for PostgreSQL + TimescaleDB (`timescale/timescaledb:2.20.3-pg16` pinned stable image)
- [x] Configure SQLAlchemy + Alembic and create initial migration (`20261207_0001_initial_sprint1_foundation.py`) covering 12 foundational tables
- [x] Enforce fail-closed PostgreSQL readiness when TimescaleDB extension is absent (HTTP 503 / `unhealthy`) and update `README.md` status
- [x] Set up Pytest foundation (`27 passed` across config/logging, domain contracts, fail-closed capability gating, virtual-only isolation, health/PostgreSQL-TimescaleDB readiness mocks, and SQLite Alembic upgrade/downgrade roundtrip), plus `ruff check .` and `mypy backend` (`0 issues`)
- [x] Start live PostgreSQL + TimescaleDB container via `docker compose up -d` (`5433 -> 5432` healthy), verify Windows Python connection to `127.0.0.1:5433`, and execute `uv run alembic upgrade head` applying migration `20261207_0001`
- [x] **GATE:** Principal Architect Sprint 1 sign-off & Sprint 2 authorization.

---

## Sprint 2: Vendor-Independent Data Layer, Parquet/DuckDB & Frontend Shell *(Approved)*

- [x] Vendor-independent `MarketDataPort` and deterministic file/Parquet/CSV adapter (`LocalFileMarketDataAdapter`) with distinct `ProviderEntitlement` enforcement on storage (`permitted_storage`) and API display (`permitted_display`)
- [x] Canonical `OHLCVRecord` & `OptionChainSnapshotRecord` (`1m` baseline; `5m` and sub-minute `<60s` schema & Parquet/TimescaleDB routing), strict option `CE`/`PE` & `L2` book validation, and explicit `option_chain_available` / `supported_option_chain_cadences_sec` capability verification (never inferred from tier) on ingestion & reads
- [x] Verified-capability synthetic fixtures (`OHLCV`, `L1` BBO-only, `L1` trades+BBO preserving `INFERRED` & `UNKNOWN`, `L2` MBP snapshots, `L3` sequenced MBO events)
- [x] Stream-isolated Data-Quality framework (`per_record_flags`, monotonic UTC timestamps per stream, `dataset_type`-scoped `SEQ_GAP` invalidation isolating `L1` trades vs `L2`/`L3` books until explicit stream-scoped `record_stream_resynchronization`, crossed/stale books, SHA-256 batch checksums)
- [x] Atomic 3-phase multi-date partitioned Parquet storage (`Polars` + `PyArrow`) preserving authoritative exchange sequence ordering (`sequence_number` / `exchange_seq_id`), committed-manifest visibility (`publication_status = 'COMMITTED'`, zero directory globs in `DuckDBQueryEngine`), startup/on-demand orphan quarantine reconciliation, idempotent retry / conflict rejection (`ImmutableBatchConflictError`), and parameterized `DuckDB` queries
- [x] Alembic migrations `20261207_0002`, `20261208_0003`, `20261208_0004`, and `20261208_0005` (`publication_status` commit gate) verified across clean DB roundtrip and live TimescaleDB (`5433 -> 5432`)
- [x] Read-only capability- and entitlement-gated API endpoints (`/api/v1/data-health`, `/data-capabilities`, `/instruments`, `/market-data/ohlcv`, `/market-data/option-chain`, `/market-data/datasets/{source_id}/preview`)
- [x] Next.js App Router + strict TypeScript + Tailwind CSS terminal shell (`Data Health`, `Capability Coverage` showing distinct verification vs contractual approval, option-chain cadences & stream-scoped gap alerts, `Instrument Master Explorer`) backed by live APIs and Vitest unit tests
- [x] Sprint 2 architectural specifications (`MARKET_DATA_PORT_SPECIFICATION.md`, `DATA_QUALITY_SPECIFICATION.md`, `PARQUET_DUCKDB_STORAGE.md`, `FRONTEND_ARCHITECTURE.md`, `SPRINT2_ACCEPTANCE_REPORT.md`)
- [x] **GATE:** Principal Architect Sprint 2 sign-off & Sprint 3A authorization.

---

## Sprint 3A: NSE F&O Reference Verification & Contract Master Foundation *(Approved)*

- [x] Verify official NSE & SEBI circulars (`NSE/FAOP/64625`, `NSE/FAOP/67372`, `NSE/FAOP/70616`, `NSE/FAOP/64506`, `NSE/FAOP/68589`/`68685`/`68747`, `NSE/FAOP/67135`, `NSE/FAOP/55756`, `NEATFO` core fields `0..9`, `SEBI/HO/MRD/TPD/P/CIR/2024/132`) and record explicit `UNVERIFIED` historical gaps & deferred Sprint 3B rate sources in `docs/REFERENCE_REGISTER.md`
- [x] Extend Pydantic v2 domain contracts (`backend/app/domain/contracts.py`, `enums.py`) and Alembic migrations `20261208_0006`–`20261208_0011` (contract-specific lot transitions, `monthly_index_tick_determinations` with `source_reference`, `UNVERIFIED` server default & explicit `IS NOT NULL` + sentinel CHECK constraints on `observation_source` and `source_reference`, tick/spec/expiry/strike/linkage tables) verified across SQLite roundtrip and live PostgreSQL/TimescaleDB
- [x] Implement Sprint 3A review & final corrections: contract-specific `NSE/FAOP/70616` lot resolution prioritizing verified `instrument_snapshots`, fail-closed `exchange_sessions` holiday validation, `UNVERIFIED` historical strike provenance post-`55756`, final-session-validated monthly `NSE/FAOP/67135` `FUTIDX` tick determinations (defaulting `UNVERIFIED`) + snapshot-vs-monthly tick mismatch detection, and honest `UNVERIFIED` trailing-field `NEATFO` core parser validation
- [x] Add read-only `/api/v1/contracts/*` FastAPI endpoints and `/contracts` Next.js/TypeScript panel backed strictly by live APIs
- [x] **GATE:** Principal Architect Sprint 3A sign-off & Sprint 3B planning authorization.

---

## Sprint 3B: Quantitative Core & Volatility/Greeks Engine *(Planning Complete — Awaiting Architect Approval)*

*(Planning-only deliverables completed under strict read-only boundary; zero production code, migrations, or package installs executed.)*
- [x] Primary-source reference-rate research & discounting methodology (`docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`, `docs/REFERENCE_REGISTER.md` `REF-RATE-001`..`003`) covering RBI 91-Day T-Bill & FBIL Overnight MIBOR (incl. Press Release `7/2025-26` effective `2025-08-04` and FBIL Benchmarks License Agreement gate)
- [x] Exact mathematical specification (`docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md`, `ADR-007`) for Black-76, BSM, Brent IV solver, standardized Greeks, Vol estimators & no-extrapolation IV surface, stats & DFA/R/S Hurst, seeded Monte Carlo, and VaR/ES + Kupiec/Christoffersen backtesting
- [x] Implementation plan (`docs/SPRINT3B_IMPLEMENTATION_PLAN.md`), API/Pydantic contracts (`docs/SPRINT3B_API_CONTRACTS.md`), and verification test strategy (`docs/SPRINT3B_TEST_STRATEGY.md`)
- [ ] **GATE:** Principal Architect sign-off on Sprint 3B mathematical/rate plan & authorization to implement code/migrations.
- [ ] Proposed Sprint 3B Implementation Slice (blocked pending plan approval): `numpy`/`scipy`/`statsmodels` lock, `macro_rates` migration `0012`, `services/quant/*`, `/api/v1/quant/*`, and full deterministic Pytest suite

---

## Downstream Backlog (Sprints 4–9)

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
