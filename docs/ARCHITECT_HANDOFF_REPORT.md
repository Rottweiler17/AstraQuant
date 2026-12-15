# AstraQuant — Architect Handoff Reports

This document maintains a structured, copy-paste-ready engineering status report after every session so it can be shared directly with the Principal Architect to authorize the next step.

> **Format Convention:** The most recent session report is placed under `## Latest Report`, with earlier session reports archived chronologically below.

---

## Latest Report — Sprint 3B: Independent Review Round 2 Corrections (R6–R7) Applied

```markdown
# AstraQuant — Sprint 3B Slices 3B.1/3B.2 Independent Review Round 2 Corrections Report
Date: 2026-12-15 | Phase: Sprint 3B (Slices 3B.1/3B.2, final corrections) | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT APPROVAL
Slices 3B.3, 3B.4, 3B.5 NOT started. No real RBI/FBIL rate ingestion. No API routes.

## 0. Input
Independent review of AstraQuant_Sprint3B_Slice1-2_IR1.zip: IR1–IR5 substantially correct; R6 (term-proxy status not propagated) and R7 (documentation) to correct; fresh disposable PostgreSQL/TimescaleDB migration test required.

## 1. R6 — Term-proxy status propagation (full detail: docs/SPRINT3B_ARCHITECT_REVIEW.md §6)
- backend/app/domain/quant.py
  - New RateQualityWarning: UNVERIFIED_RATE_PROVENANCE, RESEARCH_OVERRIDE_UNVERIFIED_RATE, RATE_TERM_MISMATCH, RATE_PROVENANCE_MISSING.
  - TERM_MATCH_TOLERANCE_DAYS + is_benchmark_term_matched() moved here (RBI_TBILL_91D ±7 d of 91; FBIL_ON_MIBOR only 1 d).
  - RateProvenance.contract_days (= ceil(T·365) the rate was resolved for) and a validator: term flags must equal the benchmark rule, so a proxy can never be labelled maturity-matched; USER_EXPLICIT_CONSTANT can never be term-matched; is_research_override only on UNVERIFIED.
  - RateProvenance.quality_warnings(): ordered warnings; empty only when VERIFIED and term-matched.
  - OptionValuation, Greeks, ImpliedVolResult gain `warnings`.
- valuation.py: VALID only when quality_warnings() is empty; otherwise DEGRADED, price kept (never discarded), reason = warnings joined by "|". Greeks inherit the same status and warnings. EXPIRED results still carry warnings. Provenance resolved for a different maturity → INVALID_INPUT (RATE_CONTRACT_DAYS_MISMATCH).
- iv_solver.py: solved IV is VALID only with a VERIFIED, term-matched provenance; otherwise DEGRADED with the same warnings and the IV retained. Raw rate_cc with no provenance → DEGRADED (RATE_PROVENANCE_MISSING) — implementer addition, flagged for review. Cross-maturity provenance → INVALID_INPUT.
- rates.py: select() records contract_days; uses is_benchmark_term_matched().
- pricing.py: contract_days_from_year_fraction().
- Reviewer decision points: (a) USER_EXPLICIT_CONSTANT carries UNVERIFIED_RATE_PROVENANCE + RATE_TERM_MISMATCH (no tenor, maturity suitability never established); (b) RATE_PROVENANCE_MISSING code.

## 2. R7 — Documentation
ADR-006 (decision 4 rewritten: no universal default; explicit policy per experiment), SPRINT3B_REFERENCE_RATE_RESEARCH.md (§4, superseded "default" wording marked), SPRINT3B_API_CONTRACTS.md (contract_days, warnings, rules), SPRINT3B_IMPLEMENTATION_PLAN.md, SPRINT3B_MATHEMATICAL_SPECIFICATION.md (status note), SPRINT3B_ARCHITECT_REVIEW.md §6, TASKS.md, README.md, this report. All documents state: explicit policy per experiment; benchmark-specific term matching; RATE_TERM_MISMATCH/DEGRADED propagation; VERIFIED source provenance ≠ maturity suitability; no silent curve interpolation or benchmark substitution; a term proxy is never maturity-matched.

## 3. Tests
- tests/test_sprint3b_pricing_greeks_iv.py: 196 → 227. R6 matrix of 10 rate scenarios (RBI 91/7/30 d, FBIL 1/7/30 d VERIFIED; RBI 91 d, FBIL 1 d, RBI 7 d, FBIL 30 d UNVERIFIED via research override): value_option × {Black-76, BSM} (status, warnings, reason, price retained, Greeks status/warnings identical) = 20 cases; implied_volatility (status, warnings, IV retained, tenor_mismatch_days) = 10 cases; explicit constant never term-matched; proxy-labelled-matched rejected; cross-maturity provenance rejected; IV without provenance DEGRADED; EXPIRED keeps warnings. Existing IV tests without provenance now assert DEGRADED/RATE_PROVENANCE_MISSING.
- tests/test_sprint3b_rates_and_migration.py: 39 (unchanged, all passing with contract_days).
- Full suite: 331 passed.

## 4. Verification on the developer machine (scripts\verify_and_package.cmd, log logs\verify_latest.log, run 2026-12-15 21:55–21:57 IST, all 23 steps exit code 0)
- docker compose ps -> astraquant_timescaledb (timescale/timescaledb:2.20.3-pg16) Up (healthy) 0.0.0.0:5433->5432
- uv sync -> Resolved 58 packages, Checked 56 packages (no changes)
- Existing dev DB: uv run alembic upgrade head -> no pending revisions; uv run alembic current -> 20261215_0012 (head)
- FRESH disposable PostgreSQL/TimescaleDB (new container astraquant_migration_test, no volume, Docker-assigned 127.0.0.1:57289, removed after the test; the dev database was not reset or modified):
  - alembic current (before) -> no revision
  - alembic upgrade head -> ran all 12 revisions: (base) -> 20261207_0001 -> ... -> 20261208_0011 -> 20261215_0012
  - alembic current -> 20261215_0012 (head)
  - alembic downgrade 20261208_0011 -> "Running downgrade 20261215_0012 -> 20261208_0011"
  - alembic upgrade head -> "Running upgrade 20261208_0011 -> 20261215_0012"; alembic current -> 20261215_0012 (head)
  - psql checks (scripts/sql/pg_fresh_migration_checks.sql): alembic_version 20261215_0012; timescaledb extension 2.20.3; tables macro_rates, quant_calculation_runs; 14 constraints incl. ck_macro_rates_benchmark_id, ck_macro_rates_verified_ref, ck_macro_rates_yield_range, ck_macro_rates_tenor_pos, ck_macro_rates_effective_after_obs, ck_macro_rates_verif_status, uq_macro_rates_benchmark_obs_method, macro_rates_source_id_fkey, ck_quant_runs_sha256_len, ck_quant_runs_kind, ck_quant_runs_version, uq_quant_runs_replay_key; NOTICE PASS: ck_macro_rates_benchmark_id enforced; PASS: ck_macro_rates_verified_ref enforced; PASS: ck_quant_runs_sha256_len enforced; FRESH_DB_CHECKS_COMPLETE
  - docker stop astraquant_migration_test -> removed (--rm)
  - Dev DB re-checked afterwards: alembic current -> 20261215_0012 (head) (unchanged)
- uv run pytest -q -> 331 passed, 1 warning in 20.49s (pre-existing StarletteDeprecationWarning)
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 62 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> Test Files 1 passed (1), Tests 7 passed (7); npm run build -> Compiled successfully, Generating static pages (8/8)
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice1-2_R6.zip, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)
- Note: a first run of the fresh-DB step failed to start the container because host port 5434 was already allocated by another process; no database was touched. The runner now uses a Docker-assigned free localhost port and the rerun above passed.

## 5. Governance
No broker/live execution code; no real market or rate data; virtual-only isolation tests passing; no Redis/Kafka/QuantLib.

## 6. Requested Next Step
Independent architect review of R6–R7 and D:\Trading\AstraQuant_Sprint3B_Slice1-2_R6.zip, including decision points (a) and (b) in §1. STOP until approval; Slice 3B.3 not authorized.
```

