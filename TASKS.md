# TASKS.md — AstraQuant Implementation Roadmap & Sprint Tracker

**Current Phase:** Sprint 3B — Slices 3B.1–3B.4 **APPROVED and CLOSED** (3B.4 after correction R12); Slice 3B.5 (read-only `/api/v1/quant` API + `/quant` terminal view) **APPROVED and CLOSED** by the project owner (decision D1, 2026-12-16), including corrections R13, R14 and R15. Owner decisions D1–D5 and D-S1–D-S6 recorded in [docs/governance/DECISION_REGISTER.md](docs/governance/DECISION_REGISTER.md) (moved from `docs/DECISION_REGISTER.md`)  
**Gate Status:** **SPRINT 4 IN PROGRESS UNDER STANDING DELEGATION (DEC-2026-12-17-DEL)** — slices 4.1, 4.2, 4.3 and 4.4 technically accepted (Principal Architect, 2026-12-17); owner kept compute on read until 4.5, persistence decided there on a licensed sample (DEC-2026-12-17-DS4L); 4.5 needs verified provider licensing and an owner decision. *(No migration without separate approval. No real RBI/FBIL rate ingestion. No live broker integration or execution. No ML/agentic research.)*  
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

## Sprint 3B: Quantitative Core & Volatility/Greeks Engine *(Slices 3B.1–3B.5 APPROVED & CLOSED)*

**Status summary:**
- Planning: completed (math spec, rate research, ADR-006/007, plan, API contracts, test strategy).
- Slices 3B.1 & 3B.2: implemented; Independent Review Round 1 corrections IR1–IR5 applied (2026-12-15).
- Slices 3B.1 & 3B.2: **APPROVED and CLOSED** by the independent architect (2026-12-15, `AstraQuant_Sprint3B_Slice1-2_R6.zip`; decision points (a) and (b) accepted). Approved baseline — not to be refactored.
- Slice 3B.3: implemented with corrections R8–R11; **APPROVED and CLOSED** (2026-12-15, `AstraQuant_Sprint3B_Slice3_R11.zip`). The R11 implementation is the approved baseline — not to be refactored.
- Slice 3B.4: **authorized and implemented** (2026-12-15); independent review found R12 (applied 2026-12-16); **APPROVED and CLOSED** (frozen by the 3B.5 authorization).
- Slice 3B.5: **authorized and implemented** (2026-12-16); independent review found R13–R14 (applied 2026-12-16; accepted as implemented pending final review), then R15 (applied 2026-12-16); **APPROVED and CLOSED** by the project owner (decision D1, 2026-12-16), including corrections R13, R14 and R15. Evidence: verification run 2026-12-16 13:52–13:58 IST (671 passed, all 23 steps exit 0). Approval is the owner's decision; no separate independent re-review of R15 is recorded.

**Planning deliverables:**
- [x] Primary-source reference-rate research & discounting methodology (`docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`, `docs/REFERENCE_REGISTER.md` `REF-RATE-001`..`003`) covering RBI 91-Day T-Bill & FBIL Overnight MIBOR (incl. Press Release `7/2025-26` effective `2025-08-04` and FBIL Benchmarks License Agreement gate)
- [x] Exact mathematical specification (`docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md`, `ADR-007`) for Black-76, BSM, Brent IV solver, standardized Greeks, Vol estimators & no-extrapolation IV surface, stats & DFA/R/S Hurst, seeded Monte Carlo, and VaR/ES + Kupiec/Christoffersen backtesting
- [x] Implementation plan (`docs/SPRINT3B_IMPLEMENTATION_PLAN.md`), API/Pydantic contracts (`docs/SPRINT3B_API_CONTRACTS.md`), and verification test strategy (`docs/SPRINT3B_TEST_STRATEGY.md`)
- [x] Implementer pre-implementation planning review (`docs/SPRINT3B_ARCHITECT_REVIEW.md` §1–3, *not* an independent approval): spec reference values re-computed; conditions PR1 (IV tolerance consistency), PR2 (non-identifiable IV → `OUT_OF_BOUNDS`), PR3 (scaled dust clamp), PR4 (migration naming), PR5 (FBIL executed-license gate) adopted.

