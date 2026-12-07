# ADR-004: Architecture Authority, Consolidation & Archival

- **Status:** Accepted (Updated in Sprint 0 Requirements Audit)
- **Date:** 2026-12-07
- **Deciders:** Principal Architect & AstraQuant Engineering

---

## Context

Two architecture documents were present in the repository during Sprint 0:
1. Root `Master_Architecture.md` (an original 1,229-line specification draft titled *"Updated Master Architecture — Indian Order Flow Edition"*).
2. `docs/MASTER_ARCHITECTURE.md` (created during Sprint 0 documentation scaffolding).

Analysis identified several conflicts and gaps between the two documents:
- **Provider Commitment:** Original `Master_Architecture.md` named Zerodha Kite Connect as an initial provider candidate, whereas vendor-independence requires verifying actual provider capabilities, historical coverage, API limits, and licensing before committing to any vendor.
- **Capability Tier Taxonomy:** Original `Master_Architecture.md` used Levels A–D (where depth snapshots preceded individual trades), while `docs/ORDERFLOW_SPECIFICATION.md` used `L3_MBO`/`L2_MBP`/`L1_TRADE`/`OHLCV`. A unified 4-tier capability hierarchy (`OHLCV`, `L1`, `L2`, `L3`) cleanly separates L2 depth snapshots from L3 order-by-order events.
- **Option-Chain Cadence:** Neither document previously locked the baseline option-chain snapshot cadence (`1m` baseline with schema support for `5m` and sub-minute snapshots).
- **Sprint Numbering & Sprint 1 Boundaries:** Original `Master_Architecture.md` specified 11 sprints and placed Next.js scaffolding in Sprint 1, whereas the Sprint 0 review mandates strict backend/DB/Pydantic/Alembic/Pytest boundaries for Sprint 1 and unified sprint numbering across all docs.
- **Preserved Requirements:** Original `Master_Architecture.md` contained critical requirements—such as explicit `UNKNOWN` aggressor-volume retention, sequence-gap invalidation of reconstructed books, signal lifecycle stages, 19 frontend terminal views, read-only endpoint & WebSocket catalogs, research/virtual kill switches, `services/orderflow/` modular layout, and detailed schema/acceptance criteria—that needed to be preserved across `docs/MASTER_ARCHITECTURE.md` and the detailed `docs/` specifications without bloating the master architecture document.

## Decision

1. **`docs/MASTER_ARCHITECTURE.md` is designated the sole authoritative architecture specification** for AstraQuant, kept concise while delegating detailed specifications to sibling `docs/` documents.
2. Original root `Master_Architecture.md` has been moved cleanly to **`docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md`** with an explicit historical-reference notice at the top.
3. All requirements from the archived original plan are tracked in **`docs/REQUIREMENTS_TRACEABILITY_REPORT.md`**, with missing valid requirements remediated into the detailed `docs/` specifications and outdated decisions superseded without silent loss.
4. `README.md` links clearly to `docs/MASTER_ARCHITECTURE.md`, all detailed specifications, and the archived original plan.

## Consequences

- **Positive:** Eliminates conflicting root vs. `docs/` architecture files; preserves 100% of the original full implementation plan in `docs/archive/`; ensures complete requirement traceability without duplicating 1,229 lines into the master architecture doc.
- **Negative:** Engineers must update the corresponding detailed specification (`ORDERFLOW_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, etc.) alongside `REQUIREMENTS_TRACEABILITY_REPORT.md` whenever requirements evolve.
