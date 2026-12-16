# Sprint Acceptance Report — <Sprint / Slice ID>

<!--
Copy this file to docs/acceptance/<SPRINT_ID>_ACCEPTANCE.md and fill it in.
Validate with:
    uv run --no-project python scripts/governance/check_review_evidence.py docs/acceptance/<SPRINT_ID>_ACCEPTANCE.md
Keep the numbered section headings exactly as written; the checker looks for them.
-->

## 1. Scope and Authorization
- Authorization: <decision register ID and date>
- In scope: <list>
- Out of scope: <list>
- Protected paths unlocked by the owner: <none / list with decision ID>

## 2. Baseline
- Branch: <branch>
- Base commit: <full SHA> (<description>)
- Reviewed commit: <full SHA>
- Tags: <tags, if any>

## 3. Changes Reviewed
| File | Change | Reviewer(s) |
| :--- | :--- | :--- |
| <path> | <added/modified> | <roles> |

## 4. Automated Checks
| Check | Command | Result | Run by |
| :--- | :--- | :--- | :--- |
| Backend tests | `uv run pytest -q` | <N passed, exit 0> | <QA Reviewer / implementer / verify script> |
| Lint | `uv run ruff check .` | <exit code> | <who> |
| Types | `uv run mypy backend` | <exit code> | <who> |
| Frontend | `npm run typecheck && npm run lint && npm run test` | <result> | <who> |
| Full verification | `scripts\verify_and_package.cmd` | <steps, exit codes> | <who> |

Checks not run, with reason: <none / list>

## 5. Specialist Reviews
| Reviewer | Scope reviewed | Findings raised | Summary |
| :--- | :--- | :--- | :--- |
| Quant Reviewer | | | |
| Market-Data Reviewer | | | |
| Security Reviewer | | | |
| QA Reviewer | | | |
| Frontend Reviewer | | | |

## 6. Findings
<!-- One block per finding, or the line "No findings." -->

### Finding PA-01
- Severity: <CRITICAL | MAJOR | MODERATE | MINOR>
- Location: <file:line or test ID>
- Evidence: <command and output, reproduction steps or quoted code; say who ran it>
- Expected: <expected behaviour>
- Actual: <actual behaviour>
- Required correction: <what must change>
- Verification test: <test that proves the fix>
- Status: <OPEN | RESOLVED | VERIFIED | WAIVED-BY-OWNER>

## 7. Evidence Classification
### Verified by reviewers
- <claim> — <reviewer, how verified>

### Reported by the implementer
- <claim> — <source, not independently verified>

## 8. Principal Architect Recommendation
- Recommendation: <APPROVE | REJECT | CONDITIONAL APPROVAL>
- Conditions: <for CONDITIONAL APPROVAL>
- Not covered by tests: <list>
- Reasoning: <short>

## 9. Owner Decision
- Decision: PENDING
- Register ID: <decision register ID; required once the decision is not PENDING; the owner records it in docs/governance/DECISION_REGISTER.md>
- Date: <date>
- Rationale: <required if the owner approves against a REJECT recommendation>
