# GOV-1: Principal Architect Verification of Corrections, Round 3

> **Provenance.** Run 2026-12-16 by the Principal Architect role as a read-only subagent. It ran in the implementer's session, in the build container, on a Linux copy of the repository with no `.git`. The hook was called through `decide()`, not exercised live in Claude Code, and nothing was run on Windows or on the owner's PC. This record condenses the reviewer's report; statuses, evidence and required corrections are kept as reported. Scratch work was done only in `/tmp/pa_verify3`.
>
> **Standard applied.** As in round 2: zero bypasses is not required. The questions were whether the corrections hold, whether legitimate work still runs, and whether the residual risk is disclosed (KNOWN_RISKS G-2) and covered by owner-side controls.
>
> The round-2 record lists PA-13 to PA-18 evidence only as summaries, so the reviewer rebuilt 75 evidence commands from those summaries.

## 1. Commands run (by the reviewer)
- 75 rebuilt round-2 evidence commands passed to `decide()` as implementer: all 75 refused (PA-13 shell grouping and reserved words, `env -S`; PA-14 test and lint configuration files; PA-15 abbreviated `--no-verify`/`--hard` etc.; PA-16 `ruff --fix-only` and `--config`; PA-17 `git am`, `commit-tree`, `branch -f`; PA-18 globs, directory-level `rm`/`mv`/`cp`, `perl -pi`, `git checkout HEAD -- <dir>`).
- 7 reviewer probes (`--fix-only`, `--fix-o`, `--config`): all refused.
- `commit_message_problems` against the live `DECISION_REGISTER.md`: Merge/Revert messages with approval words are refused; plain Merge/Revert subjects pass.
- Scratch repository with `core.hooksPath=.githooks` and a bare remote: hook-less protected commits, approval wording in a new branch, and a `--no-ff` merge hiding a protected change were all refused by pre-push; a normal commit passed the range check.
- 56 legitimate implementer commands and 10 reviewer commands: all allowed.
- 36 new bypass probes through `decide()` plus 3 live experiments (forged remote-tracking ref, `git replace`, nested `pyproject.toml` with pytest 8.4.2 and ruff).
- `PYTHONDONTWRITEBYTECODE=1 uv run pytest -q -p no:cacheprovider tests/test_governance_guards.py` → 282 passed; ruff check and `ruff format --check` on `scripts/governance` clean.

## 2. Per-finding status (as reported)

