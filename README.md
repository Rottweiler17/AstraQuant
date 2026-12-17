# AstraQuant

**AstraQuant** is a research-first, **virtual-trading-only** quantitative research, order-flow analytics, and backtesting platform. Its initial implementation targets Indian index derivatives (**NSE `NIFTY` and `BANKNIFTY` futures and options**), built on a vendor-independent, multi-asset architecture extensible to global equities, forex, commodities, and crypto.

> **Authoritative Architecture:** [docs/MASTER_ARCHITECTURE.md](docs/MASTER_ARCHITECTURE.md) is the **sole authoritative architecture specification** for AstraQuant (see [ADR-004](docs/ADR/004-architecture-authority-and-consolidation.md)).  
> **Archived Original Plan:** The original 1,229-line root `Master_Architecture.md` is preserved for historical reference at [docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md](docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md), with full requirements audited in [docs/REQUIREMENTS_TRACEABILITY_REPORT.md](docs/REQUIREMENTS_TRACEABILITY_REPORT.md).

---

## Core Principles

- **Strictly Virtual-Only:** Zero live broker connectivity, zero order execution, and zero real-money risk.
- **Vendor-Independent Four-Tier Capabilities (`OHLCV`, `L1`, `L2`, `L3`):** Clearly distinguishes `L2` depth snapshots from `L3` order-by-order events, preserves `UNKNOWN` trade classifications, and never commits to a provider before verifying capabilities, historical coverage, API limits, and licensing.
- **Fail-Closed Provenance:** Unsupported capabilities remain explicitly `UNAVAILABLE` (HTTP `422` / `CapabilityError`), and derived or inferred analytics carry explicit `is_inferred`, `inference_method`, and `calculation_version` metadata.
- **Deterministic Validation:** Agentic research proposals are strictly separated from deterministic seeded computation, leakage checks, and multiple-testing controls.

---

## Approved Technology Stack

- **Backend:** Python 3.12 (`uv` with `pyproject.toml` and committed `uv.lock`), FastAPI, Pydantic v2, Pytest, Alembic
- **Data & Storage:** PostgreSQL + TimescaleDB, Apache Parquet + DuckDB
- **Quantitative & ML:** NumPy, Pandas, Polars, SciPy, Statsmodels, scikit-learn, XGBoost, LightGBM
- **Frontend (Sprint 2+):** Next.js, TypeScript (`strict: true`), Tailwind CSS, TradingView Lightweight Charts (using custom chart primitives initially; Canvas/WebGL only if later profiling justifies)
- **Infrastructure & Deferrals:** Docker Compose, Git (`Redis`, `Kafka`, `microservices`, `Rust`, `MLflow`, and `LLM runtime selection` explicitly deferred)

---

## Documentation Index

### Authoritative Architecture & Governance
| Document | Description |
| :--- | :--- |
| [MASTER_ARCHITECTURE.md](docs/MASTER_ARCHITECTURE.md) | **Authoritative** end-to-end platform architecture |
| [AGENTS.md](AGENTS.md) | Permanent engineering, security, architecture, and testing rules |
| [TASKS.md](TASKS.md) | Sprint status, unresolved blockers, and Sprints 0–9 backlog |
| [IMPLEMENTATION_ROADMAP.md](docs/IMPLEMENTATION_ROADMAP.md) | Sprint-by-sprint delivery plan (Sprints 0–9) with strict Sprint 1 boundaries |

