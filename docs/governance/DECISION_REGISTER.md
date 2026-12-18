# AstraQuant — Decision Register

**Purpose:** One place for binding owner and architect decisions that are not themselves ADRs, with their source and the documents they affect. ADRs remain the record for architectural decisions; this register points to them where relevant.
**Location:** moved from `docs/DECISION_REGISTER.md` to `docs/governance/DECISION_REGISTER.md` by the governance setup round (2026-12-16); the old path keeps a pointer.
**Authority:** The project owner is the final authority. Entries are recorded as decided; nothing here authorizes work beyond the scope stated in each entry.

---

## Index

| ID | Date | Decision | Status |
| :--- | :--- | :--- | :--- |
| DEC-2026-12-16-GET | 2026-12-16 | Quant compute endpoints are `GET` only, keeping the Sprint 1 read-only route invariant | Decided (owner, Slice 3B.5) |
| D1 | 2026-12-16 | Slice 3B.5 approved, including corrections R13, R14 and R15 | Decided |
| D2 | 2026-12-16 | ADR-003 accepted as binding for the current development phase | Decided |
| D3 | 2026-12-16 | Final canonical navigation reconciliation deferred | Decided |
| D4 | 2026-12-16 | `ORDERFLOW_SPECIFICATION.md` conditionally accepted | Decided |
| D5 | 2026-12-16 | Product vision stored as non-authoritative `docs/PRODUCT_VISION.md` | Decided |
| D-S1 | 2026-12-16 | Evaluate NSE Historical Order & Trade Data first; no purchase, adapter, ingestion or commercial use before full licence verification | Decided |
| D-S2 | 2026-12-16 | Order-match-derived aggressor side is `INFERRED`, with its own method; never `OBSERVED` | Decided |
| D-S3 | 2026-12-16 | Sprint 4 order-flow mathematical specification completed and independently reviewed before engines | Decided |
| D-S4 | 2026-12-16 | Compute derived order-flow results on read; no migration `0013` in the initial Sprint 4 slices | Decided |
| D-S5 | 2026-12-16 | Lightweight Charts approved for the Sprint 4 frontend slice, subject to dependency, version and licence review | Decided |
| D-S6 | 2026-12-16 | Sprint 4 slicing 4.1–4.5 accepted | Decided |
| GOV-1 | 2026-12-16 | Multi-agent engineering governance (agents, governance docs, hooks) | Decided (owner, 2026-12-17) |
| DEC-2026-12-17-S41 | 2026-12-17 | Sprint 4 math spec revision 3, P1–P9, ADR-008, domain changes DC-1/DC-2/DC-5 approved; slice 4.1 authorized (synthetic data only) | Decided (owner) |
| DEC-2026-12-17-DEL | 2026-12-17 | Standing engineering delegation: agents accept slices and proceed through the approved Sprint 4 roadmap; owner approval only at listed boundaries | Decided (owner) |
| DEC-2026-12-17-OARCH1 | 2026-12-17 | O-ARCH-1: register the existing, unchanged `QuantNoStoreMiddleware` in `main.py` for `/api/v1/orderflow` and `/api/v1/volume-profile` | Decided (owner) |
| DEC-2026-12-17-S44 | 2026-12-17 | Slice 4.4 order-flow views use custom SVG/HTML chart primitives; Lightweight Charts deferred (no dependency added) | Decided (Principal Architect, under DEC-2026-12-17-DEL) |
| DEC-2026-12-17-DS4L | 2026-12-17 | Compute-on-read latency: keep compute on read through 4.4; decide persistence at 4.5 on a licensed sample | Decided (owner) |

Source for D1–D5 and D-S1–D-S6: owner message "AstraQuant — Owner Decision Resolution", 2026-12-16, responding to `PRODUCT_VISION_RECONCILIATION.md` and `SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md`.

---

## Product and architecture decisions

### D1 — Sprint 3B.5 approval
- **Decision:** APPROVED, including corrections R13, R14 and R15. Slices 3B.1–3B.5 are approved and closed.
- **Evidence of record (unchanged):** `scripts\verify_and_package.cmd` 2026-12-16 13:52:47–13:58:05 IST, all 23 steps exit 0; pytest 671 passed; ruff clean; mypy clean (70 files); frontend typecheck/lint pass; Vitest 19 passed; build 9/9; Alembic head `20261215_0012`. R13–R14 were accepted as implemented by the independent architect pending final review; R15 approval is this owner decision, with no separate independent re-review recorded.
- **Documents updated:** `TASKS.md`, `IMPLEMENTATION_ROADMAP.md`, `SPRINT3B_ARCHITECT_REVIEW.md` (§15), `ARCHITECT_HANDOFF_REPORT.md`, plus the status lines of `README.md`, `SPRINT3B_IMPLEMENTATION_PLAN.md`, `SPRINT3B_MATHEMATICAL_SPECIFICATION.md`, `SPRINT3B_API_CONTRACTS.md`, `SPRINT3B_TEST_STRATEGY.md`, `FRONTEND_ARCHITECTURE.md`, `REQUIREMENTS_TRACEABILITY_REPORT.md`.

