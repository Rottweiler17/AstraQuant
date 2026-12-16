"""git pre-commit hook: protected paths, secrets, lint, types (deterministic, read-only).

Invoked by .githooks/pre-commit. Inspects only the staged snapshot; never modifies files.
Exit 0 = commit proceeds; non-zero = commit refused with reasons.

Checks:
1. Staged changes (add/modify/delete/rename) to protected paths are refused unless the human
   owner sets ASTRAQUANT_OWNER_OVERRIDE=1 in their own shell for an authorized change.
2. Added lines are scanned for secrets; .env files (except .env.example) are refused.
3. ruff check on staged Python files; ruff format --check on newly added Python files only
   (never on approved files, never the whole repository).
4. mypy backend when any backend Python file is staged.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guard_lib as g  # noqa: E402


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=g.REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout


def _run(cmd: list[str]) -> int:
    print("  $", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=g.REPO_ROOT).returncode


def main() -> int:
    failures: list[str] = []
    status = _git("diff", "--cached", "--name-status", "-M", "--diff-filter=ACMRDT", "-z")
    parts = [p for p in status.split("\0") if p]
    touched: list[str] = []
    added: list[str] = []
    i = 0
    while i < len(parts):
        code = parts[i]
        if code.startswith(("R", "C")):
            touched += [parts[i + 1], parts[i + 2]]
            i += 3
            continue
        touched.append(parts[i + 1])
        if code == "A":
            added.append(parts[i + 1])
        i += 2

    patterns = g.load_patterns()
    protected = g.staged_protected(touched, patterns)
    if protected and os.environ.get(g.OWNER_OVERRIDE_ENV) != "1":
        failures.append(
            "protected paths staged (owner authorization required):\n    "
            + "\n    ".join(protected)
            + f"\n  The human owner may re-run with {g.OWNER_OVERRIDE_ENV}=1"
            + " for an authorized change."
        )
    elif protected:
        print(f"pre-commit: owner override used for: {', '.join(protected)}")

    env_files = [p for p in touched if Path(p).name.startswith(".env") and p != ".env.example"]
    if env_files:
        failures.append("environment files must never be committed: " + ", ".join(env_files))

    diff = _git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR")
    current = ""
    added_lines: list[str] = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            added_lines.append(f"{current}: {line[1:]}")
    secrets = g.find_secrets(added_lines)
    if secrets:
        failures.append("possible secrets in added lines:\n    " + "\n    ".join(secrets))

    staged_py = [p for p in touched if p.endswith(".py") and (g.REPO_ROOT / p).exists()]
    if staged_py and _run(["uv", "run", "ruff", "check", *staged_py]) != 0:
        failures.append("ruff check failed on staged Python files")
    new_py = [p for p in added if p.endswith(".py")]
    if new_py and _run(["uv", "run", "ruff", "format", "--check", *new_py]) != 0:
        failures.append("ruff format --check failed on newly added Python files")
    backend_py = any(p.startswith("backend/") for p in staged_py)
    if backend_py and _run(["uv", "run", "mypy", "backend"]) != 0:
        failures.append("mypy backend failed")

    if failures:
        print("\npre-commit REFUSED:\n- " + "\n- ".join(failures), file=sys.stderr)
        return 1
    print("pre-commit: governance checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
