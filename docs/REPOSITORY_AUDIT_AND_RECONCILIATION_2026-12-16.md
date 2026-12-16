# AstraQuant: Repository Audit and Reconciliation Report

**Date:** 2026-12-16
**Status:** Audit record. Changes nothing in approved documents or code. Decisions it asks for are listed in §9; none is assumed.
**Authority model applied (owner instruction, 2026-12-16):** the Master Project Blueprint (`docs/PRODUCT_VISION.md`) is the long-term product vision and is non-authoritative for implementation. `MASTER_ARCHITECTURE.md`, `IMPLEMENTATION_ROADMAP.md`, the ADRs, approved specifications and the decision register are authoritative for implementation governance.
**Previous reconciliation:** `PRODUCT_VISION_RECONCILIATION.md` (conflicts C1–C6, gaps G1–G13, decisions D1–D5). This report re-checks it against today's baseline and adds new findings.

---

## 1. Baseline audited
| Item | Value |
|---|---|
| Branch / HEAD on the owner's PC | `by-agents` at `7eac5ec` ("feat: add multi-agent governance framework, git hooks, and safety scripts"); parent `a6a3bbe` (decision closure) |
| Approved code baseline | Slice 3B.5 on `Claude-version` (`fa5982d`); 3B.1–3B.5 approved (D1) |
| Other branches | `main`, `development`; no tags |
| Copy audited | Device files staged to the build container (Linux). Git commands were read from `.git` metadata files only; `device_bash` is unavailable on the PC |