### D2 — ADR-003 (virtual trading only)
- **Decision:** ACCEPTED as binding for the current development phase. No broker order execution is authorized in current sprints.
- **Long-term:** the product vision includes separately authorized broker connectivity and live execution. A future ADR must define that architecture: isolation, credentials, security, risk controls, testing and production approval.
- **Constraint:** ADR-003 itself is not edited now (its header still reads "Proposed"; this register is the record of its acceptance).

### D3 — Frontend navigation
- **Decision:** DEFER the final canonical navigation reconciliation (`PRODUCT_VISION.md` §19 vs `MASTER_ARCHITECTURE.md` §5.3).
- **Rule meanwhile:** `MASTER_ARCHITECTURE.md` is the implementation authority. Introduce only views required by authorized sprint scope.

### D4 — `ORDERFLOW_SPECIFICATION.md`
- **Decision:** CONDITIONAL ACCEPTANCE. It is the baseline for Sprint 4 and must be clarified through `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` before order-flow engine implementation.
- **Constraint:** existing mathematical conventions are not silently changed; any change must be proposed explicitly.

### D5 — Product vision
- **Decision:** APPROVED for storage as `docs/PRODUCT_VISION.md`, clearly marked non-authoritative. `MASTER_ARCHITECTURE.md`, the ADRs, approved specifications and `IMPLEMENTATION_ROADMAP.md` remain authoritative for implementation governance.

---

## Sprint 4 decisions

### D-S1 — Provider
- Evaluate **NSE Historical Order & Trade Data** (NSE Data & Analytics, FAO segment) first.
- **No purchase, live adapter, ingestion or commercial use** until licensing, storage, display, derived-analytics and research permissions are all verified.
- Synthetic fixtures may be used for engineering and mathematical tests.

### D-S2 — Aggressor classification from order matching
- Classification derived from order matching must have **its own explicit classification method** and be labelled **`INFERRED`**. It must **never** be labelled `OBSERVED`.
- Assumptions and limitations must be documented, including order modifications (time-priority changes), auctions (pre-open / call auction trades have no aggressor), missing events and sequence gaps (which yield `UNKNOWN` or `DEGRADED`, never a guessed side).
- The method name is fixed in `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` (working name `INFERRED_ORDER_MATCH`); the enum is not changed until slice 4.1 is authorized.

### D-S3 — Mathematical specification
- Complete `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` and have it independently reviewed **before** implementing any engine.

### D-S4 — Persistence
- Compute derived order-flow results on read initially. **No migration `0013`** in the initial Sprint 4 slices.
- Reconsider persistence only when justified by measured performance and separately authorized.

### D-S5 — Lightweight Charts
- Approved for the Sprint 4 frontend slice (4.4), subject to review of the dependency, its version and its licence before it is added.

### D-S6 — Sprint 4 slicing
| Slice | Scope |
| :--- | :--- |
| 4.1 | Mathematical specification, classification, footprint, delta and CVD engines using synthetic fixtures |
| 4.2 | Volume profile engine, including `EXACT_TICK` and `INFERRED_COARSE` |
| 4.3 | Persistence decision review and read-only API integration; no migration unless separately approved |
| 4.4 | Frontend integration using Lightweight Charts |
| 4.5 | Real-data adapter only after a provider and its licensing are approved |

### DEC-2026-12-17-OARCH1 — Guards for the order-flow API (O-ARCH-1)
- Source: owner's choice "Register guards in main.py" on the decision card of 2026-12-17 (15:42 IST).
- Decided: `backend/app/main.py` (approved 3B.5 code) may register the existing `QuantNoStoreMiddleware`, unchanged, for the two new prefixes, so every response there (including 405, 404 and CORS preflight) carries `Cache-Control: no-store, private` and `Pragma: no-cache`. No other change to `main.py`; the quant middleware classes and handlers are unchanged.
- The query-size guard (8 KiB) and the sanitized 422/500 envelopes for the new routes live in the route class of `backend/app/api/v1/orderflow.py`.
- Recorded residual (slice 4.3 review, S43-SEC-09): the global 500 handler in `main.py` still covers `/quant` only; extending it would need a further owner decision.

---

## Governance decisions

