# Sprint 4 Slice 4.1: Independent Review Record (Order-Flow Engines)

Date: 2026-12-17 | Scope: DEC-2026-12-17-S41 (synthetic fixtures only; no migration, API route, real data, new dependency or broker code)
Reviewers: read-only reviewer subagents in the quant, market-data, QA, security and Principal Architect roles. Same session as the implementer, so not fully independent (KNOWN_RISKS G-1).

Code reviewed: `backend/app/services/orderflow/` (grid, models, classification, footprint, cvd), `backend/app/domain/enums.py` (DC-1), `backend/app/domain/market_data.py` (DC-2, DC-5), `tests/test_sprint4_1_orderflow.py`.
Binding references: `docs/SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` revision 3, ADR-008, `docs/SPRINT4_ACCEPTANCE_CRITERIA.md`, `docs/SPRINT4_TEST_STRATEGY.md`.

## Round 1

Gates run by the reviewer: slice tests 90 passed; full suite 1068 passed; ruff and mypy clean.
Confirmed correct: the §5.4 worked example recomputed by hand (buy imbalances 101–103, sell imbalance 104, one buy stack [101, 103], delta 85, ratio 0.361702); classification and reason precedence; the trigger-event rule; the quote decision table; the tick rule with session reset; exact paise; half-even off-tick rounding; cross-multiplied imbalances; bars aligned to the session start, with empty and partial bars; CVD flags; the domain validators. No I/O, broker code or new dependency. Protected domain files are unchanged.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S41-01 | MAJOR | Session CVD started at the footprint's first bar, not at `regular_start_utc` (§6.2). A footprint built with `window_start` gave a wrong CVD and no flag. | Fixed. `compute_cvd` rejects a footprint that does not cover the window from its start. Test `test_s41_01_*`. |
| S41-02 | MINOR | `span_sessions` with no anchor kept accumulating from the first session. | Fixed. `span_sessions=true` now requires an anchor (§6.3). |
| S41-03 | MINOR | The SPREAD and STOP checks looked at order events after the trade (§10a). | Fixed. They now use only events with raw time ≤ t. Test added. |
| S41-04 | MINOR | The order log was not limited to the trade's session. | Fixed. Order-match classification takes one session per call. See also S41-14. |
| S41-05 | MINOR | The `normalize_trades` fallbacks made the result depend on input order. | Fixed. It fails closed unless raw time is present on all records or on none, and each record has an offset or a sequence id. |
| S41-06 | MINOR | A native UNKNOWN came out as OBSERVED with no reason; mixed symbols were accepted by classification. | Fixed. Only a native BUY or SELL is OBSERVED. Mixed symbols raise an error. |
| S41-07 | MINOR | A session with no trades is UNAVAILABLE (NO_TRADES). | Accepted: spec §9 lists NO_TRADES as UNAVAILABLE. Side effect: in a span, one session with no trades makes the CVD UNAVAILABLE. |
| S41-08 | MINOR | Classification parameters were not recorded or hashed. | Fixed. They are recorded under `parameters.classification` (with `aggressor_source`) and included in the input hash. `capability_tier` stays "L1" until the 4.3 facade sets it. |
| S41-09 | MINOR | `unknown_reason` was a free string. DC-5 is only partly done. | Fixed: it is limited to `TRADE_UNKNOWN_REASONS`. Deferred to 4.5: Parquet persistence of the exact prices and lineage fields, L3 exact prices, and BBO-to-`Quote` conversion. |
| S41-10 | MINOR | Test gaps. | Closed: tests added for reason precedence, multiple sessions, degrading flags reaching the footprint and CVD, CVD_AFTER_GAP across a session boundary, permutation invariance with the tick rule and order match, and whole-tick price shift. Deferred: TIME_NOT_MONOTONIC (4.5 adapter), golden JSON outputs, and a coverage measurement (pytest-cov is not a dependency). |
| S41-11 | INFO | Some codes are defined but never emitted; the docstring was wrong. | Docstring corrected. The unused codes are reserved for 4.2 and 4.5. |

Round 1 verdict: CONDITIONAL APPROVAL.

## Round 2 (verification of the corrections)

Gates: slice tests 107 passed; mypy and ruff clean. All eleven round-1 items were verified or accepted as residual, with no regressions.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S41-12 | MINOR | The S41-01 check compared against the raw anchor, not the anchor rounded up to the bar grid, so it rejected some valid windowed footprints, including ones in later span sessions. | Fixed. The anchor is rounded up to each session's bar grid; sessions that end before the anchor are skipped. Test `test_s41_12_*`. |
| S41-13 | MINOR | Duplicate stable keys made the result depend on input order; offsets and sequence ids could be mixed. | Fixed. Duplicate keys raise an error, and `record_offset` must be present on all records or on none. |
| S41-14 | MINOR | `OrderEvent` carried no session, so a day-1 order could satisfy a day-2 trade. | Fixed. `OrderEvent.session_date` (optional) is filtered against the trades' session. An event without a date is the caller's duty (the 4.3 facade must set it). |
| (note) | INFO | `NO_AGGRESSOR_SOURCE` is not in the spec §9 per-trade list. | Recorded as a spec extension: it pairs with method NONE, since MS-15 requires a reason whenever the side is UNKNOWN. |

