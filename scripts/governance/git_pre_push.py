"""git pre-push hook: run the targeted invariant tests before anything leaves the machine.

Targeted (fast) tests only; the full suite remains scripts/verify_and_package.cmd:
- tests/test_sprint3b4_monte_carlo_risk.py::test_approved_slices_are_unchanged (engine SHA-256 pins)
- tests/test_virtual_only_isolation.py (no broker execution routes or SDKs)
- tests/test_governance_guards.py (the governance guards themselves)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guard_lib as g  # noqa: E402

TARGETS = [
    "tests/test_sprint3b4_monte_carlo_risk.py::test_approved_slices_are_unchanged",
    "tests/test_virtual_only_isolation.py",
    "tests/test_governance_guards.py",
]


def main() -> int:
    cmd = ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider", *TARGETS]
    print("pre-push: $", " ".join(cmd), flush=True)
    code = subprocess.run(cmd, cwd=g.REPO_ROOT).returncode
    if code != 0:
        print("pre-push REFUSED: invariant tests failed", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