**Implementation:**
- [x] **Slice 3B.1:** `numpy`/`scipy`/`statsmodels` locked in `uv.lock`; `backend/app/domain/quant.py` frozen contracts; Alembic `20261215_0012` (`macro_rates`, `quant_calculation_runs`) with provenance CHECKs; `services/quant/rates.py` `RateSelectionService` (explicit policy, no silent substitution, publication-time lookahead guard, FBIL methodology/publication-time validation, 14-day staleness, term-proxy flags, executed-license FBIL gate), `record_macro_rate` (idempotent, conflict-rejecting), `load_published_rates`.
- [x] **Slice 3B.2:** `services/quant/pricing.py` (Black-76, BSM, ACT/365F, boundary/limit handling), `greeks.py` (standardized `theta_daily`/`theta_annual`, `vega_1pct`/`vega_unit`, `rho_1pct`/`rho_unit`), `iv_solver.py` (strict bounds, identifiability check, `brentq` + residual verification, BBO/LTP provenance), `valuation.py` (price + Greeks + rate provenance).
- [x] **Independent Review Round 1 corrections (`docs/SPRINT3B_ARCHITECT_REVIEW.md` §5):**
  - IR1: VERIFIED-only rate selection by default (`RATE_BENCHMARK_UNVERIFIED`); separately named, default-off `allow_unverified_research_override`; new `QuantStatus.DEGRADED`; `value_option()` and IV return `DEGRADED` (never `VALID`) on any UNVERIFIED rate provenance; IV rejects `rate_cc` ≠ `rate_provenance.rate_cc`.
  - IR2: benchmark-specific term matching (`RBI_TBILL_91D` ±7 days of 91; `FBIL_ON_MIBOR` matched only for a 1-day contract).
  - IR3: BSM requires explicit `dividend_yield` (`None` → `INVALID_INPUT`; `0.0` valid) across dispatch, pricing, Greeks, IV and `value_option`; Black-76 still rejects non-zero carry.
  - IR4: `record_macro_rate()` compares all 12 immutable persisted fields; conflicts list `conflicting_fields`.
  - IR5: documentation consistency (this file, plan, review, API contracts, README).
- [x] Tests: `tests/test_sprint3b_rates_and_migration.py` (39) and `tests/test_sprint3b_pricing_greeks_iv.py` (196) — full suite `300 passed`, `ruff` clean, `mypy` clean (62 files); frontend typecheck/lint/test (7)/build passing.
- [x] **Independent Review Round 2 corrections (`docs/SPRINT3B_ARCHITECT_REVIEW.md` §6):**
  - R6: term-proxy status propagated — price, Greeks and IV are `VALID` only with a VERIFIED **and** term-matched rate; otherwise `DEGRADED` with `warnings` (`UNVERIFIED_RATE_PROVENANCE`, `RESEARCH_OVERRIDE_UNVERIFIED_RATE`, `RATE_TERM_MISMATCH`, `RATE_PROVENANCE_MISSING`); results retained; `RateProvenance.contract_days` + validator (a proxy can never be labelled matched); cross-maturity provenance reuse rejected (`RATE_CONTRACT_DAYS_MISMATCH`).
  - R7: ADR-006, rate research, API contracts, implementation plan, review, handoff report, TASKS, README: no universal default benchmark; explicit policy per experiment; benchmark-specific term matching; VERIFIED provenance ≠ maturity suitability; no silent interpolation/substitution.
