# AstraQuant — Architect Handoff Reports

This document maintains a structured, copy-paste-ready engineering status report after every session so it can be shared directly with the Principal Architect to authorize the next step.

> **Format Convention:** The most recent session report is placed under `## Latest Report`, with earlier session reports archived chronologically below.

---

## Latest Report — ADR-010 Phase 1: Read-only Angel One Candle Adapter Built

```markdown
# AstraQuant — ADR-010 Phase 1 Report (Read-only Angel One SmartAPI Candles, OHLCV Tier)
Date: 2026-12-18 (IST) | Phase: Sprint 4 follow-up | Status: ADR-010 ACCEPTED BY THE OWNER (DEC-2026-12-18-ADR10); PHASE 1 TECHNICALLY ACCEPTED (Principal Architect round 2, DEC-2026-12-17-DEL); NO REAL DATA STORED; ENTITLEMENT PENDING OWNER REVIEW OF THE SMARTAPI TERMS
No migration, no new dependency (stdlib urllib), no SDK, no order/position/holdings/funds endpoint, no API route. pyproject.toml, uv.lock and package files unchanged.

## 1. Implemented
- backend/app/ingestion/angel_one.py: GuardedTransport (exactly 4 requests: login, logout, getCandleData on apiconnect.angelone.in; GET scrip master on margincalculator.angelone.in; exact URL match; redirects refused); rate limiter 2/s and 150/min; AngelOneCredentials (API key and client code from .env only, SecretStr, separate from global Settings); in-memory session (PIN and TOTP passed per run, token dropped on logout); candle parsing (+05:30 required, UTC, exact paise, integer volume, duplicates refused); scrip-master FUTIDX parsing for NIFTY/BANKNIFTY (tick and lot UNVERIFIED); date chunking; in-session gap finder; AngelOneCandleAdapter (MarketDataPort, OHLCV only, every other dataset fails closed).
- backend/app/ingestion/angel_one_cli.py (owner-run): register (source, PENDING_REVIEW entitlement, PENDING_VERIFICATION profile), status, approve (typed APPROVE, ADR-010 §5 terms checked, time stamped), master [--ingest], fetch [--ingest]. master and fetch refuse to contact Angel One unless the entitlement is approved, active and unchanged and the profile is VERIFIED. Revisions are never overwritten and are stored as BAR_REVISED events; in-session gaps as MISSING_BARS events.
- backend/app/core/logging.py: redaction extended (jwtToken, refreshToken, feedToken, X-PrivateKey, totp, clientcode, pin, Bearer tokens, single-quoted dict reprs, mapping args, non-string messages, tracebacks).
- backend/app/ingestion/pipeline.py: non-synthetic DataSource notes now name the provider.
- .env.example: commented key names only.

## 2. Review (docs/reviews/ADR010_ANGEL_ONE_PHASE1_REVIEW.md)
Round 1 (security, market data, Principal Architect): CONDITIONAL, AO-01..AO-13 (4 MAJOR: logging filter regression, single-quote redaction gap, gaps, revisions). All fixed. Round 2: APPROVED; AO-14 and AO-15 (MINOR) fixed the same day. ADR-010 implementation notes 1-9 record where the code is narrower or stricter than the ADR.

## 3. Tests and checks
- Container: tests/test_angel_one_adapter.py 86 passed (synthetic Angel-shaped responses, fake transport, no network); full suite 1380 passed (1294 + 86), 1 existing warning; ruff clean; mypy clean (81 files).
- PC verification (scripts\verify_and_package.cmd): PENDING.

## 4. Files changed
New: backend/app/ingestion/angel_one.py; backend/app/ingestion/angel_one_cli.py; tests/test_angel_one_adapter.py; docs/reviews/ADR010_ANGEL_ONE_PHASE1_REVIEW.md.
Changed: backend/app/core/logging.py; backend/app/ingestion/pipeline.py (one line); docs/ADR/010-read-only-broker-market-data-angel-one.md (status, implementation notes); docs/governance/DECISION_REGISTER.md (DEC-2026-12-18-ADR10, current gate); .env.example; TASKS.md; docs/ARCHITECT_HANDOFF_REPORT.md; for Zip.md.

## 5. Deferral register (owner = Implementation Lead unless stated)
| Item | Reason | Impact now | Target | Acceptance condition |
|---|---|---|---|---|
| NSE session/holiday calendar for real dates | Needs an official NSE source; must not be fabricated | Real coarse profile answers UNAVAILABLE (NO_SESSION); session open/close gaps not checked | Phase 1b | Calendar loaded from an official NSE circular with source reference; open/close gap check with tests |
| Source declarations (quantity unit, bar label, daily label) | Need evidence from the first real responses | Results stay UNAVAILABLE (QTY_UNIT_UNKNOWN, BAR_LABEL_UNKNOWN) | Phase 1b | Declarations file with response hash, contract-spec source and date; market-data review + PA |
| Day limits for 15m/1h/1d, IP/MAC headers, scrip-master tick unit | UNVERIFIED Angel One facts | Possible request errors or wrong tick until checked | First real fetch | Checked against real responses; ADR note updated |
| Entitlement approval | Owner must read the SmartAPI terms | Nothing contacts Angel One | Owner | `approve` run with the terms' name, version and date |

## 6. Next
Owner: create a SmartAPI app of the historical-data type (no static IP), read its terms, put the API key and client code in the local .env, then run register, approve, master --ingest and fetch. Then phase 1b (calendar and declarations). Sprint 5 S5-A decision still open.
```

---

## Archive — Sprint 4 Slice 4.4 Order-Flow Frontend Views Technically Accepted (superseded by the ADR-010 phase 1 report above)

```markdown
# AstraQuant — Sprint 4 Slice 4.4 Report (Order-Flow Frontend Views, Synthetic Only)
Date: 2026-12-17 (IST) | Phase: Sprint 4 | Status: SLICE 4.4 TECHNICALLY ACCEPTED (Principal Architect, DEC-2026-12-17-DEL); SLICES 4.1–4.4 COMPLETE; SLICE 4.5 BLOCKED ON PROVIDER LICENSING (D-S1); LATENCY: OWNER KEPT COMPUTE ON READ UNTIL 4.5 (DEC-2026-12-17-DS4L)
No backend change, migration, real data, new dependency, provider or broker code. frontend/package.json and lock file unchanged.

## 1. Implemented
- /orderflow terminal view (navigation item "Order Flow") over the slice 4.3 GET API, three panels:
  - Footprint: price × bar grid (every tick between the session high and low), sell × buy per cell with unknown-side volume, buy/sell imbalance highlighting, stacks, per-bar delta/unknown/total and flags.
  - Delta and CVD: bar delta table; CVD chart (SVG) with the cumulative unknown-side series beside it, session boundaries, divergence markers, excluded sessions and effective anchor for anchored spans.
  - Volume profile: range profile (EXACT_TICK or INFERRED_COARSE with timeframe) with POC, value area, HVN/LVN; session levels with initial balance and value-area migration.
- Every result shows a provenance strip: status, reasons, source, capability tier, SYNTHETIC badge, observed/inferred basis (observed only when every method is OBSERVED; order-match always inferred, D-S2), fidelity, unknown-side share, calculation and facade versions, instrument and request scope, data cut-off, freshness, client receipt time, entitlement and input hash. UNAVAILABLE shows reasons and no values; DEGRADED shows a banner with the values.
- Client (frontend/src/lib/orderflowApi.ts): GET with no-store; HTTP 200 UNAVAILABLE returned as data; 422 mapped to sanitized issues; 500 and network failures shown without the response body.
- Charts are custom SVG/HTML primitives; Lightweight Charts deferred (DEC-2026-12-17-S44, Principal Architect under the delegation). This departs from the D-S6 slice label; recorded for the owner's information.

## 2. Independent review (docs/reviews/SPRINT4_SLICE44_INDEPENDENT_REVIEW.md)
Round 1 (frontend/QA/security): CONDITIONAL, S44-01..13 (2 MAJOR: chart-library decision not recorded, build not verified). All fixed, recorded or accepted. Round 2 (Principal Architect): CONDITIONAL on recording DEC-2026-12-17-S44 (done) plus PA44-01..04 (fixed). Decision: APPROVED.

## 3. Tests and checks
- Container: npm run typecheck clean; npm run lint 0 problems; npm test 61 passed (19 earlier + 42 order-flow, fixtures = slice 4.3 backend golden files); npm run build passes (/orderflow 8.94 kB). Backend unchanged since the slice 4.3 run: pytest 1294 passed, ruff and mypy clean.
- PC verification (scripts\verify_and_package.cmd) for the combined 4.1–4.4 checkpoint: run on the owner's PC 2026-12-17 16:26–16:32 IST (logs\verify_latest.log): all 23 steps exit 0. Docker/TimescaleDB up; alembic at 20261215_0012 (no new migration); fresh-DB upgrade, downgrade to 0011, re-upgrade and CHECK enforcement pass; pytest 1294 passed (1 existing warning); ruff clean; mypy clean (79 files); npm typecheck, lint, test (61 passed) and build pass; zip AstraQuant_Sprint4_Slice44.zip (258 entries, 0 forbidden), rebuilt by package_only.cmd after this line was filled in.
- Acceptance criteria §5 (4.4): dependency item met as "no dependency added" (DEC-2026-12-17-S44); every view shows source, tier, observed/inferred, fidelity, unknown share, calculation version and UNAVAILABLE/DEGRADED states: met; typecheck, lint, Vitest and build pass: met.

## 4. Files changed in slice 4.4
New: frontend/src/lib/orderflowTypes.ts; frontend/src/lib/orderflowApi.ts; frontend/src/components/orderflow/OrderFlowCommon.tsx, FootprintPanel.tsx, DeltaCvdPanel.tsx, VolumeProfilePanel.tsx, OrderFlowWorkbench.tsx; frontend/src/app/orderflow/page.tsx; frontend/src/__tests__/orderflow.test.tsx; docs/reviews/SPRINT4_SLICE44_INDEPENDENT_REVIEW.md.
Changed: frontend/src/components/AppShell.tsx (one navigation item); docs/governance/DECISION_REGISTER.md (DEC-2026-12-17-S44); docs/ARCHITECT_HANDOFF_REPORT.md; TASKS.md; README.md; for Zip.md.

## 5. Deferral register (owner of each item = Implementation Lead of the target slice)
All slice 4.3 deferrals (archived report below, §5) stand unchanged. New in 4.4:
| Item | Reason | Impact now | Target | Acceptance condition |
|---|---|---|---|---|
| Lightweight Charts (DEC-2026-12-17-S44) | No view needs pan/zoom yet | Static SVG/HTML charts | First interactive time-series view; no later than Sprint 5 planning | D-S5 review recorded, TradingView attribution added, owner unlocks package.json/lock |
| S44-12: 200-response check covers status and reasons only | Backend contract is pinned by golden tests | A malformed result would fail while rendering | Accepted (Principal Architect) | Revisit if the API gains other clients |
| S44-13: frontend tests read backend golden files | Keeps UI types pinned to real responses | Needs the full checkout | Accepted (Principal Architect) | Revisit if frontend CI runs on its own |

## 6. Next
Slices 4.1–4.4 are complete on synthetic data. Slice 4.5 (NSE adapter) stays blocked until provider licensing is verified (D-S1, NSE §7.4 question). Owner decided 2026-12-17: keep compute on read until 4.5 and decide persistence there on a licensed sample (DEC-2026-12-17-DS4L). Owner decisions pending: NSE licence questions, DC-3/DC-4 for order-log ingestion.
```

---

## Archive — Sprint 4 Slice 4.3 Facade and Read-only API Technically Accepted (superseded by the slice 4.4 report above)

```markdown
# AstraQuant — Sprint 4 Slice 4.3 Report (Facade and Read-only GET API, Compute on Read, Synthetic Only)
Date: 2026-12-17 (IST) | Phase: Sprint 4 | Status: SLICE 4.3 TECHNICALLY ACCEPTED (Principal Architect, DEC-2026-12-17-DEL); SLICE 4.4 NEXT; OWNER DECISION PENDING ON COMPUTE-ON-READ LATENCY (D-S4)
No migration, real data, new dependency, provider or broker code. Approved engines unchanged except a hash-neutral fast path in models._canon (legacy-equivalence test). main.py changed only as approved by the owner (DEC-2026-12-17-OARCH1).

## 1. Implemented
- backend/app/services/orderflow/facade.py: instrument, source and capability-profile gates (VERIFIED profile in force on every session date used, same tier; trade capability for exact results), display entitlement on the venue-local date; point-in-time exchange sessions with the tick in force (flat rules, CE/PE→OPT fallback, FUTIDX monthly determination from 2025-04-15) and contract lot size (existing resolver with expiry cycle and date); data-quality gaps known at as_of (spec §6.4); BBO → engine Quote in exact minor units; OHLCV bars from the database for coarse profiles; orchestration of footprint, delta, session/anchored CVD (holiday and no-trade days left out and reported, effective anchor reported), exact and coarse profiles, and session levels (POC, VA, HVN/LVN, initial balance, value-area migration with status and reasons).
- Ports with fail-closed defaults: ExactTradeStore → UNAVAILABLE CAPABILITY until slice 4.5 persists exact prices and lineage (nothing is built from Parquet); SourceDeclarations (quantity unit, OHLCV bar label) → none declared, so results are UNAVAILABLE QTY_UNIT_UNKNOWN / BAR_LABEL_UNKNOWN (these properties need a capability-profile column, i.e. a migration, not done under D-S4).
- backend/app/api/v1/orderflow.py: GET /api/v1/orderflow/footprint, /delta, /cvd, /api/v1/volume-profile, /api/v1/volume-profile/levels. Route class: 8 KiB query guard, sanitized 422 envelopes (no submitted values), generic 500, 5 MB response limit, no-store headers. UNAVAILABLE results are HTTP 200 with spec §9 reasons; request errors 422 (naive/future/out-of-range times, inverted ranges, limits 45 days / 31 sessions, plain-decimal parameters only).
- backend/app/main.py: registers the unchanged QuantNoStoreMiddleware for both new prefixes (owner decision). router.py: 2 includes.
- scripts/benchmarks/orderflow_compute_on_read.py: latency measurement.

## 2. Independent review (docs/reviews/SPRINT4_SLICE43_INDEPENDENT_REVIEW.md)
Round 1: security REJECTED (S43-SEC-01 BLOCKER: exponent parameters such as ratio=1e100000000 stalled the server), quant/QA CONDITIONAL (anchor on excluded days, gaps after as_of, test gaps). All fixed or recorded. Round 2 (Principal Architect): CONDITIONAL with R2-01 MAJOR (late-recorded gap rows hidden), R2-02 MAJOR (profile data faults as 422), R2-03, R2-04; fixed and verified by the Principal Architect: APPROVED. Accepted residuals: S43-SEC-08 (resource existence before entitlement; single-owner app without authentication), S43-SEC-09 (global 500 handler covers /quant only; route class catches everything), S43-QA-06 (source-wide gap rows of any dataset flag trades; conservative).

## 3. Tests and checks
- Container: pytest 1294 passed (1153 earlier + 141 slice 4.3), 1 existing warning; ruff check clean; mypy backend clean (79 files). 7 golden JSON files (OK, DEGRADED and UNAVAILABLE envelopes).
- Coverage (trace-based line measurement, no new dependency): services/orderflow and api/v1/orderflow.py 95.5 % (1220/1277 executable lines); facade 91.7 %, API 98.7 %.
- Latency (engine path, one session, synthetic, container): about 37 s per million trades; 2 million trades ≈ 74 s against the 2 s budget (SPRINT4_ARCHITECTURE §3). Budget missed: owner decision requested (D-S4).
- PC verification (scripts\verify_and_package.cmd): not run separately for 4.3 (the owner was using the PC); covered by the combined 4.1–4.4 run recorded in the slice 4.4 report above.
- Acceptance criteria §4 (4.3): GET only, 405 elsewhere, isolation test covers new routes: met. Sanitized envelopes: met. no-store on every response incl. 422/500/405/404/preflight: met. Query-size guard on new prefixes: met. Latency measured and reported, decision brought to the owner: met (decision pending). No migration 0013: met.

## 4. Files changed in slice 4.3
New: backend/app/services/orderflow/facade.py; backend/app/api/v1/orderflow.py; tests/test_sprint4_3_orderflow_api.py; tests/golden/sprint4_3/*.json (7); scripts/benchmarks/orderflow_compute_on_read.py; docs/reviews/SPRINT4_SLICE43_INDEPENDENT_REVIEW.md.
Changed: backend/app/main.py (owner-approved registration); backend/app/api/v1/router.py; backend/app/services/orderflow/models.py (_canon fast path); tests/test_sprint4_1_orderflow.py (engine-purity scan excludes facade.py); docs/governance/DECISION_REGISTER.md (DEC-2026-12-17-OARCH1); docs/ARCHITECT_HANDOFF_REPORT.md; TASKS.md; README.md; for Zip.md.

## 5. Deferral register (owner of each item = Implementation Lead of the target slice)
| Item | Reason | Impact now | Target | Acceptance condition |
|---|---|---|---|---|
| Compute-on-read latency (≈37 s per million trades vs 2 s for 2 million) | Pure-Python exact engines; persistence needs migration 0013 (D-S4) | None on synthetic data; real NSE sessions would be slow | Owner decision before 4.5 | Owner decides persistence or budget; measured again on a licensed sample |
| Parquet persistence of price_exact and the DC-2 lineage fields | Avoid changing approved storage code before real data exists | Default ExactTradeStore is UNAVAILABLE; nothing read from Parquet | 4.5 | Round-trip test keeps all 7 fields; a real ExactTradeStore replaces the default |
| Quantity unit and OHLCV bar label on the capability profile | Needs a schema column (migration) | Default declarations make lot/label-dependent results UNAVAILABLE | 4.5 (with the adapter, owner decision on the migration) | Verified profile records both; facade reads them; tests |
| OrderEvent.session_date set by the facade (re-deferred from 4.3) | Order-match is not wired: no exact L3 source; DC-3/DC-4 not approved | No order-log path exists | 4.5 | Facade sets it on every event; prior-day order → MISSING_ORDER test |
| L3 exact prices | Depends on DC-3/DC-4 (not approved) | None | 4.5 | L3 record carries an exact price with validator and test |
| TICK_MISMATCH (spec §4.2, S43-QA-12) | Needs contract-master snapshots of real contracts | Snapshot tick not compared | 4.5 | Reason code, comparison and test |
| TIME_NOT_MONOTONIC, TICK_CHANGED_INTRADAY, §8 integrity checks | Need a real source layout | Codes defined, not emitted | 4.5 | Adapter emits them; tests on fixture files |
| NO_AGGRESSOR_SOURCE reason (spec §9 extension) | Method NONE needs a reason (MS-15) | None | Next spec revision | Spec lists the code |
| Residual S43-SEC-08: existence of symbols/sources visible before entitlement | No authentication in this single-owner app | Low | Accepted (Principal Architect) | Revisit when authentication is introduced |
| Residual S43-SEC-09: global 500 handler covers /quant only | Further main.py change needs an owner decision | None today (route class catches all; tested) | Accepted (Principal Architect) | Revisit if routes are added outside OrderFlowRoute |
| Residual S43-QA-06: source-wide gap rows of any dataset flag trade bars | Conservative reading of spec §6.4 | Possible over-flagging | Accepted (Principal Architect) | Revisit with real data-quality streams in 4.5 |
Closed in 4.3: BBO→Quote, capability tier from the profile, NO_TRADES/NO_SESSION in CVD spans, OrderFlowUnavailable→UNAVAILABLE mapping, range validation, golden JSON, coverage decision (no pytest-cov; trace measurement 95.5 %).

## 6. Next
Slice 4.4: frontend panels (footprint, delta/CVD, volume profile) with capability, observed/inferred, fidelity, unknown share, calculation version and UNAVAILABLE/DEGRADED states. The Lightweight Charts dependency edits the protected frontend/package.json and lock file: owner unlock requested after the dependency, version and licence review. Owner decisions pending: D-S4 latency/persistence.
```

