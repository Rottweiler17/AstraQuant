# GOV-1: Principal Architect Verification of Corrections, Round 1

> **Provenance.** Governance step 9, run 2026-12-16 by the Principal Architect role as a read-only subagent in the implementer's session (build container, Linux copy, no `.git`, hook not exercised live, nothing run on Windows). This record condenses the reviewer's report; statuses, evidence and required corrections are kept as reported. Scratch work was done only in `/tmp/pa_verify`.

## 1. Commands run (by the reviewer)
- `uv run pytest -q -p no:cacheprovider tests/test_governance_guards.py` → 193 passed.
- `uv run ruff check scripts/governance tests/test_governance_guards.py` → all checks passed.
- `claude plugin validate .claude/agents` (Claude Code 2.1.348) → validation passed.
- About 190 commands fed to `claude_pre_tool_guard.decide()` as reviewer and implementer. Accepted-but-dangerous commands were executed in scratch folders.
- Temporary git repo with `core.hooksPath=.githooks` and a bare remote, used to exercise pre-commit, commit-msg and pre-push.
- Nine generated acceptance reports run through `check_review_evidence.check()`.

## 2. Per-finding status

| Finding | Status | Evidence (reviewer) |
|---|---|---|
| PA-01 reviewer allowlist | PARTIALLY VERIFIED | All 7 original bypasses are blocked. New escapes through tool options were found (PA-09). |
| PA-02 forbidden commands | PARTIALLY VERIFIED | All 10 original bypasses are blocked. Abbreviations, concatenation, wrappers and git configuration still bypassed it (PA-10). |
| PA-03 protected set | VERIFIED | Write refused on all 15 newly protected paths. Residual issues are in PA-11 and PA-12. |
| PA-04 checker severity rules | VERIFIED | Four refusal cases and one positive case behave correctly. |
| PA-05 PC smoke test | OPEN | Not fixable in the container. |
| PA-06 commit-msg | VERIFIED | Residual issue in PA-12. |
| PA-07 cross-references | VERIFIED | §10, §6.1 and §8.3 are now correct. |
| PA-08 frontend and evidence gates | VERIFIED | Both gates fire in a real temporary repo. |
| Best-effort wording | PARTIALLY VERIFIED | §8.4.3 and KNOWN_RISKS G-4 still claimed blocks that did not hold. |

## 3. New findings

### Finding PA-09
- Severity: MAJOR
- Location: `scripts/governance/guard_lib.py` (reviewer allowlist: git, mypy, ruff, npm, uv validators; command-name basename normalisation)
- Evidence: the reviewer guard allowed these commands.
  - `git grep --open='rm -rf backend' quant`, because git accepts abbreviated long options. Executed in scratch, it ran the command and deleted files.
  - `uv run ruff check --config 'fix = true' <dir>`, which rewrote files.
  - `uv run mypy --junit-x=<file>`, which overwrote the target. mypy accepts abbreviations.
  - `--cache-dir` (mypy and ruff), and `npm test --logs-dir/--cache/--script-sh/--node-opt/--prefix`. `--script-sh` ran a script.
  - `uv tree` and `uv run` without `--frozen`, which relocked `uv.lock`.
  - `/path/cat` and `./cat`, because the command name was reduced to its basename.
- Expected: reviewers cannot write files or run arbitrary programs through allowlisted commands.
- Actual: allowlisted tools could execute commands, rewrite approved engines and overwrite protected documents.
- Required correction:
  - Match denied long options by abbreviation.
  - Drop or fully restrict `git grep`.
  - Deny ruff `--config/--cache-dir/--isolated/--extension`, mypy `--cache-dir/--config-file` and pytest `--config-file`.
  - Allow npm only as the exact allowed forms.
  - Require `--frozen`/`--locked` for `uv run` and `uv tree`.
  - Require bare command names.
- Verification test: each command above is in the reviewer-rejection test, and `uv run --frozen pytest` stays allowed.
- Status: OPEN at round 1

