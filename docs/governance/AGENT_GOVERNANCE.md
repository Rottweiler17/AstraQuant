# AstraQuant — Multi-Agent Engineering Governance

**Status:** Proposed by the governance setup round (2026-12-16). Binding only once the human owner approves it (see `DECISION_REGISTER.md`, entry GOV-1).
**Applies to:** every AI agent (Claude Code main sessions, Claude Code subagents, external AI reviewers such as the independent ChatGPT architect) and every human contributor working on `D:\Trading\AstraQuant`.
**Protected file:** this document is listed in `scripts/governance/protected_paths.txt`. Agents cannot edit it; only the owner changes it.

---

## 1. Purpose

AstraQuant is a research-first, virtual-trading-only quantitative platform. Work is done with several AI agents. This document fixes who may decide what, who may change what, the order in which work is reviewed, how findings are graded, what evidence is required, and when a sprint can be released. It adds process; it does not change any approved architecture, calculation or decision.

Authoritative sources, in order: owner decisions (`docs/governance/DECISION_REGISTER.md`), `docs/MASTER_ARCHITECTURE.md`, the ADRs in `docs/ADR/`, approved specifications, `docs/IMPLEMENTATION_ROADMAP.md`, `AGENTS.md`. `docs/PRODUCT_VISION.md` is non-authoritative (decision D5).

## 2. Approval authority

Only the **human project owner** may approve:

1. Master architecture and ADRs.
2. Roadmap changes.
3. Sprint and slice authorization, and sprint acceptance.
4. New infrastructure, services, dependencies or data providers.
5. Database migrations outside an existing authorization.
6. Any broker connectivity or execution functionality.
7. Production releases.
8. Waivers of findings, and unlocking protected paths.

AI agents may **recommend** decisions but cannot **authorize** them. No agent may write "approved", "accepted" or "signed off" about its own work or another agent's work as if it were a decision. The Principal Architect issues a *recommendation*; the owner's decision is recorded separately in section 9 of the acceptance report and in the decision register.

## 3. Roles, responsibilities and permission boundaries

| Role | Agent file | Responsibilities | May edit code/docs | Tools |
| :--- | :--- | :--- | :--- | :--- |
| Human owner | — | Final authority (§2). Authorizes scope, approves or rejects. | Yes | — |
| Principal Architect | `.claude/agents/principal-architect.md` | Inspects requirements and architecture before work; final independent review; final recommendation. | **No** | Read, Grep, Glob, Bash (read-only allowlist) |
| Implementation Lead | `.claude/agents/implementation-lead.md` | Scoped plan, implementation, coordination, fixes, handoff report. | Yes, inside authorized scope and outside protected paths | All (subject to hooks) |
| Quant Reviewer | `.claude/agents/quant-reviewer.md` | Mathematical correctness, conventions, numerical stability, point-in-time causality, provenance. | **No** | Read, Grep, Glob, Bash (read-only) |
| Market-Data Reviewer | `.claude/agents/market-data-reviewer.md` | Capability tiers, `OBSERVED`/`INFERRED`/`UNKNOWN` labels, licensing and entitlement claims, data quality. Never accepts capability claims without evidence. | **No** | Read, Grep, Glob, Bash (read-only) |
| Security Reviewer | `.claude/agents/security-reviewer.md` | Secrets, error exposure, input validation, read-only route invariant, virtual-only isolation, dependency risk. | **No** | Read, Grep, Glob, Bash (read-only) |
| QA Reviewer | `.claude/agents/qa-reviewer.md` | Runs the permitted test and check commands; assesses coverage and edge cases. Does not modify implementation code. | **No** | Read, Grep, Glob, Bash (read-only + test runners) |
| Frontend Reviewer | `.claude/agents/frontend-reviewer.md` | UI honesty (`UNAVAILABLE`/`DEGRADED` shown, never hidden), typing, accessibility, API contract use. | **No** | Read, Grep, Glob, Bash (read-only + frontend checks) |
| External independent architect | (ChatGPT, outside this repo) | Independent review of handoff packages. | No | — |

Reviewer read-only access has two layers. (1) The agent's `tools` list excludes Edit/Write/NotebookEdit; this is enforced by Claude Code. (2) The PreToolUse hook (`scripts/governance/claude_pre_tool_guard.py`) refuses any write tool and checks every reviewer Bash command, token by token, against a narrow read-only allowlist (no redirection, substitution, variables, background `&`, environment assignments or tool options that write files). Layer 2 is a best-effort guard rail, not a sandbox (KNOWN_RISKS G-2); it was hardened after Principal Architect finding PA-01. For full isolation run reviewers on a separate read-only checkout or worktree.

