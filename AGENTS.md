# AGENTS.md — Permanent Engineering, Security & Architecture Rules

**Project:** AstraQuant  
**Mode:** Strictly Research-First & Virtual-Trading-Only  
**Target Stack:** Next.js / TypeScript / Tailwind CSS / TradingView Lightweight Charts (Frontend) | Python / FastAPI / Pydantic / Polars / DuckDB / NumPy / SciPy / Statsmodels / scikit-learn / XGBoost / LightGBM (Backend) | PostgreSQL / TimescaleDB / Parquet / Alembic / Pytest / Docker Compose

---

## 1. Non-Negotiable Project Boundaries

1. **NO LIVE TRADING OR BROKER EXECUTION:**
   - Never implement live order routing, broker order-placement/modification/cancellation clients, or live trading credential vaults.
   - Virtual positions and simulated orders must always use the isolated virtual ledger (`execution_mode = "VIRTUAL_ONLY"`). See `docs/ADR/003-virtual-trading-only.md`.
2. **NO INVENTED DATA OR FAKE MICROSTRUCTURE:**
   - Never assume a broker API provides complete historical trades, sequence IDs, or L2/L3 order-book histories.
   - Never synthesize liquidity heatmaps, resting depth, or L2 OBI from OHLCV or trade-only data.
   - Always propagate `DataFidelityTier` and explicit `is_inferred` / `inference_method` flags on derived analytics (aggressor side, coarse volume profile, computed option Greeks).
3. **FAIL CLOSED ON CAPABILITY GAPS:**
   - Every analytical endpoint and research runner must validate the dataset's `CapabilityProfile` before computation. Unsupported operations must raise a structured `CapabilityError` (HTTP `422` in API), never silently degrade without explicit provenance flags or fall back to fake defaults.
4. **NO UNAUTHORIZED SERVICES OR INFRASTRUCTURE BLOAT:**
   - Keep the stack minimal: PostgreSQL+TimescaleDB, Parquet+DuckDB, FastAPI, Next.js.
   - Do **not** add Redis, Kafka, Celery, Spark, Kubernetes, or microservices unless explicitly approved and justified by a documented bottleneck.
5. **NO UNAUTHORIZED SCRAPING OR COMPLIANCE BYPASS:**
   - Never add browser automation/scraping to extract broker terminal data, never bypass vendor rate limits/auth, and never expose raw licensed data on unauthenticated or redistributable export endpoints when `redistribution_allowed = false`.

---

## 2. Architecture & Domain Rules

1. **Timezones & Timestamps:**
   - Store and compute all timestamps internally in **UTC** (`TIMESTAMPTZ` in PostgreSQL, UTC epoch nanoseconds `int64` in Parquet).
   - Convert to exchange local time (`Asia/Kolkata` for NSE) only at session-boundary logic and UI presentation layers.
2. **Instrument & Contract Integrity:**
   - All instruments must be resolved through the canonical `InstrumentMaster` (`venue`, `asset_class`, `base_symbol`, `tick_size`, `lot_size_history`).
   - Derivatives backtests and option-chain analytics must include expired contracts (no survivorship bias) and use historical effective `lot_size` values as of timestamp $t$.
3. **Point-in-Time (`as_of`) Causality:**
   - Zero lookahead bias in features, labels, event studies, backtests, and ML pipelines. Every feature join must enforce `feature_ts <= decision_ts`.
4. **Agentic Orchestration Isolation:**
   - Agents may only propose structured `ExperimentSpec` payloads and summarize validated results.
   - All quantitative metrics must be computed deterministically by seeded Python runners and verified by the deterministic validation gate before recording `validation_status = 'PASSED'`.

---

## 3. Coding Standards

### Python (Backend & Research)
- Python 3.11+ with strict type hints across all public functions, services, and schemas.
- **Pydantic v2** for all API contracts, configuration models, `CapabilityProfile`, and `ExperimentSpec` schemas.
- Use **Polars** / **NumPy** / **DuckDB** for columnar/vectorized tick and matrix operations; avoid Python `for`-loops over tick arrays.
- Keep business logic decoupled from FastAPI route handlers (`api/` -> `services/` -> `domain/` -> `storage/`).
- All database schema changes must go through **Alembic** migrations—never modify production tables manually.
- Use `Decimal` or integer-tick/paise representations where exact price-step arithmetic matters (e.g., footprint price bins, statutory fee calculations).

### TypeScript / Next.js (Frontend)
- Strict TypeScript (`strict: true`, no `any`).
- Every order-flow or quantitative panel must render a clear **Provenance & Fidelity Badge** (`OBSERVED`, `INFERRED`, or `UNSUPPORTED`) sourced directly from backend API metadata.
- Use TradingView Lightweight Charts for standard time-series/equity charts and synchronized Canvas/WebGL overlays for footprint cells and L2 heatmaps.

---

## 4. Security & Secrets Hygiene

- Never commit `.env` files, API keys, database passwords, or licensed vendor data dumps to Git.
- Validate all file paths on local Parquet/DuckDB queries to prevent path traversal.
- Parameterize all SQL queries in PostgreSQL and DuckDB—never interpolate user input into SQL strings.

---

## 5. Testing & Verification Standards

- Framework: **Pytest** (with `pytest-asyncio` where needed) for backend/quant/order-flow/API tests; TypeScript type-check + ESLint + unit tests for frontend.
- Every mathematical module (Black-Scholes/Greeks, IV solver, Hurst, VaR/ES, footprint, VAH/VAL, Delta/CVD, India F&O fees) must have deterministic tests using known analytical identities, finite-difference checks, and synthetic fixtures.
- **Capability-Gating Tests:** Explicitly test that unsupported data tiers (e.g., running Liquidity Heatmap on `OHLCV_1M`) fail closed with `CapabilityError` / HTTP `422`.
- **Leakage & Virtual-Only Tests:** Include automated tests verifying point-in-time causality and confirming zero live execution modules/endpoints exist.
- Never report a test suite as passing without running it after the final edit and observing zero skipped/relaxed assertions on core invariants.