- [x] Tests after Round 2: `test_sprint3b_rates_and_migration.py` (39), `test_sprint3b_pricing_greeks_iv.py` (227); full suite `331 passed`.
- [x] Fresh PostgreSQL/TimescaleDB migration test on a disposable container (`scripts/verify_and_package.cmd`), existing dev database untouched.
- [x] **GATE:** Independent architect approval of Slices 3B.1/3B.2 (APPROVED and CLOSED 2026-12-15) & authorization for Slice 3B.3.
- [x] **Slice 3B.3 — Volatility Analytics & Statistical/Hurst Engine** (no migration, no API routes, no frontend):
  - `backend/app/domain/analytics.py`: `AnalyticsStatus` (`VALID`/`DEGRADED`/`INSUFFICIENT_SAMPLE`/`INVALID_INPUT`/`UNAVAILABLE`), `AnalyticsWarning`, `AnalyticsDisclosure`, `AnalyticsProvenance` (`S3B_ANALYTICS_V1`, estimator parameters, `inputs_sha256`), result contracts.
  - `backend/app/services/quant/volatility.py`: close-to-close, Parkinson, rolling close-to-close, intraday realized volatility (overnight excluded and reported separately), observed IV surface per (expiry, contract type) with log-moneyness, put-call IV spread, interior-only linear interpolation in log-moneyness, no wing extrapolation, no cross-maturity interpolation, sparse/stale/unusable-quote handling.
  - `backend/app/services/quant/statistics.py`: moments + Jarque–Bera, ACF + Ljung–Box, ADF + KPSS (explicit KPSS p-value bound), DFA Hurst (increments integrated once, documented), R/S Hurst, Lo–MacKinlay variance ratio, seeded stationary-bootstrap CIs; sample-size and reliability statuses; descriptive-only disclosures.
  - `tests/test_sprint3b3_volatility_statistics.py` (34 tests); full suite `365 passed`.
  - Docs: `SPRINT3B_MATHEMATICAL_SPECIFICATION.md` §5.1/§6.1, `SPRINT3B_TEST_STRATEGY.md` §3, `SPRINT3B_ARCHITECT_REVIEW.md` §7, `ARCHITECT_HANDOFF_REPORT.md`.
- [x] Independent review of `AstraQuant_Sprint3B_Slice3.zip` → corrections R8–R10 (2026-12-15).
- [x] **Slice 3B.3 review corrections R8–R10** (no migration, no API routes, no frontend, approved 3B.1/3B.2 code and migration 0012 untouched):
  - R8 `volatility.py`: all public configuration parameters validated before numerical work (`periods_per_year` finite > 0 in close-to-close, Parkinson, intraday RV and rolling; `min_returns ≥ 2`; `min_bars ≥ 1`; `min_strikes ≥ 1`; `max_quote_age ≥ 0`; `max_gap`/`max_staleness ≥ 0` when supplied; aware `as_of_utc`; `window`, `step`, `bar_interval_minutes`, `previous_session_close`, `time_basis`) → `INVALID_INPUT` with reason; never an exception, NaN/Inf or `VALID`.
  - R9 `volatility.py`: `build_iv_surface()` requires aware `as_of_utc`/`expiry_ts_utc`/`quote_ts_utc` (else `INVALID_INPUT`); quotes with `quote_ts_utc > as_of_utc` excluded before points/interpolation/spreads, counted in `n_excluded`, warning `FUTURE_DATED_QUOTES_EXCLUDED`; hashes unchanged.
  - R10 `statistics.py`: `hurst_exponent()` validates `n_boot`, `ci_level`, `mean_block_length`, `seed`, scale parameters; BootstrapCI `INVALID_INPUT`/`INSUFFICIENT_SAMPLE`/`UNAVAILABLE` propagate via `ci_status`/`ci_reason`/`ci_n_failed`; failed CI → point estimate kept, no bounds, `DEGRADED` + `BOOTSTRAP_CI_UNAVAILABLE`.
  - `domain/analytics.py`: warnings `FUTURE_DATED_QUOTES_EXCLUDED`, `BOOTSTRAP_CI_UNAVAILABLE`; `HurstEstimate.ci_status`/`ci_reason`/`ci_n_failed`.
  - `tests/test_sprint3b3_review_corrections.py` (51 tests); original 34 3B.3 tests unchanged; full suite `416 passed`.
  - Docs: math spec §5.2/§6.2, test strategy §4, architect review §8, implementation plan, README, handoff report.