### GOV-1 — Multi-agent engineering governance
- **Source:** owner message "AstraQuant — Multi-Agent Engineering Governance Setup", 2026-12-16.
- **Proposed content:** seven Claude Code agents in `.claude/agents/` (principal-architect, implementation-lead, quant-reviewer, market-data-reviewer, security-reviewer, qa-reviewer, frontend-reviewer); governance documents in `docs/governance/`; the Claude Code PreToolUse guard (`.claude/settings.json`, `scripts/governance/claude_pre_tool_guard.py`); git hooks in `.githooks/`; the protected-paths list `scripts/governance/protected_paths.txt`; `CLAUDE.md`.
- **Status:** **DECIDED — APPROVED by the owner on 2026-12-17** (decision card "Approve the governance setup and start Sprint 4 slice 4.1?", option "Approve all, start 4.1"). The approval covers the Principal Architect's conditions: the owner confirmed remote branch protection on `main`, `development`, `Claude-version`, `by-agents` as part of that option; PC verification after the `.claude` install passed (2026-12-17 00:15–00:20 IST, 23/23 steps); PA-23 accepted as fixed; KNOWN_RISKS G-2 accepted.
- **Owner actions to activate:** approve GOV-1; run `git config core.hooksPath .githooks`; trust the folder in Claude Code; optionally tag the approved baseline (see `AGENT_GOVERNANCE.md` §8.1).
- **Not changed:** approved engines, migrations, providers, ADR files, Sprint 4 status.
- **Principal Architect review (recommendation only, not an approval):** four read-only rounds, recorded in `docs/governance/reviews/` (initial review, verification rounds 1–4) and summarised in `GOV-1_CORRECTIONS_AND_VERIFICATION.md`. Final recommendation: CONDITIONAL APPROVAL, with conditions: (1) owner confirms remote branch protection and the clean-checkout verify step; (2) owner runs the PA-05 smoke test on the PC; (3) owner accepts or re-verifies PA-23 (fixed after round 4); (4) owner reads the corrected KNOWN_RISKS G-2.

### DEC-2026-12-17-S41 — Sprint 4 specification approval and slice 4.1 authorization
- **Source:** owner decision card, 2026-12-17 05:15 UTC, option "Approve all, start 4.1". The option text read: approve the governance setup, the math spec rev 3, ADR-008 and DC-1/DC-2/DC-5, then build slice 4.1 on synthetic data only. The accompanying message stated that it also confirms branch protection on the four branches.
- **Decided:**
  - `SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md` revision 3 is approved as the implementation basis for slices 4.1–4.2 (D-S3 satisfied; reviews in `docs/reviews/`). Proposals P1–P9 are accepted.
  - ADR-008 (aggressor classification from order match) is accepted.
  - Domain changes approved: DC-1 (`INFERRED_ORDER_MATCH` and `NONE` in `AggressorInferenceMethod`), DC-2 (trade lineage fields), DC-5 (exact prices). This is the owner unlock of `backend/app/domain/` for these changes only.
  - Slice 4.1 is authorized: price grid, classification, footprint, imbalances, delta and CVD engines on synthetic fixtures. No database migration, no API route, no real data, no new dependency, no broker code.
- **Not decided:** DC-3, DC-4 (slice 4.5); slices 4.2–4.5; NSE purchase (D-S1 still applies).

### DEC-2026-12-17-DEL — Standing engineering delegation and automatic slice progression
- **Source:** owner message "AstraQuant — Standing Engineering Delegation & Autonomous Sprint Execution Policy", 2026-12-17 07:43 UTC (13:13 IST).
- **Decided:**
  - Within the approved Master Architecture, ADRs, specifications, roadmap and recorded decisions, routine engineering decisions are delegated to the agents: plan, implement, test, specialist review, Principal Architect review, fix, re-verify, update records, then begin the next planned slice. The owner is not asked to approve fixes, test results, review findings or technical acceptance of a slice.
  - Roles: the Principal Architect owns architecture compliance, reviews every slice, issues APPROVED / CONDITIONAL / REJECTED with evidence, decides whether a condition blocks progression, and authorizes technical progression between roadmap slices. The Implementation Lead owns implementation and corrections and never marks its own work independently approved. Specialist and QA reviewers verify corrections themselves and confirm the full suite passes.
  - Automatic progression applies to the slices in the approved roadmap (D-S6): 4.1 → 4.2 → 4.3 → 4.4. Slice 4.5 still requires verified provider licensing (D-S1).
  - A deferred finding must record its reason, impact, owner, target slice and acceptance condition.
