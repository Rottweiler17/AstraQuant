# Sprint 4 Slice 4.4: Independent Review (Order-Flow Frontend Views)

Date: 2026-12-17 | Slice: 4.4 (frontend, synthetic only) | Process: DEC-2026-12-17-DEL
Reviewers: frontend/QA/security reviewer (round 1); independent reviewer acting as Principal Architect (round 2). Read-only reviews.

## Scope
frontend/src/lib/orderflowTypes.ts, frontend/src/lib/orderflowApi.ts, frontend/src/components/orderflow/{OrderFlowCommon,FootprintPanel,DeltaCvdPanel,VolumeProfilePanel,OrderFlowWorkbench}.tsx, frontend/src/app/orderflow/page.tsx (all new); frontend/src/components/AppShell.tsx (one navigation item, `/orderflow`); frontend/src/__tests__/orderflow.test.tsx (new; fixtures are the slice 4.3 backend golden files). No new dependency: frontend/package.json and the lock file are unchanged.

## Round 1 (frontend/QA/security): CONDITIONAL

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| S44-01 | MAJOR | No recorded decision for not adding Lightweight Charts (acceptance §5 item 1) | Closed: DEC-2026-12-17-S44 (Principal Architect, under DEC-2026-12-17-DEL) |
| S44-02 | MAJOR | Production build not verified by the reviewer | Closed: the Principal Architect ran `npm run build` (passes, /orderflow listed) |
| S44-03 | MINOR | Unknown method beside OBSERVED labelled observed | Fixed: observed only when every method is OBSERVED; tests |
| S44-04 | MINOR | "Computed at" was the client time; no freshness | Fixed: data cut-off, freshness and "Received at (client)"; tests |
| S44-05 | MINOR | Views did not name the instrument or request | Fixed: instrument, session or range, bar size in the strip |
| S44-06 | MINOR | CVD scale label | Fixed: "scale max / min" |
| S44-07 | MINOR | Cleared fields fell back to backend defaults silently | Fixed: Run disabled while a field is empty; effective parameters shown; tests |
| S44-08 | MINOR | Footprint rows only for traded prices | Fixed: every tick between high and low, safe fallback (unknown tick, off-grid, more than 400 rows); tests |
| S44-09 | MINOR | Profile unknown share shown as "not computed" | Fixed: "n/a (side-agnostic)" |
| S44-10 | MINOR | Timeframe select active under EXACT_TICK | Fixed: shown and sent only for INFERRED_COARSE; tests |
| S44-11 | MINOR | Test gaps | Fixed: delta and range-profile requests, order-match view (D-S2), 500 without body, degraded nodes, unavailable initial balance, formatting edges |
| S44-12 | INFO | 200-response shape check covers status and reasons only | Accepted (Principal Architect) |
| S44-13 | INFO | Tests import fixtures from tests/golden outside frontend/ | Accepted: verify_and_package.cmd runs npm in the full checkout |

## Round 2 (Principal Architect): CONDITIONAL, then APPROVED
Verified S44-03..S44-11 in code and tests and ran typecheck, lint, Vitest and build. Ruled S44-01 within delegated authority (MASTER_ARCHITECTURE §1/§5.3 approve "Lightweight Charts and custom chart primitives initially"; D-S5 approves but does not require the library; no cost, licence, scope or protected-file change). Blocking condition C1: record DEC-2026-12-17-S44 with the deferral fields; done.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| PA44-01 | MINOR | Shared "Computed at {client time}" line above order-flow results | Fixed: order-flow views use their own state view; tested that "Computed at" is absent |
| PA44-02 | MINOR | Mixed-basis labels named parts that were not present | Fixed: label lists OBSERVED / INFERRED / SIDE UNKNOWN / UNRECOGNISED as present; tests |
| PA44-03 | MINOR | Footprint/delta/CVD fidelity is a frontend constant | Fixed: labelled "(engine definition)" |
| PA44-04 | INFO | Range profile asked for a session date | Fixed: hint text for the range profile |

Decision: C1 met, so slice 4.4 is APPROVED (no re-review required by the Principal Architect).

## Checks (container)
`npm run typecheck`, `npm run lint` (0 problems), `npm test` (61 passed: 19 earlier + 42 order-flow), `npm run build` (passes; /orderflow 8.94 kB).
