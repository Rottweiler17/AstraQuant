"""git pre-push hook: re-check the pushed commits, then run the targeted invariant tests.

1. Every commit being pushed is checked for protected-path changes and commit-message problems
   (PA-17). This catches commits created without the commit hooks (git am, cherry-pick,
   commit-tree, --no-verify). For a new remote branch, only commits the remote really has
   (from `git ls-remote`) are excluded, so forged local refs/remotes/* refs cannot hide a
   commit, and replace refs are ignored (GIT_NO_REPLACE_OBJECTS=1) (PA-20). The human owner
   may push an authorized change with ASTRAQUANT_OWNER_OVERRIDE=1.
2. Targeted (fast) tests; the full suite remains scripts/verify_and_package.cmd:
   - tests/test_sprint3b4_monte_carlo_risk.py::test_approved_slices_are_unchanged (engine pins)
   - tests/test_virtual_only_isolation.py (no broker execution routes or SDKs)
   - tests/test_governance_guards.py (the governance guards themselves)
Read-only: never modifies files or refs.
"""

from __future__ import annotations

import os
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
ZERO = "0" * 40


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=g.REPO_ROOT,
        env={**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"},
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout


def _remote_known(remote: str) -> list[str]:
    """SHAs the remote really has and that exist locally (not local refs/remotes/*)."""
    shas = {line.split()[0] for line in _git("ls-remote", remote).splitlines() if line.strip()}
    known = []
    for sha in sorted(shas):
        exists = subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
            cwd=g.REPO_ROOT,
            env={**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"},
            capture_output=True,
            check=False,
        )
        if exists.returncode == 0:
            known.append(sha)
    return known


def pushed_commits(stdin_text: str, remote: str = "origin") -> list[str]:
    commits: list[str] = []
    known: list[str] | None = None
    for line in stdin_text.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        _local_ref, local_sha, _remote_ref, remote_sha = parts
        if local_sha == ZERO:
            continue  # deletion: refused for agents by the Claude Code guard; owner's choice
        if remote_sha == ZERO:
            if known is None:
                known = _remote_known(remote)
            rev = _git("rev-list", local_sha, "--not", *known)
        else:
            rev = _git("rev-list", f"{remote_sha}..{local_sha}")
        commits += [c for c in rev.split() if c not in commits]
    return commits


def check_commits(commits: list[str]) -> list[str]:
    patterns = g.load_patterns()
    register = g.REPO_ROOT / "docs" / "governance" / "DECISION_REGISTER.md"
    register_text = register.read_text(encoding="utf-8") if register.exists() else ""
    override = os.environ.get(g.OWNER_OVERRIDE_ENV) == "1"
    problems: list[str] = []
    for sha in commits:
        files = _git("diff-tree", "--no-commit-id", "--name-only", "-r", "-m", "--root", sha)
        protected = g.staged_protected(sorted(set(files.split("\n")) - {""}), patterns)
        if protected and not override:
            problems.append(f"{sha[:10]} changes protected paths: " + "; ".join(protected))
        message = _git("log", "-1", "--format=%B", sha)
        for p in g.commit_message_problems(message, register_text):
            problems.append(f"{sha[:10]} commit message: {p}")
    return problems


def main() -> int:
    stdin_text = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        remote = sys.argv[2] if len(sys.argv) > 2 else (sys.argv[1] if len(sys.argv) > 1 else "")
        problems = check_commits(pushed_commits(stdin_text, remote or "origin"))
    except subprocess.CalledProcessError as exc:
        print(f"pre-push REFUSED: could not inspect pushed commits ({exc})", file=sys.stderr)
        return 1
    if problems:
        print("pre-push REFUSED:\n- " + "\n- ".join(problems), file=sys.stderr)
        print(
            f"  The human owner may push an authorized change with {g.OWNER_OVERRIDE_ENV}=1.",
            file=sys.stderr,
        )
        return 1
    cmd = ["uv", "run", "pytest", "-q", "-p", "no:cacheprovider", *TARGETS]
    print("pre-push: $", " ".join(cmd), flush=True)
    code = subprocess.run(cmd, cwd=g.REPO_ROOT).returncode
    if code != 0:
        print("pre-push REFUSED: invariant tests failed", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