Round 2 verdict: CONDITIONAL APPROVAL. The conditions (fix or track S41-12 and S41-13; record S41-14, the NO_AGGRESSOR_SOURCE extension, the 4.5 deferrals and the S41-07 span effect) have all been met: the fixes are in the code and the items are recorded here and in the handoff report. The round-2 fixes were not re-reviewed by a third round.

Container gates after the round-2 fixes: slice tests 110 passed; full suite 1088 passed; `ruff check .` clean; `mypy backend` clean (76 files).

## Round 3 (Principal Architect close-out, under DEC-2026-12-17-DEL)

Gates: full suite 1088 passed; slice tests 110 passed; ruff and mypy clean. S41-12, S41-13 and S41-14 re-reviewed against edge cases (anchor on a bar boundary, anchor in a later span session, duplicate keys across streams, dated and undated events, trades outside every session): all correct.
Parquet deferral impact: the Parquet writer drops the seven DC-2/DC-5 fields silently, but nothing in 4.1 reads Parquet into the order-flow engines (no importer of `orderflow` outside the package; DuckDB returns aggregates), and `normalize_trades` fails closed on records without an offset. No hidden impact on 4.1.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S41-15 | MAJOR | An earlier session of a span cut short with `window_end` silently dropped its later bars (wrong CVD, status OK). | Fixed: every session of a span except the requested one must run to its session end. Test `test_s41_15_*`. |
| S41-16 | MINOR | An anchor rounding up past the session end gave OK with no points. | Fixed: rejected with OrderFlowInputError. |
| S41-17 | MINOR | Sessions ending before the anchor still set the status and reasons. | Fixed: they are left out of status, reasons, hash and coverage. |
| S41-18 | MINOR | Duplicate order-event keys made PRICE_MISMATCH depend on input order. | Fixed: duplicate `(raw_time, stream, offset)` keys in the order log are rejected. |
| S41-19 | MINOR | `CVDResult` lacked capability_tier, inference_methods, unknown_share, source_coverage; footprint parameters did not cover everything hashed. | Fixed: CVD carries all four (method shares from exact per-method volumes on each footprint); footprint `parameters` is the full hashed parameter set. |
| S41-20 | MINOR | Parquet deferral impact not stated. | Recorded in the deferral register (handoff report §6), with the round-trip acceptance condition. |
| S41-21 | MINOR | Handoff status and deferral fields out of date. | Updated: handoff report and TASKS.md show 4.1 technically accepted; deferrals carry reason, impact, owner, target and acceptance condition. |

Round 3 decision: CONDITIONAL; C1 (S41-15) and C2 (records) blocked progression; C3 (S41-16..19) due before 4.3. All were completed in the same round, and the corrections were verified by a separate read-only QA reviewer (see below).

## Round 4 (QA verification of the round-3 corrections)

First QA pass: S41-15, S41-16, S41-18 verified; S41-17 partly verified; S41-19 not verified. New findings:

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S41-22 | MAJOR | CVD method shares used whole-footprint numerators over a post-anchor denominator, so shares could exceed 1. | Fixed: one scope for every share (the whole footprints used). Test `test_s41_22_*`. |
| S41-23 | MINOR | A footprint with no session times (NO_SESSION) in a span keeps the whole CVD UNAVAILABLE, even before the anchor. | Accepted residual (fail-closed). See the deferral register: the 4.3 facade passes only trading sessions to a span. |
| S41-24 | MINOR | In a span, an anchor in the final partial bar of an earlier session was rejected instead of rolling to the next session. | Fixed: the active-session filter uses the anchor rounded up to each session's bar grid. Test `test_s41_24_*`. |

Second QA pass: S41-22 and S41-24 verified (200 random two-session spans with random anchors and auction trades; shares and totals consistent). Remaining minors, accepted: 6-dp shares are rounded one by one, so they can sum to 0.999999 (spec §1 rule 1 rounds each ratio); the bar loop compares bar starts with the raw anchor, which is equivalent because bar starts lie on the grid.

Gates after all corrections: full suite 1095 passed; slice tests 117 passed; ruff and mypy clean.

## Principal Architect decision on slice 4.1

**APPROVED (technical acceptance under DEC-2026-12-17-DEL).** Conditions C1 (S41-15) and C2 (records) are closed; C3 (S41-16..19) is closed, with S41-23 accepted as a fail-closed residual. Remaining items are deferrals with reason, impact, owner, target slice and acceptance condition in the handoff report. Slice 4.2 may begin. Reviews ran in the same session as the implementation (KNOWN_RISKS G-1).