---

## Archive — Sprint 4 Slice 4.2 Volume Profile Technically Accepted (superseded by the slice 4.3 report above)

```markdown
# AstraQuant — Sprint 4 Slice 4.2 Report (Volume Profile, Synthetic Only)
Date: 2026-12-17 (IST) | Phase: Sprint 4 | Status: SLICE 4.2 TECHNICALLY ACCEPTED (Principal Architect, DEC-2026-12-17-DEL); SLICE 4.3 NEXT
No migration, API route, real data, new dependency, provider or broker code. Approved slices and protected engines unchanged (3B SHA-256 pin test passes).

## 1. Implemented
backend/app/services/orderflow/profile.py (spec §7): EXACT_TICK profile from trade prints and INFERRED_COARSE profile from OHLCV bars; point of control with the P4 tie rules; value area by two-level expansion; HVN/LVN on the pinned integer GAUSS_V1 kernel with exact rationals (plateaus, prominence, nearest-rank percentiles, THIN_PROFILE and MIXED_TICK); lcm floor-bin grid across tick changes; developing profiles with no lookahead; initial balance (SHORT_SESSION, developing); value-area migration and POC shift in paise; OHLCV → engine bar conversion (bar label, lots, exact prices). Every result carries status, reasons, capability tier (L1 or OHLCV), coverage, parameters including session reference data, a SHA-256 input hash and calculation version orderflow-profile-4.2.0.
Also: new reason codes in models.py; OrderFlowUnavailable(reason) for UNAVAILABLE causes found while converting inputs (QTY_UNIT_UNKNOWN, NO_LOT_SIZE, BAR_LABEL_UNKNOWN), used by normalize_trades too; input_hash takes the engine's calculation version.

## 2. Independent review (docs/reviews/SPRINT4_SLICE42_INDEPENDENT_REVIEW.md)
Round 1: CONDITIONAL. S42-01 MAJOR (later sessions leaked into developing profiles), S42-02 MAJOR (coarse tier labelled L1), S42-03..10 MINOR, S42-11..12 INFO. All fixed with tests. Round 2: all verified (300-seed no-lookahead probe); N1 MINOR (hash version) fixed afterwards. Decision: APPROVED.

## 3. Tests and checks
- Container: pytest 1153 passed (978 earlier + 117 slice 4.1 + 58 slice 4.2), 1 existing warning; ruff check clean; mypy backend clean (77 files).
- PC verification (scripts\verify_and_package.cmd): not run separately for 4.2 (the owner was using the PC); covered by the combined run recorded in the slice 4.3 report above.
- Acceptance criteria §3 (4.2): VA worked example and tie tests; HVN/LVN deterministic, thin profiles UNAVAILABLE; coarse allocation exact and labelled INFERRED_COARSE; developing profile no-lookahead property test: all met.

## 4. Files changed since baseline by-agents cb50f53 (slices 4.1 and 4.2)
New: backend/app/services/orderflow/{__init__,grid,models,classification,footprint,cvd,profile}.py; tests/test_sprint4_1_orderflow.py; tests/test_sprint4_2_volume_profile.py; docs/reviews/SPRINT4_SLICE41_INDEPENDENT_REVIEW.md; docs/reviews/SPRINT4_SLICE42_INDEPENDENT_REVIEW.md.
Changed: backend/app/domain/enums.py and market_data.py (owner-unlocked DC-1, DC-2, DC-5); docs/governance/DECISION_REGISTER.md (owner decisions DEC-2026-12-17-S41 and DEC-2026-12-17-DEL); docs/ADR/008 (status Accepted); docs/ARCHITECT_HANDOFF_REPORT.md; TASKS.md; README.md; for Zip.md.

## 5. Deferral register (owner of each item = Implementation Lead of the target slice)
| Item | Reason | Impact now | Target | Acceptance condition |
|---|---|---|---|---|
| Parquet persistence of price_exact and the DC-2 lineage fields | Avoid changing approved storage code before real data exists | Writer drops the 7 fields silently; no current path reads them back | 4.5 | Round-trip test keeps all 7 fields; until then the 4.3 facade does not build order-flow inputs from Parquet |
| L3 exact prices | Depends on DC-3/DC-4 (not approved) | None | 4.5 | L3 record carries an exact price with validator and test |
| BBOQuoteRecord → engine Quote | No quote source yet | None | 4.3 | Facade converts via exact minor units; test |
| OrderEvent.session_date set by the caller | Engine cannot infer the day from raw time | Undated events trusted to the trades' session | 4.3 | Facade sets it on every event; prior-day order → MISSING_ORDER test |
| capability_tier from the source profile (footprint/CVD fixed at L1) | Tier comes from the verified capability profile | Results always say L1 (coarse: OHLCV) | 4.3 | Facade sets the tier from the profile; test per tier |
| NO_TRADES / NO_SESSION inside a CVD span → UNAVAILABLE | Spec §9 fail-closed | Illiquid days break spans | 4.3 | Facade passes only trading sessions and reports per-date UNAVAILABLE; test |
| OrderFlowUnavailable mapped to UNAVAILABLE results, not 422 | Engine raises; the API decides the response | None until the API exists | 4.3 | API test per reason |
| Range validation (inverted range, as_of before range) | Engine returns NO_SESSION | None until the API exists | 4.3 | 422 at the API; test |
| Golden JSON outputs (footprint, CVD, profile) | Output schema fixed by the 4.3 API contract | None | 4.3 | Golden files compared in tests |
| Coverage measurement | pytest-cov would be a new dependency | Not measured | 4.3 | Decided in the 4.3 dependency review; if added, ≥95 % on orderflow |
| NO_AGGRESSOR_SOURCE reason (spec §9 extension) | Method NONE needs a reason (MS-15) | None | Next spec revision | Spec lists the code |
| TIME_NOT_MONOTONIC, TICK_CHANGED_INTRADAY, §8 integrity checks | Need a real source layout | Codes defined, not emitted | 4.5 | Adapter emits them; tests on fixture files |

## 6. Next
Slice 4.3: facade loading sessions, ticks and lot sizes point-in-time; capability and entitlement gates; persistence decision review (D-S4: compute on read, no migration 0013); read-only GET API with sanitized errors, no-store headers and the query-size guard; latency measured on a synthetic large session.
```

---

## Archive — Sprint 4 Slice 4.1 Technically Accepted (Standing Delegation; superseded by the slice 4.2 report above)

```markdown
# AstraQuant — Sprint 4 Slice 4.1 Close-out Report
Date: 2026-12-17 (IST) | Phase: Sprint 4 | Status: SLICE 4.1 TECHNICALLY ACCEPTED (Principal Architect, under DEC-2026-12-17-DEL); SLICE 4.2 STARTED
No migration, API route, real data, new dependency, provider or broker code. Approved slices and protected engines unchanged.

## 0. Input
Owner message 2026-12-17 13:13 IST "Standing Engineering Delegation & Autonomous Sprint Execution Policy": routine engineering acceptance delegated to the agents; automatic progression through the approved roadmap; owner approval only at the listed boundaries. Recorded as DEC-2026-12-17-DEL in docs/governance/DECISION_REGISTER.md.

## 1. Close-out review (docs/reviews/SPRINT4_SLICE41_INDEPENDENT_REVIEW.md, rounds 3–4)
- Round 3 (Principal Architect): S41-12..14 re-reviewed and confirmed. New: S41-15 MAJOR (a span with a cut-short earlier session gave a wrong CVD with status OK), S41-16..19 MINOR (anchor past session end, excluded sessions affecting status, duplicate order-event keys, CVD provenance fields), S41-20..21 records. Decision CONDITIONAL; C1 and C2 blocked progression.
- Corrections made; round 4 (QA) verified S41-15..18 and found S41-22 MAJOR (CVD method shares above 1 under an anchor), S41-23 MINOR, S41-24 MINOR. S41-22 and S41-24 fixed and verified by a second QA pass (200 randomized spans); S41-23 accepted as fail-closed.
- Parquet exact-price deferral: no hidden impact on 4.1 (nothing reads Parquet into the order-flow engines; normalize_trades fails closed on records without an offset). Impact on later slices recorded below.
- Principal Architect decision: APPROVED (technical acceptance). Slice 4.2 may begin.

## 2. Tests and checks
- Container: pytest 1095 passed (978 earlier + 117 slice 4.1), 1 existing warning; ruff check clean; mypy backend clean (76 files).
- PC verification: not run separately for the 4.1 close-out (the owner was using the PC); covered by the combined run recorded in the slice 4.2 report above.

## 3. Acceptance criteria (SPRINT4_ACCEPTANCE_CRITERIA.md, items applying to 4.1)
All met: full suite, pin and isolation tests, ruff, mypy; no unapproved file changed; no broker code; no real data; spec reviewed before code; INFERRED_ORDER_MATCH never OBSERVED; every §3.2 UNKNOWN reason tested; §5.4 worked example; reconciliation property (seeded loops, not Hypothesis); bars aligned to sessions with no 09:15 constant; CVD reset, anchoring and gap propagation; status, reasons, provenance and hash.

## 4. Deferral register (owner of each item = Implementation Lead of the target slice)
| Item | Reason | Impact now | Target | Acceptance condition |
|---|---|---|---|---|
| Parquet persistence of price_exact and the DC-2 lineage fields | Avoid changing the approved storage code before real data exists | Writer drops the 7 fields silently; no 4.1 path reads them back | 4.5 | Round-trip test keeps all 7 fields; until then the 4.3 facade must not build order-flow inputs from Parquet |
| L3 exact prices (DC-5 for L3 records) | L3 layout depends on DC-3/DC-4, not approved | None (no L3 data or engine use) | 4.5 | L3 record carries exact price with an agreement validator and test |
| BBOQuoteRecord → engine Quote conversion | No quote source exists yet | None (engines take Quote directly) | 4.3 | Facade converts via exact minor units with a test |
| OrderEvent.session_date set by the caller | Engine cannot infer a day from raw time | Undated events are trusted to belong to the trades' session | 4.3 | Facade sets session_date on every event; test that a prior-day order yields MISSING_ORDER |
| capability_tier fixed at "L1" | Tier comes from the data source's capability profile | Results always say L1 | 4.3 | Facade sets the tier from the verified capability profile; test per tier |
| NO_TRADES or NO_SESSION session inside a span makes the CVD UNAVAILABLE (S41-07, S41-23) | Spec §9 fail-closed | Illiquid days break spans | 4.3 | Facade passes only trading sessions to a span and reports per-date UNAVAILABLE; test |
| NO_AGGRESSOR_SOURCE reason (extension of spec §9) | Needed so method NONE always has a reason (MS-15) | None | Next spec revision | Spec lists the code |
| TIME_NOT_MONOTONIC, TICK_CHANGED_INTRADAY, source-integrity checks (§8) | Need a real source layout | Codes defined, never emitted | 4.5 | Adapter emits them with tests on fixture files |
| Golden JSON outputs | Output schema is fixed only by the 4.3 API contract | None | 4.3 | Golden files for footprint and CVD responses, compared in tests |
| Coverage measurement | pytest-cov is not a dependency (new dependency) | Coverage not measured | 4.3 | Decide with the 4.3 dependency review; if added, ≥95 % line coverage on orderflow |

## 5. Next
Slice 4.2: volume profile (EXACT_TICK and INFERRED_COARSE; POC, value area, HVN/LVN, initial balance) per spec §7, on synthetic fixtures.
```

---

## Archive — Sprint 4 Slice 4.1: Order-Flow Engines on Synthetic Data (superseded by the close-out report above)

```markdown
# AstraQuant — Sprint 4 Slice 4.1 Report (Order-Flow Engines, Synthetic Only)
Date: 2026-12-17 (IST) | Phase: Sprint 4, slice 4.1 | Status: STOPPED — SLICE 4.1 DELIVERED; AWAITING OWNER REVIEW
Authorized by: DEC-2026-12-17-S41 (owner, 2026-12-17). No DB migration, API route, real data, new dependency, provider or broker code. Approved slices and protected engine files (quant.py, analytics.py, risk.py) not touched.

## 0. Input and baseline
Owner decision 2026-12-17 10:45 IST: "Approve all, start 4.1" (GOV-1 approved, branch protection confirmed, math spec rev 3, P1–P9, ADR-008, DC-1, DC-2, DC-5, slice 4.1 authorized). Baseline: by-agents cb50f53.

## 1. Decisions recorded
docs/governance/DECISION_REGISTER.md: GOV-1 → Decided; new entry DEC-2026-12-17-S41; current gate = slice 4.1 only. docs/ADR/008: Accepted. Not decided: DC-3, DC-4, slices 4.2–4.5, NSE purchase.

## 2. Domain changes (owner unlock for DC-1, DC-2 and DC-5 only; all additive)
- enums.py: AggressorInferenceMethod.INFERRED_ORDER_MATCH and NONE.
- market_data.py: TickTradeRecord optional price_exact, buy_order_id, sell_order_id, unknown_reason (spec §9 codes only), raw_exchange_time, source_stream_id, record_offset; validators: exact price agrees with price; INFERRED_ORDER_MATCH is always inferred (never OBSERVED); NONE means UNKNOWN and not inferred; unknown_reason only with UNKNOWN. BBOQuoteRecord optional bid_px_exact and ask_px_exact.
- Existing producers and records are unchanged (all earlier tests pass).

## 3. Engines (new package backend/app/services/orderflow/, pure functions, calculation_version orderflow-4.1.0)
- grid.py: exact paise via Decimal(repr(float(p))), level and off-tick rounding half-even, 6-dp half-even ratios.
- models.py: SessionSpec (caller-supplied reference data; DB loading is the 4.3 facade's job), OrderFlowTrade, OrderEvent (optional session_date), Quote, statuses and reason codes, normalize_trades (fails closed on unknown quantity unit, missing lot size or incomplete stable key), canonical SHA-256 input hash.
- classification.py: OBSERVED (only with a verified native flag) > INFERRED_ORDER_MATCH (trigger-event rule, ADR-008) > quote rule / Lee-Ready > tick rule; no fall-through; reason precedence AUCTION > SEQUENCE_UNCERTAIN > MISSING_ORDER > SPREAD_ORDER > STOP_ORDER; STOP_ORDERS_UNDETECTABLE for layouts without a stop flag; PRICE_MISMATCH informational; point-in-time order and quote use.
- footprint.py: bars aligned to the session start (no hard-coded 09:15), empty and partial bars, diagonal imbalances by cross-multiplication, stacked imbalances, HIGH_UNKNOWN_SHARE, GAP, OFF_TICK, PRICE_NOT_EXACT, method shares, coverage, parameters (incl. classification parameters) and input hash.
- cvd.py: bar delta and ratio, session CVD with cumulative unknown, anchored CVD (anchor rounded up to the bar grid; earlier-session anchor without span rejected), span with SESSION_BOUNDARY, CVD_AFTER_GAP, divergence flag (statistical, null on unusable look-back).

## 4. Tests and checks
- New tests/test_sprint4_1_orderflow.py: 110 tests (worked example, all classification reasons, quote table, tick rule, exact prices incl. numpy, UNAVAILABLE cases, CVD rules, seeded reconciliation and permutation-invariance loops, whole-tick shift invariance, domain validators, static guards: no 09:15 constant, no I/O or broker imports, no float price arithmetic).
- Container (Linux): pytest 1088 passed (978 earlier + 110 new), 1 existing warning; ruff check clean; mypy backend clean (76 files); new files ruff-formatted only.
- PC verification (scripts\verify_and_package.cmd): run 2026-12-17 12:25:40–12:30:47 IST, all 23 steps exit 0. pytest 1088 passed, 1 warning (existing httpx deprecation), 146.25 s. ruff check: All checks passed. mypy backend: no issues in 76 files. npm typecheck and lint: pass. Vitest: 19 passed. next build: 9/9 pages. Alembic head and fresh-DB upgrade/downgrade/re-apply checks: exit 0. Zip built by the script: AstraQuant_Sprint4_Slice41.zip, 233 entries, 0 forbidden (rebuilt by package_only.cmd after this report was updated).

## 5. Independent review
docs/reviews/SPRINT4_SLICE41_INDEPENDENT_REVIEW.md. Round 1: CONDITIONAL APPROVAL, S41-01 MAJOR (session CVD start) and S41-02..S41-11 MINOR/INFO. Round 2 verification: all round-1 items verified or accepted residual; S41-12..S41-14 MINOR, fixed afterwards (not re-reviewed by a third round).

## 6. Known limitations and deferrals (please note)
- DC-5 is partly implemented: exact prices are carried on the canonical records and in the engines, but the Parquet store does not yet persist price_exact or the lineage fields (deferred to 4.5, to avoid touching approved storage code). L3 exact prices and BBO-to-Quote conversion also 4.5.
- An OrderEvent without session_date is trusted to belong to the trades' session; the 4.3 facade must set it.
- capability_tier is fixed at "L1" until the 4.3 facade sets it from the data source.
- A session with no trades is UNAVAILABLE (spec §9), so a span containing one is UNAVAILABLE.
- NO_AGGRESSOR_SOURCE is an extension of the spec §9 per-trade list (pairs with method NONE).
- TIME_NOT_MONOTONIC, TICK_CHANGED_INTRADAY and source-integrity checks belong to the 4.5 adapter; golden JSON outputs and a coverage measurement are not done (pytest-cov is not a dependency).
- Reviews ran in the same session as the implementation (KNOWN_RISKS G-1).

## 7. Owner decisions requested
1. Approve slice 4.1 (or request corrections).
2. Accept the deferrals in §6 (notably DC-5 Parquet persistence to 4.5).
3. Authorize slice 4.2 (volume profile: POC, value area, HVN/LVN, coarse profile) when ready.

## 8. Requested Next Step
STOP. Slice 4.1 delivered. Waiting for the owner's review; slice 4.2 not started.
```

---

## Archive — PC Verification after the .claude Install, and Independent Review of the Sprint 4 Math Spec (Documentation Only; superseded by the slice 4.1 report above)