## 2. Checks run (in the container, on the staged copy)
| Check | Result |
|---|---|
| `uv run pytest -q -p no:cacheprovider` | 978 passed, 1 warning (671 product tests + 307 governance tests, after this round's governance corrections) |
| `uv run ruff check .` | All checks passed |
| `uv run mypy backend` | No issues in 70 source files |
| Route methods (`backend/app/api/v1/*.py`) | 21 `@router.get`; no POST/PUT/PATCH/DELETE |
| Broken relative Markdown links in `docs/` | 0 |
| `TODO` / `FIXME` in `backend/` | None |
| Broker/execution SDKs in `pyproject.toml` / `package.json` | None |
| `.claude/` on the PC | **Absent** (install bundle not yet run) |
| `core.hooksPath` in `.git/config` | **Not set** (git hooks inactive) |
| Frontend checks, PC verify script | Not run this round (no frontend change; PC verification needs the `.claude` install first) |

## 3. Document inventory and status lines
| Document | Header status | Assessment |
|---|---|---|
| `MASTER_ARCHITECTURE.md` | "Awaiting Architect Sign-Off" | Stale (C6) |
| `IMPLEMENTATION_ROADMAP.md` | Updated by D1 | Current |
| `ORDERFLOW_SPECIFICATION.md` | Conditionally accepted (D4) | Current; see C-NEW-2 |
| `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` | Draft | Stale (C6) |
| `RESEARCH_METHODOLOGY.md` | Draft | Stale (C6) |
| `SPRINT2_ACCEPTANCE_REPORT.md` | "Awaiting Principal Architect Review" | Stale (C6) |
| `SPRINT3_ACCEPTANCE_REPORT.md` | "Awaiting … Sign-Off" | Stale (C6) |
| `SPRINT3B_REFERENCE_RATE_RESEARCH.md` | Awaiting independent architect | Stale (C6) |
| ADR-001, 002, 004, 005 | Accepted | Current |
| ADR-003 | Proposed (accepted by D2; file deliberately unedited) | Recorded in the register |
| ADR-006, ADR-007 | Proposed | Stale (C6); implementing slices approved |
| `PRODUCT_VISION.md` | Non-authoritative vision (D5) | Current |
| `docs/governance/*` | GOV-1 PROPOSED | Awaiting owner |

Per the owner's instruction these lines are **not edited**. Correcting them is decision OD-6.

## 4. Product vision check
`PRODUCT_VISION.md` retains broker-connected trading as an intended long-term capability (Stage 4 and §17, "eventually, broker-connected live trading", as a separately authorized phase). Nothing in this round removes or weakens it, and nothing implements it.

## 5. Conflicts

| ID | Conflict | Status | Proposed handling |
|---|---|---|---|
| C1 | Permanent wording ("never", "all environments") in ADR-003, `AGENTS.md` §1.1, `MASTER_ARCHITECTURE.md` §1/§5.1, `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` §2.3 vs the vision's future broker trading | Open (D2 settled the current phase only) | No edit now. A future execution ADR, authorized separately, amends the wording. Owner confirms (OD-3) |
| C2 | "No conventional indicators" vs ATR/ADX as regime inputs | Open, no action needed now | Future regime spec |
| C3 | Navigation lists | Deferred (D3) | Sprint 4 adds only the views it needs |
| C4 | `session_id` on OHLCV | Open | Query-time resolution, no migration |
| C5 | NSE session constants in approved `volatility.py` and in `ORDERFLOW_SPECIFICATION.md` §3.3 | Open | Sprint 4 code uses `exchange_sessions` (math spec P6); `volatility.py` unchanged, recorded as Sprint 9 debt |
| C6 | Stale status lines (§3) | Open | OD-6 |
| **C-NEW-1** | NSE Data Usage and Data Sharing Policy §7.4: data may not be provided for "virtual trading or simulation" (summary of the policy text) vs the vision's backtesting and virtual trading | **New** | Ask NSE Data in writing before any purchase (provider evaluation §6) |
| **C-NEW-2** | `ORDERFLOW_SPECIFICATION.md` §3.1 lists L3 match events as `OBSERVED`; D-S2 requires `INFERRED` | **New** (D-S2 governs) | Math spec P1 and proposed ADR-008; the baseline text is not edited |
| **C-NEW-3** | `L3OrderEventRecord.sequence_number` is required (≥ 1), but NSE historical files carry no sequence numbers | **New** | Domain change DC-3 in slice 4.1 or 4.5 |
| **C-NEW-4** | `ORDERFLOW_SPECIFICATION.md` §2.2 stores quantities in units; NSE files report lots | Compatible | Convert with `lot_size_history` (math spec P5) |
| **C-NEW-5** | `AGENTS.md` lists XGBoost and other ML libraries as approved stack; they are not installed | Not a conflict (ADR-005 deferrals) | None |

## 6. Missing requirements and gaps
| ID | Gap | When needed |
|---|---|---|
| G2–G11 | From the previous reconciliation (decision taxonomy, strategy schema, risk gate, backtesting spec, regime engine, virtual trading spec, multi-asset adapters, layer map, security/secrets, monitoring) | Sprints 5–9 as planned |
| G12 | Multi-agent governance | **Addressed** by GOV-1 (awaiting approval) |
| G13 | Broker execution architecture | Only after separate owner authorization |
| G-REF-1 | Procedure to populate and verify tick-size, lot-size and session history for a historical range | Before slice 4.5 |
| G-API-4 | `SPRINT4_API_CONTRACTS.md` | Slice 4.3 |
| G-PLAN-4 | `SPRINT4_IMPLEMENTATION_PLAN.md` (task breakdown per slice) | After Sprint 4 is authorized |
| G-LIC-1 | Written licence answers from NSE Data & Analytics | Before any purchase (D-S1) |

## 7. Governance state
- GOV-1 delivered (agents, governance documents, guards, git hooks). The Principal Architect reviewed it independently in four rounds (`docs/governance/reviews/`). Recommendation: CONDITIONAL APPROVAL; summary in `GOV-1_CORRECTIONS_AND_VERIFICATION.md`.
- Not yet active on the PC: `.claude/` (agents and hook settings) is not installed, and `core.hooksPath` is not set.
- Authoritative controls are owner-side (KNOWN_RISKS G-2): remote branch protection, clean-checkout verification, diff review. Their existence was not verified (no access to the Git host).

## 8. Assumptions
| ID | Assumption |
|---|---|
| A-1 | The staged copy equals the PC working tree at `7eac5ec` plus this round's uncommitted changes. |
| A-2 | The blueprint text in `PRODUCT_VISION.md` matches the root `Master Project Blueprint.md` (compared in this audit; no differences in substance found). |
| A-3 | NSE documents were read through an automated summarizing fetch; figures must be re-checked against the PDFs. |
| A-4 | NSE F&O modification priority rule (A-OM-1) is unverified. |
| A-5 | Jiffies epoch timezone (DR-1) is unverified. |
| A-6 | Remote branch protection status is unknown. |

## 9. Decisions requiring the owner's approval
| ID | Decision | Recommendation |
|---|---|---|
| OD-1 | Approve GOV-1 under the Principal Architect's conditions | Approve after OD-2 and the PA-05 smoke test |
| OD-2 | Confirm (or set up) remote branch protection on `main`, `development`, `Claude-version`, `by-agents` | Yes |
| OD-3 | Confirm that C1's permanent wording stays until a future execution ADR | Yes |
| OD-4 | Run `INSTALL.cmd`, activate git hooks, run the PA-05 smoke test | Yes |
| OD-5 | Tag the approved baseline (for example `v3b5-approved` on `fa5982d`) | Yes |
| OD-6 | Correct the stale status lines in §3 (owner-authorized documentation edit) | Yes, as one docs-only change |
| OD-7 | Approve the Sprint 4 preparation documents (architecture, data requirements, math spec, test strategy, provider evaluation, acceptance criteria) | Approve after independent review of the math spec (D-S3) |
| OD-8 | Approve the domain contract changes DC-1 to DC-4 for slice 4.1/4.5 | DC-1, DC-2 for 4.1; DC-3, DC-4 with 4.5 |
| OD-9 | Decide proposed ADR-008 | Accept |
| OD-10 | Send the NSE licence questions and request a sample | Yes, before any purchase |
| OD-11 | Middleware extension for new API prefixes (O-ARCH-1) | Separate module, no change to approved middleware |
| OD-12 | Accept PA-23 as fixed or order a fifth verification round | Accept, re-verify at the next governance round |
| OD-13 | Authorize Sprint 4 slice 4.1 | Only after OD-1, OD-7, OD-8 |
