# AstraQuant: Sprint 4 Test Strategy

**Date:** 2026-12-16
**Status:** **PROPOSED, for owner approval.** Sprint 4 implementation is not authorized. Follows the structure of `SPRINT3B_TEST_STRATEGY.md` (unchanged).

## 1. Principles
- Every formula in `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` has a hand-computed test, including the worked examples in spec §5.4 and §7.3.
- Deterministic tests only: fixed fixtures, no network, no clock (inject the time source, as `_utc_now` in 3B.5).
- No floating point in expected values except HVN/LVN smoothing (compared after rounding to 1e-9).
- Synthetic data only (D-S1). Fixtures are code-generated and labelled `is_synthetic`.
- Regression pins: approved 3B.1–3B.5 SHA-256 pin test and the virtual-only isolation tests run on every slice.
- LLM review is never recorded as a test result (governance rule).

## 2. Test layers
| Layer | What | Where |
|---|---|---|
| Unit | grid, classification rules, binning, imbalance, stacks, CVD, POC, VA, HVN/LVN, IB, coarse allocation | `tests/test_sprint4_*.py` |
| Property-based | Invariants over random synthetic trade sets (hypothesis, if approved as a test dependency; else seeded random loops) | same |
| Golden | Fixed fixture → stored JSON output; changes need an explicit `calculation_version` bump | same |
| Facade | Capability, entitlement, data-quality and reference-data gates | slice 4.3 |
| API | GET only, validation, 422/500 envelopes, no-store headers, query-size guard, no internal details in errors | slice 4.3 |
| Frontend | Vitest for badges and unavailable states; typecheck, lint, build | slice 4.4 |
| Adapter | Parsing, jiffies conversion, lot conversion, integrity checks on synthetic files in the NSE layout | slice 4.5 |

## 3. Invariants (property tests)
1. $\sum (A + B + U) = \sum q$ per bar, per session and per profile.
2. CVD at bar $b$ equals the sum of bar deltas since the anchor.
3. Profile volume equals total trade volume in scope; coarse allocation sums equal bar volumes exactly.
4. POC volume ≥ every level's volume; VA contains the POC and its volume ≥ target unless the range is exhausted.
5. Permuting input order (with stable keys) does not change any output.
6. Converting all prices by an on-grid shift shifts levels and leaves volumes unchanged.
7. Unknown volume is never reduced by any operation.
8. Developing results at $t$ do not change when trades at or after $t$ are added (no lookahead).

## 4. Required negative tests
- BBO-only and OHLCV-only inputs for footprint/CVD → `CapabilityError` / `UNAVAILABLE`.
- Unentitled source → `UNAVAILABLE`.
- Missing session, tick or lot row → `UNAVAILABLE` with the reason code.
- Order-match: auction trade, missing order, stop order, spread order, tie → `UNKNOWN` with the right reason; never `OBSERVED`.
- Sequence gap or integrity failure → `DEGRADED` and gap flags.
- Off-tick price → `OFF_TICK`, `DEGRADED`.
- Mixed contracts in one request → 422.
- Naive or future timestamps → 422 (same rule as R13).
- Non-GET methods on new routes → 405; virtual-only isolation tests extended to the new routes.

## 5. Commands (verification)
Container and PC, matching the existing verify script:
- `uv run pytest -q -p no:cacheprovider`
- `uv run ruff check .` and `uv run ruff format --check` on new files only (never format approved files)
- `uv run mypy backend`
- frontend (4.4): `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`
- `scripts\verify_and_package.cmd` on the owner's PC before each acceptance

## 6. Coverage targets (proposal)
Line coverage ≥ 95% for `services/orderflow/`; every reason code exercised at least once; every parameter boundary tested.