```markdown
# AstraQuant — PC Verification and Sprint 4 Math Spec Review Report
Date: 2026-12-17 (IST) | Phase: Sprint 3B closed; Sprint 4 not authorized | Status: STOPPED — WAITING FOR OWNER DECISIONS
No product code, schema, migration, route, dependency, provider, approved document or approved quantitative engine was changed. Sprint 4 implementation has not begun. No broker execution.

## 0. Input and baseline
Owner message 2026-12-17 00:12 IST: INSTALL.cmd has been run; continue, verify, then proceed step by step.
Baseline: by-agents cb50f53 (owner commits 239b74d and cb50f53 added the audit, reviews, Sprint 4 documents and the agent files). .claude/ present with the 7 agents and settings.json.

## 1. PC verification (scripts\verify_and_package.cmd, run 2026-12-17 00:15:08–00:20:14 IST)
All 23 steps exit 0. pytest 978 passed, 1 warning (671 product + 307 governance), 152.58 s. ruff check: All checks passed. mypy backend: no issues in 70 files. npm typecheck, lint: pass. Vitest: 19 passed. next build: 9/9 pages. Alembic head and fresh-DB upgrade/downgrade/re-apply checks: exit 0. Zip built by the script: AstraQuant_Audit_Governance_Review_Sprint4_Prep.zip, 222 entries, 0 forbidden.
This also covers the non-interactive part of the PA-05 smoke test (agent and settings tests pass on the PC). Not done: a live Claude Code session exercising the hook and /agents.

## 2. Independent review of SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md (D-S3)
Three rounds by read-only reviewer subagents (quant-reviewer and market-data-reviewer roles; same session as the implementer, so not fully independent, KNOWN_RISKS G-1):
- Round 1 (docs/reviews/SPRINT4_MATH_SPEC_INDEPENDENT_REVIEW_R1.md): worked examples confirmed; MS-01..MS-05 MAJOR (aggressor entry at trade time treated as missing; stop orders silently wrong; float prices lose a paise; gcd grid breaks imbalances; FUTIDX tick by intraday level instead of the monthly determination), MS-06..MS-14 MODERATE, MS-15..MS-16 MINOR.
- Revision 2 fixed them (trigger-event classification rule, exact price boundary and DC-5, tick-in-force imbalances and lcm profile grid, monthly FUTIDX determination, integer Gaussian kernel, full HVN/LVN algorithm, OHLCV bar label, quote decision table, empty bars, stable key and canonical hash, L1 tier declaration, gap and integrity rules, sessions/IB/anchors, contract-specific lot size).
- Round 2 (…_R2.md): 11 verified, 5 partial; MS-17, MS-18 MODERATE and MS-19..MS-28 MINOR. Revision 3 fixed them (GAUSS_V1 table printed, prominence with empty walks, reason precedence, stop-order flag restored).
- Round 3 diff check (…_R3.md): all round-2 items verified; MS-29..MS-31 MINOR fixed afterwards (LVN example value 41.3721, stop flag for all layouts without a stop indicator, coarse high floor snapping); these three were not re-checked by the reviewer.
- Recommendation: CONDITIONAL APPROVAL as the basis for slices 4.1–4.2. No blocking spec items remain for 4.1.
Also updated to match: docs/ADR/008 (Proposed), SPRINT4_ARCHITECTURE.md (DC-1 adds NONE; DC-2 lineage fields; new DC-5 exact prices).

## 3. Owner decisions requested
1. Approve GOV-1 (Principal Architect: CONDITIONAL APPROVAL; conditions: branch protection confirmed, clean-checkout verification adopted, PA-23 accepted, G-2 read).
2. Confirm remote branch protection on main, development, Claude-version, by-agents.
3. Approve the math spec revision 3 and decide P1–P9.
4. Approve domain changes DC-1 (INFERRED_ORDER_MATCH, NONE), DC-2 (lineage fields), DC-5 (exact prices) for slice 4.1; DC-3, DC-4 later with 4.5. backend/app/domain/ is protected and needs an owner unlock.
5. Decide ADR-008.
6. Authorize Sprint 4 slice 4.1 (synthetic data only, no persistence, no API).
7. Send the NSE licence questions (SPRINT4_PROVIDER_EVALUATION.md §6) before any purchase.

## 4. Requested Next Step
STOP. Waiting for the owner's decisions. Sprint 4 implementation has not started.
```

---

## Archive — Repository Audit, Governance Review and Sprint 4 Preparation (Documentation and Governance Only; superseded by the report above)

```markdown
# AstraQuant — Audit, Governance Review and Sprint 4 Preparation Report
Date: 2026-12-16 | Phase: Sprint 3B closed; Sprint 4 not authorized | Status: STOPPED — WAITING FOR OWNER DECISIONS (GOV-1, OD-1–OD-13)
No product code, schema, migration, route, dependency, provider, approved document or approved quantitative engine was changed. Sprint 4 implementation has not begun. No broker execution was implemented. The product vision keeps broker-connected trading as a future, separately authorized capability.

## 0. Input and baseline
Owner message 2026-12-16 17:09 UTC: audit and reconcile; establish governance; Principal Architect independent review; prepare Sprint 4 architecture, data requirements, mathematical specification, test strategy, provider evaluation and acceptance criteria; report assumptions, conflicts, missing requirements and decisions.
Baseline: by-agents 7eac5ec (governance framework committed by the owner). .claude/ not installed on the PC; core.hooksPath not set.

## 1. Repository audit
docs/REPOSITORY_AUDIT_AND_RECONCILIATION_2026-12-16.md: checks run, status-line inventory (C6, not edited), conflicts C1–C6 re-checked plus new C-NEW-1 (NSE policy §7.4 "virtual trading or simulation"), C-NEW-2 (ORDERFLOW_SPECIFICATION §3.1 OBSERVED vs D-S2), C-NEW-3 (no sequence numbers in NSE files), C-NEW-4/5; gaps; assumptions A-1–A-6; owner decisions OD-1–OD-13.

## 2. Governance: Principal Architect independent review
Four read-only rounds (docs/governance/reviews/): initial review PA-01–PA-08; round 1 PA-09–PA-12; round 2 PA-13–PA-18; round 3 PA-19–PA-22; round 4 verified PA-19–PA-22 and raised PA-23 (MINOR).
Corrections this round: nested pyproject.toml protected (PA-19); pre-push uses git ls-remote for new branches and GIT_NO_REPLACE_OBJECTS=1 (PA-20); function bodies, coproc and env -iS scanned (PA-21); KNOWN_RISKS G-2 reworded, write channels named, G-11/G-12 reordered (PA-22); value-taking wrapper options and `time -p` unwrapped (PA-23, fixed after round 4 and NOT re-verified by the Principal Architect).
Recommendation: CONDITIONAL APPROVAL (conditions in GOV-1_CORRECTIONS_AND_VERIFICATION.md). GOV-1 register entry updated with the review status; still PROPOSED.
Agent files: wording updated (reviewer restrictions described as best-effort, not a sandbox; reviewers use `uv run --frozen`; frontend reviewer npm commands exact). Remote tools still cannot write .claude/, so the updated files replace the copies in the install bundle D:\Trading\AstraQuant_claude_install\agents\ (run INSTALL.cmd once; it overwrites agent files and leaves an existing settings.json alone).

## 3. Sprint 4 preparation (all PROPOSED / DRAFT)
docs/SPRINT4_ARCHITECTURE.md, SPRINT4_DATA_REQUIREMENTS.md, SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md (draft for independent review, D-S3; clarifications P1–P8 listed, baseline not edited), SPRINT4_TEST_STRATEGY.md, SPRINT4_PROVIDER_EVALUATION.md (NSE FAO v1.19 layout; pricing INR 12,50,000/year single site; licence questions UNVERIFIED), SPRINT4_ACCEPTANCE_CRITERIA.md; docs/ADR/008-aggressor-classification-from-order-match.md (Proposed).

## 4. Tests and checks performed (build container, Linux)
- tests/test_governance_guards.py: 307 passed.
- Full backend suite: 978 passed (671 existing + 307 governance), 1 warning (existing starlette TestClient deprecation).
- uv run ruff check . : All checks passed. ruff format --check on governance files only: clean. uv run mypy backend: no issues in 70 files; mypy scripts/governance: no issues in 6 files.
- NOT run: scripts\verify_and_package.cmd on the PC (the .claude install is still pending, so the governance agent/settings tests would fail there); frontend checks (no frontend change); live Claude Code hook.

## 5. Owner decisions requested
OD-1 approve GOV-1 under the PA conditions; OD-2 confirm remote branch protection; OD-3 keep C1 wording until a future execution ADR; OD-4 run INSTALL.cmd, activate hooks, PA-05 smoke test; OD-5 tag the approved baseline; OD-6 correct stale status lines; OD-7 approve the Sprint 4 documents after independent math-spec review; OD-8 domain changes DC-1–DC-4; OD-9 ADR-008; OD-10 send NSE licence questions and request a sample; OD-11 middleware approach for new API prefixes; OD-12 accept PA-23 or order a fifth round; OD-13 authorize slice 4.1 only after OD-1, OD-7, OD-8.

## 6. Requested Next Step
STOP. Waiting for the owner's decisions. Sprint 4 implementation has not started.
```

---

## Archive — Multi-Agent Engineering Governance Setup (GOV-1; No Product Code; superseded by the audit and Sprint 4 preparation report above)

```markdown
# AstraQuant — Multi-Agent Engineering Governance Setup Report
Date: 2026-12-16 | Phase: Sprint 3B closed; Sprint 4 not authorized | Status: STOPPED — WAITING FOR HUMAN OWNER APPROVAL (GOV-1)
No product code, schema, migration, route, dependency, provider, ADR file or approved quantitative engine was changed. Sprint 4 has not begun. Everything below is a proposal until the owner approves GOV-1.

## 0. Input and baseline
Owner message "AstraQuant — Multi-Agent Engineering Governance Setup" (2026-12-16).
Baseline inspected from .git: HEAD = by-agents a6a3bbeadbbb0c71927d932b954a402737729810 (decision closure); approved 3B.5 code fa5982dd93a6c129cf707188d2d79a514ca6e9b4 (Claude-version); main a794cd46ee0b5672d4f5e877508976a11e5f8ddd; branch development; no tags; no git hooks installed; no CLAUDE.md. Existing commits and branches untouched (no git command was run on the PC).
Claude Code: 2.1.348 in the build container (frontmatter and hook formats checked against the current Claude Code documentation). The version installed on the PC was not checked.

## 1. Files created
Delivery note: the remote file tools are not allowed to write inside a `.claude` folder, so the 7 agent files and .claude/settings.json were delivered to D:\Trading\AstraQuant_claude_install\ with INSTALL.cmd (copies only; never overwrites an existing settings.json). They are also in the zip at their final paths. Until the owner runs INSTALL.cmd, the agents and the Claude Code hook are not active in the repository.
Agents (.claude/agents/, frontmatter fields only name, description, tools, model: inherit, color):
- principal-architect.md, implementation-lead.md, quant-reviewer.md, market-data-reviewer.md, security-reviewer.md, qa-reviewer.md, frontend-reviewer.md
Claude Code settings: .claude/settings.json (PreToolUse hook on Edit|Write|MultiEdit|NotebookEdit|Bash; deny Read/Edit of ./.env)
Governance docs (docs/governance/): AGENT_GOVERNANCE.md, REVIEW_CHECKLIST.md, SPRINT_ACCEPTANCE_TEMPLATE.md, DECISION_REGISTER.md (moved from docs/DECISION_REGISTER.md, which is now a pointer; GOV-1 entry added as PROPOSED), KNOWN_RISKS.md
Guards (scripts/governance/): protected_paths.txt, guard_lib.py, claude_pre_tool_guard.py, git_pre_commit.py, git_commit_msg.py, git_pre_push.py, check_review_evidence.py
Git hooks (.githooks/): pre-commit, commit-msg, pre-push (sh wrappers calling the Python scripts); .gitattributes keeps them LF
Root: CLAUDE.md (imports AGENTS.md and AGENT_GOVERNANCE.md)
Tests: tests/test_governance_guards.py (128 tests)
Updated: TASKS.md, README.md, for Zip.md (zip name and required entries), this report.

## 2. Agent roles and tool restrictions
| Agent | Role | Tools | Can edit? |
| principal-architect | Pre-implementation and final independent review; APPROVE / REJECT / CONDITIONAL APPROVAL recommendation; separates verified from reported evidence; never approves on passing tests alone | Read, Grep, Glob, Bash | No |
| implementation-lead | Scoped plan, implementation inside authorized scope, fixes, handoff; never claims architect approval; stops at gates | all (inherited), subject to the hook | Yes, outside protected paths |
| quant-reviewer | Formulas, conventions, numerical stability, point-in-time causality, provenance | Read, Grep, Glob, Bash | No |
| market-data-reviewer | Capability tiers, OBSERVED/INFERRED/UNKNOWN, licensing; never accepts unsupported data claims | Read, Grep, Glob, Bash | No |
| security-reviewer | Secrets, error exposure, input limits, read-only routes, virtual-only isolation, dependencies | Read, Grep, Glob, Bash | No |
| qa-reviewer | Runs permitted tests and checks, coverage and edge cases; does not modify code | Read, Grep, Glob, Bash | No |
| frontend-reviewer | UI honesty of UNAVAILABLE/DEGRADED, types vs. contracts, accessibility | Read, Grep, Glob, Bash | No |
Reviewer Bash is limited by the hook to a read-only allowlist (git inspection, pytest, ruff check, ruff format --check, mypy, read-only alembic, npm run typecheck/lint/test, file viewing); redirection and command substitution are refused.

## 3. Hooks
- Claude Code PreToolUse (scripts/governance/claude_pre_tool_guard.py): blocks writes by reviewer agents; blocks edits to protected paths by any agent; blocks force push, reset --hard, rebase/filter-branch, commit --amend, tag delete/move, branch -D, git clean -f, --no-verify, changing core.hooksPath, ASTRAQUANT_OWNER_OVERRIDE, rm -rf, alembic downgrade/stamp and whole-repo ruff format; blocks write-like Bash naming a protected path (heuristic). Exit 2 with a reason; malformed input fails closed.
- git pre-commit: protected paths (owner override ASTRAQUANT_OWNER_OVERRIDE=1, set by the owner only), .env files, secret patterns in added lines, ruff check on staged .py, ruff format --check on new .py only, mypy backend when backend .py is staged.
- git commit-msg: Conventional Commits subject ≤ 100 chars; approval claims must name the owner.
- git pre-push: approved-engine SHA pins, virtual-only isolation tests, governance tests.
No hook deletes files, modifies files, or executes commands taken from its input.

## 4. Tests and checks performed (build container, Linux, Claude Code 2.1.348)
- tests/test_governance_guards.py: 128 passed.
- Full backend suite: 799 passed (671 existing + 128 new), 1 warning (existing starlette TestClient deprecation).
- uv run ruff check . : All checks passed. ruff format --check on the new Python files only: 7 files already formatted. uv run mypy backend: no issues in 70 files; mypy on scripts/governance + new test: no issues in 7 files.
- claude plugin validate .claude/agents: "Validation passed".
- Hook command exactly as written in .claude/settings.json, fed sample hook JSON: reviewer Write → exit 2; Edit of backend/app/domain/quant.py → exit 2; git push --force → exit 2; Edit of docs/NEW.md → exit 0.
- Real git in a temporary copy with core.hooksPath=.githooks: commit touching backend/app/domain/risk.py refused by pre-commit; subject "bad message" refused by commit-msg; "docs: add notes" committed; pre-push targets: 142 passed.
- NOT done: a live Claude Code session using the agents (the container's Claude Code is not signed in; headless runs also ignore project hooks until the folder is trusted). Agent discovery was checked by the validator and frontmatter tests, not by a live /agents listing.
- PC verification (scripts\verify_and_package.cmd): see section 6.

## 5. Known limitations
See docs/governance/KNOWN_RISKS.md (G-1 to G-9): subagent reviewers are not fully independent of the calling session; Bash protected-write detection is heuristic (git pre-commit is the second layer); the Claude Code hook fails open if uv cannot start; git hooks are inactive until the owner runs `git config core.hooksPath .githooks` and humans can bypass them with --no-verify; project hooks need the folder to be trusted; the PC's Claude Code version was not checked; dependency manifests are protected, so D-S5 work needs an owner unlock; no baseline tags exist.

## 6. PC verification
NOT RUN in this round. tests/test_governance_guards.py checks the files under .claude/, which are not in the repository until the owner runs INSTALL.cmd; running scripts\verify_and_package.cmd before that would fail those tests (and the zip's required-entry check) for a reason that is not a defect. The zip D:\Trading\AstraQuant_Governance_Setup.zip was therefore built in the container from AstraQuant_Decision_Closure.zip plus the new and changed files, not by package_only. Next step after install: run scripts\verify_and_package.cmd and record the results here. All results in section 4 come from the build container, not the PC.

## 7. How to invoke
- `/agents` in Claude Code inside D:\Trading\AstraQuant lists them.
- As a subagent: "Use the security-reviewer agent to review the last commit" or @agent-security-reviewer.
- As its own session (recommended for independent review): `claude --agent principal-architect`.
- Acceptance reports: copy docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md, then `uv run --no-project python scripts/governance/check_review_evidence.py <report.md>`.

## 8. Owner actions requested
0. Double-click D:\Trading\AstraQuant_claude_install\INSTALL.cmd to put the agents and settings into D:\Trading\AstraQuant\.claude (or copy them by hand).
1. Review and approve or reject GOV-1 (docs/governance/DECISION_REGISTER.md).
2. Commit the new files (they are protected, so commit them before activating the hooks, or with ASTRAQUANT_OWNER_OVERRIDE=1 afterwards).
3. Activate the git hooks: `git config core.hooksPath .githooks`.
4. Open Claude Code in the repo and trust the folder, so the project hook runs.
5. Optional: tag the baseline, e.g. `git tag -a sprint-3b5-approved fa5982dd -m "Sprint 3B.5 approved (D1)"`.
6. Authorize Sprint 4 separately when ready (governance step 1).

## 9. Requested Next Step
STOP. Waiting for the human owner's decision on GOV-1. Sprint 4 implementation has not started.
```

---

## Archive — Owner Decision Closure (D1–D5, D-S1–D-S6; Documentation Only; superseded by the governance setup report above)

```markdown
# AstraQuant — Owner Decision Closure Report
Date: 2026-12-16 | Phase: Sprint 3B closed; Sprint 4 slicing accepted, not authorized | Status: STOPPED — WAITING FOR THE MULTI-AGENT GOVERNANCE SETUP
No code, test, schema, migration, route, dependency, provider or approved quantitative engine was changed. ADR-003 was not edited. Sprint 4 has not begun.

## 0. Input
Owner message "AstraQuant — Owner Decision Resolution" (2026-12-16) resolving D1–D5 (docs/PRODUCT_VISION_RECONCILIATION.md) and D-S1–D-S6 (docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md).

## 1. Decisions recorded (docs/DECISION_REGISTER.md, new)
- D1 Slice 3B.5 APPROVED including R13, R14, R15. Evidence unchanged: verify run 2026-12-16 13:52:47–13:58:05 IST, 23/23 steps exit 0, pytest 671 passed, ruff/mypy clean, Vitest 19 passed, build 9/9, Alembic head 20261215_0012. R15 approval is the owner's decision; no separate independent re-review of R15 is recorded, and none is claimed.
- D2 ADR-003 ACCEPTED as binding for the current phase; no broker order execution in current sprints; any future execution subsystem needs its own ADR (isolation, credentials, security, risk controls, testing, production approval). ADR-003 file not changed.
- D3 Canonical navigation DEFERRED; MASTER_ARCHITECTURE.md §5.3 is the implementation authority; only views required by authorized scope.
- D4 ORDERFLOW_SPECIFICATION.md CONDITIONALLY ACCEPTED as Sprint 4 baseline; to be clarified by SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md before engines; conventions not silently changed.
- D5 Product vision APPROVED for storage as docs/PRODUCT_VISION.md, marked non-authoritative.
- D-S1 Evaluate NSE Historical Order & Trade Data first; no purchase, live adapter, ingestion or commercial use before full licence verification; synthetic fixtures allowed for tests.
- D-S2 Order-match-derived aggressor side: own classification method, labelled INFERRED, never OBSERVED; limitations (modifications, auctions, missing events, sequence gaps) to be documented. Working method name INFERRED_ORDER_MATCH; enum unchanged until slice 4.1 is authorized.
- D-S3 Mathematical specification completed and independently reviewed before engines.
- D-S4 Compute on read; no migration 0013 in the initial slices.
- D-S5 Lightweight Charts approved for slice 4.4 subject to dependency, version and licence review.
- D-S6 Slicing 4.1–4.5 accepted.

## 2. Documentation updated consistently
- Sprint 3B.5 status → approved (D1): TASKS.md (phase, gate, Sprint 3B summary, gate items), docs/IMPLEMENTATION_ROADMAP.md (status; stale Sprint 2 heading corrected to Approved; Sprint 3 heading; Sprint 4 accepted slicing and binding constraints), docs/SPRINT3B_ARCHITECT_REVIEW.md (status note, §13/§14 headings, new §15 owner approval with evidence), README.md, docs/SPRINT3B_IMPLEMENTATION_PLAN.md, docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md, docs/SPRINT3B_API_CONTRACTS.md, docs/SPRINT3B_TEST_STRATEGY.md, docs/FRONTEND_ARCHITECTURE.md (also D3 rule), docs/REQUIREMENTS_TRACEABILITY_REPORT.md.
- D2/D3/D5 note under the authority notice of docs/MASTER_ARCHITECTURE.md (no architectural content changed).
- D4/D-S2 status line of docs/ORDERFLOW_SPECIFICATION.md (no mathematical content changed).
- New docs/PRODUCT_VISION.md (D5): owner blueprint text with Markdown headings, non-authoritative banner.
- docs/PRODUCT_VISION_RECONCILIATION.md §6 and docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md §7: decision outcomes; status lines updated.
- TASKS.md Sprint 4 backlog rewritten as slices 4.1–4.5 with their constraints (all unchecked).
- for Zip.md: zip AstraQuant_Decision_Closure.zip; required entries docs/DECISION_REGISTER.md and docs/PRODUCT_VISION.md added.

## 3. Still open (not decided)
Reconciliation items C2, C4, C5 (NSE session constants in the approved volatility module, recorded as multi-asset debt), remaining stale headers (DATA_ENTITLEMENTS_AND_COMPLIANCE.md, ADR-003/006/007 "Proposed"), gaps G2–G13.

## 4. Verification
- Only Markdown files changed. No test, ruff, mypy or frontend check was re-run this round; the last full run (above) remains the evidence of record.
- The ZIP was built in the same way as the previous round: from the verified R15 package (176 entries, 0 forbidden), replacing every changed document and adding the new ones; each replaced or added entry is byte-identical to the repository copy. scripts\package_only.cmd was not run.

## 5. Requested Next Step
Owner sets up the multi-agent governance framework, then issues a formal Sprint 4 authorization (slice 4.1 starts with SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md). STOP.
```