| Finding | Status |
|---|---|
| PA-01 reviewer allowlist | VERIFIED (`--fix-only` refused for reviewers on any path) |
| PA-02 forbidden commands | VERIFIED (shell functions and `coproc` → PA-21) |
| PA-03 protected set | VERIFIED |
| PA-04 checker severity rules | VERIFIED (round 1) |
| PA-05 PC smoke test | OPEN (owner's PC) |
| PA-06 commit-msg | VERIFIED |
| PA-07 cross-references | VERIFIED (minor drift in G-2 → PA-22) |
| PA-08 frontend and evidence gates | VERIFIED (round 1) |
| PA-09 | VERIFIED |
| PA-10 | ACCEPTED-RESIDUAL (G-2) |
| PA-11 | VERIFIED for ini-style files (nested `pyproject.toml` → PA-19) |
| PA-12 | ACCEPTED-RESIDUAL (word-list limit) |
| PA-13 | VERIFIED (new forms → PA-21) |
| PA-14 | VERIFIED for the listed files (nested `pyproject.toml` → PA-19) |
| PA-15 | VERIFIED |
| PA-16 | VERIFIED |
| PA-17 | VERIFIED (one way around it on new branches → PA-20) |
| PA-18 | VERIFIED |

## 3. New findings

### PA-19 (MODERATE): a nested `pyproject.toml` weakens the pytest and ruff gates
- Location: `scripts/governance/protected_paths.txt`; only the root `pyproject.toml` was protected.
- Evidence: `tests/pyproject.toml` with `[tool.pytest.ini_options] addopts="-k \"not test_pin\""` deselected the pin test in a pre-push-style pytest call (owner-style `pytest -q` from the root still failed it). `backend/pyproject.toml` with `[tool.ruff] exclude=["*"]` made `ruff check .` pass on a file with an F821 error. `decide()` allowed writing both files.
- Required correction: protect `*pyproject.toml` at any depth; optionally pin the gates' configuration.
- Verification test: guard and pre-commit tests that nested `pyproject.toml` files are protected.

### PA-20 (MINOR): the pre-push range check trusted local remote-tracking refs and replace refs
- Location: `scripts/governance/git_pre_push.py` (`rev-list local --not --remotes`; `diff-tree` honoured `refs/replace`).
- Evidence: after `git fetch . HEAD:refs/remotes/origin/zz` (allowed by `decide()`), a new-branch push of a protected change with "approved by owner" in the message was not refused by the range check. `git replace` also hid a change (already refused for agents by the guard).
- Required correction: for new branches exclude only what the remote really has (`git ls-remote`); run the hook's git calls with `GIT_NO_REPLACE_OBJECTS=1`.
- Verification test: scratch-repo test with a forged `refs/remotes` ref.

### PA-21 (MINOR): new shell forms hide forbidden commands
- Location: `scripts/governance/guard_lib.py` (`_TRANSPARENT`, `env -S` handling).
- Evidence: allowed as implementer: `f() { git reset --hard; }; f`, `function f { git reset --hard; }; f`, `coproc git reset --hard`, `env -iS 'git reset --hard'`.
- Required correction: treat `coproc`/`function` as transparent, scan function bodies, detect `S` in combined `env` flag clusters; or list under G-2.
- Verification test: add the four commands to the forbidden-command tests.

### PA-22 (MINOR): G-2 wording overstated verification
- Location: `docs/governance/KNOWN_RISKS.md` G-2; G-12 placed before G-11.
- Evidence: G-2 said "a third verification round's residual gaps (PA-13 to PA-18) were also closed"; these are round-2 findings, written up as closed before round 3 verified them. G-2 did not name the write channels the Bash heuristic does not see (`rsync`, `tar -C`, `unzip -d`, `git apply`, `patch`, `python -c open(...,'w')`, `git restore`/`checkout` of a subtree), which pre-commit and the pre-push range check catch.
- Required correction: reword G-2, name the channels and the backstop, reorder G-11/G-12.
- Verification test: owner reads the corrected document.

## 4. Verified by the reviewer / reported by the implementer
- **Verified by the reviewer:** the 75 rebuilt round-2 commands and 7 reviewer probes are refused; Merge/Revert scan; pre-push range check (except PA-20); 66 legitimate commands allowed; PA-19/PA-20 reproduced live; PA-21 reproduced through `decide()`; 282 governance tests passed; ruff clean.
- **Reported by the implementer, not checked by the reviewer:** the full suite (953 passed at the time); any behaviour on Windows or the owner's PC; live Claude Code hook wiring; that remote branch protection exists.

## 5. Recommendation
- **CONDITIONAL APPROVAL.** Conditions:
  1. The owner confirms remote branch protection on `main`, `development`, `Claude-version` and `by-agents`, and adopts the clean-checkout `scripts\verify_and_package.cmd` step before each acceptance.
  2. The owner runs the PA-05 smoke test on their PC.
  3. Before the first Sprint 4 implementation slice, PA-19 is fixed and verified, or waived explicitly by the owner.
  4. The owner accepts PA-20, PA-21 and PA-22 as tracked residuals under G-2, to be fixed in the next governance round.
- Residual-risk judgement (as reported): G-2 is adequate disclosure once PA-22's wording is corrected. None of the new findings lets an agent change protected code on a protected branch without the owner seeing the diff.

## 6. Owner decision
- Decision: PENDING

> **Implementer note (added after this review, not verified by the Principal Architect):** PA-19, PA-20, PA-21 and PA-22 were corrected after this report. See `GOV-1_CORRECTIONS_AND_VERIFICATION.md`. A fourth Principal Architect round verified them: see `GOV-1_PA_VERIFICATION_ROUND4.md`.
