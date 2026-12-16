# GOV-1: Principal Architect Independent Review

> **Provenance.** Produced 2026-12-16 by the Principal Architect role (`.claude/agents/principal-architect.md`), run as a read-only subagent inside the implementer's session in the build container, on a Linux copy of the repository. It is therefore **not fully independent** (KNOWN_RISKS G-1) and the hook was not exercised in a live Claude Code session on the owner's PC. Text below is the reviewer's report as returned, unedited except for this note. Corrections and their verification are recorded in `GOV-1_CORRECTIONS_AND_VERIFICATION.md`.

## 1. Scope and baseline

- **Reviewed:** the repository copy at `/home/claude/work/AstraQuant`, which is a Linux copy of `D:\Trading\AstraQuant`. In scope:
  - the 7 agent files under `.claude/agents/` and `.claude/settings.json`
  - `docs/governance/*.md`, `CLAUDE.md` and `docs/DECISION_REGISTER.md`
  - `scripts/governance/*` and `.githooks/*`
  - `.gitattributes` and `tests/test_governance_guards.py`
  - the Latest Report at the top of `docs/ARCHITECT_HANDOFF_REPORT.md` (lines 9–86)
- **Requirements source:** `Multi-Agent Governance Setup.md`.
- **Baseline: not verifiable.** This copy has no `.git` directory, so I could not confirm the owner's commit `7eac5ec` (branch `by-agents`), the approved 3B.5 code `fa5982dd`, or the SHAs quoted in `AGENT_GOVERNANCE.md:112`. I treat every commit ID as reported.
- **Limits of this review:**
  - This is a subagent review run inside the implementer's session. It is not a separate `claude --agent principal-architect` session on the owner's PC, so it is not fully independent (KNOWN_RISKS G-1).
  - The Claude Code PreToolUse hook was **not exercised live** in a Claude Code session. I tested it by calling `guard_lib` and `claude_pre_tool_guard.decide()` directly.
  - The `.claude/` files are not yet installed on the owner's PC (they wait in `AstraQuant_claude_install` with `INSTALL.cmd`).
  - Nothing was run on Windows.
- **Read-only:** I changed no repository file. Scratch work was done in `/tmp/pa_scratch` and `/tmp/pa_git`. Running pytest may have created `__pycache__`.

## 2. Method

I ran these commands myself:

1. `uv run pytest -q -p no:cacheprovider tests/test_governance_guards.py` → **128 passed**, exit 0.
2. `uv run ruff check scripts/governance tests/test_governance_guards.py` → "All checks passed!", exit 0.
3. `claude --version` → `2.1.348 (Claude Code)`. `claude plugin validate .claude/agents` → "√ Validation passed", exit 0.
4. Probed the allowlist and forbidden-command list by calling `guard_lib.read_only_violation`, `guard_lib.forbidden_for_all`, `guard_lib.bash_protected_write` and `claude_pre_tool_guard.decide()` directly.
5. Ran the commands the guard accepted, in `/tmp/pa_scratch` (outside the repo), to confirm they really write files or execute code.
6. Built a temporary git repo at `/tmp/pa_git` with `scripts/governance` and `.githooks` copied in and `core.hooksPath=.githooks`. There I exercised the pre-commit refusal and two bypasses.
7. Ran `check_review_evidence.py` on two reports generated from the template.
8. Read every in-scope file and every section cross-reference. Checked that each referenced document and anchor exists.
9. Searched the Claude Code 2.1.348 binary's embedded hook-input documentation for `agent_type`. It says the field is present when the hook fires from within a subagent or on the main thread of a session started with `--agent`. So keying reviewer rules on `agent_type` is sound in principle; this was not tested live.

## 3. Requirement coverage