---

## Archive — Product Vision Reconciliation & Sprint 4 Readiness Report (decisions resolved 2026-12-16, see the decision closure report above)

```markdown
# AstraQuant — Product Vision Reconciliation & Sprint 4 Readiness Report
Date: 2026-12-16 | Phase: between Sprint 3B.5 and Sprint 4 | Status: STOPPED — AWAITING OWNER DECISIONS AND SPRINT 4 AUTHORIZATION
No code, schema, migration, route, dependency or approved specification was changed. Sprint 4 has not begun.

## 0. Input
Owner's "AstraQuant Master Project Vision & Technical Blueprint" (2026-12-16), §25 immediate task: verify the approved 3B.5 baseline, reconcile the blueprint with the repository, identify missing architecture documentation, prepare Sprint 4 architecture and data readiness, do not implement.

## 1. Baseline verification (Sprint 3B.5)
- Device listing of D:\Trading\AstraQuant (excluding caches, .venv, node_modules, logs, data): no source or document modified after the R15 handoff-report commit (13:59 IST).
- Last full run, scripts\verify_and_package.cmd 2026-12-16 13:52:47–13:58:05 IST: 23/23 steps exit 0; pytest 671 passed; ruff clean; mypy clean (70 files); npm typecheck/lint pass; Vitest 19 passed; build 9/9; Alembic head 20261215_0012 with fresh-DB upgrade/downgrade/upgrade and 3 psql CHECK probes PASS; engine SHA-256 pins pass.
- Not re-run this round: the full verification script, because only Markdown files changed since that run. scripts\package_only.cmd was not run either: the architect ZIP D:\Trading\AstraQuant_Sprint4_Readiness.zip was built from the verified R15 package (176 entries, 0 forbidden) by replacing TASKS.md, for Zip.md and this report and adding the two new documents (178 entries; every replaced or added entry byte-identical to the repository copy).
- Status discrepancy D1: blueprint header calls 3B.5 the "current approved milestone"; repository still records 3B.5 (with R15) as awaiting review. Status lines left unchanged pending explicit confirmation.

## 2. Reconciliation (docs/PRODUCT_VISION_RECONCILIATION.md)
- Matches: fail-closed UNAVAILABLE/DEGRADED, four data tiers (OHLCV/L1/L2/L3 = blueprint Tiers 0–3), observed vs inferred aggressor with UNKNOWN preserved, data quality and sequence-gap invalidation, effective-dated NSE reference data, approved quant capabilities, tech stack and deferrals, Sprint 0–9 roadmap order.
- Conflicts: C1 long-term live broker execution vs ADR-003 / AGENTS.md / MASTER_ARCHITECTURE "never" wording (no change now; future separate ADR; ADR-003 still "Proposed"); C2 ATR/ADX vs "no conventional indicators"; C3 20 vs 19 terminal views; C4 session_id not stored on OHLCV; C5 NSE session constants in the approved volatility module and in the order-flow spec (not changed; Sprint 4 to use exchange_sessions); C6 stale statuses (MASTER_ARCHITECTURE, ORDERFLOW_SPECIFICATION and DATA_ENTITLEMENTS still Draft; ADR-006/007 Proposed; roadmap Sprint 2 line).
- Gaps G1–G13: no in-repo vision document, decision-output taxonomy (LONG/SHORT/WAIT/NO TRADE), strategy definition schema, independent risk gate, backtesting spec, regime engine (no sprint assigned), virtual trading spec, multi-asset adapters, layer-to-module map, security/environment separation, monitoring/audit, multi-agent review framework, broker execution architecture (prohibited until authorized).
- Decisions D1–D5 listed.

## 3. Sprint 4 readiness (docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md)
- Ready: TickTradeRecord with aggressor provenance; BBO/L2/L3 records; Parquet tick_trades + DuckDB with capability checks; FeatureCapability gates FOOTPRINT, DELTA_CVD, TICK_EXACT_VOLUME_PROFILE, COARSE_VOLUME_PROFILE; entitlement gates; QA and gap invalidation; tick/lot/session history; synthetic L1/L2/L3 fixtures.
- Missing: services/orderflow, order-flow API routes, footprint_bars/cvd_series/volume_profiles tables (planned DDL only), lightweight-charts package.
- Data: no real source registered; all data synthetic. Candidate paths A–E. Path A (NSE Data & Analytics Historical Order & Trade Data, FAO; spec v1.19: orders + trades with buy/sell order numbers, ~15 µs jiffy timestamps, quantities in lots, trim daily / full after 30–90 days) is the only identified path for genuine historical footprint/CVD, subject to licence verification. Retail broker WebSocket full mode (5-level depth, last traded quantity) is not documented as every trade and cannot give a genuine footprint.
- Proposed architecture (services/orderflow modules, integer-tick binning, exchange_sessions boundaries, read-only GET routes with the 3B.5 guards) and slicing 4.1–4.5; decisions D-S1–D-S6; documentation to write (order-flow mathematical spec, plan, test strategy, API contracts, ADR-008 aggressor from order match, ADR-009 if Path A).

## 4. Files changed
- New: docs/PRODUCT_VISION_RECONCILIATION.md, docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md
- Updated: TASKS.md (two documentation items and a decision gate), this report (R15 report archived), for Zip.md (zip AstraQuant_Sprint4_Readiness.zip; two new required entries)

## 5. Requested Next Step
Owner/architect decisions D1–D5 and D-S1–D-S6, then a formal Sprint 4 authorization. STOP: Sprint 4 not started.
```

---

## Archive — Sprint 3B Slice 3B.5 Correction R15 Report (reconciliation round followed; approval status pending D1)

```markdown
# AstraQuant — Sprint 3B Slice 3B.5 Correction Report (R15)
Date: 2026-12-16 | Phase: Sprint 3B, Slice 3B.5 correction R15 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.1–3B.4: APPROVED and CLOSED — engine modules unchanged (SHA-256 pins pass). R13–R14: accepted as implemented, pending final review — behaviour and tests unchanged.
Not implemented (not authorized): Sprint 4, route-method changes, migrations, engine changes, new dependencies.

## 0. Input
R15 — quant GET responses (positions, risk estimates, valuation assumptions, research results) carried no server-side cache-prevention headers; only the frontend used cache: "no-store".

## 1. Defect reproduced before fixing
With the new tests and the fix removed (middleware unregistered, 500 header removed), 11 of 14 new tests fail: no Cache-Control / Pragma on 200, engine-status 200, request-validation 422, QuantRequestError 422, CapabilityError 422, R13 FUTURE_DATED_INPUT, R14 QUERY_TOO_LARGE (with and without Origin), /quant 404, CORS preflight and the generic 500. The 3 passing ones are the constant check and the two non-quant assertions.

## 2. Correction (backend/app/main.py only)
- `QUANT_NO_STORE_HEADERS = {"Cache-Control": "no-store, private", "Pragma": "no-cache"}`.
- `QuantNoStoreMiddleware` (pure ASGI, no dependency): for HTTP requests whose path starts with /api/v1/quant it wraps `send` and sets both headers on the `http.response.start` message, replacing any cache header set further in (never duplicated).
- Registered last, so it is the outermost user middleware: order is QuantNoStore → CORS → QuantQueryLimit → router. It therefore covers route responses, every exception-handler response (RequestValidationError, QuantRequestError incl. R13 FUTURE_DATED_INPUT, CapabilityError, ValueError), the early R14 QUERY_TOO_LARGE response, /quant 404s and CORS preflights.
- Starlette sends the generic `Exception` handler's 500 from ServerErrorMiddleware, which sits outside all user middleware, so the /quant branch of that handler passes `headers=QUANT_NO_STORE_HEADERS` itself. Body unchanged (fixed INTERNAL_ERROR, no internals).
- Non-quant routes: no header added (health route and a non-quant 404 asserted without Cache-Control / Pragma). Route methods, CORS settings, R13/R14 logic unchanged.

## 3. Files changed
- backend/app/main.py (constant, middleware, registration, 500 headers)
- tests/test_sprint3b5_r15_cache_headers.py (new, 14 tests)
- Docs: SPRINT3B_API_CONTRACTS.md (§4.2 cache prevention), SPRINT3B_ARCHITECT_REVIEW.md (status note, §13 heading, new §14), SPRINT3B_TEST_STRATEGY.md (§7.4), TASKS.md, this report (R13–R14 report archived), for Zip.md (zip AstraQuant_Sprint3B_Slice5_R15.zip; new test file required).
- Unchanged: backend/app/api/v1/quant.py, every services/quant engine, domain modules, facade.py, frontend, migrations (head 20261215_0012), tests/test_sprint3b5_r13_r14.py and all earlier tests.

## 4. Tests added (tests/test_sprint3b5_r15_cache_headers.py; server clock fixed at 2025-05-21 12:00 UTC)
Each asserts exactly one `Cache-Control: no-store, private` and one `Pragma: no-cache`:
1. successful price-and-greeks 200; 2. monte-carlo/simulate 200 carrying engine status INVALID_INPUT; 3. request-validation 422 (non-numeric strike); 4. QuantRequestError 422 (naive timestamp); 5. CapabilityError 422 (FBIL_ON_MIBOR_LATEST_PUBLISHED without entitlement, status UNAVAILABLE); 6. R13 FUTURE_DATED_INPUT 422; 7. R14 QUERY_TOO_LARGE 422; 8. R14 422 with Origin (CORS allow-origin also present); 9. unknown /quant path 404; 10. unexpected error 500 (value_option patched to raise; no internal text leaked); 11. CORS preflight OPTIONS on a /quant path (allow-origin also present).
Plus: header constant check; /api/v1/health 200 and a non-quant 404 have neither header (unchanged). No test skipped.
Container run: 671 passed (657 + 14); ruff check . clean; mypy backend clean (70 files).

## 5. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-16 13:52:47–13:58:05 IST, all 23 steps exit code 0.
- docker compose up -d -> exit 0; docker compose ps -> astraquant_timescaledb Up 15 hours (healthy), 0.0.0.0:5433->5432
- uv sync -> Resolved 58 packages, Checked 56 packages (no changes)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (Docker-assigned 127.0.0.1:64575, removed afterwards; dev DB untouched): upgrade head from empty -> 20261215_0012 (head) -> downgrade 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 671 passed, 1 warning in 150.51s (0:02:30) (657 previous + 14 R15; warning is the pre-existing StarletteDeprecationWarning). Approved-module SHA-256 pins pass; R13–R14 tests unchanged and passing.
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 70 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0
- npm test -> Test Files 2 passed (2); Tests 19 passed (19) (frontend unchanged in this round)
- npm run build -> Compiled successfully; 9/9 static pages; /quant 10.7 kB
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice5_R15.zip, TOTAL_ENTRIES 176, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)
- Not run: `ruff format --check` on the whole repo (not part of the script; main.py and the new test file were checked individually: already formatted). No other check skipped.

## 6. Requested Next Step
Independent architect review of Slice 3B.5 after R13–R15. STOP: Sprint 4 not authorized.
```

---

## Archive — Sprint 3B Slice 3B.5 Corrections R13–R14 Report (accepted as implemented, pending final review; R15 requested)

```markdown
# AstraQuant — Sprint 3B Slice 3B.5 Correction Report (R13–R14)
Date: 2026-12-16 | Phase: Sprint 3B, Slice 3B.5 corrections R13–R14 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.1–3B.4: APPROVED and CLOSED — engine modules unchanged (SHA-256 pins pass). Rest of Slice 3B.5 unchanged.
Not implemented (not authorized): Sprint 4, POST/PUT/PATCH/DELETE routes, forward-reference / chain-analytics / IV-surface engines, broker or virtual execution, ML / agents, migrations.

## 0. Input
R13 — standalone pricing/rate/Monte Carlo routes did not reject valuation timestamps later than server time.
R14 — no backend query-string size guard on /api/v1/quant.

## 1. Defect reproduced before fixing
- R13: with the new tests and the guard disabled (bar loader only), 14 of 28 new tests fail: future pricing_ts_utc / as_of_utc returned 200 on rates/resolve, price-and-greeks, implied-volatility and monte-carlo/simulate (future, +1 µs boundary, +05:30 offset cases), a pricing time at a later rate publication was accepted, and engines ran on future timestamps.
- R14: nothing limited the query string; a 200-leg option_leg list reached parsing and the leg parser.

## 2. Corrections
R13 (backend/app/api/v1/quant.py):
- `_utc_now()` — server UTC clock, module-level so tests inject a fixed instant.
- `_point_in_time(name, ts)` — aware required (naive → 422 INVALID_INPUT "must be timezone-aware"), normalized to UTC, rejected when later than `_utc_now()` (422 FUTURE_DATED_INPUT; equality allowed). Returns (ts_utc, now).
- Applied to rates/resolve, options/price-and-greeks, options/implied-volatility (pricing_ts_utc), monte-carlo/simulate (as_of_utc), and the bar loader `_load` (as_of_utc; same rule as before, now shared). Runs before any rate lookup or engine call.
- Consequences: rate publications used are ≤ pricing_ts_utc ≤ now; IV quotes ≤ pricing_ts_utc (unchanged); Monte Carlo inputs observed after as_of keep the approved engine's INVALID_INPUT status. expiry_ts_utc is a contract term and may be in the future.
R14 (backend/app/main.py):
- `MAX_QUANT_QUERY_BYTES = 8192`; `QuantQueryLimitMiddleware` (pure ASGI) measures the raw, percent-encoded query string of /api/v1/quant requests before routing or parsing; larger → 422 {"error":"QUERY_TOO_LARGE","message","status":"INVALID_INPUT","details":{"query_bytes","max_query_bytes"}}. No truncation or partial parsing; no data load or computation runs.
- Registered inside CORSMiddleware, so the 422 carries CORS headers; CORS methods unchanged (GET/HEAD/OPTIONS); non-quant routes untouched. No new dependency.

## 3. Files changed
- backend/app/api/v1/quant.py (`_utc_now`, `_point_in_time`, 5 call sites), backend/app/main.py (middleware + registration)
- tests/test_sprint3b5_r13_r14.py (new, 28 tests)
- Docs: SPRINT3B_API_CONTRACTS.md (§4.2 query limit, §4.4 point-in-time rule), SPRINT3B_ARCHITECT_REVIEW.md (status note corrected, §13), SPRINT3B_TEST_STRATEGY.md (§7.3), SPRINT3B_IMPLEMENTATION_PLAN.md and SPRINT3B_MATHEMATICAL_SPECIFICATION.md (stale status lines corrected), TASKS.md, this report (3B.5 report archived), for Zip.md (zip AstraQuant_Sprint3B_Slice5_R13_R14.zip; new test file required).
- Unchanged: every services/quant engine, domain modules, facade.py, frontend, migrations (head 20261215_0012), tests/test_sprint3b5_quant_api.py and all earlier tests.

## 4. Tests added (tests/test_sprint3b5_r13_r14.py; server clock fixed at 2025-05-21 12:00 UTC)
For each of rates/resolve, price-and-greeks, implied-volatility (pricing_ts_utc) and monte-carlo/simulate (as_of_utc): future (+1 day) → FUTURE_DATED_INPUT; exact boundary (= now → 200; now + 1 µs → FUTURE_DATED_INPUT); historical (now − 2 days) → 200; naive → INVALID_INPUT; +05:30 offset of the same instant → 200, +1 s → FUTURE_DATED_INPUT.
Plus: a rate published 30 min after now is not used (resolved yield 6.5, publication ≤ now) and a pricing time at that publication is rejected; an MC sigma observed after as_of → engine INVALID_INPUT; engines (value_option, simulate_gbm) not called on rejection.
R14: query of exactly 8192 bytes passes the guard (200); 8193 bytes → QUERY_TOO_LARGE with sizes; 200 repeated option_leg values rejected whole with loader / leg parser / VaR / simulation spies never called; CORS allow-origin header present on the 422; /api/v1/health with a 16 KiB query → 200 (unchanged).
Container run: 657 passed (629 + 28); ruff check . clean; mypy backend clean (70 files).

## 5. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-16 13:27:21–13:35:41 IST, all 23 steps exit code 0.
- docker compose up -d -> exit 0; docker compose ps -> astraquant_timescaledb Up 14 hours (healthy), 0.0.0.0:5433->5432
- uv sync -> Resolved 58 packages, Checked 56 packages (no changes)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (Docker-assigned 127.0.0.1:49682, removed afterwards; dev DB untouched): upgrade head from empty -> 20261215_0012 (head) -> downgrade 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 657 passed, 1 warning in 260.88s (0:04:20) (629 previous + 28 R13–R14; warning is the pre-existing StarletteDeprecationWarning). Approved-module SHA-256 pins pass; earlier 3B.5 tests unchanged and passing.
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 70 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0
- npm test -> Test Files 2 passed (2); Tests 19 passed (19) (frontend unchanged in this round)
- npm run build -> Compiled successfully; 9/9 static pages; /quant 10.7 kB
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice5_R13_R14.zip, TOTAL_ENTRIES 175, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)
- Not run: `ruff format --check` on the whole repo (not part of the script; new/changed Python files were formatted individually). No other check skipped.

## 6. Requested Next Step
Independent architect review of Slice 3B.5 after R13–R14. STOP: Sprint 4 not authorized.
```

---

## Archive — Sprint 3B Slice 3B.5 Implementation Report (reviewed: corrections R13–R14 requested)