### Detailed Specifications
| Document | Description |
| :--- | :--- |
| [ORDERFLOW_SPECIFICATION.md](docs/ORDERFLOW_SPECIFICATION.md) | Four-tier (`OHLCV`/`L1`/`L2`/`L3`) specs & acceptance criteria for all order-flow components |
| [DATA_REQUIREMENTS.md](docs/DATA_REQUIREMENTS.md) | Feature-to-data contracts, `1m` baseline option-chain cadence, and QA checks |
| [DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | PostgreSQL/TimescaleDB DDL and Parquet/DuckDB archive layouts |
| [MARKET_DATA_PORT_SPECIFICATION.md](docs/MARKET_DATA_PORT_SPECIFICATION.md) | Vendor-independent `MarketDataPort` adapter, entitlement, and capability contracts |
| [DATA_QUALITY_SPECIFICATION.md](docs/DATA_QUALITY_SPECIFICATION.md) | Stream-isolated QA checks, sequence-gap invalidation, and explicit resynchronization |
| [PARQUET_DUCKDB_STORAGE.md](docs/PARQUET_DUCKDB_STORAGE.md) | Multi-day Hive-partitioned Parquet immutability, batch manifests, and DuckDB queries |
| [FRONTEND_ARCHITECTURE.md](docs/FRONTEND_ARCHITECTURE.md) | Next.js + TypeScript Data Health, Capability Coverage, and Instrument Explorer shell |
| [RESEARCH_METHODOLOGY.md](docs/RESEARCH_METHODOLOGY.md) | Statistical rigor, options/F&O analysis, event studies, backtesting, virtual risk, ML, and validation |
| [DATA_ENTITLEMENTS_AND_COMPLIANCE.md](docs/DATA_ENTITLEMENTS_AND_COMPLIANCE.md) | Vendor-independent licensing rules, broker API limits, and compliance checks |

### Architecture Decision Records, Traceability & Archive
| Document | Description |
| :--- | :--- |
| [ADR-001](docs/ADR/001-market-data-abstraction.md) | Vendor-independent market data abstraction & four-tier capability gating |
| [ADR-002](docs/ADR/002-orderflow-data-model.md) | Hybrid order-flow storage model & observed/inferred separation |
| [ADR-003](docs/ADR/003-virtual-trading-only.md) | Strict research-first, virtual-trading-only isolation |
| [ADR-004](docs/ADR/004-architecture-authority-and-consolidation.md) | Consolidation of original plan into `docs/MASTER_ARCHITECTURE.md` |
| [ADR-005](docs/ADR/005-technology-stack-and-deferrals.md) | Approved stack (`Python 3.12`, `uv`, Lightweight Charts primitives) & deferrals |
| [REQUIREMENTS_TRACEABILITY_REPORT.md](docs/REQUIREMENTS_TRACEABILITY_REPORT.md) | Line-by-line requirements audit from archived original plan to detailed specs |
| [ORIGINAL_FULL_IMPLEMENTATION_PLAN.md](docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md) | Archived original 1,229-line `Master_Architecture.md` (historical reference only) |
| [REFERENCE_REGISTER.md](docs/REFERENCE_REGISTER.md) | Auditable register for circulars, papers, videos, and repositories |
| [SPRINT2_ACCEPTANCE_REPORT.md](docs/SPRINT2_ACCEPTANCE_REPORT.md) | Sprint 2 architecture verification, entitlement enforcement, and review corrections checklist |
| [SPRINT3_ACCEPTANCE_REPORT.md](docs/SPRINT3_ACCEPTANCE_REPORT.md) | Sprint 3A official reference verification, NSE F&O contract master & discovery checklist |
| [SPRINT3B_ARCHITECT_REVIEW.md](docs/SPRINT3B_ARCHITECT_REVIEW.md) | Sprint 3B implementer planning review (PR1–PR7) and Independent Review Round 1 corrections (IR1–IR5) |
| [ARCHITECT_HANDOFF_REPORT.md](docs/ARCHITECT_HANDOFF_REPORT.md) | Copy-paste status reports for Principal Architect review |
| [AGENT_GOVERNANCE.md](docs/governance/AGENT_GOVERNANCE.md) | Multi-agent governance: authority, roles, 11-step review sequence, severity, evidence, release criteria |
| [DECISION_REGISTER.md](docs/governance/DECISION_REGISTER.md) | Owner decisions (D1–D5, D-S1–D-S6, GOV-1) |
| [REPOSITORY_AUDIT_AND_RECONCILIATION_2026-12-16.md](docs/REPOSITORY_AUDIT_AND_RECONCILIATION_2026-12-16.md) | Repository audit, conflicts, gaps, assumptions and owner decisions (2026-12-16) |
| [SPRINT4_ARCHITECTURE.md](docs/SPRINT4_ARCHITECTURE.md) | Sprint 4 architecture (proposed; not authorized), with data requirements, math spec, test strategy, provider evaluation and acceptance criteria in `docs/SPRINT4_*.md` |

---

## Project Status

- **Sprint 0:** Approved (authoritative architecture, specifications, ADRs 001–005, and requirements traceability audit completed).
- **Sprint 1:** Approved (backend foundation, Pydantic domain contracts, Docker TimescaleDB, Alembic `20261207_0001`, Pytest suite).
- **Sprint 2:** Approved (vendor-independent `MarketDataPort`, synthetic multi-tier fixtures, stream-isolated QA, atomic Parquet + DuckDB committed-manifest visibility, Next.js research terminal shell).
- **Sprint 3A:** Approved. Implemented & review corrections applied (`docs/REFERENCE_REGISTER.md` official circulars + `UNVERIFIED` gaps, Alembic `20261208_0006` & `20261208_0007`, contract-specific `NSE/FAOP/70616` lot transitions, fail-closed `exchange_sessions` holiday checks, monthly `NSE/FAOP/67135` `FUTIDX` tick determinations, honest `NEATFO` core-column parser, read-only `/api/v1/contracts/*` APIs, and `/contracts` Next.js panel); signed off.
- **Sprint 3B:** Planning completed. Slices 3B.1 (`numpy`/`scipy`/`statsmodels`, migration `20261215_0012` `macro_rates` + `quant_calculation_runs`, VERIFIED-only entitlement-gated `RateSelectionService`) and 3B.2 (Black-76/BSM pricing, standardized Greeks, bracketed Brent IV solver, `DEGRADED` status with explicit warnings on unverified or term-proxy rates) implemented, with Independent Review Rounds 1–2 corrections applied; **APPROVED and CLOSED** (2026-12-15). Slice 3B.3 (volatility analytics & statistical/Hurst engine, `volatility.py`, `statistics.py`) with corrections R8–R11 **APPROVED and CLOSED** (2026-12-15). Slice 3B.4 (seeded GBM Monte Carlo under explicit P/Q measures, historical / parametric / Monte Carlo VaR and Expected Shortfall with full option revaluation, Kupiec/Christoffersen backtesting; `monte_carlo.py`, `risk_metrics.py`, `domain/risk.py`) implemented with independent-review correction R12 (rate provenance validation), **APPROVED and CLOSED**. Slice 3B.5 (read-only `GET /api/v1/quant/*` endpoints over the approved engines and the `/quant` Quant Analytics terminal view, with corrections R13–R15) **APPROVED and CLOSED** by the project owner (decision D1, 2026-12-16).
- **Governance:** multi-agent governance setup delivered 2026-12-16 (agents in `.claude/agents/`, docs in `docs/governance/`, hooks); awaiting owner approval (GOV-1); Principal Architect review: CONDITIONAL APPROVAL (`docs/governance/reviews/`).
- **Sprint 4:** Slicing accepted (D-S6). Slices 4.1 (order-flow engines), 4.2 (volume profile) and 4.3 (facade and read-only `GET /api/v1/orderflow/*`, `/api/v1/volume-profile*`) on synthetic data, technically accepted 2026-12-17; slice 4.4 (read-only `/orderflow` terminal view: footprint, delta/CVD, volume profile) technically accepted 2026-12-17 under the standing delegation (DEC-2026-12-17-DEL); 4.5 needs verified licensing. Owner decisions: [docs/governance/DECISION_REGISTER.md](docs/governance/DECISION_REGISTER.md).
- **Sprint 5+:** Not authorized.
- **Product vision:** [docs/PRODUCT_VISION.md](docs/PRODUCT_VISION.md) (non-authoritative; implementation is governed by `docs/MASTER_ARCHITECTURE.md`, the ADRs, approved specifications and the roadmap).