## 4. Review sequence (11 steps)

No sprint advances automatically. Each arrow is a gate; a gate is passed only with the evidence named.

| # | Step | Owner of the step | Output / evidence |
| :--- | :--- | :--- | :--- |
| 1 | Principal Architect inspects requirements and architecture | Principal Architect | Pre-implementation review: constraints, risks, open questions |
| 2 | Implementation Lead prepares a scoped plan | Implementation Lead | Plan: files, tests, out-of-scope list, protected paths touched (if any) |
| 3 | **Owner authorizes** the plan and scope | Owner | Decision register entry; protected-path unlocks if needed |
| 4 | Implementation Lead coordinates implementation | Implementation Lead | Commits on a feature branch or worktree |
| 5 | Specialists review independently | Quant, Market-Data, Security, QA, Frontend reviewers as relevant | Findings in the §6.1 format |
| 6 | Automated checks run | QA Reviewer and/or `scripts\verify_and_package.cmd` | Exact commands, exit codes, counts, who ran them |
| 7 | Principal Architect final independent review | Principal Architect | Verified vs. reported evidence; findings |
| 8 | Implementation Lead resolves findings | Implementation Lead | Fix commits linked to finding IDs |
| 9 | Reviewers verify corrections | The reviewer who raised each finding | Finding status `VERIFIED` with the verification test run |
| 10 | Principal Architect final recommendation | Principal Architect | APPROVE / REJECT / CONDITIONAL APPROVAL in the acceptance report |
| 11 | **Owner approves or rejects** | Owner | Owner decision in the acceptance report and decision register |

After step 11 the Implementation Lead stops. The next sprint starts again at step 1 and needs its own authorization.

## 5. Finding severity

| Severity | Meaning | Examples | Effect |
| :--- | :--- | :--- | :--- |
| CRITICAL | Could cause harm outside the research sandbox or corrupt the record | Security breach; unauthorized live execution; data corruption; major point-in-time (lookahead) violation; uncontrolled financial-risk exposure | Blocks APPROVE and CONDITIONAL APPROVAL; work stops until resolved and verified |
| MAJOR | Wrong results or a broken guarantee | Incorrect quant calculation; incorrect market-data classification; broken risk control; major architectural violation; important unsupported capability presented as valid | Blocks APPROVE until `VERIFIED` (or waived by the owner) |
| MODERATE | Weakness that does not yet give wrong results | Incomplete edge cases; significant test-coverage gap; reliability or performance issue | May be accepted under CONDITIONAL APPROVAL with a tracked correction |
| MINOR | Documentation or non-critical usability | Typos, unclear text, cosmetic UI | Tracked; does not block |

When unsure between two severities, reviewers choose the higher one and say why.

## 6. Required evidence

### 6.1 Every finding
`ID`, `Severity`, `Location` (file and line or test ID), `Evidence` (reproduction steps, command and output, or quoted code), `Expected`, `Actual`, `Required correction`, `Verification test`, `Status` (`OPEN` → `RESOLVED` → `VERIFIED`, or `WAIVED-BY-OWNER`). Format: `REVIEW_CHECKLIST.md` §2.

### 6.2 Every review
- Cite actual file paths, line numbers, test IDs and commit IDs where possible.
- Separate **verified** evidence (the reviewer ran or read it) from **reported** evidence (the implementer says so). Reported evidence is never presented as verified.
- Passing tests are necessary but not sufficient: a reviewer may not recommend approval solely because tests pass. The reviewer states what the tests do *not* cover.
- An LLM judgement is never recorded as a deterministic test result.
- Never claim a check passed if it was not executed. A check that was not run is listed as "not run" with the reason.

### 6.3 Every acceptance report
Written from `SPRINT_ACCEPTANCE_TEMPLATE.md` and validated with:

```
uv run --no-project python scripts/governance/check_review_evidence.py <report.md>
```

The checker validates structure and consistency only (sections, finding fields, severities, no APPROVE with an unverified CRITICAL/MAJOR finding, who ran each check). It cannot judge whether the review is right.

## 7. Escalation