- [x] Independent review confirmed R8–R10; final correction R11 requested (2026-12-15).
- [x] **R11 — price-series point-in-time integrity** (`volatility.py` only): when `as_of_utc` is supplied, `close_to_close_volatility()` and `parkinson_volatility()` reject any observation with `ts_utc > as_of_utc` as `INVALID_INPUT` naming each offending index and timestamp (never filtered); `ts_utc == as_of_utc` allowed; `as_of_utc=None` unchanged; valid-input outputs and hashes unchanged. All historical price-series calculations now enforce point-in-time cutoffs when `as_of_utc` is provided.
  - 9 new tests in `tests/test_sprint3b3_review_corrections.py` (60 total); full suite `425 passed`.
  - Docs: math spec §5.3, test strategy §4 (R11 rows), architect review §9, handoff report.
- [x] **GATE:** Independent architect approval of Slice 3B.3 (APPROVED and CLOSED 2026-12-15, after R11) & authorization for Slice 3B.4.
- [x] **Slice 3B.4 — Monte Carlo, VaR/ES & Backtesting** (no migration, no API routes, no frontend; approved 3B.1–3B.3 modules byte-identical, pinned by test):
  - `backend/app/domain/risk.py`: `ProbabilityMeasure` (P/Q), `UnderlyingKind`, `RiskStatus` (incl. `UNSUPPORTED_ASSUMPTION`), `RiskMethod`, `HorizonMethod`, `RiskWarning`, `RiskDisclosure`, `RiskProvenance` (`S3B_RISK_V1`, RNG algorithm, seed, software versions, parameters, `inputs_sha256`, sources), `MarketInput`, positions, `SimulationSummary` (`is_forecast: Literal[False]`), `MCValuationResult`, `VaRESResult`, `BacktestResult`.
  - `services/quant/monte_carlo.py`: seeded PCG64 exact log-Euler GBM; strict P (caller drift + source, no rate) vs Q (`r − q` / 0 from `RateProvenance`, ACT/365F, term-matched days) separation; point-in-time inputs; limits; antithetic variates; mean/SE/CI, analytic-mean z-check, quantiles, max-drawdown, convergence; risk-neutral European valuation (Q only).
  - `services/quant/risk_metrics.py`: historical (full revaluation, single or overlapping h-period), parametric Normal / Student-t MLE (linear books only; √h only with Ljung-Box i.i.d. evidence), Monte Carlo (P only, full revaluation, convergence) VaR/ES; order-statistic VaR CI and ES SE; Kupiec POF, Christoffersen independence and conditional coverage backtesting with look-ahead rejection.
  - Decision: MJD and block bootstrap (planning §7) are not in the 3B.4 authorized list and were not implemented.
  - `tests/test_sprint3b4_monte_carlo_risk.py` (110 tests incl. parametrized cases); full suite `535 passed`.
  - Docs: math spec §7.1/§8.1, test strategy §5, architect review §10, implementation plan, README, handoff report.
- [x] Independent review of `AstraQuant_Sprint3B_Slice4.zip` → correction R12 (2026-12-16).
- [x] **R12 — rate provenance validation** (`monte_carlo.rate_problem()` only): naive `publication_ts_utc` → `INVALID_INPUT` before any comparison (was an uncaught `TypeError`); publication after `as_of_utc` rejected (equality allowed); blank / whitespace / sentinel `source_reference` rejected via `is_blank_or_sentinel` (was `VALID`). Applies to Q `simulate_gbm()`, historical and Monte Carlo VaR/ES with options. Valid outputs and hashes unchanged.
  - `tests/test_sprint3b4_r12_rate_provenance.py` (28 tests); full suite `563 passed`.
  - Docs: math spec §7.2, test strategy §6, architect review §11, handoff report.