| # | Requirement (setup doc) | Where met | Status |
|---|---|---|---|
| §1 | Owner-only authority (7 items); agents recommend only | `AGENT_GOVERNANCE.md:15-28`, `CLAUDE.md:9`, each agent's Authority/Rules line | PARTIAL: documented, but the owner-decision record is editable by any agent (PA-03) |
| §2A | Principal Architect responsibilities | `principal-architect.md` | MET |
| §2A | Principal Architect restrictions | `principal-architect.md` | Text MET; read-only enforcement NOT MET (PA-01) |
| §2B | Implementation Lead | `implementation-lead.md` | MET |
| §2C | Quant reviewer: 12 review items, read-only | `quant-reviewer.md` (all 12 present) | Content MET; read-only see PA-01 |
| §2D | Market data reviewer: 12 items plus "never claim capability" | `market-data-reviewer.md` (all present) | Content MET; read-only see PA-01 |
| §2E | Security reviewer: 11 items | `security-reviewer.md` (all present) | MET (one bad cross-reference, PA-07) |
| §2F | QA: 10 items; runs tests, never modifies code | `qa-reviewer.md` | Content MET; "never modifies" not enforced (PA-01) |
| §2G | Frontend reviewer: 9 items | `frontend-reviewer.md` | Content MET; read-only see PA-01 |
| §3 | Five governance docs exist | `docs/governance/` | MET |
| §3 | Docs cover responsibilities, permissions, approval authority, review sequence, escalation, severity, evidence, release criteria | `AGENT_GOVERNANCE.md` §3, §2, §4, §7, §5, §6, §9 | MET (the §3 permission claims are overstated: PA-01, PA-02) |
| §4 | 11-step workflow; no automatic advance | `AGENT_GOVERNANCE.md` §4 | MET |
| §5 | Severity definitions | `AGENT_GOVERNANCE.md` §5 | MET; checker does not apply the CRITICAL rule (PA-04) |
| §5 | Finding fields | `REVIEW_CHECKLIST.md`, `SPRINT_ACCEPTANCE_TEMPLATE.md`, `check_review_evidence.py` | MET |
| §6 | Inspect 3B.5 baseline | `AGENT_GOVERNANCE.md` §8.1 | Reported; not verifiable here (no `.git`) |
| §6 | Preserve commits/tags; no history rewrite | `AGENT_GOVERNANCE.md` §8.2; `guard_lib.py` | PARTIAL: guard is trivially bypassed (PA-02) |
| §6 | Worktrees; reviewer read-only; no secrets; protected files; ADRs | `AGENT_GOVERNANCE.md` §8.2; pre-commit secret scan | PARTIAL: reviewer read-only (PA-01) and protected set (PA-03) |
| §7 | Formatting / lint / types / targeted tests / protected files / review evidence / commit validation | `AGENT_GOVERNANCE.md` §8.3; hook scripts | PARTIAL: backend only; no frontend gate; evidence checker is manual (PA-08); commit validation is weak (PA-06) |
| §7 | No dangerous hooks | All hook scripts use fixed argv lists, no `shell=True`, no deletes | MET |
| §7 | LLM judgement is not a deterministic test | `AGENT_GOVERNANCE.md` §6.2 | MET |
| §8 | 8-component broker separation and separate gates | `AGENT_GOVERNANCE.md` §10 | MET |
| §9 | Inspect the actual Claude Code version | Container 2.1.348 only; PC version not checked (KNOWN_RISKS G-6) | PARTIAL |
| §9 | Supported agent formats; no invented fields | Frontmatter uses only `name`, `description`, `tools`, `model`, `color`; validator passed | MET |
| §9 | Test discoverability and that permissions are appropriate | Validator plus unit tests only; no live `/agents`; permissions not adversarially tested | PARTIAL (PA-01, PA-05) |
| §9 | Report contents; no Sprint 4; stop | Handoff report; register "Current gate" | MET |

## 4. Findings