| Situation | Action |
| :--- | :--- |
| Scope unclear or a request goes beyond the authorization | Implementation Lead stops and asks the owner |
| A change to a protected path or an approved calculation seems necessary | Stop; propose it to the owner with the reason; do not work around the guard |
| Reviewers disagree | Both positions go into the report; the Principal Architect recommends; the owner decides |
| A CRITICAL finding | Stop work on the sprint; notify the owner in the next message; no further merges |
| A governance hook blocks a legitimate action | Report the block verbatim to the owner; never bypass it (`--no-verify`, changing `core.hooksPath`, setting `ASTRAQUANT_OWNER_OVERRIDE`) |
| Evidence cannot be produced (tool unavailable, environment broken) | Record the check as "not run" with the reason; do not substitute a claim |

## 8. Git, change protection and quality gates

### 8.1 Baseline
At setup time (2026-12-16): `HEAD` = branch `by-agents` at `a6a3bbeadbbb0c71927d932b954a402737729810` (decision closure docs); the approved Sprint 3B.5 code commit is `fa5982dd93a6c129cf707188d2d79a514ca6e9b4` on `Claude-version`; `main` = `a794cd46ee0b5672d4f5e877508976a11e5f8ddd`; branch `development` exists; **no tags exist**. Recommended owner action: tag the approved baseline (for example `git tag -a sprint-3b5-approved fa5982dd -m "Sprint 3B.5 approved (D1)"`) and the decision closure (`git tag -a governance-baseline a6a3bbe -m ...`). Agents do not create or move tags.

### 8.2 Rules
- Preserve existing approved commits and tags. Do not rewrite approved history (no force push, `reset --hard`, rebase of shared branches, `commit --amend` of pushed commits, tag deletion).
- Use a separate `git worktree` (or the subagent `isolation: worktree` option) for parallel implementation tasks that touch the same files.
- Reviewer work is read-only.
- Do not commit secrets; `.env` stays untracked (only `.env.example`).
- Do not silently change protected files (`scripts/governance/protected_paths.txt`).
- Record every material architecture decision in a new ADR (`docs/ADR/NNN-*.md`); owner decisions go in `docs/governance/DECISION_REGISTER.md`.
- Never run `ruff format` on the whole repository (it reformats approved modules pinned by SHA-256 in `tests/test_sprint3b4_monte_carlo_risk.py`). Format only new files.

### 8.3 Quality gates (deterministic)

| Gate | Where | What it does |
| :--- | :--- | :--- |
| Protected-file detection | Claude Code PreToolUse hook + git `pre-commit` | Refuses edits/commits to protected paths unless the owner unlocks them |
| Reviewer read-only | Claude Code PreToolUse hook | Refuses writes and non-allowlisted Bash for reviewer agents (token-based, best-effort) |
| Dangerous commands | Claude Code PreToolUse hook | Refuses, in their common spellings (git global options, short/long/split flags, quoting): force push and remote deletion, `reset --hard`, history rewrite, `commit --amend`, hook bypass (`--no-verify`, `commit -n`, `git -c`, `GIT_CONFIG_*`, `core.hooksPath`), tag/branch force operations, `git clean -f`, `rm` recursive+force, Alembic downgrade/stamp, the owner override variable, and `ruff format` / `ruff check --fix` on the whole repository or on any path that is or contains a protected path. Best-effort (KNOWN_RISKS G-2) |
| Secrets | git `pre-commit` | Refuses staged `.env` files and added lines matching common secret patterns |
| Lint | git `pre-commit` | `ruff check` on staged Python files |
| Formatting | git `pre-commit` | `ruff format --check` on newly added Python files only |
| Type checks | git `pre-commit` | `mypy backend` when backend Python files are staged; `npm run typecheck` and `npm run lint` in `frontend/` when frontend source files are staged |
| Commit validation | git `commit-msg` | Conventional-commit subject ≤ 100 chars; refuses approval wording anywhere in the message unless it is a trailer line that is exactly `Owner-Approved: <ID>`, where `<ID>` is a **Decided** entry of the decision register |
| Targeted tests | git `pre-push` | Re-checks every pushed commit for protected-path changes and commit-message problems (catches commits made without the commit hooks), then runs the approved-engine SHA pins, virtual-only isolation tests and governance guard tests |
| Review evidence | `check_review_evidence.py`, run by git `pre-commit` on staged `docs/acceptance/*.md` | Structure and consistency check of acceptance reports; an owner decision other than PENDING must cite a Register ID that is a **Decided** entry of the (owner-controlled) decision register |
| Full verification | `scripts\verify_and_package.cmd` | All backend and frontend checks, then packaging |