---

## Archive — Sprint 3B Independent Review Round 1 Corrections Report

<details>
<summary>2026-12-15 — Sprint 3B IR1–IR5 Corrections Report (superseded by R6–R7)</summary>

```markdown
# AstraQuant — Sprint 3B Slices 3B.1/3B.2 Independent Review Corrections Report
Date: 2026-12-15 | Phase: Sprint 3B (Slices 3B.1/3B.2 corrections) | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.3, 3B.4, 3B.5 NOT started. No real RBI/FBIL rate ingestion introduced.

## 1. Corrections (full detail: docs/SPRINT3B_ARCHITECT_REVIEW.md §5)
- IR1 Verified-only rates:
  - backend/app/services/quant/rates.py: default selection filters to VERIFIED; UNVERIFIED-only → CapabilityError RATE_BENCHMARK_UNVERIFIED (422). A newer UNVERIFIED observation never displaces an older VERIFIED one.
  - Separately named, default-off `allow_unverified_research_override`; provenance sets `is_research_override=True`, `verification_status=UNVERIFIED`.
  - backend/app/domain/quant.py: new QuantStatus.DEGRADED; RateProvenance.is_research_override, RateProvenance.is_verified.
  - valuation.py: VALID only on VERIFIED rate; any UNVERIFIED rate (override or USER_EXPLICIT_CONSTANT) → DEGRADED for price and Greeks, reason RESEARCH_OVERRIDE_UNVERIFIED_RATE / UNVERIFIED_RATE_PROVENANCE.
  - iv_solver.py: DEGRADED on UNVERIFIED provenance; INVALID_INPUT when rate_cc ≠ rate_provenance.rate_cc.
  - Fixtures: `_rbi()`/`_fbil()` remain UNVERIFIED by default; a separately labelled `verified=True` builder ("TEST_ONLY_SIMULATED_VERIFIED_RECORD") is used only where selection logic requires VERIFIED data.
- IR2 Term matching: TERM_MATCH_TOLERANCE_DAYS = {RBI_TBILL_91D: 7, FBIL_ON_MIBOR: 0}. RBI 91d matched within one weekly auction cycle of 91 days; FBIL O/N matched only for 1-day contracts, explicit proxy otherwise. Generic constructor tolerance removed.
- IR3 BSM carry: bsm_price/bsm_greeks require dividend_yield; require_bsm_carry() rejects None in model_price, model_greeks, implied_volatility (INVALID_INPUT) and value_option (INVALID_INPUT). Explicit 0.0 valid; Black-76 still rejects non-zero.
- IR4 Immutable ingestion: record_macro_rate() compares all 12 persisted fields; IMMUTABLE_RATE_CONFLICT with details.conflicting_fields; identical retry idempotent. benchmark_id/observation_date/methodology_version are the natural key (a change inserts a distinct row, never overwrites); rate_cc and tenor_days are derived/validator-coupled and are tested via tampered stored rows.
- IR5 Docs: TASKS.md, README.md, docs/IMPLEMENTATION_ROADMAP.md, SPRINT3B_IMPLEMENTATION_PLAN.md, SPRINT3B_API_CONTRACTS.md, SPRINT3B_MATHEMATICAL_SPECIFICATION.md, SPRINT3B_REFERENCE_RATE_RESEARCH.md, SPRINT3B_ARCHITECT_REVIEW.md updated. Implementer's own planning review relabelled PR1–PR7 and explicitly "not an independent approval". No document claims independent approval.

## 2. New / Changed Tests
- tests/test_sprint3b_rates_and_migration.py: 15 → 39 (IR1 rejection/override/newer-unverified; IR2 10 term cases; IR4 7 field conflicts + 2 tampered-row + 2 natural-key cases).
- tests/test_sprint3b_pricing_greeks_iv.py: 191 → 196 (IR1 value_option VALID/DEGRADED, IV DEGRADED + rate mismatch; IR3 dispatch/Greeks/IV/value_option missing carry).

## 3. Validation (exact outputs, run after final code edit in the review workspace)
- uv sync -> "Resolved 58 packages", "Checked 56 packages" (no changes)
- uv run pytest -q -> 300 passed, 1 warning in 10.30s (pre-existing StarletteDeprecationWarning; 0 failed, 0 skipped)
  - per file: sprint3b_pricing_greeks_iv 196, sprint3b_rates_and_migration 39, sprint2_final_corrections 11, sprint2_review_corrections 8, capability_gating 7, domain_contracts 6, database_and_migrations 5, health_endpoints 5, ingestion_and_qa 4, sprint3a_contract_master 4, sprint3a_discovery_and_scanner 4, virtual_only_isolation 4, config_and_logging 3, parquet_and_duckdb 2, sprint2_api 2
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 62 source files
- Frontend (npm ci, unchanged sources): npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> Test Files 1 passed (1), Tests 7 passed (7); npm run build -> Compiled successfully, 8/8 static pages (/, /_not-found, /capabilities, /contracts, /data-health, /instruments)
- Alembic — SQLITE ONLY:
  - pytest SQLite migration tests (upgrade/downgrade roundtrip incl. 20261215_0012 CHECK constraints) passed.
  - CLI against SQLite (ASTRAQUANT_DATABASE_URL=sqlite:////tmp/aq_cli.db): uv run alembic upgrade head -> "Running upgrade 20261208_0011 -> 20261215_0012"; uv run alembic current -> 20261215_0012 (head)
- Alembic — PostgreSQL/TimescaleDB (VERIFIED on the local Docker database via scripts\verify_and_package.cmd, log: logs\verify_latest.log, 2026-12-15 19:16 IST):
  - docker compose ps -> astraquant_timescaledb (timescale/timescaledb:2.20.3-pg16) Up (healthy), 0.0.0.0:5433->5432
  - uv run alembic upgrade head -> "Context impl PostgresqlImpl." (no pending revisions; 20261215_0012 had already been applied to this database before this run)
  - uv run alembic current -> 20261215_0012 (head)
- Same run on the developer machine (Windows, local .venv): uv sync -> no changes; uv run pytest -q -> 300 passed, 1 warning in 68.80s; ruff -> All checks passed!; mypy -> Success: no issues found in 62 source files; npm typecheck/lint exit 0; npm test 7 passed; next build 8/8 static pages; architect ZIP -> FORBIDDEN_ENTRIES: 0.

## 4. Governance
- No broker/live execution code; no real market or rate data; no Redis/Kafka/QuantLib; virtual-only isolation tests passing.

## 5. Requested Next Step
Independent architect review of the IR1–IR5 corrections and D:\Trading\AstraQuant_Sprint3B_Slice1-2_IR1.zip. STOP until approval; Slice 3B.3 not authorized.
```