```markdown
# AstraQuant — Sprint 3B Slice 3B.5 Implementation Report
Date: 2026-12-16 | Phase: Sprint 3B, Slice 3B.5 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.1–3B.4: APPROVED and CLOSED — engine modules and their tests unchanged (SHA-256 pins pass).
Not implemented (not authorized): Sprint 4, broker / OMS / execution, virtual trading engine, ML / agents, new data providers, migrations.

## 0. Input
"Sprint 3B.5 Implementation Authorization": expose the approved Slice 3B services through versioned, read-only FastAPI endpoints and integrate them into the Next.js terminal, without changing any approved calculation.
Decision (user, decision card, 2026-12-16): GET only, keeping the Sprint 1 read-only route invariant (the planning doc proposed POST).

## 1. Changed-file inventory
New backend:
- backend/app/api/v1/quant.py: 8 GET routes, frozen Pydantic v2 views (extra="forbid"), resource limits, P/Q and provenance rules.
- backend/app/services/quant/facade.py: point-in-time entitled bar windows (BarWindow), rate resolution with no default (resolve_rate), rolling historical backtest orchestration. No new mathematics.
- tests/test_sprint3b5_quant_api.py: 66 tests.
Modified backend (additive):
- backend/app/core/exceptions.py: QuantRequestError (422, status INVALID_INPUT).
- backend/app/main.py: /quant handlers (QuantRequestError → 422; sanitized RequestValidationError → 422; engine ValueError/ValidationError → 422; generic 500 without internals). Non-/quant routes keep FastAPI defaults.
- backend/app/api/v1/router.py: registers the quant router.
New frontend:
- frontend/src/app/quant/page.tsx; frontend/src/lib/quantTypes.ts; frontend/src/components/quant/QuantWorkbench.tsx, QuantCommon.tsx, QuantRateInputs.tsx, QuantPricingPanel.tsx, QuantVolatilityPanel.tsx, QuantStatisticsPanel.tsx, QuantMonteCarloPanel.tsx, QuantRiskPanel.tsx; frontend/src/__tests__/quant.test.tsx (12 tests).
Modified frontend: frontend/src/lib/api.ts (QuantApiError, buildQuantQuery, fetchQuant + 8 typed fetchers; existing fetchers unchanged); frontend/src/components/AppShell.tsx (nav link "Quant Analytics").
Docs: SPRINT3B_API_CONTRACTS.md (§4 implemented contracts, §4.3 deviations), FRONTEND_ARCHITECTURE.md (§3), SPRINT3B_MATHEMATICAL_SPECIFICATION.md (§9 integration contract only), SPRINT3B_TEST_STRATEGY.md (§7), SPRINT3B_ARCHITECT_REVIEW.md (§12), REQUIREMENTS_TRACEABILITY_REPORT.md (3B.5 table), IMPLEMENTATION_ROADMAP.md, TASKS.md, README.md, this report, for Zip.md (zip AstraQuant_Sprint3B_Slice5.zip + 16 new required entries).
Unchanged: every services/quant engine module (pricing, greeks, iv_solver, valuation, rates, volatility, statistics, monte_carlo, risk_metrics), domain/quant.py, domain/analytics.py, domain/risk.py, all earlier tests, migrations (head 20261215_0012).

## 2. Endpoint inventory (GET /api/v1/quant/...; full contracts in SPRINT3B_API_CONTRACTS.md §4)
| Route | Engine | Key inputs | Response |
| rates/resolve | RateSelectionService.select | rate_policy, pricing_ts_utc, contract_days, explicit_* (USER_EXPLICIT_CONSTANT only) | status, warnings, rate_provenance |
| options/price-and-greeks | valuation.value_option | model, contract_type, underlying, strike, pricing/expiry ts, volatility, rate_policy, dividend_yield (BSM) | contract_days, greek_conventions, valuation |
| options/implied-volatility | iv_solver.implied_volatility | as above + quote_ts_utc (≤ pricing), price_source, bid/ask or ltp or market_price, max_quote_age_seconds | quote age / stale flag, result |
| volatility/historical | close_to_close_volatility, parkinson_volatility | canonical_symbol, source_id, as_of_utc, timeframe, lookback_bars | data window, close_to_close, parkinson |
| statistics/series | describe_returns, autocorrelation, stationarity_tests, hurst_exponent (DFA, RS), variance_ratio | data window, bootstrap samples, seed, q | data, caveat DESCRIPTIVE_FEATURE_NOT_SIGNAL, 6 results |
| monte-carlo/simulate | simulate_gbm (+ risk_neutral_european_value for Q) | measure, kind, s0/sigma with observed ts + source, horizon, as_of, seed, paths, steps; P: drift + source; Q: rate_policy | measure, measure_note, summary (no paths), rate_provenance, valuation |
| risk/var-es | historical_var_es / parametric_var_es / simulate_gbm(P) + monte_carlo_var_es | data window, method, confidence 0.95/0.99, horizon_calendar_hours, underlying_quantity, option_leg (≤ 10) + IV provenance + rate_policy, MC inputs | data, conventions, result, simulation, option_rates |
| risk/backtest | historical_var_es per forecast + backtest_var | data window, confidence, horizon, quantity, estimation_window ≤ 1000, max_forecasts ≤ 500 | data, forecast counts/statuses, conventions, result |
Errors: engine statuses returned verbatim with HTTP 200; 422 INVALID_INPUT envelope for bad/unsupported requests (validation errors sanitized to loc/msg/type); 422 CapabilityError envelope (status UNAVAILABLE) for missing instrument, source, entitlement, data, rate; fixed 500 body for /quant.
Limits: lookback 5000; legs 10; n_paths × n_steps ≤ 10,000,000 (plus engine MAX_PATHS/MAX_STEPS); repricings ≤ 500,000; backtest forecasts ≤ 500, window ≤ 1000; Hurst bootstrap ≤ 1000.
Deferred: options/chain-analytics and volatility/iv-surface (need a forward-reference engine: futures matching or put-call parity; not approved); intraday realized volatility; MJD / bootstrap Monte Carlo (never approved engines).

## 3. Frontend inventory
/quant page (nav "Quant Analytics"): shared data context (instrument, source id, as-of, timeframe) and five panels: Pricing, Greeks & IV; Historical Volatility; Return Statistics & Hurst; Monte Carlo (GBM) Scenarios; VaR/ES & Backtesting.
- Strict TypeScript, no `any`; response types in quantTypes.ts mirror the OpenAPI schemas (a backend test fails if a field is missing).
- Nothing is fetched on load; no input holds market data; each panel has idle (empty), loading, success, rejected (INVALID_INPUT with issues), unavailable (UNAVAILABLE, "no value is substituted") and server-error states; engine statuses (VALID / DEGRADED / INSUFFICIENT_SAMPLE / …) shown as badges with warnings and disclosures; null shown as "not computed". A newer request supersedes an older one (no stale results).
- Provenance: provider, SYNTHETIC badge, observed point-in-time bars, entitlement permitted use, as-of, first/last bar, quality-flagged bars, source reference, calculation and facade versions; rate provenance card.
- P vs Q badges ("P-MEASURE · REAL-WORLD · RISK SCENARIOS" / "Q-MEASURE · RISK-NEUTRAL · VALUATION ONLY") and "SIMULATED SCENARIOS · NOT A FORECAST" banner.
- VaR/ES: confidence, calendar horizon and horizon method, scenarios and tail count, CI, ES SE, loss-positive conventions.
- No charting or other dependency added.

## 4. Test results (actual outputs; PC run in §8)
- Backend: tests/test_sprint3b5_quant_api.py 66 tests — route inventory and whole-surface read-only check via OpenAPI; 405 on POST/PUT/PATCH/DELETE; regression (API JSON == direct engine call) for price/Greeks, historical vol, Hurst DFA/RS + variance ratio, P simulation, historical VaR/ES; rates (published, before any publication → RATE_BENCHMARK_UNAVAILABLE, 60 days later → RATE_BENCHMARK_STALE, unlicensed FBIL → UNAVAILABLE, sentinel explicit reference → 422); validation (negative, zero, NaN, inf, bad enums, missing rate_policy, BSM without dividend yield); point-in-time (as-of between bars, future as-of, future quote, stale quote); entitlement missing, no data, zero close (DATA_QUALITY_REJECTED), unknown instrument/source, OPTION underlying; status preservation (INSUFFICIENT_SAMPLE, expired, INVALID_INPUT MC); P/Q refusals; limits; backtest prior-data rule; generic 500 without secrets; frontend contract sync.
- Frontend: quant.test.tsx 12 tests (client GET/query/422 mapping/no body leak; no fetch on load; disabled until inputs; explicit inputs sent; DEGRADED, INSUFFICIENT_SAMPLE, unavailable, rejected; provenance/freshness; P/Q labelling; VaR conventions). Fixtures are controlled test objects.
- Container run (Linux): pytest 629 passed; ruff check . clean; mypy backend clean (70 files); tsc, eslint, vitest 19 passed, next build OK.

## 5. Security / compliance review
- Read-only: all 8 routes GET; whole API surface checked GET/HEAD/OPTIONS with no execution fragments; CORS unchanged (GET/HEAD/OPTIONS).
- No broker, OMS, order, credential, account or execution code; no virtual trading engine; no ML/agents; no new provider or network call; no new dependency (backend or frontend).
- No internal exception text, DSN or configuration returned (/quant 500 is a fixed body; validation errors drop raw input and context).
- Compute bounded by the limits in §2; Monte Carlo paths are never returned (store_paths=False).

## 6. Provenance / licensing review
- Stored bars are computed on only with an APPROVED provider entitlement that permits display (existing require_source_display_entitlement); otherwise 422 UNAVAILABLE.
- Point-in-time: aware timestamps only; bars ts ≤ as_of in SQL and re-checked; as_of ≤ server time; quotes ≤ pricing time; rates published ≤ pricing time.
- No substitution: no default rate, benchmark, volatility, drift or price; missing → 422 or engine status; bad bars are rejected, not dropped or repaired.
- Every response carries provenance (data window, entitlement use, source references, rate provenance, calculation versions). FBIL remains license-gated; no real RBI/FBIL data ingested.

## 7. Approved slices unchanged
No file under services/quant other than the new facade.py, and none of domain/quant.py, analytics.py, risk.py, changed (LF-normalized comparison with the device copies before commit). The SHA-256 pin test in tests/test_sprint3b4_monte_carlo_risk.py passes; all 563 earlier tests pass unchanged.

## 8. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-16 12:44:51–12:53:20 IST, every step exit code 0.
- docker compose up -d -> exit 0; docker compose ps -> astraquant_timescaledb Up 13 hours (healthy), 0.0.0.0:5433->5432
- uv sync -> Resolved 58 packages, Checked 56 packages (no changes)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (Docker-assigned 127.0.0.1:49902, removed afterwards; dev DB untouched): current (none) -> upgrade head -> 20261215_0012 (head) -> downgrade 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 629 passed, 1 warning in 247.68s (0:04:07) (563 previous + 66 new; warning is the pre-existing StarletteDeprecationWarning). Approved-module SHA-256 pins pass.
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 70 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0 (no warnings)
- npm test -> Test Files 2 passed (2); Tests 19 passed (19) (7 existing + 12 new)
- npm run build -> Compiled successfully; 9/9 static pages; /quant 10.7 kB (114 kB first load)
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice5.zip, TOTAL_ENTRIES 174, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written: 174 entries, 0 forbidden)
- Not run: nothing skipped. `ruff format --check` is not part of the project's verification script and was not run on the whole repo (new Python files were formatted individually).

## 9. Observations for review (documented, not changed)
- O1: tests/test_virtual_only_isolation.py::test_fastapi_exposes_zero_execution_routes is vacuous under the locked FastAPI 0.165.2 (app.routes no longer lists APIRoute objects, so it checks nothing). 3B.5 adds a non-vacuous OpenAPI-based whole-surface check; fixing the Sprint 1 test needs authorization.
- O2: RateSelectionService accepts a blank or sentinel explicit_reference for USER_EXPLICIT_CONSTANT. The API rejects it; the engine is unchanged.
- Facade decisions for review: no published rate → RATE_BENCHMARK_UNAVAILABLE (the service would report ENTITLEMENT_REQUIRED first); more than one source for a benchmark → RATE_SOURCE_AMBIGUOUS.

## 10. Limitations and deferred work
- chain-analytics, iv-surface (forward reference), intraday realized vol, MJD/bootstrap MC: deferred.
- Inputs are query parameters (GET); option legs use a compact "CE|PE,strike,expiry,qty,iv" string.
- The terminal has no instrument/source pickers (ids are typed); no charts (tables only).
- Synthetic seed data in the dev DB is too short for most analytics (INSUFFICIENT_SAMPLE is expected until real, entitled history is loaded).
- No authentication layer exists in the project yet (same as earlier read-only routes); none added.

## 11. Requested Next Step
Independent architect review of Slice 3B.5. STOP: Sprint 4 not authorized.
```

---

## Archive — Sprint 3B Slice 3B.4 Correction R12 Report (APPROVED and CLOSED)

```markdown
# AstraQuant — Sprint 3B Slice 3B.4 Correction Report (R12)
Date: 2026-12-16 | Phase: Sprint 3B, Slice 3B.4 correction R12 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.1–3B.3: APPROVED and CLOSED — byte-identical (SHA-256 pins pass). Rest of Slice 3B.4 unchanged.
Not implemented (not authorized): Slice 3B.5, API routes, frontend, migrations, broker execution, ML / agents.

## 0. Input
R12 — monte_carlo.rate_problem() did not validate (1) timezone awareness of RateProvenance.publication_ts_utc, (2) blank or sentinel RateProvenance.source_reference.

## 1. Defect reproduced on the delivered 3B.4 code before fixing
- Q simulate_gbm() with a naive publication_ts_utc -> uncaught TypeError: can't compare offset-naive and offset-aware datetimes.
- Q simulate_gbm() with source_reference="UNKNOWN" -> VALID.
- The new R12 test file on the old code: 15 failed, 13 passed (5 invalid cases x 3 paths).

## 2. Correction (backend/app/services/quant/monte_carlo.py, rate_problem() only)
Order of checks (as_of_utc is already required aware by every caller):
1. rate_cc finite (unchanged).
2. publication_ts_utc not None -> must be a timezone-aware datetime BEFORE any comparison, else INVALID_INPUT "rate.publication_ts_utc must be timezone-aware (got naive or non-datetime ...)".
3. publication_ts_utc > as_of_utc -> INVALID_INPUT "FUTURE_DATED_INPUT: rate published at ... after as_of_utc=..." (unchanged rule); equality permitted.
4. source_reference not a string, blank, whitespace-only or sentinel (UNKNOWN, N/A, NONE; case/whitespace-insensitive) via the existing domain.quant.is_blank_or_sentinel -> INVALID_INPUT "rate.source_reference must be a real source reference (got ...)".
rate_problem() is shared by Q simulate_gbm() and the option validation of historical_var_es() and monte_carlo_var_es() (reason prefixed "option <position_id>: "), so all three paths are covered. No exception escapes. Valid outputs and inputs_sha256 unchanged (pinned).

## 3. Files changed
- backend/app/services/quant/monte_carlo.py (rate_problem() + docstring)
- tests/test_sprint3b4_r12_rate_provenance.py (new, 28 tests)
- docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md (§7.1 bullet, new §7.2, status), docs/SPRINT3B_TEST_STRATEGY.md (§6, status), docs/SPRINT3B_ARCHITECT_REVIEW.md (§11), docs/ARCHITECT_HANDOFF_REPORT.md (this report; 3B.4 report archived), TASKS.md, README.md and docs/SPRINT3B_IMPLEMENTATION_PLAN.md (status lines), for Zip.md (zip AstraQuant_Sprint3B_Slice4_R12.zip; new test file required).
- Unchanged: risk_metrics.py, domain/risk.py, tests/test_sprint3b4_monte_carlo_risk.py (110 tests), every 3B.1–3B.3 module and test, migrations, API, frontend.

## 4. Tests added (each case through Q simulate_gbm(), historical VaR/ES with an option, Monte Carlo VaR/ES with an option)
Naive publication -> INVALID_INPUT; aware future publication (as_of + 1 s) -> INVALID_INPUT; publication exactly at as_of -> VALID; historical publication -> VALID; empty source -> INVALID_INPUT; whitespace-only source -> INVALID_INPUT; sentinel sources "UNKNOWN" and " n/a " -> INVALID_INPUT; valid non-sentinel source -> VALID. Plus a regression pin: Q simulation hash 47c97c7c…3bca and mean 24857.102544865968; historical hash 83586777…e6e6, VaR 15534.504994721634, ES 19341.440975810357; MC hash 7090dc54…678a, VaR 16495.34534309325, ES 21442.031779712364 — all equal to the pre-R12 code.

## 5. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-16 10:51–10:55 IST, every step exit code 0.
- docker compose up -d -> exit 0; docker compose ps -> astraquant_timescaledb Up (healthy), 0.0.0.0:5433->5432
- uv sync -> Checked 56 packages (no changes)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (astraquant_migration_test, Docker-assigned 127.0.0.1:54360, removed afterwards; dev DB untouched): current (none) -> upgrade head base→0001…0011→0012 -> current 20261215_0012 (head) -> downgrade to 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 563 passed, 1 warning in 66.74s (0:01:06) (535 previous + 28 R12; warning is the pre-existing StarletteDeprecationWarning). Approved-module SHA-256 pins pass.
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 68 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> 1 file, 7 tests passed; npm run build -> 8/8 static pages (frontend unchanged; run as part of the full script)
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice4_R12.zip, TOTAL_ENTRIES 160, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)
- Not run: nothing skipped. `ruff format --check` is not part of the project's verification script and was not run.

## 6. Requested Next Step
Independent architect review of Slice 3B.4 after R12. STOP: Slice 3B.5 not authorized.
```

---

## Archive — Sprint 3B Slice 3B.4 Implementation Report (reviewed: correction R12 requested)

<details>
<summary>2026-12-15 — Slice 3B.4 Implementation Report</summary>