### Finding PA-01
- Severity: MAJOR
- Location: `scripts/governance/guard_lib.py` (`_SEGMENT_SPLIT`, `_READ_ONLY_ALLOW`, `read_only_violation`); claims in `AGENT_GOVERNANCE.md` §3 and §8.3, each reviewer agent file, handoff report
- Evidence: `read_only_violation(...)` returned `None` (allowed) for `cat README.md & touch /tmp/pwn` (single `&` not a separator); `sed -n 1p -i FILE` (sed pattern accepted any argument); `sed -n 1p -e '1e touch /tmp/pwn' README.md` (GNU sed `e` runs a shell command); `uv run pytest -q --junitxml=docs/governance/AGENT_GOVERNANCE.md tests/...`; `uv run ruff format backend/app/services/quant --exclude=--check`; `npm test -- --outputFile=x.json --reporter=json`; `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=... git status` (leading assignments stripped). `bash_protected_write` also allowed them (tokens beginning with `-` skipped). Executed in a scratch folder: the `&` form created a file; `sed -n 1p -i` truncated a file; the `1e` form created a file; `ruff format <dir> --exclude=--check` reformatted a file; `pytest --junitxml=<file>` overwrote the target.
- Expected: reviewer agents cannot write files or run arbitrary code through Bash ("enforced in two layers").
- Actual: the reviewer Bash allowlist can be escaped with ordinary shell syntax and with options of allowlisted tools.
- Required correction: parse with `shlex` and reject shell metacharacters outside quotes; reject leading environment assignments for reviewers; restrict `sed` to `sed -n 'N[,M]p' FILE...`; deny pytest output/plugin/config options; require exact `--check`/`--diff` tokens for ruff format and deny `--exclude=`; deny npm `--` pass-through, `--script-shell`, `--node-options`; reword documents until fixed.
- Verification test: parametrized cases in `test_reviewer_allowlist_rejects_writes` covering every command above, each expecting `decide(...)[0] == 2`.
- Status: OPEN

### Finding PA-02
- Severity: MAJOR
- Location: `scripts/governance/guard_lib.py` (`FORBIDDEN_FOR_ALL`); claims in `AGENT_GOVERNANCE.md`, `implementation-lead.md`, handoff report
- Evidence: `decide()` with `agent_type="implementation-lead"` allowed `git -C . push --force origin by-agents`, `git --no-pager reset --hard HEAD~1`, `git -c core.hooksPath=/dev/null commit -m 'feat: x'`, `git commit -n -m 'feat: x'`, `rm -r -f backend`, `rm --recursive --force docs`, `env ASTRAQUANT_OWNER_OVERRID"E"=1 git commit ...`, `git branch -d -f main`, `uv run ruff format backend/app/services/quant`, `uv run ruff check --fix backend/app/services/quant`. In a temporary repo with `core.hooksPath=.githooks`, `git commit -n` committed a protected file and `git -c core.hooksPath=/dev/null commit` skipped both hooks.
- Expected: no agent can force-push, rewrite history, skip hooks, set the owner override, `rm -rf`, or reformat approved engines.
- Actual: each rule matches only one spelling.
- Required correction: normalise git commands (strip global options, inspect subcommand flags as tokens); block `commit -n`, `-c core.hooksPath`/`core.fsmonitor`, `GIT_CONFIG_*`; block `rm` with recursive and force in any form; detect the override variable after shell unquoting; block `ruff format` (without `--check`/`--diff`) and `ruff check --fix` on protected paths; add a KNOWN_RISKS entry that the guard is best-effort and the SHA-pin test is authoritative.
- Verification test: add every command above to `test_forbidden_commands_blocked_for_everyone`, all expecting exit 2.
- Status: OPEN