</details>

---

## Archive — Sprint 3B Slices 3B.1/3B.2 Initial Implementation Report

<details>
<summary>2026-12-15 — Sprint 3B Slices 3B.1 & 3B.2 Initial Report (superseded by IR1–IR5 corrections)</summary>

```markdown
# AstraQuant — Sprint 3B Slices 3B.1 & 3B.2 Implementation Report
Date: 2026-12-15 | Phase: Sprint 3B (Rates Foundation + Pricing/Greeks/IV Core) | Status: STOPPED FOR REVIEW BEFORE SLICE 3B.3

## 0. Planning Review (docs/SPRINT3B_ARCHITECT_REVIEW.md)
- All spec reference values independently recomputed and matched: Black-76 ATM 511.880263; BSM 6.307635 / 4.833643; Normal VaR/ES 95% 0.02467280 / 0.03094069, 99% 0.03489522 / 0.03997821.
- Formula audit passed (Black-76/BSM prices, parity, Delta/Gamma/Vega, both Thetas, both Rhos).
- Conditions adopted:
  - R1 (Major): IV tolerances were inconsistent — xtol=1e-8 on σ × NIFTY ATM vega ≈ 2,900 INR allows ≈ 2.9e-5 INR residual vs the 1e-6 INR target. Now brentq(xtol=1e-14, rtol=4·eps, maxiter=100) + residual ≤ max(1e-6, 1e-12·max(F,K)) INR verified post-solve.
  - R2 (Major): Round-trip spec was infeasible for non-identifiable wings (price == intrinsic to machine precision). Solver now returns OUT_OF_BOUNDS / INDETERMINATE_AT_INTRINSIC — never a fabricated σ.
  - R3: Negative-dust clamp scaled to 64·eps·max(F,K) (absolute 1e-12 was below float rounding at INR 25,000).
  - R4: Migration named 20261215_0012 (revises 20261208_0011).
  - R5: FBIL requires APPROVED + active entitlement AND a non-sentinel executed agreement_reference.
  - R6/R7 notes: DFA must take increments (3B.3); r_cc = (365/d)·ln(1 + y·d/365) pinned.

## 1. Slice 3B.1 — Dependencies, Contracts, Migration 0012, Rate Selection
- pyproject.toml + uv.lock: numpy>=2.1, scipy>=1.14, statsmodels>=0.14 (locked: numpy 2.5.5, scipy 1.18.1, statsmodels 0.15.0); mypy ignore_missing_imports for scipy/statsmodels.
- backend/app/domain/quant.py: frozen Pydantic v2 contracts — MacroRateObservation (tenor/benchmark validation, VERIFIED requires non-sentinel source_reference, FBIL methodology_version by date, FBIL publication_ts ≥ official 10:45/12:45 IST time → lookahead rejected), RateProvenance, Greeks, OptionValuation, ImpliedVolResult, QuantStatus, PricingModel, ExerciseStyle, PriceSource, RatePolicy; CALCULATION_VERSION = "S3B_CORE_V1".
- Alembic 20261215_0012 (forward-only, additive): macro_rates (benchmark CHECK, yield range, tenor>0, effective≥observation, VERIFIED-requires-ref with IS NOT NULL + sentinel guard, unique (benchmark, observation_date, methodology), publication index) and quant_calculation_runs (sha256 length 64, unique replay key). Downgrade drops only these two tables.
- backend/app/services/quant/rates.py: RateSelectionService.select() — explicit policy only (no fallback chain), publication_ts_utc ≤ pricing_ts_utc, effective_date ≤ IST pricing date, 14-day staleness → RATE_BENCHMARK_STALE, missing → RATE_BENCHMARK_UNAVAILABLE, entitlement required + source match, FBIL license gate, term-proxy flags (±7d), USER_EXPLICIT_CONSTANT tagged is_synthetic_or_manual. record_macro_rate() enforces storage entitlement and immutable idempotent retries (IMMUTABLE_RATE_CONFLICT). load_published_rates() point-in-time loader.

## 2. Slice 3B.2 — Pricing, Greeks, IV
- pricing.py: Black-76 & BSM via scipy.special.ndtr (Φ(−x) as ndtr(−x)); ACT/365F exact seconds; T=0 → intrinsic; σ<1e-12 → discounted intrinsic; INVALID_INPUT on non-finite/out-of-domain; Black-76 rejects dividend_yield; non-European → CapabilityError UNSUPPORTED_EXERCISE_STYLE (422).
- greeks.py: analytical Greeks with theta_annual/theta_daily, vega_unit/vega_1pct, rho_unit/rho_1pct, delta_reference and rho_convention labels; EXPIRED / zero-vol return None Greeks with explicit status.
- iv_solver.py: quote provenance (BBO mid needs 0<bid≤ask & non-stale; LTP_EXPLICIT; explicit), strict no-arbitrage bounds, identifiability check, bracket [1e-6, 10] → 20, brentq + residual check; statuses VALID / INVALID_INPUT / OUT_OF_BOUNDS / NO_CONVERGENCE / EXPIRED / UNAVAILABLE.
- valuation.py: value_option() = price + Greeks + RateProvenance (service entry point for future /api/v1/quant routes).
- Pure-math modules verified (AST test) to import no FastAPI/SQLAlchemy/Starlette.

## 3. Verification & Observed Outputs (after final edit, PYTHONDONTWRITEBYTECODE=1)
- uv run pytest -q -> 271 passed, 1 warning (pre-existing StarletteDeprecationWarning); 0 failed, 0 skipped.
  - tests/test_sprint3b_rates_and_migration.py: 15 passed
  - tests/test_sprint3b_pricing_greeks_iv.py: 191 passed (reference values, parity ≤1e-9, BSM≡Black-76 on equivalent forward, limits, tails no NaN/Inf, domain rejection, dust clamp, ACT/365F, Greeks vs central differences for both models × ITM/ATM/OTM × CE/PE × 7d/60d, scaling & rho signs, 144-case IV grid)
  - IV grid outcome: 123 VALID (max |σ̂−σ| = 2.0e-8), 15 OUT_OF_BOUNDS (non-identifiable), 6 INVALID_INPUT (model price underflows to exactly 0) — zero fabricated IVs.
  - Prior 65 Sprint 1–3A tests unchanged and passing (incl. virtual-only isolation).
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 62 source files
- Frontend: unchanged in this slice (no TS edits).
- NOT run here: live TimescaleDB `alembic upgrade head` for 20261215_0012 (review workspace has no Docker DB) — run locally.

## 4. Scope & Governance Invariants
- No /api/v1/quant routes or UI yet (Slice 3B.5). No real RBI/FBIL data ingested; all rates in tests are synthetic fixtures. No broker/live execution code. No Redis/Kafka/QuantLib.

## 5. Requested Next Step
Review Slices 3B.1/3B.2, the planning review conditions R1–R7, and D:\Trading\AstraQuant_Sprint3B_Slice1-2.zip; issue findings or sign-off, and authorize Slice 3B.3 (volatility analytics + statistics/Hurst).
```

