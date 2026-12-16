"""Deterministic structure check for a sprint acceptance report.

Usage: python scripts/governance/check_review_evidence.py <report.md> [...]

Validates a report written from docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md:
- every required section is present;
- every finding has all required fields, a valid severity and a valid status;
- an APPROVE recommendation has no unresolved CRITICAL or MAJOR finding;
- the owner decision is one of PENDING / APPROVED / REJECTED; an owner approval over a REJECT
  recommendation must record a rationale (the owner is the final authority);
- automated-check evidence states who ran each check.

This checks structure and consistency only. It cannot judge whether the review is correct;
that remains a human and reviewer responsibility. It never modifies files.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REQUIRED_SECTIONS = (
    "## 1. Scope and Authorization",
    "## 2. Baseline",
    "## 3. Changes Reviewed",
    "## 4. Automated Checks",
    "## 5. Specialist Reviews",
    "## 6. Findings",
    "## 7. Evidence Classification",
    "## 8. Principal Architect Recommendation",
    "## 9. Owner Decision",
)
FINDING_FIELDS = (
    "Severity",
    "Location",
    "Evidence",
    "Expected",
    "Actual",
    "Required correction",
    "Verification test",
    "Status",
)
SEVERITIES = {"CRITICAL", "MAJOR", "MODERATE", "MINOR"}
STATUSES = {"OPEN", "RESOLVED", "VERIFIED", "WAIVED-BY-OWNER"}
RECOMMENDATIONS = {"APPROVE", "REJECT", "CONDITIONAL APPROVAL"}
OWNER_DECISIONS = {"PENDING", "APPROVED", "REJECTED"}

_FINDING_HEAD = re.compile(r"^### Finding\s+(\S+)", re.M)
_FIELD = re.compile(r"^-\s*\*{0,2}([A-Za-z ]+?)\*{0,2}\s*:\s*(.*)$", re.M)


def _section(text: str, heading: str) -> str:
    start = text.find(heading)
    if start < 0:
        return ""
    nxt = text.find("\n## ", start + len(heading))
    return text[start + len(heading) : nxt if nxt >= 0 else len(text)]


def _value(block: str, name: str) -> str:
    for m in _FIELD.finditer(block):
        if m.group(1).strip().lower() == name.lower():
            return m.group(2).strip()
    return ""


def check(text: str) -> list[str]:
    errors: list[str] = []
    for sec in REQUIRED_SECTIONS:
        if sec not in text:
            errors.append(f"missing section '{sec}'")

    findings_text = _section(text, "## 6. Findings")
    heads = list(_FINDING_HEAD.finditer(findings_text))
    open_blocking: list[str] = []
    for idx, m in enumerate(heads):
        end = heads[idx + 1].start() if idx + 1 < len(heads) else len(findings_text)
        block = findings_text[m.end() : end]
        fid = m.group(1)
        for field in FINDING_FIELDS:
            if not _value(block, field):
                errors.append(f"finding {fid}: missing '{field}'")
        sev = _value(block, "Severity").upper()
        if sev and sev not in SEVERITIES:
            errors.append(f"finding {fid}: invalid severity '{sev}'")
        status = _value(block, "Status").upper()
        if status and status not in STATUSES:
            errors.append(f"finding {fid}: invalid status '{status}'")
        if sev in {"CRITICAL", "MAJOR"} and status in {"OPEN", "RESOLVED"}:
            open_blocking.append(fid)
    if not heads and "no findings" not in findings_text.lower():
        errors.append("section 6 has no findings; write 'No findings.' explicitly if none")

    checks = _section(text, "## 4. Automated Checks")
    rows = [r for r in checks.splitlines() if r.startswith("|") and not set(r) <= set("|-: ")]
    for row in rows[1:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) < 4 or not cells[3]:
            errors.append(f"automated check row lacks 'Run by': {row.strip()[:80]}")

    evidence = _section(text, "## 7. Evidence Classification")
    for sub in ("Verified by reviewers", "Reported by the implementer"):
        if sub.lower() not in evidence.lower():
            errors.append(f"section 7 must contain '{sub}'")

    rec = _value(_section(text, "## 8. Principal Architect Recommendation"), "Recommendation")
    rec = rec.upper().strip("* ")
    if rec not in RECOMMENDATIONS:
        errors.append(f"recommendation must be one of {sorted(RECOMMENDATIONS)}, got '{rec}'")
    if rec == "APPROVE" and open_blocking:
        errors.append(
            f"APPROVE with unverified CRITICAL/MAJOR findings: {', '.join(open_blocking)}"
        )

    owner_sec = _section(text, "## 9. Owner Decision")
    owner = _value(owner_sec, "Decision").upper().strip("* ")
    if owner not in OWNER_DECISIONS:
        errors.append(f"owner decision must be one of {sorted(OWNER_DECISIONS)}, got '{owner}'")
    if owner == "APPROVED" and rec == "REJECT" and not _value(owner_sec, "Rationale"):
        # The owner may overrule the recommendation, but the reason must be recorded.
        errors.append("owner APPROVED over a REJECT recommendation without a 'Rationale'")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    status = 0
    for name in argv[1:]:
        errs = check(Path(name).read_text(encoding="utf-8"))
        if errs:
            status = 1
            print(f"{name}: {len(errs)} problem(s)")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"{name}: structure OK")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))