- **Owner approval still required before:** purchases or new external costs; data-provider licences or commercial obligations; real market data without verified entitlement; changes to approved architecture or material scope expansion; unapproved changes to protected quantitative modules or security boundaries; broker connectivity or live order placement or execution; irreversible or high-impact actions outside the approved plan.
- **Records:** status is kept in `TASKS.md`, this register and `docs/ARCHITECT_HANDOFF_REPORT.md`. Git commits and checkpoints after each accepted slice are made by the owner on the PC (the agents' tooling cannot run git there).
- **Unchanged constraints:** D-S4 (no migration `0013` without separate approval), D-S5 (Lightweight Charts subject to dependency, version and licence review), DEC-2026-12-16-GET (read-only `GET` endpoints), ADR-003 (no broker execution).

### DEC-2026-12-17-S44 — Order-flow charts without Lightweight Charts in slice 4.4
- **Source:** Principal Architect ruling on finding S44-01, slice 4.4 review (`docs/reviews/SPRINT4_SLICE44_INDEPENDENT_REVIEW.md`), under the standing delegation DEC-2026-12-17-DEL.
- **Decided:** slice 4.4 renders the footprint, delta/CVD and volume-profile views with custom SVG/HTML chart primitives and adds no dependency; `frontend/package.json` and the lock file are unchanged. MASTER_ARCHITECTURE §1/§5.3 approve "Lightweight Charts and custom chart primitives initially"; D-S5 approves Lightweight Charts but does not require it. The decision adds no cost, licence, scope, security or protected-file change and is reversible.
- **Acceptance §5 item 1** ("Dependency, version and licence review recorded; TradingView attribution present") is met as: no dependency added, so no licence or attribution obligation.
- **Deferral:**
  - Reason: no view needs pan/zoom or interactive time-series charting yet.
  - Impact: the views are static SVG/HTML, with no interactive zoom.
  - Owner: Implementation Lead.
  - Target: the first view that needs interactive time-series charting, and no later than Sprint 5 planning.
  - Acceptance condition: before that view merges, the D-S5 version and licence review is recorded, the TradingView attribution notice and link are added, and the owner unlocks `frontend/package.json` and the lock file (governance §8.4).
- **Note for the owner (information, not approval):** this departs from the D-S6 slice label "Frontend with Lightweight Charts".

### DEC-2026-12-17-DS4L — Compute-on-read latency (D-S4 follow-up)
- **Source:** owner's choice "Keep compute-on-read until 4.5" on the decision card of 2026-12-17 (16:24 IST).
- **Context:** the slice 4.3 engine path measured about 37 s per million trades against the SPRINT4_ARCHITECTURE §3 budget of 2 s for 2 million trades (synthetic, container).
- **Decided:** D-S4 stands: results are computed on read and there is no migration `0013` now. The persistence question (stored per-session results versus a revised budget) is decided at slice 4.5, measured on a licensed real-data sample. The latency miss is a known, accepted gap until then.
- **Not approved:** migration `0013`; any change to the latency budget.

### DEC-2026-12-18-ADR10 — Angel One SmartAPI as the read-only OHLCV-tier provider (ADR-010)
- **Source:** owner's choice "Accept ADR-010" on the decision card of 2026-12-18 (13:09 IST), after choosing Angel One SmartAPI as a free, data-only source earlier that day.
- **Decided:** `docs/ADR/010-read-only-broker-market-data-angel-one.md` is accepted, including its clarification of ADR-003 for read-only broker market data. Angel One SmartAPI is the provider for the OHLCV tier (historical NFO index-futures candles). Only the `INFERRED_COARSE` volume profile can come from it; footprint, delta and CVD stay `UNAVAILABLE` on this source.
- **Unchanged:** D-S1 still governs tick and order data (NSE first). ADR-003: no broker execution; the adapter allows only login, logout, candle and scrip-master requests. No migration, no new dependency, no static IP.
- **Still owner-only:** reading the SmartAPI terms and approving the entitlement (`angel_one_cli approve`); putting the API key and client code in the local `.env`; running each fetch with the PIN and TOTP typed at the prompt; phase 2 (live feed) and Dhan as a later source.
- **Phase 1 build:** delegated under DEC-2026-12-17-DEL; review AO-01..AO-13 in `docs/reviews/ADR010_ANGEL_ONE_PHASE1_REVIEW.md`.

---

## Current gate
GOV-1 is approved. Under the standing delegation (DEC-2026-12-17-DEL), the agents accept slices technically and proceed through Sprint 4 slices 4.1–4.4 in order (4.1–4.4 technically accepted 2026-12-17), on synthetic data, with no migration unless separately approved, read-only `GET` routes only, and no broker code. Slice 4.5 (real-data adapter) needs verified provider licensing and an owner decision. ADR-010 accepted 2026-12-18 (DEC-2026-12-18-ADR10): the read-only Angel One candle adapter (phase 1) is built; no real data is stored until the owner approves the entitlement. Approved quantitative engines and migrations are unchanged.