```markdown
# AstraQuant — Sprint 3B Slice 3B.4 Implementation Report
Date: 2026-12-15 | Phase: Sprint 3B, Slice 3B.4 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.1, 3B.2, 3B.3 (R11 baseline): APPROVED and CLOSED — code byte-identical (SHA-256 pinned by test).
Not implemented (not authorized): Slice 3B.5 (API routes, frontend), broker integration / execution, ML / agentic research. No new migration (head 20261215_0012).

## 0. Input
Formal authorization of Slice 3B.4: GBM; risk-neutral and real-world simulation; reproducible simulation infrastructure; convergence diagnostics and CIs; historical, parametric and Monte Carlo VaR; historical, parametric and Monte Carlo ES; backtesting and exception analysis — with the mandatory P/Q, provenance, conventions, full-revaluation, no-blind-√h, point-in-time, fail-closed and not-a-forecast requirements.

## 1. Delivered modules
- backend/app/domain/risk.py — typed contracts: ProbabilityMeasure (P, Q), UnderlyingKind (SPOT, FUTURES), RiskStatus (VALID, DEGRADED, INSUFFICIENT_SAMPLE, INVALID_INPUT, UNAVAILABLE, UNSUPPORTED_ASSUMPTION), RiskMethod, HorizonMethod (SINGLE_PERIOD, OVERLAPPING_H_PERIOD, SQRT_TIME_IID, SIMULATED_HORIZON), RiskWarning, RiskDisclosure, RiskProvenance (S3B_RISK_V1: estimator, parameters, inputs_sha256, rng_algorithm, seed, software_versions, source_references, n_input, n_used), MarketInput (value, observed_ts_utc, source_reference), UnderlyingPosition, OptionPosition, ReturnObservation, BacktestObservation, SimulationSummary (is_simulation: Literal[True], is_forecast: Literal[False]), MCValuationResult, SimulationOutput, PositionPnL, VaRESResult, BacktestResult.
- backend/app/services/quant/monte_carlo.py — simulate_gbm(): exact log-Euler GBM with numpy.random.Generator(PCG64(seed)), mandatory seed, limits (n_paths ≤ 200 000, n_steps ≤ 2 520, stored paths ≤ 512 MiB), antithetic variates, mean/SE/95 % CI, analytic-mean z-check, terminal and max-drawdown quantiles, convergence table. P: explicit real_world_drift + drift_source, rate/carry refused. Q: r − q (SPOT, explicit carry) or 0 (FUTURES) from RateProvenance only, ACT/365F, contract_days = ceil(365T), real-world drift refused. risk_neutral_european_value(): discounted mean payoff, Q only.
- backend/app/services/quant/risk_metrics.py — historical_var_es() (full revaluation, single or overlapping compounded h-period), parametric_var_es() (Normal; Student-t MLE with ν > 2; linear books only; √h only for Normal with Ljung-Box i.i.d. evidence), monte_carlo_var_es() (P scenarios only, full revaluation, convergence), closed forms normal_var_es()/student_t_var_es(), empirical_var_es() with order-statistic VaR CI and ES SE, backtest_var() with Kupiec POF, Christoffersen independence and conditional coverage.

## 2. Conventions (math spec §7.1, §8.1)
- PnL = V(t0 + h_cal, S_h) − V(t0, S_0) in INR; L = −PnL (positive = loss); VaR_α = α-quantile of L (numpy linear); ES_α = E[L | L ≥ VaR_α]; α ∈ {0.95, 0.99}; tail probability 1 − α. VaR/ES are P-measure.
- Options fully repriced per scenario with the approved pricing.model_price; IV and rate held constant over the horizon (disclosed); each option has its own term-matched RateProvenance; options expiring within the horizon refused.
- Every input must be at or before as_of_utc (equality allowed, never filtered); gaps/stale data → UNAVAILABLE; non-finite data → INVALID_INPUT; outliers counted, never trimmed.

## 3. Implementer decisions for review (also SPRINT3B_ARCHITECT_REVIEW.md §10)
(a) GBM only — MJD and block bootstrap are not in the authorized list. (b) Per-option RateProvenance keyed by position_id. (c) Options expiring within the horizon → UNSUPPORTED_ASSUMPTION. (d) MC dynamics horizon (horizon_years + time_basis) and calendar decay horizon (horizon_calendar) are both explicit. (e) < 10 tail observations → DEGRADED LOW_TAIL_SAMPLE (so 99 % historical VaR on < 1 000 days is DEGRADED). (f) Underlying position value reported as notional q·S_0. (g) Antithetic paths refused for VaR, allowed for Q valuation. (h) Student-t by MLE only.

## 4. Files changed
- New: backend/app/domain/risk.py, backend/app/services/quant/monte_carlo.py, backend/app/services/quant/risk_metrics.py, tests/test_sprint3b4_monte_carlo_risk.py (110 tests incl. parametrized cases).
- Docs: docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md (§7.1, §8.1, status), docs/SPRINT3B_TEST_STRATEGY.md (§5, status), docs/SPRINT3B_ARCHITECT_REVIEW.md (§10, status note), docs/SPRINT3B_IMPLEMENTATION_PLAN.md, README.md, TASKS.md, docs/ARCHITECT_HANDOFF_REPORT.md (this report; R11 report archived), for Zip.md (zip name AstraQuant_Sprint3B_Slice4.zip; new test file in required entries).
- Unchanged: every 3B.1–3B.3 module (pricing, greeks, iv_solver, valuation, rates, volatility, statistics, services/quant/__init__.py, domain/quant.py, domain/analytics.py), all earlier tests, all migrations, API routes, frontend.

## 5. Tests (tests/test_sprint3b4_monte_carlo_risk.py)
Reproducibility (same seed bit-identical, different seed differs, unseeded refused); provenance contents; not-a-forecast flags (is_forecast=True is a ValidationError); GBM analytic mean / log-moments, σ = 0, stored paths and drawdown; Q valuation vs Black-76 and BSM within 3.5 SE; antithetic SE reduction; P/Q separation (13 refusal cases); point-in-time (future s0, sigma, IV, rate publication, returns, backtest realizations); Normal reference values 0.02467280 / 0.03094069 / 0.03489522 / 0.03997821; Student-t ES vs numerical integral; empirical definition; historical linear and option-book full revaluation vs manual repricing (rel 1e-12); overlapping h-period compounding; √h refusals and the i.i.d.-only path; Student-t ν ≤ 2 refusal; MC VaR vs lognormal analytic quantile; MC option revaluation; MC refusals (Q, antithetic, as_of mismatch, failed simulation); convergence warning; Kupiec / Christoffersen / conditional coverage vs hand computation; look-ahead rejection; purity (no FastAPI/SQLAlchemy/HTTP/broker imports); approved-module SHA-256 pins.

## 6. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-16 00:11–00:13 IST, every step exit code 0.
- docker compose up -d -> exit 0; docker compose ps -> astraquant_timescaledb Up (healthy), 0.0.0.0:5433->5432
- uv sync -> Checked 56 packages (no changes; no new dependencies for 3B.4)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (astraquant_migration_test, Docker-assigned 127.0.0.1:55888, removed afterwards; dev DB untouched): current (none) -> upgrade head base→0001…0011→0012 -> current 20261215_0012 (head) -> downgrade to 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 535 passed, 1 warning in 31.53s (425 previous + 110 Slice 3B.4; warning is the pre-existing StarletteDeprecationWarning)
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 68 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> 1 file, 7 tests passed; npm run build -> 8/8 static pages
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice4.zip, TOTAL_ENTRIES 159, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)

## 7. Requested Next Step
Independent architect review of Slice 3B.4 and of decisions (a)–(h). STOP: Slice 3B.5 (API routes, frontend) not authorized.
```

</details>

---

## Archive — Sprint 3B Slice 3B.3 Final Correction R11 Report (APPROVED and CLOSED)

<details>
<summary>2026-12-15 — Slice 3B.3 R11 Correction Report</summary>

```markdown
# AstraQuant — Sprint 3B Slice 3B.3 Final Correction Report (R11)
Date: 2026-12-15 | Phase: Sprint 3B, Slice 3B.3 correction R11 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
R8–R10: confirmed correctly implemented by independent review. Slices 3B.1/3B.2: APPROVED and CLOSED — unchanged.
Not implemented (not authorized): Slice 3B.4 (Monte Carlo, VaR, Expected Shortfall), API routes, frontend. No new migration; migration 0012 unchanged. Pricing, Greeks and IV behaviour unchanged.

## 0. Input
R11 — reject future-dated price observations: close_to_close_volatility() and parkinson_volatility() accepted observations timestamped after an optional as_of_utc (look-ahead bias).

## 1. Defect reproduced on the R8–R10 code before fixing
31 daily closes T0..T0+30d with as_of_utc = T0+20d (and max_staleness = 1 day): close_to_close_volatility -> VALID; parkinson_volatility -> VALID. Both used the 10 observations after the cutoff.

## 2. Correction (backend/app/services/quant/volatility.py)
- New helper _future_dated_problem(stamps, as_of_utc, label), called in close_to_close_volatility() and parkinson_volatility() right after the timestamp-form checks (aware, strictly increasing) and before price validation, sample size and staleness.
- When as_of_utc is supplied (already required aware by R8): any ts_utc > as_of_utc -> INVALID_INPUT, reason "FUTURE_DATED_OBSERVATION: <n> observation(s)|bar(s) after as_of_utc=<iso> (look-ahead; not filtered): observation[i] ts_utc=<iso>, ..." (first 5 listed with index + timestamp, then "(+k more)"; count exact). No sigma, no warnings, n_used = 0.
- Never filtered or removed. ts_utc == as_of_utc permitted. as_of_utc = None: unchanged behaviour.
- Parameters unchanged -> previously valid inputs keep identical outputs and inputs_sha256 (regression-pinned).
- Policy stated in the math spec §5.3: all historical price-series calculations enforce point-in-time cutoffs when as_of_utc is provided.

## 3. Files changed
- backend/app/services/quant/volatility.py (helper + two call sites + module docstring)
- tests/test_sprint3b3_review_corrections.py (+9 R11 tests; 60 total)
- docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md (§5.1 bullet, new §5.3, status), docs/SPRINT3B_TEST_STRATEGY.md (§4 R11 rows, counts, status), docs/SPRINT3B_ARCHITECT_REVIEW.md (§9), docs/ARCHITECT_HANDOFF_REPORT.md (this report), TASKS.md, README.md and docs/SPRINT3B_IMPLEMENTATION_PLAN.md (status lines), for Zip.md (zip name AstraQuant_Sprint3B_Slice3_R11.zip).
- Unchanged: statistics.py, domain/analytics.py, all 3B.1/3B.2 code and tests, all migrations, API routes, frontend.

## 4. Tests (R11)
(1) one future close rejected, names observation[30] + timestamp + cutoff; (2) three and ten future closes rejected, not filtered, exact count with "(+5 more)"; (3) one future OHLC bar rejected (bar[29]); (4) four future bars rejected (bar[26..29]); (5) observation exactly at as_of_utc accepted, sigma identical to as_of=None; (6) valid historical dataset: sigma and inputs_sha256 equal the pre-R11 values; (7) staleness + cutoff: stale historical -> DEGRADED STALE_DATA, future with staleness limit -> INVALID_INPUT, fresh -> VALID; (8) naive as_of_utc -> INVALID_INPUT naming as_of_utc; (9) as_of_utc=None unchanged, including a series dated 10 years ahead and rolling windows.

## 5. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-15 23:41–23:43 IST, every step exit code 0.
- docker compose up -d -> exit 0; docker compose ps -> astraquant_timescaledb Up (healthy), 0.0.0.0:5433->5432
- uv sync -> Checked 56 packages (no changes)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (astraquant_migration_test, Docker-assigned 127.0.0.1:63217, removed afterwards; dev DB untouched): current (none) -> upgrade head base→0001…0011→0012 -> current 20261215_0012 (head) -> downgrade to 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 425 passed, 1 warning in 28.22s (416 previous + 9 R11; warning is the pre-existing StarletteDeprecationWarning)
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 65 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> 1 file, 7 tests passed; npm run build -> 8/8 static pages
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice3_R11.zip, TOTAL_ENTRIES 155, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)

## 6. Requested Next Step
Independent architect review of Slice 3B.3 (R8–R11 applied). STOP: Slice 3B.4 (Monte Carlo, VaR/ES) and 3B.5 (API routes, frontend) not authorized.
```

</details>

---

## Archive — Sprint 3B Slice 3B.3 Independent Review Corrections R8–R10 Report (confirmed correct)

<details>
<summary>2026-12-15 — Slice 3B.3 R8–R10 Corrections Report</summary>

```markdown
# AstraQuant — Sprint 3B Slice 3B.3 Independent Review Corrections Report (R8–R10)
Date: 2026-12-15 | Phase: Sprint 3B, Slice 3B.3 corrections | Status: STOPPED — AWAITING INDEPENDENT REVIEW AFTER CORRECTIONS
Slices 3B.1/3B.2: APPROVED and CLOSED — approved files and migration 0012 unchanged.
Not implemented (not authorized): Slice 3B.4 (Monte Carlo, VaR, Expected Shortfall), API routes, frontend. No new migration. No real RBI/FBIL ingestion. No live execution.

## 0. Input
Independent review of AstraQuant_Sprint3B_Slice3.zip: R8 public numerical parameter validation (volatility.py), R9 future-dated IV quote protection (build_iv_surface), R10 Hurst bootstrap status propagation (statistics.py). Instruction: correct only the identified problems; do not rebuild the engine.

## 1. Defects reproduced on the reviewed code before fixing
- R8: parkinson_volatility([], min_bars=0) -> IndexError; close_to_close_volatility(min_returns=1) on 1 return -> VALID with sigma NaN; naive as_of_utc + max_staleness -> TypeError; max_gap=-1 day accepted; build_iv_surface(min_strikes=0) on an unusable chain -> IndexError; max_quote_age=-1 day accepted.
- R9: a quote stamped 1 h after as_of_utc was used as a fresh observed point (slice VALID); a future quote at an existing strike invalidated the slice as a duplicate; naive quote_ts_utc -> TypeError.
- R10: hurst_exponent(n_boot=10) -> VALID with ci_level 0.95 and no bounds; ci_level=1.5 -> VALID with ci_level 1.5; n_boot=-5 -> VALID (silently no CI); seed=-1, min_box=0, n_scales=-1 -> NumPy ValueError.

## 2. Corrections
- R8 (volatility.py): every public configuration parameter validated before numerical work -> INVALID_INPUT with a reason naming it: periods_per_year finite > 0 (close-to-close, Parkinson, intraday RV, rolling); min_returns >= 2; min_bars >= 1; min_strikes >= 1; max_quote_age >= 0; max_gap / max_staleness >= 0 when supplied; aware as_of_utc (checked before any comparison); window >= 20, step >= 1, bar_interval_minutes positive divisor of 375, previous_session_close finite > 0, non-empty time_basis. Never an exception, NaN/Inf or VALID.
- R9 (build_iv_surface): aware as_of_utc, expiry_ts_utc, quote_ts_utc required (naive anywhere -> surface INVALID_INPUT naming quote[i]). Per slice, quotes with quote_ts_utc > as_of_utc are removed FIRST (before staleness, usability, de-duplication, points, support, interpolation and put-call spreads), counted in n_excluded, warning FUTURE_DATED_QUOTES_EXCLUDED (slice DEGRADED, not invalidated). Provenance hashes deterministic and unchanged for valid inputs.
- R10 (statistics.py): hurst_exponent validates n_boot (0 or >= 50), ci_level (finite, 0 < level < 1), mean_block_length (None or finite >= 1), seed (>= 0), min_box, n_scales, max_box -> INVALID_INPUT. BootstrapCI INVALID_INPUT / INSUFFICIENT_SAMPLE / UNAVAILABLE propagate via new HurstEstimate.ci_status, ci_reason, ci_n_failed; on failure the point estimate is kept, ci_lower/ci_upper/ci_level are None, status DEGRADED with BOOTSTRAP_CI_UNAVAILABLE (+ BOOTSTRAP_FAILURES). stationary_bootstrap_ci: same validation; statistic failing on the full sample -> UNAVAILABLE instead of raising.
- domain/analytics.py: AnalyticsWarning.FUTURE_DATED_QUOTES_EXCLUDED, AnalyticsWarning.BOOTSTRAP_CI_UNAVAILABLE; HurstEstimate.ci_status, ci_reason, ci_n_failed.

## 3. Files changed
Code: backend/app/services/quant/volatility.py, backend/app/services/quant/statistics.py, backend/app/domain/analytics.py.
Tests (new): tests/test_sprint3b3_review_corrections.py (51 tests). Existing tests/test_sprint3b3_volatility_statistics.py (34) unchanged.
Docs: docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md (§5.2, §6.2, status), docs/SPRINT3B_TEST_STRATEGY.md (§4, status), docs/SPRINT3B_ARCHITECT_REVIEW.md (§8), docs/SPRINT3B_IMPLEMENTATION_PLAN.md (status), TASKS.md, README.md, this report; for Zip.md (zip name AstraQuant_Sprint3B_Slice3_R10.zip, new test file required).
Unchanged: domain/quant.py, services/quant/{rates,pricing,greeks,iv_solver,valuation,__init__}.py, migration 20261215_0012 and all earlier migrations, API routes, frontend, all 3B.1/3B.2 tests.

## 4. Implementer decisions for review (also SPRINT3B_ARCHITECT_REVIEW.md §8)
(1) A naive timestamp on any IV quote invalidates the whole surface (no partial surface). (2) Excluding future quotes makes the slice DEGRADED, never VALID; a quote at exactly as_of_utc is not future-dated. (3) Invalid bootstrap configuration -> whole Hurst result INVALID_INPUT; run-time bootstrap failure -> point estimate kept, DEGRADED + BOOTSTRAP_CI_UNAVAILABLE. (4) ci_level validated even when n_boot = 0. (5) calculation_version kept at S3B_ANALYTICS_V1: valid-input outputs and inputs_sha256 are byte-identical to the reviewed code (regression-pinned). Observation left unchanged: close-to-close/Parkinson accept observations after an optional as_of_utc (R9 analogue for price series) - reviewer decision requested.

## 5. Verification on the developer machine
scripts\verify_and_package.cmd, logs\verify_latest.log, run 2026-12-15 23:24–23:26 IST, every step exit code 0. (A first run at 23:15 started before Docker Desktop was running: docker compose and the dev-DB alembic upgrade failed to connect; Docker Desktop was started and the whole script re-run. Results below are from the clean re-run only.)
- docker compose up -d -> astraquant_timescaledb Running; docker compose ps -> Up (healthy), 0.0.0.0:5433->5432
- uv sync -> Checked 56 packages (no changes)
- Dev DB: uv run alembic upgrade head -> no pending migrations; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (astraquant_migration_test, Docker-assigned 127.0.0.1:54763, removed afterwards; dev DB untouched): current (none) -> upgrade head ran base→0001…0011→0012 -> current 20261215_0012 (head) -> downgrade to 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 416 passed, 1 warning in 33.99s (365 previous + 51 new; warning is the pre-existing StarletteDeprecationWarning)
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 65 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> 1 file, 7 tests passed; npm run build -> 8/8 static pages
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice3_R10.zip, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)

## 6. Requested Next Step
Independent review of Slice 3B.3 after corrections R8–R10 and the §4 decisions. STOP: Slice 3B.4 (Monte Carlo, VaR/ES) and 3B.5 (API routes, frontend) not authorized.
```

</details>

---

## Archive — Sprint 3B Slice 3B.3 Initial Implementation Report (reviewed: corrections R8–R10 requested)

<details>
<summary>2026-12-15 — Slice 3B.3 Volatility Analytics & Statistical/Hurst Engine Implementation Report</summary>