None of the hooks deletes files or runs commands taken from their input. They only read, run the fixed check commands above, and exit non-zero to block. Activation of the git hooks is an owner action: `git config core.hooksPath .githooks`.

**Authoritative controls.** All of the above run on the owner's machine, where an agent with a shell could in principle evade or disable them (KNOWN_RISKS G-2). The controls that agents cannot reach are: remote branch protection on the Git host (no force push or deletion of the shared branches, owner review before merge), the owner running `scripts\verify_and_package.cmd` on a clean checkout before every acceptance decision, and the owner's review of each commit. Acceptance decisions rely on those, not on the local guards alone.

### 8.4 Owner unlock procedure
1. Owner authorizes the change (decision register entry).
2. Owner either comments out the pattern in `scripts/governance/protected_paths.txt` for the duration of the work, or commits the change in their own shell with `ASTRAQUANT_OWNER_OVERRIDE=1`.
3. Owner restores the pattern afterwards. Agents never edit the protected-paths file or set the override variable; the Claude Code hook refuses the known spellings of the variable (best-effort, KNOWN_RISKS G-2).
4. `docs/governance/` (including the decision register) is protected. Agents draft decision-register entries as text in their report; the owner records them, or unlocks the register for a round in which the owner has asked an agent to record decisions already taken.
5. The Claude Code hook sees only actions taken through Claude Code on the owner's machine. Edits made any other way (an editor, a script, or a remote assistant writing files directly) are checked only by the git `pre-commit` hook when they are committed (KNOWN_RISKS G-10).

## 9. Release criteria

A sprint or slice is releasable (accepted) only when all of these hold:
1. It was authorized by the owner (step 3) and stayed inside that scope.
2. All automated checks were run, with exact commands, exit codes and counts recorded, and all passed.
3. Each relevant specialist reviewed it, and the Principal Architect completed the final review.
4. No CRITICAL or MAJOR finding is `OPEN` or `RESOLVED`-but-unverified (each is `VERIFIED` or `WAIVED-BY-OWNER`).
5. The acceptance report passes `check_review_evidence.py`.
6. The handoff report (`docs/ARCHITECT_HANDOFF_REPORT.md`) has a new Latest Report with the exact results.
7. The owner recorded APPROVED.

A **production release** additionally needs explicit owner production-release approval. None is authorized today.

## 10. Future execution architecture (documentation only — not authorized)

ADR-003 (virtual trading only) is binding (D2). The long-term vision includes broker connectivity; if it is ever authorized, the system must keep these components separate, each with its own module boundary, credentials scope and tests:

| Component | Responsibility | Must never |
| :--- | :--- | :--- |
| Research Engine | Data, analytics, quant engines (today's code) | Place or simulate orders |
| Strategy Engine | Turns research into signals/intents | Talk to a broker |
| Risk Engine | Pre-trade limits, exposure, kill thresholds; can veto any intent | Be bypassed by any other component |
| Virtual Execution Engine | Simulated fills on the isolated virtual ledger (`VIRTUAL_ONLY`) | Share code paths or credentials with live execution |
| Broker Adapter Layer | Broker-specific API translation behind a port | Contain strategy or risk logic |
| Live Execution Service | Separate deployable service that sends approved orders | Run without the Risk Engine and emergency controls |
| Account and Order Reconciliation | Compares broker state with internal state; flags breaks | Silently correct breaks |
| Audit and Emergency Controls | Immutable audit log; kill switch; manual halt | Be disabled by agents |

Live execution requires, each as a separate gate: a new ADR, separate owner authorization, broker-specific testing (sandbox/paper first), independent security review, and explicit production-release approval. **Nothing in this section is authorized now. Do not implement live execution.**

## 11. How to invoke the agents

- List and inspect: run `/agents` inside Claude Code in the repo.
- As a subagent from a main session: "Use the quant-reviewer agent to review …" or `@agent-quant-reviewer …`.
- As the main session (recommended for independence): `claude --agent principal-architect` (likewise `implementation-lead`, etc.), started in its own terminal.
- Independence: a reviewer invoked as a subagent by the Implementation Lead shares the same session and is not fully independent. For the step 7 and step 10 reviews, start the Principal Architect in a separate session (`claude --agent principal-architect`), ideally on a clean checkout or worktree, and continue to use the external independent architect.

## 12. Limitations

Listed in `KNOWN_RISKS.md` (section "Governance").
