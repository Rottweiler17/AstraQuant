# AstraQuant

**AstraQuant** is a research-first, **virtual-trading-only** quantitative research, order-flow analytics, and backtesting platform. Its initial implementation targets Indian index derivatives (**NSE NIFTY and BANKNIFTY futures and options**), built on a multi-asset architecture extensible to global equities, forex, commodities, and crypto.

---

## Core Principles

- **Strictly Virtual-Only:** Zero live broker connectivity, zero order execution, and zero real-money risk.
- **Observed vs. Inferred Separation:** Every order-flow and derivatives metric tracks exact provenance (`L3_MBO`, `L2_MBP`, `L1_TRADE`, `OHLCV`) and marks heuristic derivations explicitly (`is_inferred = true`).
- **Capability-Gated Analytics:** Features unavailable in a given dataset (e.g., liquidity heatmaps on OHLCV-only feeds) fail closed rather than fabricating microstructure signals.
- **Deterministic Validation:** Agentic research proposals are strictly separated from deterministic seeded computation, leakage checks, and multiple-testing controls.

---

## Technology Stack

- **Frontend:** Next.js, TypeScript, Tailwind CSS, TradingView Lightweight Charts (+ custom Canvas/WebGL overlays)
- **Backend:** Python, FastAPI, Pydantic
- **Data & Storage:** PostgreSQL, TimescaleDB, Apache Parquet, DuckDB (Redis deferred until justified)
- **Quantitative & ML:** NumPy, Pandas, Polars, SciPy, Statsmodels, scikit-learn, XGBoost, LightGBM
- **Infrastructure:** Docker Compose, Git, Pytest, Alembic

---

## Documentation Index

| Document | Description |
| :--- | :--- |
| [AGENTS.md](file:///d:/Trading/AstraQuant/AGENTS.md) | Permanent engineering, security, architecture, and testing rules |
| [TASKS.md](file:///d:/Trading/AstraQuant/TASKS.md) | Sprint status, open decisions, blockers, and implementation backlog |
| [MASTER_ARCHITECTURE.md](file:///d:/Trading/AstraQuant/docs/MASTER_ARCHITECTURE.md) | End-to-end platform architecture and module boundaries |
| [ORDERFLOW_SPECIFICATION.md](file:///d:/Trading/AstraQuant/docs/ORDERFLOW_SPECIFICATION.md) | Mathematical and capability specs for all order-flow components |
| [DATA_REQUIREMENTS.md](file:///d:/Trading/AstraQuant/docs/DATA_REQUIREMENTS.md) | Feature-to-data contracts, NSE NFO rules, and QA checks |
| [DATABASE_SCHEMA.md](file:///d:/Trading/AstraQuant/docs/DATABASE_SCHEMA.md) | PostgreSQL/TimescaleDB DDL and Parquet/DuckDB archive layouts |
| [RESEARCH_METHODOLOGY.md](file:///d:/Trading/AstraQuant/docs/RESEARCH_METHODOLOGY.md) | Statistical rigor, options pricing, anti-leakage ML, and deterministic validation |
| [DATA_ENTITLEMENTS_AND_COMPLIANCE.md](file:///d:/Trading/AstraQuant/docs/DATA_ENTITLEMENTS_AND_COMPLIANCE.md) | Provider licensing boundaries, broker API limitations, and compliance rules |
| [IMPLEMENTATION_ROADMAP.md](file:///d:/Trading/AstraQuant/docs/IMPLEMENTATION_ROADMAP.md) | Sprint-by-sprint delivery plan (Sprints 0–8) |
| [REFERENCE_REGISTER.md](file:///d:/Trading/AstraQuant/docs/REFERENCE_REGISTER.md) | Auditable register for circulars, papers, videos, and repos |
| [ADR-001](file:///d:/Trading/AstraQuant/docs/ADR/001-market-data-abstraction.md) | Provider-agnostic market data abstraction & capability gating |
| [ADR-002](file:///d:/Trading/AstraQuant/docs/ADR/002-orderflow-data-model.md) | Hybrid order-flow storage model & observed/inferred separation |
| [ADR-003](file:///d:/Trading/AstraQuant/docs/ADR/003-virtual-trading-only.md) | Strict research-first, virtual-trading-only isolation |

---

## Project Status

Currently in **Sprint 0 (Documentation & Architecture Review)**. No application code is implemented until Sprint 0 deliverables are reviewed and approved.
