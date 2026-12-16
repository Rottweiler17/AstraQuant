# GOV-1: Principal Architect Verification of Corrections, Round 4

> **Provenance.** Run 2026-12-16 by the Principal Architect role as a read-only subagent, narrowly scoped to the corrections for PA-19 to PA-22. It ran in the build container on a Linux copy of the repository with no `.git`. The hook was called through `decide()`; PA-20 was exercised in a scratch git repository (git 2.43.0) with bare remotes, with the hook's test step stubbed so only the range check ran. Nothing ran on Windows or on the owner's PC. Scratch work: `/tmp/pa_verify4`. This record condenses the reviewer's report.

## 1. Commands run (by the reviewer)
- 9 round-3 evidence items through `decide()` as implementer: all refused.
- About 50 variant probes (nested configuration files; `function f()`, `f() ( … )`, nested functions, multi-line functions; `coproc` with redirections and `coproc ( … )`; `env -vS`, `--split-string=…`, `-S'…'`, `-i -S`, `-uFOO -S`, `/usr/bin/env -iS`).
- Scratch repository: (A) normal new-branch push; (B) forged `refs/remotes/origin/zz` plus a new-branch push of an engine change with "approved by owner", by remote name and by URL; (C) `git replace` of a protected commit, on existing and new branches; (F) `.git/info/grafts`; (E) unreachable URL, no arguments, only `origin`, unknown remote SHA, empty second remote.
- 28 legitimate commands and writes through `decide()`.
- `PYTHONDONTWRITEBYTECODE=1 uv run pytest -q -p no:cacheprovider tests/test_governance_guards.py` → 294 passed; `ruff check` and `ruff format --check` on `scripts/governance` clean.

## 2. Status (as reported)

| Finding | Status | Evidence (summary) |
|---|---|---|
| PA-19 | VERIFIED | Every nested `pyproject.toml` tried is refused by Write, redirect, `cp` and `cd … &&`; nested `.ruff.toml`, `pytest.ini`, `setup.cfg`, `conftest.py` refused; pre-commit path covered by a test. |
| PA-20 | VERIFIED | (A) passed; (B) refused by name and by URL with both problems reported; (C) and (F) refused; (E) fails closed (exit 1). Gap noted: the regression test covers the forged ref, not replace refs. |
| PA-21 | VERIFIED | The four round-3 forms and all variants listed above are refused. |
| PA-22 | VERIFIED (wording; owner to read) | G-2 provenance accurate, write channels and backstops named, G-11/G-12 in order. |

## 3. New finding

### PA-23 (MINOR): wrapper options that take a separate value ended the wrapper scan
- Location: `scripts/governance/guard_lib.py`, `_unwrap()`. `time` was matched as a reserved word before the wrapper list, and separate option values (`-a NAME`, `-s SIG`, `-u VAR`, `-C DIR`) were not consumed.
- Evidence (allowed as implementer): `time -p git reset --hard`, `time -p git push --force`, `! time -p git reset --hard`, `time -p rm -rf /tmp/x`, `exec -a x git reset --hard`, `timeout -s KILL 60 git reset --hard`, `env -u FOO git reset --hard`, `env -C /tmp git reset --hard`.
- Impact (as reported): limited; force push and deletion are still stopped by remote protection, protected changes by pre-commit, pre-push and owner review. Within G-2's "new spelling" class. Probably older than round 3.
- Required correction: check wrappers before reserved words for `time`; consume the value of value-taking wrapper options; or list under G-2.
- Verification test: the eight commands refused; `time uv run pytest -q` and `timeout 600 uv run pytest -q` still allowed.

## 4. Verified by the reviewer / reported by the implementer
- **Verified by the reviewer:** all of section 1; 294 tests; ruff clean; G-2 text.
- **Reported by the implementer, not checked:** the full suite; Windows/PC behaviour (PA-05); live Claude Code hook wiring; remote branch protection; the corrections summary document.

## 5. Recommendation
- **CONDITIONAL APPROVAL** of GOV-1. Conditions:
  1. Owner confirms remote branch protection on `main`, `development`, `Claude-version`, `by-agents` and adopts the clean-checkout `scripts\verify_and_package.cmd` step before each acceptance.
  2. Owner runs the PA-05 smoke test on their PC.
  3. PA-23 fixed and verified, or accepted as a tracked G-2 residual. Not a blocker for Sprint 4, given the backstops.
  4. Owner reads and confirms the corrected G-2.
- None of PA-19 to PA-23 lets an agent get protected code onto a protected branch without the owner seeing the diff.

## 6. Owner decision
- Decision: PENDING

> **Implementer note (added after this review, not verified by the Principal Architect):** PA-23 was corrected after this report (wrappers checked before reserved words; value-taking options of `env`, `exec`, `timeout`, `sudo`, `doas`, `nice`, `ionice`, `stdbuf`, `xargs` consume their value). The eight evidence commands are now regression tests, and `time`/`timeout`/`nice` forms of `uv run pytest -q` remain allowed (307 governance tests). The replace-ref case is not yet a regression test.