```markdown
# AstraQuant — Sprint 3B Slice 3B.3 Implementation Report
Date: 2026-12-15 | Phase: Sprint 3B, Slice 3B.3 | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.1/3B.2: APPROVED and CLOSED (2026-12-15; decision points (a), (b) accepted) — approved files unchanged.
Not implemented (not authorized): Monte Carlo, VaR, Expected Shortfall, API routes, frontend. No migration. No real RBI/FBIL ingestion. No live execution.

## 0. Input
Formal architect authorization: approve/close 3B.1–3B.2; implement Slice 3B.3 (volatility: CC, Parkinson, intraday RV, rolling windows, IV surface with strike/moneyness and maturity dimensions, no extrapolation, sparse/stale/insufficient handling; statistics: moments, skewness/kurtosis, Jarque–Bera, ACF/Ljung–Box, ADF/KPSS, DFA and R/S Hurst, bootstrap CIs, sample-size/reliability statuses) under 14 mandatory constraints.

## 1. Files
New:
- backend/app/domain/analytics.py — AnalyticsStatus (VALID/DEGRADED/INSUFFICIENT_SAMPLE/INVALID_INPUT/UNAVAILABLE), AnalyticsWarning, AnalyticsDisclosure, ReturnType, SurfacePointSource, PriceObservation/OHLCBar, AnalyticsProvenance (calculation_version S3B_ANALYTICS_V1, estimator, all parameters, inputs_sha256, n_input, n_used), result contracts (VolatilityEstimate, RollingVolatility, RealizedVolatilityDay, IVQuote, IVSurfacePoint, IVSmileSlice, PutCallIVSpread, IVSurface, DistributionSummary, AutocorrelationResult, StationarityTestResult, HurstEstimate, VarianceRatioResult, BootstrapCI).
- backend/app/services/quant/volatility.py — close_to_close_volatility, parkinson_volatility, rolling_close_to_close_volatility, intraday_realized_volatility, build_iv_surface, interpolate_smile, surface_lookup.
- backend/app/services/quant/statistics.py — describe_returns, autocorrelation, stationarity_tests, hurst_exponent (DFA | RS, optional bootstrap CI), variance_ratio, stationary_bootstrap_ci.
- tests/test_sprint3b3_volatility_statistics.py — 34 tests.
Updated docs: SPRINT3B_MATHEMATICAL_SPECIFICATION.md (§5.1, §6.1, status), SPRINT3B_TEST_STRATEGY.md (§3, status), SPRINT3B_ARCHITECT_REVIEW.md (§7), SPRINT3B_IMPLEMENTATION_PLAN.md, TASKS.md, README.md, this report; for Zip.md (zip name + required 3B.3 entries).
Unchanged (approved baseline): domain/quant.py, services/quant/{rates,pricing,greeks,iv_solver,valuation,__init__}.py, migration 20261215_0012, 3B.1/3B.2 tests.

## 2. Constraint compliance
1 Spec/test strategy followed (deviations listed in §3). 2 volatility.py, statistics.py, domain/analytics.py import no FastAPI/SQLAlchemy/frontend (AST test). 3 Units explicit: sigma_per_period, sigma_annualized, periods_per_year, time_basis; RV sqrt(252·RV_d); surface ACT/365F. 4 Missing/stale/sparse/invalid never VALID (INVALID_INPUT / INSUFFICIENT_SAMPLE / DEGRADED / UNAVAILABLE; excluded quotes counted). 5 IVSurfacePoint.source OBSERVED vs INTERPOLATED, is_inferred, method. 6 No wing extrapolation (UNAVAILABLE_OUTSIDE_SUPPORT); no cross-maturity interpolation. 7 DFA integrates increments once; levels give alpha ≈ H+1 (tested). 8 Hurst/VR carry HURST_IS_DESCRIPTIVE_NOT_A_DIRECTIONAL_OR_MEAN_REVERSION_SIGNAL. 9 inputs_sha256 + version + parameters on every result. 10 Deterministic synthetic + closed-form reference tests. 11 Approved code untouched. 12 No API/frontend. 13 No RBI/FBIL ingestion. 14 No live execution.

## 3. Implementer decisions for review (also SPRINT3B_ARCHITECT_REVIEW.md §7)
(1) KPSS p-values truncated by statsmodels → reported via kpss_pvalue_bound (AT_LEAST/AT_MOST), status VALID. (2) H == L bars → DEGRADED ZERO_RANGE_BARS; inconsistent OHLC / non-positive → INVALID_INPUT. (3) RV coverage: ≥0.90 VALID, 0.50–0.90 DEGRADED, <0.50 INSUFFICIENT_SAMPLE. (4) Interpolation linear in log-moneyness only (PCHIP not implemented); no cross-maturity interpolation. (5) Lo–MacKinlay variance ratio included (spec lists it beside Hurst). (6) Bootstrap mean block length ⌈N^(1/3)⌉; Hurst CI disclosed as block-scale dependence only.
Defect found and fixed in NEW code before delivery: variance-ratio robust z* lacked sqrt(n); now tested (z* ≈ z on homoskedastic white noise).

## 4. Synthetic benchmark results (N = 2048, fixed seeds)
DFA: white noise 0.471; AR(1) φ=−0.6 0.425; exact Davies–Harte fGn H=0.8 → 0.814, H=0.3 → 0.318; levels (misuse) 1.568. R/S: white noise 0.528; fGn 0.8 → 0.804. ADF/KPSS separate white noise from random walk. Parkinson on fine-grid GBM σ=0.20 → 0.191 (disclosed downward bias). White-noise Hurst bootstrap CI (B=500) [0.433, 0.556], 0.42 s.

## 5. Verification on the developer machine (scripts\verify_and_package.cmd, logs\verify_latest.log, 2026-12-15 22:25–22:27 IST, all steps exit code 0)
- docker compose up/ps -> astraquant_timescaledb running (healthy)
- uv sync -> no changes
- Dev DB: uv run alembic upgrade head -> no pending; uv run alembic current -> 20261215_0012 (head)
- Fresh disposable TimescaleDB (astraquant_migration_test, Docker-assigned 127.0.0.1:56707, removed afterwards; dev DB untouched): current (none) -> upgrade head ran base→0001…0011→0012 -> current 20261215_0012 (head) -> downgrade to 20261208_0011 -> upgrade head -> 20261215_0012 (head); psql: PASS ck_macro_rates_benchmark_id, PASS ck_macro_rates_verified_ref, PASS ck_quant_runs_sha256_len
- Dev DB re-check -> 20261215_0012 (head) unchanged
- uv run pytest -q -> 365 passed, 1 warning in 32.04s (pre-existing StarletteDeprecationWarning)
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 65 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> 1 file, 7 tests passed; npm run build -> 8/8 static pages
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice3.zip, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)

## 6. Requested Next Step
Independent architect review of Slice 3B.3 and the §3 decisions. STOP: Slice 3B.4 (Monte Carlo, VaR/ES) and 3B.5 (API routes, frontend) not authorized.
```

</details>

---

## Archive — Sprint 3B Independent Review Round 2 Corrections Report (3B.1/3B.2, APPROVED)

<details>
<summary>2026-12-15 — Sprint 3B R6–R7 Corrections Report (3B.1/3B.2 subsequently APPROVED and CLOSED)</summary>

```markdown
# AstraQuant — Sprint 3B Slices 3B.1/3B.2 Independent Review Round 2 Corrections Report
Date: 2026-12-15 | Phase: Sprint 3B (Slices 3B.1/3B.2, final corrections) | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT APPROVAL
Slices 3B.3, 3B.4, 3B.5 NOT started. No real RBI/FBIL rate ingestion. No API routes.

## 0. Input
Independent review of AstraQuant_Sprint3B_Slice1-2_IR1.zip: IR1–IR5 substantially correct; R6 (term-proxy status not propagated) and R7 (documentation) to correct; fresh disposable PostgreSQL/TimescaleDB migration test required.

## 1. R6 — Term-proxy status propagation (full detail: docs/SPRINT3B_ARCHITECT_REVIEW.md §6)
- backend/app/domain/quant.py
  - New RateQualityWarning: UNVERIFIED_RATE_PROVENANCE, RESEARCH_OVERRIDE_UNVERIFIED_RATE, RATE_TERM_MISMATCH, RATE_PROVENANCE_MISSING.
  - TERM_MATCH_TOLERANCE_DAYS + is_benchmark_term_matched() moved here (RBI_TBILL_91D ±7 d of 91; FBIL_ON_MIBOR only 1 d).
  - RateProvenance.contract_days (= ceil(T·365) the rate was resolved for) and a validator: term flags must equal the benchmark rule, so a proxy can never be labelled maturity-matched; USER_EXPLICIT_CONSTANT can never be term-matched; is_research_override only on UNVERIFIED.
  - RateProvenance.quality_warnings(): ordered warnings; empty only when VERIFIED and term-matched.
  - OptionValuation, Greeks, ImpliedVolResult gain `warnings`.
- valuation.py: VALID only when quality_warnings() is empty; otherwise DEGRADED, price kept (never discarded), reason = warnings joined by "|". Greeks inherit the same status and warnings. EXPIRED results still carry warnings. Provenance resolved for a different maturity → INVALID_INPUT (RATE_CONTRACT_DAYS_MISMATCH).
- iv_solver.py: solved IV is VALID only with a VERIFIED, term-matched provenance; otherwise DEGRADED with the same warnings and the IV retained. Raw rate_cc with no provenance → DEGRADED (RATE_PROVENANCE_MISSING) — implementer addition, flagged for review. Cross-maturity provenance → INVALID_INPUT.
- rates.py: select() records contract_days; uses is_benchmark_term_matched().
- pricing.py: contract_days_from_year_fraction().
- Reviewer decision points: (a) USER_EXPLICIT_CONSTANT carries UNVERIFIED_RATE_PROVENANCE + RATE_TERM_MISMATCH (no tenor, maturity suitability never established); (b) RATE_PROVENANCE_MISSING code.

## 2. R7 — Documentation
ADR-006 (decision 4 rewritten: no universal default; explicit policy per experiment), SPRINT3B_REFERENCE_RATE_RESEARCH.md (§4, superseded "default" wording marked), SPRINT3B_API_CONTRACTS.md (contract_days, warnings, rules), SPRINT3B_IMPLEMENTATION_PLAN.md, SPRINT3B_MATHEMATICAL_SPECIFICATION.md (status note), SPRINT3B_ARCHITECT_REVIEW.md §6, TASKS.md, README.md, this report. All documents state: explicit policy per experiment; benchmark-specific term matching; RATE_TERM_MISMATCH/DEGRADED propagation; VERIFIED source provenance ≠ maturity suitability; no silent curve interpolation or benchmark substitution; a term proxy is never maturity-matched.

## 3. Tests
- tests/test_sprint3b_pricing_greeks_iv.py: 196 → 227. R6 matrix of 10 rate scenarios (RBI 91/7/30 d, FBIL 1/7/30 d VERIFIED; RBI 91 d, FBIL 1 d, RBI 7 d, FBIL 30 d UNVERIFIED via research override): value_option × {Black-76, BSM} (status, warnings, reason, price retained, Greeks status/warnings identical) = 20 cases; implied_volatility (status, warnings, IV retained, tenor_mismatch_days) = 10 cases; explicit constant never term-matched; proxy-labelled-matched rejected; cross-maturity provenance rejected; IV without provenance DEGRADED; EXPIRED keeps warnings. Existing IV tests without provenance now assert DEGRADED/RATE_PROVENANCE_MISSING.
- tests/test_sprint3b_rates_and_migration.py: 39 (unchanged, all passing with contract_days).
- Full suite: 331 passed.

## 4. Verification on the developer machine (scripts\verify_and_package.cmd, log logs\verify_latest.log, run 2026-12-15 21:55–21:57 IST, all 23 steps exit code 0)
- docker compose ps -> astraquant_timescaledb (timescale/timescaledb:2.20.3-pg16) Up (healthy) 0.0.0.0:5433->5432
- uv sync -> Resolved 58 packages, Checked 56 packages (no changes)
- Existing dev DB: uv run alembic upgrade head -> no pending revisions; uv run alembic current -> 20261215_0012 (head)
- FRESH disposable PostgreSQL/TimescaleDB (new container astraquant_migration_test, no volume, Docker-assigned 127.0.0.1:57289, removed after the test; the dev database was not reset or modified):
  - alembic current (before) -> no revision
  - alembic upgrade head -> ran all 12 revisions: (base) -> 20261207_0001 -> ... -> 20261208_0011 -> 20261215_0012
  - alembic current -> 20261215_0012 (head)
  - alembic downgrade 20261208_0011 -> "Running downgrade 20261215_0012 -> 20261208_0011"
  - alembic upgrade head -> "Running upgrade 20261208_0011 -> 20261215_0012"; alembic current -> 20261215_0012 (head)
  - psql checks (scripts/sql/pg_fresh_migration_checks.sql): alembic_version 20261215_0012; timescaledb extension 2.20.3; tables macro_rates, quant_calculation_runs; 14 constraints incl. ck_macro_rates_benchmark_id, ck_macro_rates_verified_ref, ck_macro_rates_yield_range, ck_macro_rates_tenor_pos, ck_macro_rates_effective_after_obs, ck_macro_rates_verif_status, uq_macro_rates_benchmark_obs_method, macro_rates_source_id_fkey, ck_quant_runs_sha256_len, ck_quant_runs_kind, ck_quant_runs_version, uq_quant_runs_replay_key; NOTICE PASS: ck_macro_rates_benchmark_id enforced; PASS: ck_macro_rates_verified_ref enforced; PASS: ck_quant_runs_sha256_len enforced; FRESH_DB_CHECKS_COMPLETE
  - docker stop astraquant_migration_test -> removed (--rm)
  - Dev DB re-checked afterwards: alembic current -> 20261215_0012 (head) (unchanged)
- uv run pytest -q -> 331 passed, 1 warning in 20.49s (pre-existing StarletteDeprecationWarning)
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 62 source files
- npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> Test Files 1 passed (1), Tests 7 passed (7); npm run build -> Compiled successfully, Generating static pages (8/8)
- Architect ZIP -> D:\Trading\AstraQuant_Sprint3B_Slice1-2_R6.zip, FORBIDDEN_ENTRIES: 0 (rebuilt by scripts\package_only.cmd after this report was written)
- Note: a first run of the fresh-DB step failed to start the container because host port 5434 was already allocated by another process; no database was touched. The runner now uses a Docker-assigned free localhost port and the rerun above passed.

## 5. Governance
No broker/live execution code; no real market or rate data; virtual-only isolation tests passing; no Redis/Kafka/QuantLib.

## 6. Requested Next Step
Independent architect review of R6–R7 and D:\Trading\AstraQuant_Sprint3B_Slice1-2_R6.zip, including decision points (a) and (b) in §1. STOP until approval; Slice 3B.3 not authorized.
```

</details>

---

## Archive — Sprint 3B Independent Review Round 1 Corrections Report

<details>
<summary>2026-12-15 — Sprint 3B IR1–IR5 Corrections Report (superseded by R6–R7)</summary>

```markdown
# AstraQuant — Sprint 3B Slices 3B.1/3B.2 Independent Review Corrections Report
Date: 2026-12-15 | Phase: Sprint 3B (Slices 3B.1/3B.2 corrections) | Status: STOPPED — AWAITING INDEPENDENT ARCHITECT REVIEW
Slices 3B.3, 3B.4, 3B.5 NOT started. No real RBI/FBIL rate ingestion introduced.

## 1. Corrections (full detail: docs/SPRINT3B_ARCHITECT_REVIEW.md §5)
- IR1 Verified-only rates:
  - backend/app/services/quant/rates.py: default selection filters to VERIFIED; UNVERIFIED-only → CapabilityError RATE_BENCHMARK_UNVERIFIED (422). A newer UNVERIFIED observation never displaces an older VERIFIED one.
  - Separately named, default-off `allow_unverified_research_override`; provenance sets `is_research_override=True`, `verification_status=UNVERIFIED`.
  - backend/app/domain/quant.py: new QuantStatus.DEGRADED; RateProvenance.is_research_override, RateProvenance.is_verified.
  - valuation.py: VALID only on VERIFIED rate; any UNVERIFIED rate (override or USER_EXPLICIT_CONSTANT) → DEGRADED for price and Greeks, reason RESEARCH_OVERRIDE_UNVERIFIED_RATE / UNVERIFIED_RATE_PROVENANCE.
  - iv_solver.py: DEGRADED on UNVERIFIED provenance; INVALID_INPUT when rate_cc ≠ rate_provenance.rate_cc.
  - Fixtures: `_rbi()`/`_fbil()` remain UNVERIFIED by default; a separately labelled `verified=True` builder ("TEST_ONLY_SIMULATED_VERIFIED_RECORD") is used only where selection logic requires VERIFIED data.
- IR2 Term matching: TERM_MATCH_TOLERANCE_DAYS = {RBI_TBILL_91D: 7, FBIL_ON_MIBOR: 0}. RBI 91d matched within one weekly auction cycle of 91 days; FBIL O/N matched only for 1-day contracts, explicit proxy otherwise. Generic constructor tolerance removed.
- IR3 BSM carry: bsm_price/bsm_greeks require dividend_yield; require_bsm_carry() rejects None in model_price, model_greeks, implied_volatility (INVALID_INPUT) and value_option (INVALID_INPUT). Explicit 0.0 valid; Black-76 still rejects non-zero.
- IR4 Immutable ingestion: record_macro_rate() compares all 12 persisted fields; IMMUTABLE_RATE_CONFLICT with details.conflicting_fields; identical retry idempotent. benchmark_id/observation_date/methodology_version are the natural key (a change inserts a distinct row, never overwrites); rate_cc and tenor_days are derived/validator-coupled and are tested via tampered stored rows.
- IR5 Docs: TASKS.md, README.md, docs/IMPLEMENTATION_ROADMAP.md, SPRINT3B_IMPLEMENTATION_PLAN.md, SPRINT3B_API_CONTRACTS.md, SPRINT3B_MATHEMATICAL_SPECIFICATION.md, SPRINT3B_REFERENCE_RATE_RESEARCH.md, SPRINT3B_ARCHITECT_REVIEW.md updated. Implementer's own planning review relabelled PR1–PR7 and explicitly "not an independent approval". No document claims independent approval.

## 2. New / Changed Tests
- tests/test_sprint3b_rates_and_migration.py: 15 → 39 (IR1 rejection/override/newer-unverified; IR2 10 term cases; IR4 7 field conflicts + 2 tampered-row + 2 natural-key cases).
- tests/test_sprint3b_pricing_greeks_iv.py: 191 → 196 (IR1 value_option VALID/DEGRADED, IV DEGRADED + rate mismatch; IR3 dispatch/Greeks/IV/value_option missing carry).

## 3. Validation (exact outputs, run after final code edit in the review workspace)
- uv sync -> "Resolved 58 packages", "Checked 56 packages" (no changes)
- uv run pytest -q -> 300 passed, 1 warning in 10.30s (pre-existing StarletteDeprecationWarning; 0 failed, 0 skipped)
  - per file: sprint3b_pricing_greeks_iv 196, sprint3b_rates_and_migration 39, sprint2_final_corrections 11, sprint2_review_corrections 8, capability_gating 7, domain_contracts 6, database_and_migrations 5, health_endpoints 5, ingestion_and_qa 4, sprint3a_contract_master 4, sprint3a_discovery_and_scanner 4, virtual_only_isolation 4, config_and_logging 3, parquet_and_duckdb 2, sprint2_api 2
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 62 source files
- Frontend (npm ci, unchanged sources): npm run typecheck -> exit 0; npm run lint -> exit 0; npm test -> Test Files 1 passed (1), Tests 7 passed (7); npm run build -> Compiled successfully, 8/8 static pages (/, /_not-found, /capabilities, /contracts, /data-health, /instruments)
- Alembic — SQLITE ONLY:
  - pytest SQLite migration tests (upgrade/downgrade roundtrip incl. 20261215_0012 CHECK constraints) passed.
  - CLI against SQLite (ASTRAQUANT_DATABASE_URL=sqlite:////tmp/aq_cli.db): uv run alembic upgrade head -> "Running upgrade 20261208_0011 -> 20261215_0012"; uv run alembic current -> 20261215_0012 (head)
- Alembic — PostgreSQL/TimescaleDB (VERIFIED on the local Docker database via scripts\verify_and_package.cmd, log: logs\verify_latest.log, 2026-12-15 19:16 IST):
  - docker compose ps -> astraquant_timescaledb (timescale/timescaledb:2.20.3-pg16) Up (healthy), 0.0.0.0:5433->5432
  - uv run alembic upgrade head -> "Context impl PostgresqlImpl." (no pending revisions; 20261215_0012 had already been applied to this database before this run)
  - uv run alembic current -> 20261215_0012 (head)
- Same run on the developer machine (Windows, local .venv): uv sync -> no changes; uv run pytest -q -> 300 passed, 1 warning in 68.80s; ruff -> All checks passed!; mypy -> Success: no issues found in 62 source files; npm typecheck/lint exit 0; npm test 7 passed; next build 8/8 static pages; architect ZIP -> FORBIDDEN_ENTRIES: 0.

## 4. Governance
- No broker/live execution code; no real market or rate data; no Redis/Kafka/QuantLib; virtual-only isolation tests passing.

## 5. Requested Next Step
Independent architect review of the IR1–IR5 corrections and D:\Trading\AstraQuant_Sprint3B_Slice1-2_IR1.zip. STOP until approval; Slice 3B.3 not authorized.
```

</details>

---

## Archive — Sprint 3B Slices 3B.1/3B.2 Initial Implementation Report

<details>
<summary>2026-12-15 — Sprint 3B Slices 3B.1 & 3B.2 Initial Report (superseded by IR1–IR5 corrections)</summary>

