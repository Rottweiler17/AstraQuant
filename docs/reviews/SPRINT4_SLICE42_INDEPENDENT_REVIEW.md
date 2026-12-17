# Sprint 4 Slice 4.2: Independent Review Record (Volume Profile)

Date: 2026-12-17 | Authority: DEC-2026-12-17-DEL (standing delegation; roadmap slice D-S6 4.2) | Scope: engine only, synthetic fixtures, no API, migration, new dependency or real data.
Reviewers: read-only reviewer subagents in the quant, QA and Principal Architect roles (same session as the implementer, KNOWN_RISKS G-1).
Code: `backend/app/services/orderflow/profile.py` (new), `models.py` (reason codes, `OrderFlowUnavailable`, versioned `input_hash`), `__init__.py`; tests `tests/test_sprint4_2_volume_profile.py`.

## Round 1 (quant, QA, Principal Architect)

Confirmed against spec rev 3: GAUSS_V1 equals the §7.4 table (recomputed at 60 digits); §7.3 value-area example (POC 5, VA 3–7, S = 205); §7.4 HVN/LVN example with exact prominences 10367653/250595 and 44995279692574/874678780395; POC and VA ties; plateaus, edge rules and ignored walks; nearest-rank percentiles; half-even and lcm floor binning; coarse allocation and snapping; IB; migration in paise; permutation invariance; no I/O or dependency change; protected files unchanged.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S42-01 | MAJOR | Grid and flags came from every supplied session, so a later session changed a developing profile (lookahead, §10a) and a clipped range was falsely degraded. | Fixed: only trading sessions overlapping `[range_start, min(range_end, as_of))` count. Test `test_s42_01_*`; a 300-seed probe found no mismatch. |
| S42-02 | MAJOR | Coarse profiles reported `capability_tier` L1. | Fixed: `OHLCV` for INFERRED_COARSE, including UNAVAILABLE results. |
| S42-03 | MINOR | The hash left out per-session reference data. | Fixed: `parameters.sessions` (date, type, times, tick, lot, verified flags) is hashed. |
| S42-04 | MINOR | A float `sigma` was accepted and later crashed. | Fixed: integer only. |
| S42-05 | MINOR | Coarse conversion raised on inexact prices; UNAVAILABLE causes used the 422 error type. | Fixed: `CoarseBar.price_exact` → PRICE_NOT_EXACT, DEGRADED; new `OrderFlowUnavailable(reason)` for BAR_LABEL_UNKNOWN, QTY_UNIT_UNKNOWN, NO_LOT_SIZE (also in `normalize_trades`). |
| S42-06 | MINOR | IB counted PO trades for PRICE_NOT_EXACT; IB had no provenance. | Fixed. |
| S42-07 | MINOR | UNAVAILABLE profiles lost coverage, hash and straddling flags. | Fixed. |
| S42-08 | MINOR | Profiles carried the 4.1 calculation version. | Fixed: `orderflow-profile-4.2.0`. |
| S42-09 | MINOR | GAUSS test changed the global decimal context. | Fixed: `localcontext`, key-set assertion. |
| S42-10 | MINOR | Test gaps. | Closed: exact prominences, VA edge cases, VA on a mixed-tick grid, reference-data flags, whole-tick shift, coarse sum/permutation/developing properties. Golden JSON → 4.3 (deferral register). |
| S42-11 | INFO | Migration did not check fidelity; other observations. | Fidelity check added; the rest recorded. |
| S42-12 | INFO | Handoff report stale. | Updated in this round. |

Round 1 decision: CONDITIONAL (S42-01, S42-02, S42-04, S42-12 blocking).

## Round 2 (QA and Principal Architect verification)

All round-1 fixes verified (S42-10 partially, as claimed). Regression probes: `as_of` before any session, range after all sessions, partial session overlap, `as_of` mid-bar for coarse: all correct. New: N1 MINOR (the hash payload carried the 4.1 calculation version for profile results) fixed afterwards by passing the profile version into `input_hash`; N2 INFO (an inverted range gives NO_SESSION; the 4.3 API validates ranges); N3 INFO (TICK_UNVERIFIED is informational per §9).

## Principal Architect decision on slice 4.2

**APPROVED (technical acceptance under DEC-2026-12-17-DEL).** No blocking condition remains. Carried into 4.3 as tracked items: golden JSON outputs; range validation at the API; mapping `OrderFlowUnavailable` to UNAVAILABLE results. PC verification is recorded in the handoff report. Final container gates: see the handoff report.
