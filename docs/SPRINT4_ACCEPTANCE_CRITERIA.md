# AstraQuant: Sprint 4 Acceptance Criteria

**Date:** 2026-12-16
**Status:** **PROPOSED, for owner approval.** Sprint 4 implementation is not authorized. These criteria extend `ORDERFLOW_SPECIFICATION.md` §4 (unchanged) per slice. Each slice is accepted only by the owner, after reviewer and Principal Architect reports in the format of `docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md`.

## 1. All slices
- [ ] Full backend suite passes, including the 3B.1–3B.5 SHA-256 pin test and virtual-only isolation tests; ruff and mypy clean; `scripts\verify_and_package.cmd` all steps exit 0 on the owner's PC.
- [ ] No approved file changed except those the owner unlocked for the slice, listed in the handoff report.
- [ ] No broker, order-placement or execution code, dependency or route.
- [ ] No real market data in the repository or in zips.
- [ ] Handoff report: new Latest Report with exact commands and results; previous one archived.

## 2. Slice 4.1 (classification, footprint, delta, CVD)
- [ ] Math spec independently reviewed and approved before code (D-S3).
- [ ] `INFERRED_ORDER_MATCH` added with owner approval; never emitted as `OBSERVED` (test).
- [ ] Every `UNKNOWN` reason in spec §3.2 covered by tests.
- [ ] Footprint worked example (spec §5.4) reproduced exactly.
- [ ] Reconciliation identity holds for every bar (property test).
- [ ] Bars aligned to `exchange_sessions`; no 09:15 constant in code (static test).
- [ ] CVD session reset and anchoring per spec §6; gap flags propagate.
- [ ] Results carry status, reasons, provenance and input hash.

## 3. Slice 4.2 (volume profile)
- [ ] VA worked example (spec §7.3) reproduced exactly; tie-break tests for POC and VA.
- [ ] HVN/LVN deterministic across runs; thin profiles `UNAVAILABLE`.
- [ ] Coarse allocation exact and labelled `INFERRED_COARSE`.
- [ ] Developing profile has no lookahead (property test).

## 4. Slice 4.3 (API, compute on read)
- [ ] GET only; 405 for other methods; isolation tests extended.
- [ ] Error envelopes sanitized; no stack traces or internal names.
- [ ] `Cache-Control: no-store, private` and `Pragma: no-cache` on every response, including 422 and 500.
- [ ] Query-size guard applies to the new prefixes.
- [ ] Latency measured on a synthetic large session and reported; persistence decision brought to the owner if the budget is missed.
- [ ] No migration 0013.

## 5. Slice 4.4 (frontend)
- [ ] Dependency, version and licence review recorded; TradingView attribution present.
- [ ] Every chart shows source, tier, observed/inferred, fidelity, unknown share, calculation version, and renders `UNAVAILABLE`/`DEGRADED` states.
- [ ] Typecheck, lint, Vitest and build pass.

## 6. Slice 4.5 (NSE adapter)
- [ ] Licence questions answered in writing and recorded as a Decided register entry; ADR-009 approved.
- [ ] Parser tested on synthetic files in the NSE layout: jiffies conversion (DR-1 verified on a licensed sample), lot conversion, integrity checks, referential checks.
- [ ] Usage log in place; real data stored outside the repository.