```markdown
# AstraQuant — Sprint 3B Slices 3B.1 & 3B.2 Implementation Report
Date: 2026-12-15 | Phase: Sprint 3B (Rates Foundation + Pricing/Greeks/IV Core) | Status: STOPPED FOR REVIEW BEFORE SLICE 3B.3

## 0. Planning Review (docs/SPRINT3B_ARCHITECT_REVIEW.md)
- All spec reference values independently recomputed and matched: Black-76 ATM 511.880263; BSM 6.307635 / 4.833643; Normal VaR/ES 95% 0.02467280 / 0.03094069, 99% 0.03489522 / 0.03997821.
- Formula audit passed (Black-76/BSM prices, parity, Delta/Gamma/Vega, both Thetas, both Rhos).
- Conditions adopted:
  - R1 (Major): IV tolerances were inconsistent — xtol=1e-8 on σ × NIFTY ATM vega ≈ 2,900 INR allows ≈ 2.9e-5 INR residual vs the 1e-6 INR target. Now brentq(xtol=1e-14, rtol=4·eps, maxiter=100) + residual ≤ max(1e-6, 1e-12·max(F,K)) INR verified post-solve.
  - R2 (Major): Round-trip spec was infeasible for non-identifiable wings (price == intrinsic to machine precision). Solver now returns OUT_OF_BOUNDS / INDETERMINATE_AT_INTRINSIC — never a fabricated σ.
  - R3: Negative-dust clamp scaled to 64·eps·max(F,K) (absolute 1e-12 was below float rounding at INR 25,000).
  - R4: Migration named 20261215_0012 (revises 20261208_0011).
  - R5: FBIL requires APPROVED + active entitlement AND a non-sentinel executed agreement_reference.
  - R6/R7 notes: DFA must take increments (3B.3); r_cc = (365/d)·ln(1 + y·d/365) pinned.

## 1. Slice 3B.1 — Dependencies, Contracts, Migration 0012, Rate Selection
- pyproject.toml + uv.lock: numpy>=2.1, scipy>=1.14, statsmodels>=0.14 (locked: numpy 2.5.5, scipy 1.18.1, statsmodels 0.15.0); mypy ignore_missing_imports for scipy/statsmodels.
- backend/app/domain/quant.py: frozen Pydantic v2 contracts — MacroRateObservation (tenor/benchmark validation, VERIFIED requires non-sentinel source_reference, FBIL methodology_version by date, FBIL publication_ts ≥ official 10:45/12:45 IST time → lookahead rejected), RateProvenance, Greeks, OptionValuation, ImpliedVolResult, QuantStatus, PricingModel, ExerciseStyle, PriceSource, RatePolicy; CALCULATION_VERSION = "S3B_CORE_V1".
- Alembic 20261215_0012 (forward-only, additive): macro_rates (benchmark CHECK, yield range, tenor>0, effective≥observation, VERIFIED-requires-ref with IS NOT NULL + sentinel guard, unique (benchmark, observation_date, methodology), publication index) and quant_calculation_runs (sha256 length 64, unique replay key). Downgrade drops only these two tables.
- backend/app/services/quant/rates.py: RateSelectionService.select() — explicit policy only (no fallback chain), publication_ts_utc ≤ pricing_ts_utc, effective_date ≤ IST pricing date, 14-day staleness → RATE_BENCHMARK_STALE, missing → RATE_BENCHMARK_UNAVAILABLE, entitlement required + source match, FBIL license gate, term-proxy flags (±7d), USER_EXPLICIT_CONSTANT tagged is_synthetic_or_manual. record_macro_rate() enforces storage entitlement and immutable idempotent retries (IMMUTABLE_RATE_CONFLICT). load_published_rates() point-in-time loader.

## 2. Slice 3B.2 — Pricing, Greeks, IV
- pricing.py: Black-76 & BSM via scipy.special.ndtr (Φ(−x) as ndtr(−x)); ACT/365F exact seconds; T=0 → intrinsic; σ<1e-12 → discounted intrinsic; INVALID_INPUT on non-finite/out-of-domain; Black-76 rejects dividend_yield; non-European → CapabilityError UNSUPPORTED_EXERCISE_STYLE (422).
- greeks.py: analytical Greeks with theta_annual/theta_daily, vega_unit/vega_1pct, rho_unit/rho_1pct, delta_reference and rho_convention labels; EXPIRED / zero-vol return None Greeks with explicit status.
- iv_solver.py: quote provenance (BBO mid needs 0<bid≤ask & non-stale; LTP_EXPLICIT; explicit), strict no-arbitrage bounds, identifiability check, bracket [1e-6, 10] → 20, brentq + residual check; statuses VALID / INVALID_INPUT / OUT_OF_BOUNDS / NO_CONVERGENCE / EXPIRED / UNAVAILABLE.
- valuation.py: value_option() = price + Greeks + RateProvenance (service entry point for future /api/v1/quant routes).
- Pure-math modules verified (AST test) to import no FastAPI/SQLAlchemy/Starlette.

## 3. Verification & Observed Outputs (after final edit, PYTHONDONTWRITEBYTECODE=1)
- uv run pytest -q -> 271 passed, 1 warning (pre-existing StarletteDeprecationWarning); 0 failed, 0 skipped.
  - tests/test_sprint3b_rates_and_migration.py: 15 passed
  - tests/test_sprint3b_pricing_greeks_iv.py: 191 passed (reference values, parity ≤1e-9, BSM≡Black-76 on equivalent forward, limits, tails no NaN/Inf, domain rejection, dust clamp, ACT/365F, Greeks vs central differences for both models × ITM/ATM/OTM × CE/PE × 7d/60d, scaling & rho signs, 144-case IV grid)
  - IV grid outcome: 123 VALID (max |σ̂−σ| = 2.0e-8), 15 OUT_OF_BOUNDS (non-identifiable), 6 INVALID_INPUT (model price underflows to exactly 0) — zero fabricated IVs.
  - Prior 65 Sprint 1–3A tests unchanged and passing (incl. virtual-only isolation).
- uv run ruff check . -> All checks passed!
- uv run mypy backend -> Success: no issues found in 62 source files
- Frontend: unchanged in this slice (no TS edits).
- NOT run here: live TimescaleDB `alembic upgrade head` for 20261215_0012 (review workspace has no Docker DB) — run locally.

## 4. Scope & Governance Invariants
- No /api/v1/quant routes or UI yet (Slice 3B.5). No real RBI/FBIL data ingested; all rates in tests are synthetic fixtures. No broker/live execution code. No Redis/Kafka/QuantLib.

## 5. Requested Next Step
Review Slices 3B.1/3B.2, the planning review conditions R1–R7, and D:\Trading\AstraQuant_Sprint3B_Slice1-2.zip; issue findings or sign-off, and authorize Slice 3B.3 (volatility analytics + statistics/Hurst).
```

</details>

---

## Archive — Sprint 3A Final Report

<details>
<summary>2026-12-08 — Sprint 3A Final NULL Provenance Guard Report</summary>

```markdown
# AstraQuant — Sprint 3A Final NULL Provenance Guard Report
Date: 2026-12-08 | Phase: Sprint 3A (Migration 0011 Explicit NULL & Sentinel CHECK Completed) | Status: STOPPED FOR PRINCIPAL ARCHITECT SIGN-OFF BEFORE SPRINT 3B

## 1. Corrections Implemented (Strictly Within Sprint 3A)
1. **Forward-Only Migration `20261208_0011` (`IS NOT NULL` Provenance Guard):**
   - Created forward-only Alembic migration `20261208_0011_sprint3a_tick_null_guard.py` revising `20261208_0010` without altering applied migrations `0006`–`0010`.
   - Downgrades any `VERIFIED` rows failing NULL/blank/sentinel rules to `UNVERIFIED`, and updates `ck_monthly_tick_verified_requires_ref` in both the migration and `MonthlyIndexTickDeterminationModel` to explicitly enforce `source_reference IS NOT NULL` and `observation_source IS NOT NULL` alongside `LENGTH(TRIM(...)) > 0` and `NOT IN ('UNKNOWN', 'N/A', 'NONE')`, preventing three-valued SQL `UNKNOWN` evaluation.
   - Safe non-destructive `downgrade()` restores `20261208_0010` CHECK constraint without deleting or promoting rows.
   - Added `test_migration_0011_explicit_null_and_sentinel_provenance_guards` in `tests/test_database_and_migrations.py` directly asserting `IS NOT NULL` in reflected CHECK SQL and testing all 10 forbidden `VERIFIED` insertions (`NULL`, blank, `UNKNOWN`, `N/A`, `NONE` in both columns), valid `VERIFIED` insertion, unavailable `UNVERIFIED` insertion, and safe downgrade/re-upgrade.
2. **Prior Sprint 3A Controls Preserved:**
   - Staggered `NSE/FAOP/70616` lot transitions, fail-closed `exchange_sessions` holiday checks, `UNVERIFIED` strike provenance post-`55756`, final-session monthly `FUTIDX` tick validation, snapshot-vs-monthly alignment checks, and honest `NEATFO` parser status.

## 2. Verification & Observed Outputs (Post Final Edits)
- **Backend Automated Suite (`PYTHONDONTWRITEBYTECODE=1`):**
  - `uv run pytest -q` -> `65 passed, 1 warning in 16.98s` (`StarletteDeprecationWarning` on httpx client; 0 failures, 0 skipped).
  - `uv run ruff check .` -> `All checks passed!`
  - `uv run mypy backend` -> `Success: no issues found in 54 source files`
- **Frontend Automated Suite:**
  - `npm run typecheck` (`tsc --noEmit`) -> Exit `0`; `npm run lint` (`eslint .`) -> Exit `0`; `npm test` (`vitest run`) -> `Test Files 1 passed (1)`, `Tests 7 passed (7)` (`275ms`); `npm run build` (`next build`) -> Exit `0`, `8/8` static routes compiled (`/`, `/_not-found`, `/capabilities`, `/contracts`, `/data-health`, `/instruments`).
- **Live PostgreSQL / TimescaleDB Verification (`5433 -> 5432`):**
  - `uv run alembic upgrade head` -> `Running upgrade 20261208_0010 -> 20261208_0011`; `uv run alembic current` -> `20261208_0011 (head)`.

## 3. Requested Next Step
Review the updated Sprint 3A implementation, migration `20261208_0011`, tests, updated documentation, and `D:\Trading\AstraQuant_Sprint3A.zip`, issue Sprint 3A sign-off, and authorize **Sprint 3B**.
```

</details>

---

## Archive — Sprint 2, Sprint 1 & Sprint 0 Reports

<details>
<summary>2026-12-08 — Sprint 2 Report</summary>

```markdown
# AstraQuant — Sprint 2 Final Principal Architect Correction Report
Date: 2026-12-08 | Phase: Sprint 2 (Final Review Corrections Completed & Verified) | Status: STOPPED FOR SPRINT 2 SIGN-OFF & SPRINT 3 AUTHORIZATION

## 1. Corrections Implemented (Strictly Within Sprint 2 Scope)
All four remaining Principal Architect review findings have been implemented and verified alongside prior Sprint 2 guarantees:

1. **Sequence-Gap Stream Isolation:**
   - `backend/app/db/models.py`, `backend/app/ingestion/qa.py`, & Alembic `20261208_0004`: Persisted explicit `dataset_type` stream identity alongside `source_id` and `canonical_symbol` on every `DataQualityEventModel` row.
   - `backend/app/domain/capabilities.py`, `backend/app/api/v1/capabilities.py`, `backend/app/api/v1/market_data.py`, `backend/app/api/v1/data_health.py`: Scoped `unresolved_gap_streams` invalidation per `dataset_type`—an `L1` `tick_trades` gap invalidates only trade-print features/reads (leaving `L2` depth and `L3` book state available), while an `L3` `l3_orderbook_events` gap invalidates only `L3` features/reads.
   - `backend/app/ingestion/pipeline.py`: Scoped `record_stream_resynchronization()` explicitly by `(source_id, dataset_type, canonical_symbol)` so an `L3` resync never resolves an `L1` trade gap, preserving all original `SEQ_GAP` and `RESYNC_COMPLETED` audit history.
2. **Explicit Option-Chain Capability:**
   - `backend/app/domain/capabilities.py`, `backend/app/db/models.py`, & Alembic `20261208_0004`: Added explicit `option_chain_available` and normalized `supported_option_chain_cadences_sec` (`60s` baseline, `300s`, sub-minute `<60s`) plus `FeatureCapability.OPTION_CHAIN_SNAPSHOTS`, `supports_option_chain()`, and `require_option_chain()`—never inferred from `OHLCV`/`L1`/`L2`/`L3` tiers.
   - `backend/app/ingestion/file_adapter.py`, `fixtures.py`, `pipeline.py`, `backend/app/api/v1/market_data.py`, & `backend/app/storage/duckdb_engine.py`: Enforced explicit capability verification and cadence support before both ingestion (`LocalFileMarketDataAdapter`, `SyntheticMarketDataAdapter`, `IngestionPipeline`) and TimescaleDB/Parquet read paths (`/api/v1/market-data/option-chain`, `/datasets/{source_id}/preview`, `DuckDBQueryEngine`), alongside `ProviderEntitlement.require_display_allowed()`.
   - `backend/app/storage/duckdb_engine.py` (`_validate_dataset_capability()`, `query_dataset_preview()`, `query_option_chain_subminute()`), `backend/app/api/v1/market_data.py` (`preview_parquet_dataset()`): Enforced cadence-aware `option_chain_subminute` Parquet preview (`cadence_sec` filtering to `supported_option_chain_cadences_sec`, explicit `CapabilityError`/HTTP `422` rejection for unsupported or revoked cadences, and contractual `permitted_display` enforcement so historical Parquet records cannot bypass current capability restrictions).
   - Updated `/api/v1/data-capabilities` and `frontend/src/components/CapabilityCoveragePanel.tsx` to render explicit option-chain availability, verified cadences, distinct verification vs. contractual approval statuses, and stream-scoped sequence-gap banners.
3. **Preserve Authoritative Exchange Event Ordering:**
   - `backend/app/storage/parquet_store.py` (`_sort_partition_table()`) & `backend/app/storage/duckdb_engine.py`: Preserved `sequence_number ASC` primary ordering for `L3` MBO events and `(exchange_seq_id IS NULL) ASC, exchange_seq_id ASC` primary ordering for sequenced `tick_trades` across Parquet writes and DuckDB previews, never reordering exchange sequence events by `ts_exchange_ns` when timestamp anomalies occur (which remain logged by QA), with documented deterministic ordering and stable retries for unsequenced datasets.
4. **Atomic Multi-Date Parquet Batches & Committed-Manifest Batch Visibility:**
   - `backend/app/storage/parquet_store.py` (`_write_partitioned_rows()`): Implemented 3-phase multi-date atomic writes—staging and SHA-256 hashing all partitions before preflighting every target file, promoting only after all partition checks pass, preserving identical retry idempotency, never overwriting existing immutable files, and rolling back any newly promoted files plus all staging files on conflict or I/O failure.
   - `backend/app/db/models.py`, Alembic `20261208_0005`, `backend/app/ingestion/pipeline.py`, `backend/app/storage/duckdb_engine.py`, `backend/app/api/v1/data_health.py`, `backend/app/main.py`, & `frontend/src/components/DataHealthPanel.tsx`: Introduced `ingestion_batches.publication_status` (`STAGED`, `COMMITTED`, `ROLLED_BACK`, `ORPHANED`), eliminated directory-glob Parquet discovery in `DuckDBQueryEngine` so analytical queries read exclusively from `COMMITTED` DB manifests, added fresh-session server commit outcome verification (`_reconcile_failed_commit_outcome()`) on commit exceptions (preserving Parquet files when server commit succeeded or DB is unreachable, and safely cleaning only unreferenced failed-batch files on confirmed rollback), added startup and on-demand orphan reconciliation (`reconcile_orphaned_parquet_batches` moving uncommitted orphans into `_quarantine/` without touching valid committed data), and surfaced incomplete/orphaned artifacts in `/api/v1/data-health` and `DataHealthPanel`.
5. **Documentation Updated:**
   - `docs/MARKET_DATA_PORT_SPECIFICATION.md`, `docs/DATA_QUALITY_SPECIFICATION.md`, `docs/PARQUET_DUCKDB_STORAGE.md`, `docs/DATABASE_SCHEMA.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/SPRINT2_ACCEPTANCE_REPORT.md`, `docs/ARCHITECT_HANDOFF_REPORT.md`, `TASKS.md`, `README.md`, and `for Zip.md`.

## 2. Verification & Observed Outputs
- **Backend Automated Suite (post final Python/test edit, `PYTHONDONTWRITEBYTECODE=1`):**
  - `uv run pytest -q` -> `54 passed, 1 warning in 21.34s` (0 failed, 0 skipped; covers `tests/test_sprint2_final_corrections.py` including Tests A, B, and C for ambiguous commit outcome safety, committed-manifest visibility, PG rollback isolation, startup orphan reconciliation, cadence-aware option-chain preview, stream-isolated gaps, exchange sequence ordering, and multi-date batch atomicity, plus `tests/test_virtual_only_isolation.py`).
  - `uv run ruff check .` -> `All checks passed!`
  - `uv run mypy backend` -> `Success: no issues found in 41 source files`
  - Python bytecode cleanup (`backend/`, `tests/`) -> `REMAINING_CACHE_COUNT: 0`.
- **Frontend Automated Suite (post final TypeScript edit):**
  - `npm run typecheck` (`tsc --noEmit`) -> Exit 0 (`strict: true`, 0 errors).
  - `npm run lint` (`eslint .`) -> Exit 0 (0 errors, 0 warnings).
  - `npm test` (`vitest run`) -> `Test Files 1 passed (1)`, `Tests 6 passed (6)` in `src/__tests__/components.test.tsx`.
  - `npm run build` (`next build`) -> Exit 0; compiled in `3.9s`, generated `7/7` static pages (`/`, `/_not-found`, `/capabilities`, `/data-health`, `/instruments`).
- **Live PostgreSQL / TimescaleDB Verification (`astraquant_timescaledb`, `timescale/timescaledb:2.20.3-pg16`, port `5433 -> 5432`):**
  - `uv run alembic upgrade head` -> `Running upgrade 20261208_0004 -> 20261208_0005`; `uv run alembic current` -> `20261208_0005 (head)`.
  - Re-seeded `10` synthetic batches cleanly (`SEEDED_BATCHES: 10`), then ran `with TestClient(create_app())` (lifespan reconciliation + live TimescaleDB):
    - `GET /api/v1/data-health` -> `200`, `status='ok'`, `batches=10`, `orphans=0`, committed Parquet row counts (`tick_trades=5`, `bbo_quotes=7`, `l2_orderbook_snapshots=4`, `l3_orderbook_events=4`, `option_chain_subminute=8`)
    - `GET /api/v1/market-data/datasets/{l3_source_id}/preview?dataset_type=l3_orderbook_events` -> `200` (`4` rows)
    - `GET /api/v1/market-data/datasets/{ohlcv_source_id}/preview?dataset_type=option_chain_subminute&cadence_sec=10` -> `200` (`8` rows).

## 3. Scope, Non-Execution & Governance Invariants
- Sprint 0 and Sprint 1 remain Approved; Sprint 2 awaits Principal Architect sign-off; Sprint 3 has NOT been started and approved roadmap milestones remain intact.
- Zero live broker integrations, zero order-execution routes or credentials, zero fabricated real market data (all seeded datasets explicitly `is_synthetic=True`), and zero weakened `VIRTUAL_ONLY` safeguards.

## 4. Requested Next Step
Review the updated Sprint 2 implementation, regression tests, documentation, and `D:\Trading\AstraQuant_Sprint2.zip`, issue Sprint 2 sign-off, and authorize **Sprint 3**.
```

</details>

---

## Archive — Sprint 1 & Sprint 0 Reports

<details>
<summary>2026-12-07 — Sprint 1 & Sprint 0 Reports</summary>

- Sprint 1 live PostgreSQL/TimescaleDB verification (`5433 -> 5432`, Alembic `20261207_0001`), readiness fix, `for Zip.md` safe packaging, and initial Sprint 1 scaffold.
- Sprint 0 documentation, `ADR-001` through `ADR-005`, archival of original plan to `docs/archive/ORIGINAL_FULL_IMPLEMENTATION_PLAN.md`, and `docs/REQUIREMENTS_TRACEABILITY_REPORT.md`.

</details>
