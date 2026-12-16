# GOV-1: Principal Architect Verification of Corrections, Round 2

> **Provenance.** Governance step 9, run 2026-12-16 by the Principal Architect role as a read-only subagent. It ran in the implementer's session, in the build container, on a Linux copy of the repository with no `.git`. The hook was called through `decide()`, not exercised live in Claude Code, and nothing was run on Windows. This record condenses the reviewer's report; statuses, evidence and required corrections are kept as reported. Scratch work was done only in `/tmp/pa_verify2`.
>
> **Standard applied.** Round 1 concluded that local guards cannot be made airtight. This round therefore asks three things: do the corrections hold, does legitimate work still run, and is the residual risk disclosed honestly and covered by owner-side controls? It does not require zero bypasses.

## 1. Commands run (by the reviewer)
- About 200 commands passed to `decide()`, as reviewer and as implementer:
  - 60 round-1 evidence commands;
  - 85 legitimate-work commands;
  - about 100 new bypass probes.
- A scratch git repository with a failing pre-commit hook and a bare remote.
- ruff 0.17.6 and pytest run in scratch.
- `commit_message_problems` and `check_review_evidence.check` run against the live `DECISION_REGISTER.md`.
- `uv run pytest -q -p no:cacheprovider tests/test_governance_guards.py` → 249 passed.
- ruff check, `ruff format --check` and mypy on `scripts/governance` → clean.

## 2. Per-finding status

| Finding | Status |
|---|---|
| PA-01 reviewer allowlist | VERIFIED (remaining `--fix-only` gap → PA-16) |
| PA-02 forbidden commands | VERIFIED (new gaps → PA-13, PA-15) |
| PA-03 protected set | VERIFIED (`.git/config`, `.git/hooks/*` and `conftest.py` at every depth are refused) |
| PA-04 checker severity rules | VERIFIED (round 1) |
| PA-05 PC smoke test | OPEN (owner's PC) |
| PA-06 commit-msg | VERIFIED |
| PA-07 cross-references | VERIFIED (minor drift → PA-18) |
| PA-08 frontend and evidence gates | VERIFIED (round 1) |
| PA-09 | VERIFIED. All 24 round-1 reviewer commands are refused; normal reviewer commands still pass. |
| PA-10 | VERIFIED, with ACCEPTED-RESIDUAL. All 36 round-1 implementer commands are refused. The residual is disclosed in G-2. |
| PA-11 | PARTIALLY VERIFIED. A root `pytest.ini` could still deselect the pin test (→ PA-14). |
| PA-12 | VERIFIED, with ACCEPTED-RESIDUAL. Exact Decided IDs are enforced. Disguised spellings such as "appr0ved", "OK'd" and homoglyphs are an inherent limit of a word list. |
| Best-effort wording | VERIFIED (minor drift → PA-18) |

**False positives.** None makes the framework unusable. Normal git, uv, ruff, mypy, npm, file and alembic work passes. These frictions remain:
- `git config --get core.hooksPath` is refused;
- `rm -rf` is refused everywhere (`rm -r` works);
- `find -delete/-exec` from the repository root is refused;
- `ruff format` with no path is refused;
- `cp .env.example .env` is refused.

## 3. New findings (round 2)

| ID | Severity | Summary | Required correction |
|---|---|---|---|
| PA-13 | MODERATE | Shell braces and reserved words (`{ …; }`, `if … then`, `!`, `for … do`) and `env -S '…'` hid forbidden commands. | Treat them as transparent leading tokens; recurse into `env -S`. |
| PA-14 | MODERATE | Tool configuration files (`pytest.ini`, `tox.ini`, `setup.cfg`, `mypy.ini`, `ruff.toml`, …) were writable. A root `pytest.ini` deselected the SHA pin test, both in pre-push and in owner verification. | Protect these files at any depth, and the frontend lint, type and test configuration. |
| PA-15 | MINOR | Two-letter git abbreviations (`reset --ha`, `commit --am`, `tag --de`, `push --de`) still executed. | Match shorter prefixes. |
| PA-16 | MODERATE | `ruff check --fix-only`, and `--config <file>` with `fix = true`, rewrote files. Reviewers could write through `--fix-only`. | Deny `--fix-only`; treat a `--config` file path as fixing on protected targets. |
| PA-17 | MINOR | `git am`, `cherry-pick` and `commit-tree` + `reset --soft` created commits without the commit hooks, and pre-push did not re-check the pushed commits. | Re-check the pushed range in pre-push, or forbid `am`, `commit-tree` and `branch -f`. |
| PA-18 | MINOR | Remaining gaps and drift: glob and parent-directory write forms (`.g?t/config`, `rm -r backend`, `mv backend …`); `perl -pi`; `git checkout HEAD -- backend/`; the Merge/Revert subject skipped the approval scan; the hook docstring still called local checks authoritative; §8.3 said "present" instead of "Decided". | Fix the heuristic, the scan and the wording. |

## 4. Recommendation at round 2
- Recommendation: CONDITIONAL APPROVAL
- Conditions:
  1. The owner confirms that remote branch protection is set on `main`, `development`, `Claude-version` and `by-agents`, and adopts the clean-checkout `verify_and_package.cmd` step before each acceptance.
  2. PA-14 is fixed and verified before any Sprint 4 implementation slice, or the owner waives it.
  3. PA-16 and PA-13 are fixed before GOV-1 is binding, or the owner waives them.
  4. The PA-05 PC smoke test is run on the owner's machine.
  5. PA-15, PA-17 and PA-18 are tracked and fixed in the next governance round.
- Residual-risk judgement (reviewer): G-2 is now adequate disclosure; PA-13, PA-15, PA-17 and PA-18 are covered by the owner-side controls once they exist. PA-14 was the exception, because it could also neutralise the owner's clean-checkout verification.
- Owner decision: PENDING
