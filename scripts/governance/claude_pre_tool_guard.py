"""Claude Code PreToolUse hook: deterministic governance guard for every agent.

Wired in .claude/settings.json for Edit, Write, MultiEdit, NotebookEdit and Bash.
Reads the hook JSON from stdin. Exit 0 = no objection (normal permission flow continues);
exit 2 = block, with the reason on stderr (shown to the agent).

Rules (docs/governance/AGENT_GOVERNANCE.md §8.3):
1. Read-only reviewer agents may not edit or write any file, and may run only allowlisted
   read-only Bash commands.
2. No agent may edit or write a protected path (scripts/governance/protected_paths.txt).
3. No agent may run history-rewriting, hook-skipping or destructive commands.
4. Bash commands that look like writes and name a protected path are blocked.
Rules 1, 3 and 4 inspect Bash commands token by token. They are best-effort guard rails, not a
sandbox. The authoritative controls are outside agent reach: remote branch protection, the owner
running scripts\verify_and_package.cmd on a clean checkout, and the owner's review of each commit
(docs/governance/KNOWN_RISKS.md G-2).

This script never modifies anything.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guard_lib as g  # noqa: E402

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def _block(reason: str) -> int:
    sys.stderr.write(f"AstraQuant governance guard: {reason}\n")
    return 2


def decide(event: dict[str, object]) -> tuple[int, str]:
    tool = str(event.get("tool_name", ""))
    tool_input = event.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    agent = str(event.get("agent_type") or "")
    patterns = g.load_patterns()

    if tool in EDIT_TOOLS:
        if agent in g.READ_ONLY_AGENTS:
            return 2, f"'{agent}' is a read-only reviewer and cannot use {tool}."
        raw = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        rel = g.to_repo_relative(str(raw)) if raw else None
        if rel:
            pat = g.protected_match(rel, patterns)
            if pat:
                return 2, (
                    f"{rel} is protected by '{pat}' in scripts/governance/protected_paths.txt. "
                    "Changing it needs explicit human-owner authorization; stop and report."
                )
        return 0, ""

    if tool == "Bash":
        command = str(tool_input.get("command", ""))
        label = g.forbidden_for_all(command, patterns)
        if label:
            return 2, f"blocked command ({label}). Ask the human owner instead."
        if agent in g.READ_ONLY_AGENTS:
            why = g.read_only_violation(command)
            if why:
                return 2, f"'{agent}' is a read-only reviewer: {why}."
        hit = g.bash_protected_write(command, patterns)
        if hit:
            return 2, f"this command appears to modify a protected path: {hit}."
        return 0, ""

    return 0, ""


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError) as exc:
        return _block(f"could not read hook input ({exc}); failing closed")
    code, reason = decide(event)
    if code:
        return _block(reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
