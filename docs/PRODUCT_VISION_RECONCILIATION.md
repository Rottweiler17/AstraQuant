# AstraQuant — Product Vision Blueprint Reconciliation

**Date:** 2026-12-16
**Input:** "AstraQuant Master Project Vision & Technical Blueprint" supplied by the project owner on 2026-12-16 (referred to below as *the blueprint*, cited by its section numbers §1–§25).
**Status:** Analysis only. No code, schema, route or approved specification was changed by this analysis. **All decisions D1–D5 were resolved by the owner on 2026-12-16** — see §6 and `DECISION_REGISTER.md`.

> The blueprint states that it "does not override existing approved specifications, ADRs, contracts or roadmap decisions" (§25). This document therefore records where the repository already satisfies the blueprint, where the two conflict, and where the repository has no documentation yet. It does not treat any blueprint feature as approved.

---

## 1. Baseline verified (Sprint 3B.5)

| Check | Evidence | Result |
| :--- | :--- | :--- |
| Repository unchanged since last verification | Device listing of `D:\Trading\AstraQuant` (excluding caches, `.venv`, `node_modules`, `logs`, `data`): no source or doc file modified after the R15 handoff-report commit (2026-12-16 13:59 IST). | Unchanged |
| Full verification on the developer machine | `scripts\verify_and_package.cmd`, run 2026-12-16 13:52:47–13:58:05 IST: 23 of 23 steps exit 0. pytest 671 passed; ruff clean; mypy clean (70 files); frontend typecheck, lint, 19 Vitest tests, build 9/9 pages; Alembic head `20261215_0012`, fresh-DB upgrade/downgrade/upgrade and 3 psql CHECK probes PASS. | Pass |
| Approved quant engines unchanged | SHA-256 pin tests in `tests/test_sprint3b4_monte_carlo_risk.py` pass in that run. | Pass |
| Read-only API invariant | Sprint 1 virtual-only isolation tests and the 3B.5 GET-only route inventory pass in that run. | Pass |

**Status discrepancy (DECISION D1).** The blueprint header says "Current approved milestone: Sprint 3B.5". The repository records Slice 3B.5 as *implemented with corrections R13–R15, awaiting independent architect review* (`TASKS.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/SPRINT3B_ARCHITECT_REVIEW.md` §14). No explicit approval of R15 has been recorded. The status lines have **not** been changed; the owner should confirm whether the blueprint header is the formal approval of Slice 3B.5 (including R15).

---

## 2. Areas where the repository already matches the blueprint

| Blueprint | Repository evidence |
| :--- | :--- |
| §1 outputs UNAVAILABLE / DEGRADED; never manufacture a signal | `CapabilityError` → 422 `UNAVAILABLE` (ADR-001, `core/exceptions.py`); engine statuses `DEGRADED`, `INSUFFICIENT_SAMPLE`, `INVALID_INPUT` preserved through the quant API (`SPRINT3B_API_CONTRACTS.md` §4.2). |
| §3 shared core with market adapters; effective-dated NSE reference data | Vendor-independent `MarketDataPort` (ADR-001, `MARKET_DATA_PORT_SPECIFICATION.md`); effective-dated `lot_size_history`, `tick_size_history`, `exchange_sessions`, `monthly_index_tick_determinations`, `expiry_calendar` (Sprint 3A, migrations 0006–0011); `UNVERIFIED`/`UNAVAILABLE` on missing evidence (`DATA_REQUIREMENTS.md` §4). |
| §5 four data tiers | Same tiers under repository names: Tier 0 = `OHLCV`, Tier 1 = `L1` (trades and/or BBO), Tier 2 = `L2` (MBP snapshots), Tier 3 = `L3` (MBO events). Canonical records `OHLCVRecord`, `TickTradeRecord`, `BBOQuoteRecord`, `L2DepthSnapshotRecord`, `L3OrderEventRecord` (`domain/market_data.py`). Repository names are kept; no rename proposed. |
| §5.2 / §8.2 observed vs inferred aggressor; UNKNOWN stays UNKNOWN | `AggressorClassification` (`BUY`/`SELL`/`UNKNOWN`), `AggressorInferenceMethod` (`OBSERVED`, `INFERRED_QUOTE_RULE`, `INFERRED_LEE_READY`, `INFERRED_TICK_RULE`), validator on `TickTradeRecord` rejecting inconsistent provenance. |
| §5.5 data quality | Stream-isolated QA, sequence-gap invalidation until explicit resynchronization, crossed/stale book detection, SHA-256 batch checksums (`DATA_QUALITY_SPECIFICATION.md`, `ingestion/qa.py`). |
| §6 point-in-time contract resolution | Contract master and discovery use historical evidence; current specs are not back-applied (`SPRINT3_ACCEPTANCE_REPORT.md`). |
| §7 Greeks, IV, historical volatility, volatility statistics | Approved Slices 3B.2–3B.3 (ADR-007, `SPRINT3B_MATHEMATICAL_SPECIFICATION.md`). Volatility surface, skew, term structure and forward estimation remain unimplemented and fail closed (deferred in 3B.5: `chain-analytics`, `iv-surface` need a forward-reference engine). |
| §8 order-flow definitions (footprint, delta, CVD, volume profile, absorption, exhaustion, large trades) | `ORDERFLOW_SPECIFICATION.md` §3 already defines each, including `buy + sell + unknown = total` reconciliation and statistical (not intent) definitions of absorption/exhaustion. Planned tables in `DATABASE_SCHEMA.md` §2.3. |
| §9 L2 vs L3 limitations | ADR-001, ADR-002, `ORDERFLOW_SPECIFICATION.md` §3.7 (snapshot vs event heatmaps, `UNOBSERVED` bands). |
| §10 approved quant capabilities | All listed capabilities exist in `services/quant/` and are exposed read-only under `/api/v1/quant`. |
| §20 technology stack | ADR-005 and `AGENTS.md` match; Redis, Kafka, Rust and microservices are deferred in both. |
| §22 secrets hygiene | `AGENTS.md` §4; quant error handlers never echo internals (3B.5, R15). |
| §23 roadmap Sprints 0–9 | Same sprint numbering and order as `IMPLEMENTATION_ROADMAP.md`; Sprint 3B.1–3B.5 slices match `SPRINT3B_IMPLEMENTATION_PLAN.md`. No Sprint 10/11 exists in either. |