</details>

---

## Archive — Sprint 3A Final Report

<details>
<summary>2026-12-08 — Sprint 3A Final NULL Provenance Guard Report</summary>

```markdown
# AstraQuant — Sprint 3A Final NULL Provenance Guard Report
Date: 2026-12-08 | Phase: Sprint 3A (Migration 0011 Explicit NULL & Sentinel CHECK Completed) | Status: STOPPED FOR PRINCIPAL ARCHITECT SIGN-OFF BEFORE SPRINT 3B

## 1. Corrections Implemented (Strictly Within Sprint 3A)
1. **Forward-Only Migration `20261208_0011` (`IS NOT NULL` Provenance Guard):**
   - Created forward-only Alembic migration `20261208_0011_sprint3a_tick_null_guard.py` revising `20261208_0010` without altering applied migrations `0006`–`0010`.
   - Downgrades any `VERIFIED` rows failing NULL/blank/sentinel rules to `UNVERIFIED`, and updates `ck_monthly_tick_verified_requires_ref` in both the migration and `MonthlyIndexTickDeterminationModel` to explicitly enforce `source_reference IS NOT NULL` and `observation_source IS NOT NULL` alongside `LENGTH(TRIM(...)) > 0` and `NOT IN ('UNKNOWN', 'N/A', 'NONE')`, preventing three-valued SQL `UNKNOWN` evaluation.
   - Safe non-destructive `downgrade()` restores `20261208_0010` CHECK constraint without deleting or promoting rows.
   - Added `test_migration_0011_explicit_null_and_sentinel_provenance_guards` in `tests/test_database_and_migrations.py` directly asserting `IS NOT NULL` in reflected CHECK SQL and testing all 10 forbidden `VERIFIED` insertions (`NULL`, blank, `UNKNOWN`, `N/A`, `NONE` in both columns), valid `VERIFIED` insertion, unavailable `UNVERIFIED` insertion, and safe downgrade/re-upgrade.
2. **Prior Sprint 3A Controls Preserved:**
   - Staggered `NSE/FAOP/70616` lot transitions, fail-closed `exchange_sessions` holiday checks, `UNVERIFIED` strike provenance post-`55756`, final-session monthly `FUTIDX` tick validation, snapshot-vs-monthly alignment checks, and honest `NEATFO` parser status.

## 2. Verification & Observed Outputs (Post Final Edits)
- **Backend Automated Suite (`PYTHONDONTWRITEBYTECODE=1`):**
  - `uv run pytest -q` -> `65 passed, 1 warning in 16.98s` (`StarletteDeprecationWarning` on httpx client; 0 failures, 0 skipped).
  - `uv run ruff check .` -> `All checks passed!`
  - `uv run mypy backend` -> `Success: no issues found in 54 source files`
- **Frontend Automated Suite:**
  - `npm run typecheck` (`tsc --noEmit`) -> Exit `0`; `npm run lint` (`eslint .`) -> Exit `0`; `npm test` (`vitest run`) -> `Test Files 1 passed (1)`, `Tests 7 passed (7)` (`275ms`); `npm run build` (`next build`) -> Exit `0`, `8/8` static routes compiled (`/`, `/_not-found`, `/capabilities`, `/contracts`, `/data-health`, `/instruments`).
- **Live PostgreSQL / TimescaleDB Verification (`5433 -> 5432`):**
  - `uv run alembic upgrade head` -> `Running upgrade 20261208_0010 -> 20261208_0011`; `uv run alembic current` -> `20261208_0011 (head)`.

## 3. Requested Next Step
Review the updated Sprint 3A implementation, migration `20261208_0011`, tests, updated documentation, and `D:\Trading\AstraQuant_Sprint3A.zip`, issue Sprint 3A sign-off, and authorize **Sprint 3B**.
```

