"""git commit-msg hook: Conventional Commits subject and no agent approval claims."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guard_lib as g  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("commit-msg: missing message file argument", file=sys.stderr)
        return 1
    message = Path(argv[1]).read_text(encoding="utf-8", errors="replace")
    register = g.REPO_ROOT / "docs" / "governance" / "DECISION_REGISTER.md"
    register_text = register.read_text(encoding="utf-8") if register.exists() else ""
    problems = g.commit_message_problems(message, register_text)
    if problems:
        print("commit-msg REFUSED:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