### Finding PA-10
- Severity: MAJOR
- Location: `scripts/governance/guard_lib.py` (`_has_flag` exact match, wrappers, override and `GIT_CONFIG_` scan, `git config`, ruff target resolution); `protected_paths.txt` (no `.git/`)
- Evidence: the implementer guard allowed these commands. Each was proven in a temporary repo with the hooks active.
  - Option abbreviations: `git commit --no-verif` (committed a protected file), `git push --no-verif`, `git push --force-w --no-verif` (overwrote the remote), `git reset --har`, `git commit --amen`, `git tag --delet`, `git branch --delet --forc`, `git push --delet`, `rm -r --forc`.
  - Variable concatenation: `env "${V}OVERRIDE=1"` and `env "${P}COUNT=1" ...` (committed protected files).
  - Git configuration: `git config include.path`, `git config alias.ci 'commit --no-verify'`, `git --exec-path`.
  - Direct edits: `Write` to `.git/config`.
  - Wrappers and indirection: `xargs`, `timeout`, `sh -c`, `bash -c`, `eval`, `find -delete`.
  - Ruff reaching approved engines: `cd backend && ruff format app/services/quant`, `uv run --directory backend`, `uvx ruff`, `python -m ruff`, `--config 'fix = true'`.
  - Destructive git: `git checkout -f -- .`, `git restore --staged --worktree .`, `git gc --prune=now`.
- Expected: the documented spellings are refused, and agents cannot switch off the git layer.
- Actual: one ordinary command defeated the hook guard, the git hooks and the protected-path rule.
- Required correction:
  - Match options by abbreviation.
  - Refuse variable-built assignments.
  - Refuse `git config` writes, `--exec-path`, `--git-dir` and `--work-tree`.
  - Protect `.git/`.
  - Treat `xargs`, `timeout` and similar as wrappers, and scan `sh -c` and `eval`.
  - Resolve ruff targets against `cd` and `--directory`, and recognise `uvx` and `python -m ruff`.
  - Reword §8.4.3 and G-4.
  - **Architecturally, a local hook cannot stop a local agent with a shell.** Add owner-side controls: remote branch protection, and the owner running `verify_and_package.cmd` on a clean checkout before acceptance.
- Verification test: every command above is in the forbidden-command test; `.git/config` Write returns 2.
- Status: OPEN at round 1

### Finding PA-11
- Severity: MODERATE
- Location: `scripts/governance/protected_paths.txt`; `tests/conftest.py`
- Evidence: `tests/conftest.py` was writable by the implementer. It is loaded for every pre-push target and can deselect the invariant tests.
- Expected: the invariant tests cannot be silently disabled.
- Actual: the collection layer was unprotected.
- Required correction: protect `conftest.py` files.
- Verification test: Write on `tests/conftest.py` returns 2.
- Status: OPEN at round 1

### Finding PA-12
- Severity: MINOR
- Location: `scripts/governance/check_review_evidence.py`; `guard_lib.commit_message_problems`
- Evidence:
  - Register ID matching was a substring match (`D`, `Decided`, and the still-Proposed `GOV-1` were all accepted).
  - The trailer exempted its whole line.
  - `#` lines kept by `git commit -m` were not checked.
  - Synonyms passed: "approval", "LGTM".
- Expected: only exact, Decided register entries are accepted, and approval claims cannot be smuggled in.
- Actual: fragments and synonyms passed.
- Required correction:
  - Match the exact first-column ID with status Decided.
  - Require the trailer to be exactly `Owner-Approved: <ID>`.
  - Scan all lines.
  - Add the synonyms.
- Verification test: the cases above are refused.
- Status: OPEN at round 1

## 4. Recommendation at round 1
- Recommendation: CONDITIONAL APPROVAL
- Conditions:
  1. The governance content is fit to adopt.
  2. PA-09 and PA-10 are resolved and verified before GOV-1 is binding. Alternatively, the owner waives them and the docs state plainly that agents with Bash can defeat local guards; `.git/` is protected either way.
  3. Authoritative controls move out of agent reach: remote branch protection, and the owner running verification on a clean checkout.
  4. PA-05 PC smoke test.
  5. PA-11 is fixed before Sprint 4 implementation. PA-12 is tracked.
- Owner decision: PENDING