</details>

---

## Archive — Sprint 2, Sprint 1 & Sprint 0 Reports

<details>
<summary>2026-12-08 — Sprint 2 Report</summary>

```markdown
# AstraQuant — Sprint 2 Final Principal Architect Correction Report
Date: 2026-12-08 | Phase: Sprint 2 (Final Review Corrections Completed & Verified) | Status: STOPPED FOR SPRINT 2 SIGN-OFF & SPRINT 3 AUTHORIZATION

## 1. Corrections Implemented (Strictly Within Sprint 2 Scope)
All four remaining Principal Architect review findings have been implemented and verified alongside prior Sprint 2 guarantees:

1. **Sequence-Gap Stream Isolation:**
   - `backend/app/db/models.py`, `backend/app/ingestion/qa.py`, & Alembic `20261208_0004`: Persisted explicit `dataset_type` stream identity alongside `source_id` and `canonical_symbol` on every `DataQualityEventModel` row.
   - `backend/app/domain/capabilities.py`, `backend/app/api/v1/capabilities.py`, `backend/app/api/v1/market_data.py`, `backend/app/api/v1/data_health.py`: Scoped `unresolved_gap_streams` invalidation per `dataset_type`—an `L1` `tick_trades` gap invalidates only trade-print features/reads (leaving `L2` depth and `L3` book state available), while an `L3` `l3_orderbook_events` gap invalidates only `L3` features/reads.
   - `backend/app/ingestion/pipeline.py`: Scoped `record_stream_resynchronization()` explicitly by `(source_id, dataset_type, canonical_symbol)` so an `L3` resync never resolves an `L1` trade gap, preserving all original `SEQ_GAP` and `RESYNC_COMPLETED` audit history.
2. **Explicit Option-Chain Capability:**
   - `backend/app/domain/capabilities.py`, `backend/app/db/models.py`, & Alembic `20261208_0004`: Added explicit `option_chain_available` and normalized `supported_option_chain_cadences_sec` (`60s` baseline, `300s`, sub-minute `<60s`) plus `FeatureCapability.OPTION_CHAIN_SNAPSHOTS`, `supports_option_chain()`, and `require_option_chain()`—never inferred from `OHLCV`/`L1`/`L2`/`L3` tiers.
   - `backend/app/ingestion/file_adapter.py`, `fixtures.py`, `pipeline.py`, `backend/app/api/v1/market_data.py`, & `backend/app/storage/duckdb_engine.py`: Enforced explicit capability verification and cadence support before both ingestion (`LocalFileMarketDataAdapter`, `SyntheticMarketDataAdapter`, `IngestionPipeline`) and TimescaleDB/Parquet read paths (`/api/v1/market-data/option-chain`, `/datasets/{source_id}/preview`, `DuckDBQueryEngine`), alongside `ProviderEntitlement.require_display_allowed()`.
   - `backend/app/storage/duckdb_engine.py` (`_validate_dataset_capability()`, `query_dataset_preview()`, `query_option_chain_subminute()`), `backend/app/api/v1/market_data.py` (`preview_parquet_dataset()`): Enforced cadence-aware `option_chain_subminute` Parquet preview (`cadence_sec` filtering to `supported_option_chain_cadences_sec`, explicit `CapabilityError`/HTTP `422` rejection for unsupported or revoked cadences, and contractual `permitted_display` enforcement so historical Parquet records cannot bypass current capability restrictions).
   - Updated `/api/v1/data-capabilities` and `frontend/src/components/CapabilityCoveragePanel.tsx` to render explicit option-chain availability, verified cadences, distinct verification vs. contractual approval statuses, and stream-scoped sequence-gap banners.
3. **Preserve Authoritative Exchange Event Ordering:**
   - `backend/app/storage/parquet_store.py` (`_sort_partition_table()`) & `backend/app/storage/duckdb_engine.py`: Preserved `sequence_number ASC` primary ordering for `L3` MBO events and `(exchange_seq_id IS NULL) ASC, exchange_seq_id ASC` primary ordering for sequenced `tick_trades` across Parquet writes and DuckDB previews, never reordering exchange sequence events by `ts_exchange_ns` when timestamp anomalies occur (which remain logged by QA), with documented deterministic ordering and stable retries for unsequenced datasets.
4. **Atomic Multi-Date Parquet Batches & Committed-Manifest Batch Visibility:**
   - `backend/app/storage/parquet_store.py` (`_write_partitioned_rows()`): Implemented 3-phase multi-date atomic writes—staging and SHA-256 hashing all partitions before preflighting every target file, promoting only after all partition checks pass, preserving identical retry idempotency, never overwriting existing immutable files, and rolling back any newly promoted files plus all staging files on conflict or I/O failure.
   - `backend/app/db/models.py`, Alembic `20261208_0005`, `backend/app/ingestion/pipeline.py`, `backend/app/storage/duckdb_engine.py`, `backend/app/api/v1/data_health.py`, `backend/app/main.py`, & `frontend/src/components/DataHealthPanel.tsx`: Introduced `ingestion_batches.publication_status` (`STAGED`, `COMMITTED`, `ROLLED_BACK`, `ORPHANED`), eliminated directory-glob Parquet discovery in `DuckDBQueryEngine` so analytical queries read exclusively from `COMMITTED` DB manifests, added fresh-session server commit outcome verification (`_reconcile_failed_commit_outcome()`) on commit exceptions (preserving Parquet files when server commit succeeded or DB is unreachable, and safely cleaning only unreferenced failed-batch files on confirmed rollback), added startup and on-demand orphan reconciliation (`reconcile_orphaned_parquet_batches` moving uncommitted orphans into `_quarantine/` without touching valid committed data), and surfaced incomplete/orphaned artifacts in `/api/v1/data-health` and `DataHealthPanel`.
5. **Documentation Updated:**
   - `docs/MARKET_DATA_PORT_SPECIFICATION.md`, `docs/DATA_QUALITY_SPECIFICATION.md`, `docs/PARQUET_DUCKDB_STORAGE.md`, `docs/DATABASE_SCHEMA.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/SPRINT2_ACCEPTANCE_REPORT.md`, `docs/ARCHITECT_HANDOFF_REPORT.md`, `TASKS.md`, `README.md`, and `for Zip.md`.

## 2. Verification & Observed Outputs
- **Backend Automated Suite (post final Python/test edit, `PYTHONDONTWRITEBYTECODE=1`):**
  - `uv run pytest -q` -> `54 passed, 1 warning in 21.34s` (0 failed, 0 skipped; covers `tests/test_sprint2_final_corrections.py` including Tests A, B, and C for ambiguous commit outcome safety, committed-manifest visibility, PG rollback isolation, startup orphan reconciliation, cadence-aware option-chain preview, stream-isolated gaps, exchange sequence ordering, and multi-date batch atomicity, plus `tests/test_virtual_only_isolation.py`).
  - `uv run ruff check .` -> `All checks passed!`
  - `uv run mypy backend` -> `Success: no issues found in 41 source files`
  - Python bytecode cleanup (`backend/`, `tests/`) -> `REMAINING_CACHE_COUNT: 0`.
- **Frontend Automated Suite (post final TypeScript edit):**
  - `npm run typecheck` (`tsc --noEmit`) -> Exit 0 (`strict: true`, 0 errors).
  - `npm run lint` (`eslint .`) -> Exit 0 (0 errors, 0 warnings).
  - `npm test` (`vitest run`) -> `Test Files 1 passed (1)`, `Tests 6 passed (6)` in `src/__tests__/components.test.tsx`.
  - `npm run build` (`next build`) -> Exit 0; compiled in `3.9s`, generated `7/7` static pages (`/`, `/_not-found`, `/capabilities`, `/data-health`, `/instruments`).
- **Live PostgreSQL / TimescaleDB Verification (`astraquant_timescaledb`, `timescale/timescaledb:2.20.3-pg16`, port `5433 -> 5432`):**
  - `uv run alembic upgrade head` -> `Running upgrade 20261208_0004 -> 20261208_0005`; `uv run alembic current` -> `20261208_0005 (head)`.
  - Re-seeded `10` synthetic batches cleanly (`SEEDED_BATCHES: 10`), then ran `with TestClient(create_app())` (lifespan reconciliation + live TimescaleDB):
    - `GET /api/v1/data-health` -> `200`, `status='ok'`, `batches=10`, `orphans=0`, committed Parquet row counts (`tick_trades=5`, `bbo_quotes=7`, `l2_orderbook_snapshots=4`, `l3_orderbook_events=4`, `option_chain_subminute=8`)
    - `GET /api/v1/market-data/datasets/{l3_source_id}/preview?dataset_type=l3_orderbook_events` -> `200` (`4` rows)
    - `GET /api/v1/market-data/datasets/{ohlcv_source_id}/preview?dataset_type=option_chain_subminute&cadence_sec=10` -> `200` (`8` rows).

## 3. Scope, Non-Execution & Governance Invariants
- Sprint 0 and Sprint 1 remain Approved; Sprint 2 awaits Principal Architect sign-off; Sprint 3 has NOT been started and approved roadmap milestones remain intact.
- Zero live broker integrations, zero order-execution routes or credentials, zero fabricated real market data (all seeded datasets explicitly `is_synthetic=True`), and zero weakened `VIRTUAL_ONLY` safeguards.

## 4. Requested Next Step
Review the updated Sprint 2 implementation, regression tests, documentation, and `D:\Trading\AstraQuant_Sprint2.zip`, issue Sprint 2 sign-off, and authorize **Sprint 3**.
```

</details>

---

## Archive — Sprint 1 & Sprint 0 Reports

<details>
<summary>2026-12-07 — Sprint 1 & Sprint 0 Reports</summary>

- Sprint 1 live PostgreSQL/TimescaleDB verification (`5433 -> 5432`, Alembic `20261207_0001`), readiness fix, `for Zip.md` safe packaging, and initial Sprint 1 scaffold.
- Sprint 0 documentation, `ADR-001` through `ADR-005`, archival of original plan to `docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md`, and `docs/REQUIREMENTS_TRACEABILITY_REPORT.md`.

</details>