### Finding PA-03
- Severity: MAJOR
- Location: `scripts/governance/protected_paths.txt`; `docs/governance/DECISION_REGISTER.md`; `AGENT_GOVERNANCE.md` §1–§2
- Evidence: Edit by `implementation-lead` was allowed for `docs/governance/DECISION_REGISTER.md`, `docs/DECISION_REGISTER.md`, `docs/governance/REVIEW_CHECKLIST.md`, `docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md`, `docs/governance/KNOWN_RISKS.md`, `docs/MASTER_ARCHITECTURE.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `tests/test_virtual_only_isolation.py`, `tests/test_governance_guards.py`, `scripts/verify_and_package.cmd`, `docs/acceptance/S4_ACCEPTANCE.md`. `check_review_evidence.py` accepts `Decision: APPROVED` written by anyone.
- Expected: owner-only decisions cannot be recorded or changed by an agent; the invariant tests the pre-push gate depends on are owner-controlled.
- Actual: an implementation agent can change GOV-1 or authorize Sprint 4 in the register, edit the master architecture or roadmap, write the owner decision in an acceptance report, and weaken the invariant tests.
- Required correction: protect `docs/governance/`, `docs/DECISION_REGISTER.md`, `docs/MASTER_ARCHITECTURE.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `tests/test_virtual_only_isolation.py`, `tests/test_governance_guards.py`, `scripts/verify_and_package.cmd`; agents draft register entries only as text; optionally make the checker reject `Decision: APPROVED` without a register ID.
- Verification test: extend `test_protected_paths_match`; test that Edit of `docs/governance/DECISION_REGISTER.md` by `implementation-lead` returns 2.
- Status: OPEN

### Finding PA-04
- Severity: MODERATE
- Location: `scripts/governance/check_review_evidence.py`; rules at `AGENT_GOVERNANCE.md` §5 and §9
- Evidence: a report with an OPEN CRITICAL finding, `Recommendation: CONDITIONAL APPROVAL` and owner `Decision: APPROVED` printed "structure OK".
- Expected: CRITICAL blocks APPROVE and CONDITIONAL APPROVAL; no CRITICAL/MAJOR may be OPEN or RESOLVED at acceptance.
- Actual: the open-blocking rule is enforced only for `APPROVE`.
- Required correction: reject CONDITIONAL APPROVAL with an unverified CRITICAL; when the owner decision is APPROVED, require every CRITICAL/MAJOR finding to be VERIFIED or WAIVED-BY-OWNER.
- Verification test: new tests feeding both cases to `check()` and expecting an error.
- Status: OPEN

### Finding PA-05
- Severity: MODERATE
- Location: `.claude/settings.json`; `KNOWN_RISKS.md` G-3, G-6; handoff report
- Evidence: the hook command uses POSIX `$CLAUDE_PROJECT_DIR` expansion; the Claude Code binary warns that PowerShell reads `$CLAUDE_PROJECT_DIR` as undefined; G-3 says a hook that fails to start is fail-open; no live session, `/agents` listing or PC run took place.
- Expected: agents discoverable and permissions appropriate on the installed Claude Code version.
- Actual: discovery checked only by the validator and the hook only by direct calls on Linux; a start failure on Windows would fail open silently.
- Required correction: after `INSTALL.cmd`, record `claude --version`, the `/agents` listing, a live reviewer `Write` and `touch x` attempt (expect a block), an implementation-lead Edit of `backend/app/domain/quant.py` (expect a block), `uv run pytest -q tests/test_governance_guards.py` and `scripts\verify_and_package.cmd`, with exact outputs in the handoff report.
- Verification test: that PC transcript, with exit codes, in a new Latest Report.
- Status: OPEN

### Finding PA-06
- Severity: MINOR
- Location: `scripts/governance/guard_lib.py` (`APPROVAL_CLAIM`, `commit_message_problems`)
- Evidence: `commit_message_problems()` accepted `docs: sprint 4 approved by principal architect`, `GOV-1 approved by the architect` in the body, and `Architect approved: yes, owner sign-off not needed`.
- Expected: commit messages cannot carry agent approval claims.
- Actual: only body lines starting with specific phrases are checked; the word "owner" anywhere satisfies the lookahead.
- Required correction: check the subject too; match `\bapproved\b` anywhere unless the line matches a fixed owner form (e.g. `Owner-Approved: <register ID>`).
- Verification test: add the three messages to `test_commit_message_rules` with `ok=False`.
- Status: OPEN