- [x] **GATE:** Independent architect approval of Slice 3B.4 (after R12) & authorization for Slice 3B.5 (2026-12-16).
- [x] **Slice 3B.5 — API & terminal integration** (no migration, no engine change; approved 3B.1–3B.4 modules unchanged, SHA-256 pins pass):
  - `backend/app/api/v1/quant.py`: 8 read-only GET routes (`rates/resolve`, `options/price-and-greeks`, `options/implied-volatility`, `volatility/historical`, `statistics/series`, `monte-carlo/simulate`, `risk/var-es`, `risk/backtest`), strict Pydantic v2 views, resource limits.
  - `backend/app/services/quant/facade.py`: point-in-time entitled bar windows, rate resolution without defaults, rolling historical backtest orchestration (no new mathematics).
  - `core/exceptions.py` `QuantRequestError`; `main.py` `/quant` 422 and generic 500 handlers; `router.py` registration.
  - Frontend: `/quant` page, `src/components/quant/*` (pricing/IV, volatility, statistics/Hurst, Monte Carlo, VaR/ES + backtest), `src/lib/quantTypes.ts`, `fetchQuant` in `src/lib/api.ts`, nav link.
  - Tests: `tests/test_sprint3b5_quant_api.py` (66), `frontend/src/__tests__/quant.test.tsx` (12).
  - Deferred: `chain-analytics`, `iv-surface` (need a forward-reference engine), intraday realized volatility.
  - Docs: API contracts §4, frontend architecture §3, math spec §9, test strategy §7, architect review §12, traceability, handoff report.
- [x] Independent review of `AstraQuant_Sprint3B_Slice5.zip` → corrections R13–R14 (2026-12-16).
- [x] **R13 — future-dated valuation timestamps:** shared `_point_in_time()` guard (aware → UTC, not after server UTC time, equality allowed, injectable clock `_utc_now`) on `rates/resolve` and both option routes (`pricing_ts_utc`), `monte-carlo/simulate` (`as_of_utc`) and the existing bar loader (`as_of_utc`). Future → 422 `FUTURE_DATED_INPUT`; naive → 422 `INVALID_INPUT`.
- [x] **R14 — query-string size limit:** `QuantQueryLimitMiddleware` (pure ASGI, inside CORS) rejects `/api/v1/quant` requests whose raw query string exceeds `MAX_QUANT_QUERY_BYTES = 8192` with 422 `QUERY_TOO_LARGE` before routing, parsing or computation. Other routes unchanged.
  - `tests/test_sprint3b5_r13_r14.py` (28 tests); existing tests unchanged; full suite `657 passed`.
  - Docs: API contracts §4.2/§4.4, architect review §13, handoff report.
- [x] Architect response: R13–R14 accepted as implemented, pending final review; correction R15 requested (2026-12-16).
- [x] **R15 — server-side cache prevention:** `QuantNoStoreMiddleware` (pure ASGI, outermost user middleware) sets `Cache-Control: no-store, private` and `Pragma: no-cache` on every `/api/v1/quant` HTTP response (200 incl. engine statuses, 422 validation / `QuantRequestError` / `CapabilityError` / R13 / R14, 404, CORS preflight). The generic `/quant` 500 handler sets the same headers itself, because Starlette sends that response outside all user middleware. Non-quant routes unchanged.
  - `tests/test_sprint3b5_r15_cache_headers.py` (14 tests); existing tests unchanged; full suite `671 passed`.
  - Docs: API contracts §4.2, architect review §14, test strategy §7.4, handoff report.
- [x] **GATE:** Slice 3B.5 approval — APPROVED by the project owner, including R13–R15 (decision D1, 2026-12-16).
- [x] Product-vision blueprint reconciliation (2026-12-16, documentation only): baseline re-verified, conflicts C1–C6, gaps G1–G13, decisions D1–D5 → `docs/PRODUCT_VISION_RECONCILIATION.md`.
- [x] Sprint 4 architecture and data readiness (2026-12-16, documentation only; no implementation): existing foundations, missing pieces, candidate data paths A–E, proposed slicing 4.1–4.5, decisions D-S1–D-S6 → `docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md`.
- [x] Owner decisions D1–D5 and D-S1–D-S6 recorded (2026-12-16) → `docs/DECISION_REGISTER.md`; owner-approved product vision stored as non-authoritative `docs/PRODUCT_VISION.md` (D5); `ORDERFLOW_SPECIFICATION.md` conditionally accepted (D4); decision closure report in `docs/ARCHITECT_HANDOFF_REPORT.md`.
- [x] Multi-agent governance setup delivered (2026-12-16) → see *Governance Setup* below.
- [ ] **GATE:** Owner approval of the governance setup (GOV-1), then formal Sprint 4 authorization.
- [x] Live PostgreSQL/TimescaleDB: `uv run alembic current` -> `20261215_0012 (head)` on the local Docker database (`astraquant_timescaledb`, healthy), verified 2026-12-15 via `scripts/verify_and_package.cmd`.
- [x] Repeatable verification + packaging: `scripts/verify_and_package.cmd` runs docker, uv sync, alembic upgrade/current, pytest, ruff, mypy, frontend typecheck/lint/test/build and the `for Zip.md` architect ZIP, logging to `logs/verify_latest.log`.