---

## 3. Conflicts

### C1 — Broker-connected live trading (blueprint §2 Stage 4, §17) vs the virtual-only invariant
- **Repository:** ADR-003 ("zero broker order-placement adapters, zero order-routing endpoints, zero live trading credential fields"; status still *Proposed*), `AGENTS.md` §1.1, `MASTER_ARCHITECTURE.md` §1 invariant 1 and §5.1 (prohibited `/orders` routes "must never exist"), `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` §2.3 ("broker order-placement/execution permissions are strictly excluded across all AstraQuant environments"), Sprint 1 virtual-only isolation tests.
- **Blueprint:** live execution is part of the long-term vision, as a separately authorized, isolated subsystem; not in current scope.
- **Implication:** no conflict for Sprints 4–9 as long as nothing changes. The permanent wording ("never", "all environments") does conflict with the long-term vision.
- **Proposed resolution:** keep ADR-003 and the tests exactly as they are. When (and only if) the owner authorizes the execution phase, a new ADR partially supersedes ADR-003 by defining a separate execution subsystem with its own environments, credentials store, pre-trade risk gate and kill switch; research, strategy and risk engines stay broker-independent. **DECISION D2:** formally accept ADR-003 as the binding rule until that point (its status is still *Proposed*).

### C2 — "Not conventional indicators" (§1) vs ATR / ADX as regime inputs (§11)
- Minor internal tension in the blueprint. ATR/ADX would be measurable regime features, not chart indicators. Proposed: allow them only as documented, versioned features in a future regime specification. No action now.

### C3 — Terminal navigation (§19, 20 views) vs `MASTER_ARCHITECTURE.md` §5.3 (19 views)
- Blueprint adds Market Watch, separate Futures Analytics / Options Analytics, Portfolio, Trade Journal, Settings & Provider Management; repository has Market Structure, Event Studies, Large Trade Monitor, Absorption & Exhaustion Events, ML Experiments, Configuration & Audit.
- Proposed: merge into one list when the next frontend views are planned (Sprint 4 adds Footprint / Volume Profile / CVD views). **DECISION D3** on the canonical view list; until then `MASTER_ARCHITECTURE.md` §5.3 stays authoritative.

### C4 — Session ID on OHLCV (§5.1) vs schema
- `ohlcv_bars` has no `session_id`; sessions are resolved from `exchange_sessions` at query time. Proposed: keep query-time resolution (no migration) unless the architect wants a stored column.

### C5 — NSE session times hard-coded in approved code
- `services/quant/volatility.py` (`SESSION_OPEN_IST = time(9, 15)`, 09:15–15:30 IST) and the order-flow spec's "CVD resets at 09:15 IST" (`ORDERFLOW_SPECIFICATION.md` §3.3) are NSE-specific. Blueprint §3 forbids hard-coded NSE assumptions in shared modules.
- The volatility module is approved and hash-pinned, so it is **not** changed. Proposed: Sprint 4 order-flow code takes session boundaries from `exchange_sessions` (effective-dated), and the volatility constant is recorded as multi-asset debt for Sprint 9.

### C6 — Stale status wording in governing documents
- `MASTER_ARCHITECTURE.md` ("Awaiting Architect Sign-Off"), `ORDERFLOW_SPECIFICATION.md` and `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` ("Draft … Awaiting Architect Sign-Off"), ADR-006 and ADR-007 ("Proposed") although the slices that implement them are approved; `IMPLEMENTATION_ROADMAP.md` still says Sprint 2 "Awaiting Principal Architect Acceptance".
- Sprint 4 would be built on `ORDERFLOW_SPECIFICATION.md`, which is still a draft. **DECISION D4:** approve (or revise) the order-flow specification before Sprint 4 implementation; correct the other status lines.

