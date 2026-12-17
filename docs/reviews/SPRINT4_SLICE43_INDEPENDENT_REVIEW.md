# Sprint 4 Slice 4.3: Independent Review (Facade and Read-only Order-Flow API)

Date: 2026-12-17 | Slice: 4.3 (compute on read, synthetic only) | Process: DEC-2026-12-17-DEL
Reviewers: security/API reviewer, quant/QA reviewer (round 1); independent re-reviewer acting as Principal Architect (round 2). Read-only reviews; probes outside the repository.

## Scope
backend/app/services/orderflow/facade.py (new), backend/app/api/v1/orderflow.py (new), backend/app/api/v1/router.py (2 includes), backend/app/main.py (registration of the unchanged QuantNoStoreMiddleware for /api/v1/orderflow and /api/v1/volume-profile; owner decision O-ARCH-1, 2026-12-17), backend/app/services/orderflow/models.py (`_canon` fast path, hashes unchanged), tests/test_sprint4_3_orderflow_api.py, tests/golden/sprint4_3/*.json (7 files), tests/test_sprint4_1_orderflow.py (`_orderflow_sources` scans engine modules only), scripts/benchmarks/orderflow_compute_on_read.py.

## Round 1
Security/API: REJECTED. Quant/QA: CONDITIONAL.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S43-SEC-01 | BLOCKER | `ratio=1e100000000` (12 characters) builds a 100-million-digit Fraction: seconds of CPU per request | Fixed: plain ASCII decimal text checked before any conversion, ratio ≤ 100; timing tests |
| S43-SEC-02 | MAJOR | async handlers ran blocking DB and CPU work on the event loop | Fixed: plain `def` handlers (threadpool) |
| S43-SEC-03 | MAJOR | 422 echoed the submitted symbol and source id | Fixed: fixed messages |
| S43-SEC-04 / QA-02 | MAJOR | gap rows recorded after as_of were used (lookahead, hash instability) | Fixed: knowledge cut-off = as_of (see R2-01) |
| S43-SEC-05 | MINOR | capability profile checked on one date only | Fixed: every session of a range, span or previous session must have the same VERIFIED tier |
| S43-SEC-06 | MINOR | extreme offsets gave 500 | Fixed: years 1970–2100, else 422 |
| S43-SEC-07 | MINOR | stored-data faults returned 422 with internal text | Fixed: UNAVAILABLE INCOMPLETE_SOURCE (trades, quotes; profiles in R2-02) |
| S43-SEC-08 | MINOR | resource existence visible before the entitlement gate | Accepted residual: single-owner research app without authentication, same pattern as /api/v1/quant |
| S43-SEC-09 | MINOR | global 500 handler in main.py covers /quant only | Accepted residual: outside the owner-approved main.py change; OrderFlowRoute catches every exception (tested) |
| S43-SEC-10 | INFO | lookahead check skipped for unmapped venues | Fixed: unmapped venue → UNAVAILABLE NO_SESSION |
| S43-SEC-11 | INFO | entitlement checked on the UTC date | Fixed: venue-local date of now |
| S43-SEC-12 | INFO | query guard after routing | Accepted (unmatched paths parse nothing) |
| S43-QA-01 | MAJOR | anchor on a holiday or no-trade day gave 422 | Fixed: anchor moves to the first included session; `effective_anchor` reported |
| S43-QA-03 | MAJOR | latency budget missed (about 37 s per million trades; budget 2 s for 2 million) | Owner decision D-S4 (persistence); does not block 4.4 on synthetic data |
| S43-QA-04 | MAJOR | untested spec-critical paths, loose assertions | Fixed: 60+ tests added (gaps, quotes, spans, tick and lot rules, limits, tiers) |
| S43-QA-05 | MINOR | empty/unreadable gap ranges | Fixed: empty = no gap, unreadable = whole window (fail closed); bounds read half-open |
| S43-QA-06 | MINOR | source-wide gap rows of any dataset flag trades | Accepted: conservative, never hides a gap |
| S43-QA-07 | MINOR | lookback/anchor rules only inside the engine | Fixed: checked before data access |
| S43-QA-08 | MINOR | migration null without reason; previous-day errors failed /levels | Fixed: migration_status and migration_reasons |
| S43-QA-09 | MINOR | `1d` timeframe can never fit a session | Fixed: removed |
| S43-QA-10 | MINOR | quotes not checked for symbol and source | Fixed |
| S43-QA-11 | MINOR | span failure did not name the session | Fixed: failed_session_date; sessions ending before the anchor listed as SESSION_BOUNDARY (R2-03) |
| S43-QA-12 | MINOR | TICK_MISMATCH (spec §4.2) not implemented | Deferred to 4.5 (needs contract-master snapshots of real contracts) |
| S43-QA-13 | MINOR | coarse /levels IB null without reason | Fixed: initial_balance_reasons ["COARSE"] |
| S43-QA-14 | INFO | `_canon` fast path | Verified identical over 24 value types; legacy-equivalence test and pinned hash added |
| S43-QA-17 | INFO | goldens happy-path only | Fixed: DEGRADED (gap day, span) and UNAVAILABLE envelope goldens |

## Round 2 (re-review and Principal Architect)
All round-1 fixes verified except SEC-04 and SEC-07, which were completed by:

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| R2-01 | MAJOR | the SEC-04 fix used the window end as knowledge cut-off, hiding end-of-day audit gap rows | Fixed: `load_gaps(..., known_at=as_of)`; window clipping separate; tests |
| R2-02 | MAJOR | profile and /levels routes still returned 422 for stored-data faults | Fixed: UNAVAILABLE INCOMPLETE_SOURCE; tests |
| R2-03 | MINOR | effective_anchor not rounded to the bar grid; dropped sessions unlisted | Fixed: first bar start used; dropped sessions listed |
| R2-04 | LOW | `\d` accepted non-ASCII digits | Fixed: `[0-9]`; tests |

Checks after the fixes (container): pytest 1294 passed, 1 existing warning; ruff check clean; mypy backend clean (79 files).
Coverage (trace-based line measurement, no new dependency; tests of slices 4.1–4.3): services/orderflow + api/v1/orderflow.py 1220/1277 executable lines = 95.5 %; facade.py 91.7 %, api 98.7 %, engines 94.6–99.3 %.

## Principal Architect decision
CONDITIONAL → conditions 1–2 (R2-01..04) fixed and tested; condition 3 (deferral register) and condition 4 (latency to the owner) recorded in the handoff report. Slice 4.3 is technically accepted; slice 4.4 may proceed on synthetic data. The latency budget miss blocks any 4.5 real-data sign-off until the owner decides D-S4.