---

## Governance Setup *(Delivered 2026-12-16 — awaiting owner approval, GOV-1)*

- [x] Seven Claude Code agents in `.claude/agents/` (principal-architect, implementation-lead, quant-reviewer, market-data-reviewer, security-reviewer, qa-reviewer, frontend-reviewer); reviewers limited to `Read, Grep, Glob, Bash`.
- [x] Governance documents in `docs/governance/` (`AGENT_GOVERNANCE.md`, `REVIEW_CHECKLIST.md`, `SPRINT_ACCEPTANCE_TEMPLATE.md`, `DECISION_REGISTER.md` (moved), `KNOWN_RISKS.md`) and root `CLAUDE.md`.
- [x] Deterministic guards: Claude Code PreToolUse hook (`.claude/settings.json` → `scripts/governance/claude_pre_tool_guard.py`), git hooks in `.githooks/` (pre-commit, commit-msg, pre-push), protected paths in `scripts/governance/protected_paths.txt`, acceptance-report checker `scripts/governance/check_review_evidence.py`, tests `tests/test_governance_guards.py`.
- [x] Principal Architect independent review, four read-only rounds (PA-01–PA-23) → `docs/governance/reviews/`; recommendation CONDITIONAL APPROVAL; summary `GOV-1_CORRECTIONS_AND_VERIFICATION.md` (2026-12-16).
- [ ] **GATE:** Owner approves GOV-1, activates the git hooks (`git config core.hooksPath .githooks`) and trusts the folder in Claude Code.
- [ ] **GATE:** Owner formally authorizes Sprint 4 (governance step 1 onwards).

## Audit and Sprint 4 Preparation *(Delivered 2026-12-16 — documentation only; awaiting owner decisions)*

- [x] Repository audit and reconciliation → `docs/REPOSITORY_AUDIT_AND_RECONCILIATION_2026-12-16.md` (owner decisions OD-1–OD-13).
- [x] Sprint 4 architecture, data requirements, order-flow mathematical specification (draft for independent review, D-S3), test strategy, provider evaluation (NSE FAO, evaluation only), acceptance criteria → `docs/SPRINT4_*.md`; proposed ADR-008 (order-match aggressor, D-S2).
- [x] PC verification after the `.claude` install (2026-12-17 00:15–00:20 IST): all 23 steps exit 0; pytest 978 passed; Vitest 19 passed.
- [x] Independent review of `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` (D-S3): three rounds (`docs/reviews/SPRINT4_MATH_SPEC_INDEPENDENT_REVIEW_R1–R3.md`), spec now revision 3; recommendation CONDITIONAL APPROVAL (owner decisions P1–P9, DC-1–DC-5; NSE items UNVERIFIED until a licensed sample).
- [ ] **GATE:** Owner decisions OD-1–OD-13; Sprint 4 implementation not authorized.

---

## Downstream Backlog (Sprints 4–9)

