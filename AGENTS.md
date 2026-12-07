# AGENTS.md — Permanent Engineering, Security & Architecture Rules

**Project:** AstraQuant  
**Authoritative Architecture:** `docs/MASTER_ARCHITECTURE.md` (see `docs/ADR/004-architecture-authority-and-consolidation.md`)  
**Mode:** Strictly Research-First & Virtual-Trading-Only  
**Approved Stack:** Python 3.12 (`uv` + `pyproject.toml` + `uv.lock`) / FastAPI / Pydantic v2 / Polars / DuckDB / NumPy / SciPy / Statsmodels / scikit-learn / XGBoost / LightGBM | PostgreSQL + TimescaleDB / Parquet / Alembic / Pytest / Docker Compose | Next.js / TypeScript / Tailwind CSS / TradingView Lightweight Charts (custom primitives initially)

---

## 1. Non-Negotiable Project Boundaries

1. **NO LIVE TRADING OR BROKER EXECUTION:**
   - Never implement live order routing, broker order-placement/modification/cancellation clients, or live trading credential vaults.
   - Virtual positions and simulated orders must always use the isolated virtual ledger (`execution_mode = "VIRTUAL_ONLY"`). See `docs/ADR/003-virtual-trading-only.md`.
2. **NO INVENTED DATA OR FAKE MICROSTRUCTURE:**
   - Do not commit to or assume any broker/vendor API supplies historical trades, sequence IDs, or L2/L3 order-book histories before verifying capabilities, historical coverage, API limits, and licensing.
   - Standardize on four distinct capability tiers: **`OHLCV`**, **`L1`**, **`L2`** (depth snapshots), and **`L3`** (order-by-order MBO events). Never claim `L3` queue reconstruction or inter-snapshot add/cancel tracking from `L2` snapshots, and never synthesize heatmaps or `L2` `OBI` from `OHLCV` or `L1`.
   - Always preserve `UNKNOWN` trade classifications rather than silently coercing them into buy or sell volume, and propagate `capability_tier`, `is_inferred`, `inference_method`, and `calculation_version`.
3. **FAIL CLOSED ON CAPABILITY GAPS:**
   - Every analytical endpoint and research runner must validate the dataset's `DataCapabilityProfile` before computation. Unsupported operations must raise a structured `CapabilityError` (HTTP `422` in API) and appear as `UNAVAILABLE` in the UI—never silently falling back to fake defaults.
   - Sequence gaps on `L3`/`L2` streams invalidate affected book state until resynchronization; stale or missing data blocks new virtual entries.
4. **NO UNAUTHORIZED SERVICES OR INFRASTRUCTURE BLOAT:**
   - Keep the stack minimal: PostgreSQL + TimescaleDB, Parquet + DuckDB, FastAPI, Next.js.
   - **Redis, Kafka, microservices, Rust extensions, and MLflow are explicitly deferred** and must not be added unless justified by measured bottlenecks and approved by an ADR.
   - **LLM runtime selection is deferred** until the Sprint 8 agentic research phase.
5. **NO UNAUTHORIZED SCRAPING OR COMPLIANCE BYPASS:**
   - Never add browser automation/scraping to extract broker terminal data, never bypass vendor rate limits/auth, and never expose raw licensed data on unauthenticated or redistributable export endpoints when `redistribution_allowed = false`.

---

## 2. Architecture & Domain Rules

1. **Timezones & Timestamps:**
   - Store and compute all timestamps internally in **UTC** (`TIMESTAMPTZ` in PostgreSQL, UTC epoch nanoseconds `int64` in Parquet), preserving both `ts_exchange_utc` and `ts_receipt_utc`.
   - Convert to exchange local time (`Asia/Kolkata` for NSE) only at session-boundary logic and UI presentation layers.
2. **Instrument & Contract Integrity:**
   - All instruments must be resolved through the canonical `InstrumentMaster` (`venue`, `segment`, `asset_class`, `base_symbol`, `tick_size`, `lot_size_history`, `instrument_snapshots`).
   - Derivatives backtests and option-chain analytics (`1m` baseline; schema supporting `5m` and sub-minute) must include expired contracts (no survivorship bias) and use historical effective `lot_size` values as of timestamp $t$.
3. **Point-in-Time (`as_of`) Causality:**
   - Zero lookahead bias in features, labels, event studies, backtests, and ML pipelines. Every feature join must enforce `feature_ts <= decision_ts`.
4. **Agentic Orchestration Isolation:**
   - Agents may only propose structured `ExperimentSpec` payloads and summarize validated results.
   - All quantitative metrics must be computed deterministically by seeded Python runners and verified by the deterministic validation gate before recording `validation_status = 'PASSED'`.

---

## 3. Coding Standards

### Python (Backend & Research)
- **Python 3.12** managed via **`uv`** with `pyproject.toml` and a committed `uv.lock` lockfile; strict type hints across all public functions, services, and schemas.
- **Pydantic v2** for all API contracts, `pydantic-settings` configuration models, `DataCapabilityProfile`, `ProviderEntitlement`, and `ExperimentSpec` schemas.
- Structured JSON logging from Sprint 1 onward; zero silent exception handling.
- Use **Polars** / **NumPy** / **DuckDB** for columnar/vectorized tick and matrix operations; avoid Python `for`-loops over tick arrays.
- Keep business logic decoupled from FastAPI route handlers (`api/` -> `services/` -> `domain/` -> `storage/`).
- All database schema changes must go through **Alembic** migrations—never modify production tables manually.
- Use `Decimal` or integer-tick/paise representations where exact price-step arithmetic matters (e.g., footprint price bins, statutory fee calculations).

### TypeScript / Next.js (Frontend — Introduced in Sprint 2+)
- Strict TypeScript (`strict: true`, no `any`).
- Every analytical panel must render clear **Data Source, Capability Tier (`OHLCV`/`L1`/`L2`/`L3`), Freshness, Observed vs. Inferred Badge, Calculation Version, and Unavailable-Feature Status** sourced from backend metadata.
- Use **TradingView Lightweight Charts** with **custom chart primitives initially**; introduce dedicated Canvas/WebGL overlays only if later performance profiling justifies it.

---

## 4. Security & Secrets Hygiene

- Never commit `.env` files, API keys, database passwords, or licensed vendor data dumps to Git.
- Never print secrets in structured logs.
- Validate all file paths on local Parquet/DuckDB queries to prevent path traversal.
- Parameterize all SQL queries in PostgreSQL and DuckDB—never interpolate user input into SQL strings.

---

## 5. Testing & Verification Standards

- Framework: **Pytest** (with `pytest-asyncio` where needed) for backend/quant/order-flow/API tests; TypeScript type-check + ESLint + unit tests for frontend (when added in Sprint 2+).
- **Sprint 1 Mandatory Suites:** Health/config tests, Pydantic contract tests, Alembic migration smoke tests, **fail-closed capability-gating tests** (`CapabilityError` / HTTP `422`), and **virtual-only isolation tests** confirming zero live execution modules/endpoints exist.
- Every mathematical module (Black-76/Greeks, IV solver, Hurst, VaR/ES, footprint, VAH/VAL, Delta/CVD, India F&O fees) must have deterministic tests using analytical identities, finite-difference checks, and synthetic fixtures.
- Never report a test suite as passing without running it after the final edit and observing zero skipped/relaxed assertions on core invariants.