---

## 4. Blueprint content with no repository documentation yet (gaps)

| # | Topic (blueprint) | Repository today | Needed by |
| :--- | :--- | :--- | :--- |
| G1 | Product vision (§1–§2, §24) | No vision document in `docs/`; `MASTER_ARCHITECTURE.md` §1 is narrower (research and virtual only). | Now: store the blueprint as a non-authoritative vision document (owner to supply the file or approve a copy). |
| G2 | Decision output taxonomy LONG / SHORT / WAIT / NO TRADE / UNAVAILABLE / DEGRADED and evidence record (§1, §13) | Only the signal lifecycle `DETECTED → … → EXITED` (`MASTER_ARCHITECTURE.md` §4.6). | Sprint 6 |
| G3 | Strategy definition schema (18 fields incl. version and configuration hash), AND/OR logic, pass/fail explanation (§12) | Strategy archetypes listed only (`RESEARCH_METHODOLOGY.md` §2.2). | Sprint 6 |
| G4 | Independent risk engine and pre-trade gate (§14) | VaR/ES research engines (3B.4); virtual risk limits listed in `MASTER_ARCHITECTURE.md` §4.7. No standalone risk-gate spec. | Sprint 6–7 |
| G5 | Backtesting and validation specification (§15: costs, spreads, partial fills, walk-forward, metrics) | Principles in `RESEARCH_METHODOLOGY.md` §2.3–§2.5; no engine spec. | Sprint 6 |
| G6 | Market regime engine (§11) | Mentioned in `MASTER_ARCHITECTURE.md` §4.6; no spec, not assigned to a sprint. | Owner to assign a sprint |
| G7 | Virtual trading engine specification (§16) | `MASTER_ARCHITECTURE.md` §4.7, `RESEARCH_METHODOLOGY.md` §2.4; `virtual_portfolios` table only. | Sprint 7 |
| G8 | Multi-asset market adapters (§3 phases 2–5: pips, swaps, funding, 24/7 sessions) | Asset-class enum and Sprint 9 one-liner. | Sprint 9 |
| G9 | Layer model (§4, 17 layers) | Different decomposition in `MASTER_ARCHITECTURE.md` §3; no layer-to-module map. | Useful now (documentation only) |
| G10 | Security, environment separation and secrets management (§22; §17 paper/live separation) | `AGENTS.md` §4 only. | Before any real provider credentials are stored (Sprint 4 if a provider is approved) |
| G11 | Monitoring, audit and governance (Layer 17) | `system_events` table, structured logging. | Sprint 7+ |
| G12 | Multi-agent engineering and review framework (§25) | Not defined in the repository. | Owner to define; not engineering scope |
| G13 | Broker execution architecture (§17) | Prohibited (C1). | Only after a separate owner authorization |

Sprint 4-specific documentation gaps are listed in `SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md` §6.

---

## 5. Decisions requested

| ID | Decision | Recommended |
| :--- | :--- | :--- |
| D1 | Is the blueprint header the formal approval of Slice 3B.5 including R15? | Owner confirms explicitly; then status lines are updated. |
| D2 | Accept ADR-003 as binding until a separate execution ADR is authorized. | Accept. |
| D3 | Canonical terminal view list (blueprint §19 vs `MASTER_ARCHITECTURE.md` §5.3). | Decide during Sprint 4 planning. |
| D4 | Approve or revise `ORDERFLOW_SPECIFICATION.md` before Sprint 4; correct stale statuses. | Approve with the Sprint 4 clarifications in the readiness document. |
| D5 | Add the blueprint to `docs/` as a non-authoritative vision document. | Yes. |

---

## 6. Owner decision outcomes (2026-12-16)

| ID | Outcome | Effect |
| :--- | :--- | :--- |
| D1 | **APPROVED** — Slice 3B.5 including R13, R14, R15 | Status lines updated across TASKS, roadmap, Sprint 3B documents, README and handoff report; test evidence unchanged (671 passed, run 2026-12-16 13:52–13:58 IST). |
| D2 | **ACCEPTED** — ADR-003 binding for the current phase | C1 resolved for now: no broker execution in current sprints; a future ADR will define any execution subsystem. ADR-003 file unchanged. |
| D3 | **DEFERRED** — canonical navigation | C3: `MASTER_ARCHITECTURE.md` §5.3 remains the authority; only views required by authorized scope are introduced. |
| D4 | **CONDITIONALLY ACCEPTED** — `ORDERFLOW_SPECIFICATION.md` | C6 (order-flow part): baseline for Sprint 4, clarified by `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` before engines; conventions not silently changed. |
| D5 | **APPROVED** — store the vision | G1 closed: `docs/PRODUCT_VISION.md`, marked non-authoritative. |

Remaining open items from this analysis (not decided, not scheduled): C2, C4, C5 (NSE session constants in the approved volatility module — recorded as multi-asset debt), the other stale statuses in C6 (`DATA_ENTITLEMENTS_AND_COMPLIANCE.md`, ADR-006/007 headers), and gaps G2–G13.