### Sprint 4: Order-Flow Core (`L1`+) — Footprint, Volume Profile & Delta/CVD
*(Depends on: Sprint 2 & Sprint 3; tick-exact mode gated to verified `L1`+ data)*
*(Slicing accepted 2026-12-16, decision D-S6; slice 4.1 authorized 2026-12-17 (DEC-2026-12-17-S41) and accepted; 4.2–4.4 proceed under DEC-2026-12-17-DEL; 4.5 needs licensing. See `docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md` and `docs/governance/DECISION_REGISTER.md`.)*
- [x] 4.1 Math spec reviewed (rev 3, approved) and engines delivered 2026-12-17 on synthetic fixtures: aggressor classification (order-match `INFERRED_ORDER_MATCH`, never `OBSERVED`), footprint and imbalances, delta and CVD → `backend/app/services/orderflow/`, 110 tests, review `docs/reviews/SPRINT4_SLICE41_INDEPENDENT_REVIEW.md`. **Technically accepted 2026-12-17** (Principal Architect, review rounds 1–4, S41-01..24; 117 tests). Deferrals with reason, impact, target and acceptance condition: `docs/ARCHITECT_HANDOFF_REPORT.md` (4.1 close-out, §4).
- [x] 4.2 Volume profile engine (`POC`/`VAH`/`VAL`/`HVN`/`LVN`; `EXACT_TICK` and `INFERRED_COARSE`; initial balance; value-area migration) → `backend/app/services/orderflow/profile.py`, 58 tests, review `docs/reviews/SPRINT4_SLICE42_INDEPENDENT_REVIEW.md`. **Technically accepted 2026-12-17.** Deferrals: handoff report (slice 4.2, §5).
- [x] 4.3 Persistence decision review + read-only API; results computed on read, no migration `0013` (D-S4) → `backend/app/services/orderflow/facade.py`, `backend/app/api/v1/orderflow.py` (GET `/api/v1/orderflow/{footprint,delta,cvd}`, `/api/v1/volume-profile`, `/api/v1/volume-profile/levels`), 141 tests + 7 golden files, review `docs/reviews/SPRINT4_SLICE43_INDEPENDENT_REVIEW.md`. **Technically accepted 2026-12-17.** Latency about 37 s per million trades (budget 2 s for 2 million): owner kept compute on read; persistence decided at 4.5 (DEC-2026-12-17-DS4L). Deferrals: handoff report (slice 4.3, §5).
- [x] 4.4 Frontend order-flow views → `/orderflow` (footprint, delta/CVD, volume profile and session levels) with provenance, observed/inferred, fidelity, unknown share, calculation version and UNAVAILABLE/DEGRADED states; 42 Vitest tests; review `docs/reviews/SPRINT4_SLICE44_INDEPENDENT_REVIEW.md`. **Technically accepted 2026-12-17.** Charts are custom SVG/HTML primitives; Lightweight Charts deferred, no dependency added (DEC-2026-12-17-S44; departs from the D-S6 label "with Lightweight Charts", for the owner's information).
- [x] ADR-010 (read-only Angel One SmartAPI candles, OHLCV tier) **accepted by the owner 2026-12-18** (DEC-2026-12-18-ADR10). Phase 1 built: `backend/app/ingestion/angel_one.py` (guarded transport, rate limiter, parsing, adapter), `backend/app/ingestion/angel_one_cli.py` (register/status/approve/master/fetch), redaction extended in `core/logging.py`; 86 tests on synthetic Angel-shaped responses; review `docs/reviews/ADR010_ANGEL_ONE_PHASE1_REVIEW.md` (APPROVED round 2). No real data until the owner reads the SmartAPI terms and runs `approve`.
- [ ] ADR-010 phase 1b: official NSE session/holiday calendar and source declarations (quantity unit, bar label) with evidence from the first real responses, so a real coarse profile can be served; session open/close gap checks.
- [ ] Sprint 5 plan **proposed** 2026-12-18 (`docs/SPRINT5_PLAN_PROPOSED.md`, Principal Architect review incorporated); awaiting owner decisions S5-A..S5-F. Not authorized. NSE licence enquiry drafted for the owner to send.
- [ ] 4.5 Real-data adapter only after a provider and its licensing are approved (NSE Historical Order & Trade Data evaluated first; no purchase, adapter, ingestion or commercial use before full verification, D-S1)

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