### Finding PA-07
- Severity: MINOR
- Location: `.claude/agents/security-reviewer.md`; `docs/governance/AGENT_GOVERNANCE.md` §4; `scripts/governance/claude_pre_tool_guard.py` docstring
- Evidence: `security-reviewer.md` refers to "AGENT_GOVERNANCE.md §9" for the execution phase (it is §10); `AGENT_GOVERNANCE.md` §4 says "Findings in the §7 format" (format is §6.1 / `REVIEW_CHECKLIST.md` §2); the guard docstring cites "§6" (gates are §8.3).
- Expected: correct cross-references.
- Actual: three wrong section numbers.
- Required correction: change them to §10, §6.1 and §8.3.
- Verification test: grep the section references and check them against the headings.
- Status: OPEN

### Finding PA-08
- Severity: MINOR
- Location: `scripts/governance/git_pre_commit.py`; `AGENT_GOVERNANCE.md` §8.3
- Evidence: pre-commit runs only ruff and mypy on Python; no hook runs frontend typecheck/lint, and `check_review_evidence.py` is not called from any hook.
- Expected: formatting, lint, type and review-evidence gates "where appropriate"; the frontend is in scope.
- Actual: no deterministic frontend gate before `verify_and_package.cmd`; the review-evidence gate is manual.
- Required correction: run `npm run typecheck && npm run lint` in pre-commit when `frontend/` files are staged, or document that these gates are manual or run only in `verify_and_package.cmd`.
- Verification test: a temporary-repo test, or the doc wording reviewed.
- Status: OPEN

## 5. Verified by me / Reported by the implementer

**Verified by me**
- 128 governance tests pass; ruff clean on `scripts/governance` and the new test; `claude plugin validate .claude/agents` passes on Claude Code 2.1.348.
- All 7 agent files exist; frontmatter uses only `name`, `description`, `tools`, `model`, `color`; reviewers have `tools: Read, Grep, Glob, Bash`; implementation-lead inherits all tools.
- Each agent's review list covers every item in setup-doc §2.
- `AGENT_GOVERNANCE.md` covers authority, roles, the 11 steps, severities, evidence, escalation, release criteria and the 8 broker components.
- The hooks use fixed argv lists, no `shell=True`, and no deletion; `.githooks/*` have LF endings; the pre-commit wrapper refuses a staged protected file in a real temporary git repo.
- Bypasses and gaps: PA-01, PA-02, PA-03, PA-04, PA-06, PA-07.
- Hook input carries `agent_type` for subagents and `--agent` main sessions (from the binary's embedded documentation, not a live run).

**Reported by the implementer (not checked by me)**
- Baseline SHAs, "no tags" and the owner commit `7eac5ec` (no `.git` here).
- Full backend suite 799 passed, `uv run ruff check .`, `mypy backend` 70 files.
- Hook command fed sample JSON; pre-push targets 142 passed.
- Delivery via `INSTALL.cmd`, which never overwrites an existing `settings.json`.

**On the honesty of the report**: candid about what was not done, but it overstates enforcement in two places (reviewer allowlist, and the list of blocked commands), which hold only for canonical spellings (PA-01, PA-02).

## 6. Recommendation

- Recommendation: CONDITIONAL APPROVAL
- Conditions:
  1. The governance content is fit to adopt as written, apart from PA-07.
  2. PA-01, PA-02 and PA-03 (MAJOR) are RESOLVED by the Implementation Lead and VERIFIED by a reviewer before GOV-1 is recorded as binding. Until then, no document may describe reviewer read-only status or the forbidden-command list as enforced.
  3. PA-05: the PC smoke test is run after `INSTALL.cmd`, with outputs recorded.
  4. PA-04, PA-06, PA-07 and PA-08 are tracked and corrected in the same or the next governance round.
- Not covered by tests: adversarial command forms; a live Claude Code hook invocation; Windows execution; agent discovery via `/agents`; whether reviewers actually follow their instructions (LLM behaviour, not deterministically testable).
- Reasoning: the framework meets the documentation and role requirements well. Its deterministic enforcement can be bypassed with ordinary syntax, and the owner-decision record is itself unprotected. Approval still rests with the owner; the enforcement claims must be made true, or reworded, before the framework is binding.

## 7. Owner decision

- Decision: PENDING
