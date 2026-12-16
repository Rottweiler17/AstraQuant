# AstraQuant — Review Checklist

**Use with:** `AGENT_GOVERNANCE.md` (roles, sequence, severity) and `SPRINT_ACCEPTANCE_TEMPLATE.md` (report).
Every reviewer works read-only, cites files, lines, tests and commits, and separates what they verified from what the implementer reported. Passing tests alone never justify approval.

---

## 1. Common checklist (every reviewer)

- [ ] Read the owner authorization for this sprint/slice in `docs/governance/DECISION_REGISTER.md`; note the scope and out-of-scope list.
- [ ] Record the baseline: branch, `HEAD` commit, compared-to commit (`git log --oneline -5`, `git diff --stat <base>..HEAD`).
- [ ] Confirm the change stays inside the authorized scope; list any file outside it.
- [ ] Confirm no protected path changed without an owner unlock (`git diff --name-only <base>..HEAD` against `scripts/governance/protected_paths.txt`).
- [ ] Confirm approved calculations are unchanged (`uv run pytest -q tests/test_sprint3b4_monte_carlo_risk.py::test_approved_slices_are_unchanged`).
- [ ] For every claim in the handoff report, mark it *verified by me* or *reported by the implementer*.
- [ ] Write each finding in the §2 format; choose the higher severity when unsure.
- [ ] State what the tests do not cover.

## 2. Finding format

```markdown
### Finding QR-01
- Severity: MAJOR
- Location: backend/app/services/quant/example.py:120 (function `foo`)
- Evidence: `uv run pytest -q tests/test_x.py::test_y` -> 1 failed: AssertionError ... (verified by reviewer)
- Expected: value 0.5123 (spec §4.2, eq. 7)
- Actual: value 0.5098 (uses 365-day year instead of the spec's ACT/365F with ...)
- Required correction: use the year fraction from `rates.year_fraction`
- Verification test: tests/test_x.py::test_y passes; new test test_year_fraction_act365f
- Status: OPEN
```

ID prefixes: `PA-` Principal Architect, `QR-` Quant, `MD-` Market data, `SR-` Security, `QA-` QA, `FE-` Frontend.
Status flow: `OPEN` → `RESOLVED` (implementer fixed it) → `VERIFIED` (the raising reviewer re-ran the verification test), or `WAIVED-BY-OWNER` (owner decision recorded).

## 3. Role checklists

### 3.1 Principal Architect
- [ ] Pre-implementation (step 1): requirements, governing ADRs/specs, constraints, risks and open questions listed before planning.
- [ ] Architecture conformance with `MASTER_ARCHITECTURE.md` and ADR-003 to ADR-007; new material decisions have a new ADR.
- [ ] Module boundaries respected (research vs. virtual execution; no broker code).
- [ ] Specialist findings collected; disagreements recorded.
- [ ] Automated check evidence re-run or explicitly marked as reported.
- [ ] Final recommendation APPROVE / REJECT / CONDITIONAL APPROVAL, with conditions listed; owner decision left `PENDING`.

### 3.2 Quant Reviewer
- [ ] Formulas match the mathematical specification (section and equation cited).
- [ ] Conventions unchanged unless authorized: day count, rate compounding, Greek units, sign conventions (ADR-006, ADR-007).
- [ ] Point-in-time causality: every input as of decision time; no lookahead.
- [ ] Numerical stability: extreme strikes/vols/times, tolerances, convergence failure paths.
- [ ] Statuses (`VALID`/`DEGRADED`/`INSUFFICIENT_SAMPLE`/`INVALID_INPUT`/`UNAVAILABLE`) and provenance (`inputs_sha256`, versions, seeds) set correctly.
- [ ] Reference values independently reproduced where feasible (say how).

### 3.3 Market-Data Reviewer
- [ ] Capability tier (`OHLCV`/`L1`/`L2`/`L3`) declared and checked before computation; fail closed with `CapabilityError`.
- [ ] `OBSERVED` / `INFERRED` / `UNKNOWN` labels correct; `UNKNOWN` never coerced; inferred methods named (D-S2).
- [ ] No data capability, coverage or licence claimed without evidence (document, contract, or captured sample).
- [ ] Licensing and redistribution flags respected (`DATA_ENTITLEMENTS_AND_COMPLIANCE.md`, D-S1).
- [ ] Data-quality rules: gaps, duplicates, sequence breaks, session boundaries, UTC storage.

### 3.4 Security Reviewer
- [ ] No secrets in code, tests, docs, logs or the package (`git grep` for key patterns; `.env` untracked).
- [ ] Errors do not expose internals (generic 500 body; no stack traces, SQL or config in responses).
- [ ] Input validation and size limits on every new endpoint; read-only route invariant (`GET` only for quant API).
- [ ] Virtual-only isolation intact (`tests/test_virtual_only_isolation.py`); no broker or order-routing code.
- [ ] New dependencies: pinned, licence known, owner-approved.
- [ ] Cache and header policy for sensitive responses (e.g. R15 `Cache-Control: no-store, private`).

### 3.5 QA Reviewer
- [ ] Run (where permitted): `uv run pytest -q`, `uv run ruff check .`, `uv run mypy backend`, `npm run typecheck`, `npm run lint`, `npm run test` in `frontend/`; record exact commands, exit codes and counts.
- [ ] New behaviour has tests, including edge and failure cases.
- [ ] Tests are deterministic (seeded RNG, injected clocks such as `_utc_now`).
- [ ] No test was skipped, weakened or deleted to get green.
- [ ] Do not modify implementation code; report failures as findings.

### 3.6 Frontend Reviewer
- [ ] `UNAVAILABLE`, `DEGRADED` and `INFERRED` states are shown to the user, never hidden or replaced by fake values.
- [ ] Types match the API contract (`SPRINT3B_API_CONTRACTS.md` or the sprint's contract doc).
- [ ] Views introduced only where the authorized scope requires them (D3).
- [ ] Accessibility basics: labels, keyboard focus, contrast; loading and error states.
- [ ] New UI dependencies reviewed for version and licence (D-S5 for Lightweight Charts).
