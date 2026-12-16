# GOV-1: Review Findings, Corrections and Verification Summary

**Date:** 2026-12-16. **Status of GOV-1:** PROPOSED (owner decision pending).
**Sources:** `GOV-1_PRINCIPAL_ARCHITECT_REVIEW.md` and `GOV-1_PA_VERIFICATION_ROUND1.md` to `ROUND4.md` in this folder.

All reviews ran as read-only Principal Architect subagents in the build container (Linux copy, no `.git`), calling the hook through `decide()` and scratch git repositories. None ran live in Claude Code or on the owner's Windows PC.

## Findings

| ID | Severity | Topic | Raised | Status |
|---|---|---|---|---|
| PA-01 | MAJOR | Reviewer allowlist bypasses | Initial | VERIFIED (rounds 1–3) |
| PA-02 | MAJOR | Forbidden-command bypasses | Initial | VERIFIED (round 3) |
| PA-03 | MAJOR | Decision register and protected set | Initial | VERIFIED |
| PA-04 | MODERATE | Review-evidence checker severity rules | Initial | VERIFIED (round 1) |
| PA-05 | MODERATE | Smoke test on the owner's PC | Initial | **OPEN, owner action** |
| PA-06 | MINOR | commit-msg checks | Initial | VERIFIED |
| PA-07 | MINOR | Cross-references | Initial | VERIFIED |
| PA-08 | MINOR | Frontend and evidence gates | Initial | VERIFIED (round 1) |
| PA-09 | MAJOR | Reviewer allowlist, round-1 forms | Round 1 | VERIFIED (round 2) |
| PA-10 | MAJOR | Forbidden commands via shell constructs | Round 1 | ACCEPTED-RESIDUAL (G-2) |
| PA-11 | MODERATE | Test/lint configuration files | Round 1 | VERIFIED (nested pyproject via PA-19) |
| PA-12 | MINOR | Approval-word list limit | Round 1 | ACCEPTED-RESIDUAL |
| PA-13 | MODERATE | Shell grouping, reserved words, `env -S` | Round 2 | VERIFIED (round 3) |
| PA-14 | MODERATE | Configuration files at any depth | Round 2 | VERIFIED (round 3) |
| PA-15 | MINOR | Abbreviated git options | Round 2 | VERIFIED (round 3) |
| PA-16 | MODERATE | `ruff --fix-only`, `--config` | Round 2 | VERIFIED (round 3) |
| PA-17 | MINOR | Hook-less commits (pre-push range check) | Round 2 | VERIFIED (round 3) |
| PA-18 | MINOR | Globs, directory-level writes, `perl -pi` | Round 2 | VERIFIED (round 3) |
| PA-19 | MODERATE | Nested `pyproject.toml` | Round 3 | VERIFIED (round 4) |
| PA-20 | MINOR | Forged remote-tracking and replace refs | Round 3 | VERIFIED (round 4); replace-ref case has no regression test yet |
| PA-21 | MINOR | Functions, `coproc`, `env -iS` | Round 3 | VERIFIED (round 4) |
| PA-22 | MINOR | G-2 wording | Round 3 | VERIFIED (round 4); owner to read |
| PA-23 | MINOR | Wrapper options with a separate value (`time -p`, `env -u VAR`) | Round 4 | **FIXED, not re-verified by the Principal Architect** |

## Evidence of the implementer's last run (container, after the PA-23 fix)
- `uv run pytest -q -p no:cacheprovider tests/test_governance_guards.py` → 307 passed.
- `uv run pytest -q -p no:cacheprovider` → 978 passed, 1 warning (671 existing + 307 governance).
- `uv run ruff check .` → All checks passed. `uv run mypy backend` → no issues in 70 files; `uv run mypy scripts/governance` → no issues in 6 files.
- Not run: `scripts\verify_and_package.cmd` on the PC (needs the `.claude` install first), frontend checks (no frontend change), live Claude Code hook.

## Principal Architect recommendation (round 4)
CONDITIONAL APPROVAL. Conditions for the owner:
1. Confirm remote branch protection on `main`, `development`, `Claude-version`, `by-agents`, and adopt the clean-checkout `scripts\verify_and_package.cmd` step before each acceptance.
2. Run the PA-05 smoke test on the PC (after running `D:\Trading\AstraQuant_claude_install\INSTALL.cmd`).
3. Accept PA-23 as fixed by the implementer, or ask for a fifth verification round.
4. Read and confirm `KNOWN_RISKS.md` G-2.

## Model of control (KNOWN_RISKS G-2)
Local guards (Claude Code hook, git hooks) are best-effort guard rails. The authoritative controls are owner-side: remote branch protection, the owner's clean-checkout verification, and owner review of every diff.
