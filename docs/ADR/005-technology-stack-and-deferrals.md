# ADR-005: Approved Technology Stack & Explicit Deferrals

- **Status:** Accepted (Sprint 0 Architect Review)
- **Date:** 2026-12-07
- **Deciders:** Principal Architect & AstraQuant Engineering

---

## Context

To avoid premature complexity, tooling drift, and unnecessary distributed infrastructure during early development, AstraQuant requires explicit, binding technology choices before Sprint 1 scaffolding begins.

## Decision

The following stack and deferrals are formally adopted:

1. **Backend Language & Packaging:**
   - **Python 3.12** as the target runtime.
   - **`uv`** for package and virtual environment management, backed by `pyproject.toml` and a committed `uv.lock` lockfile for deterministic builds.
   - **FastAPI** + **Pydantic v2** + **structlog** (or stdlib structured JSON logging) + **Pytest** + **Alembic**.

2. **Storage & Analytical Engines:**
   - **PostgreSQL + TimescaleDB** (containerized via Docker Compose) for relational metadata, capability/entitlement tables, canonical bars, baseline `1m` option-chain snapshots, derived profiles/events, experiment metadata, and the isolated `VIRTUAL_ONLY` ledger.
   - **Apache Parquet + Embedded DuckDB** (with **Polars**, **PyArrow**, **NumPy**, **Pandas**, **SciPy**, **Statsmodels**, **scikit-learn**, **XGBoost**, **LightGBM**) for high-volume tick trades, L2 depth snapshots, L3 order events (if licensed), and sub-minute option chains.

3. **Frontend & Charting:**
   - **Next.js** (App Router) + **TypeScript** (`strict: true`) + **Tailwind CSS**.
   - **TradingView Lightweight Charts** with **custom chart primitives initially** for order-flow footprint/profile/heatmap overlays.
   - Dedicated **Canvas/WebGL** rendering layers will be introduced **only if later performance profiling demonstrates** that custom Lightweight Charts primitives cannot meet frame-rate or density targets.

4. **Explicit Infrastructure & Runtime Deferrals:**
   - **Redis, Kafka, and microservices** are explicitly deferred until empirically justified by measured concurrency, pub/sub, or throughput bottlenecks.
   - **Rust extensions** and **MLflow** are deferred until performance or experiment-volume requirements justify them.
   - **LLM runtime selection** for the agentic research orchestrator is explicitly deferred until the Sprint 8 agentic research phase.

## Consequences

- **Positive:** Guarantees deterministic Python 3.12 environments via `uv.lock`; keeps Sprint 1–4 infrastructure lean (Docker Compose with PostgreSQL/TimescaleDB only); prevents premature WebGL/Canvas complexity or Kafka/Redis bloat.
- **Negative:** Custom Lightweight Charts primitives may later require migration to a dedicated Canvas/WebGL overlay if dense multi-session heatmaps exceed primitive rendering budgets—mitigated by isolating visualization behind clean chart data contracts.
