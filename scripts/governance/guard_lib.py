"""Deterministic governance checks shared by the Claude Code hook and the git hooks.

Standard library only (runs before any project dependency is installed). Nothing here deletes,
moves or rewrites files; every function only inspects text and returns findings.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shlex
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

GOVERNANCE_DIR = Path(__file__).resolve().parent
REPO_ROOT = GOVERNANCE_DIR.parent.parent
PROTECTED_PATHS_FILE = GOVERNANCE_DIR / "protected_paths.txt"

OWNER_OVERRIDE_ENV = "ASTRAQUANT_OWNER_OVERRIDE"

# Subagents that must never change the repository (see docs/governance/AGENT_GOVERNANCE.md §3).
READ_ONLY_AGENTS = frozenset(
    {
        "principal-architect",
        "quant-reviewer",
        "market-data-reviewer",
        "security-reviewer",
        "qa-reviewer",
        "frontend-reviewer",
    }
)


# --------------------------------------------------------------------------- protected paths
@dataclass(frozen=True)
class ProtectedPatterns:
    include: tuple[str, ...]
    exclude: tuple[str, ...]


def load_patterns(path: Path = PROTECTED_PATHS_FILE) -> ProtectedPatterns:
    include: list[str] = []
    exclude: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            exclude.append(line[1:].strip())
        else:
            include.append(line)
    return ProtectedPatterns(tuple(include), tuple(exclude))


def to_repo_relative(path: str, root: Path = REPO_ROOT) -> str | None:
    """Return the repository-relative POSIX path, or None if ``path`` is outside the repository."""
    p = Path(path.replace("\\", "/"))
    if not p.is_absolute():
        p = root / p
    try:
        rel = os.path.relpath(os.path.normpath(str(p)), os.path.normpath(str(root)))
    except ValueError:  # different drive on Windows
        return None
    rel = rel.replace("\\", "/")
    if rel == ".." or rel.startswith("../"):
        return None
    return "" if rel == "." else rel


def _match(rel: str, pattern: str) -> bool:
    if os.name == "nt":
        rel, pattern = rel.lower(), pattern.lower()
    if pattern.endswith("/"):
        return rel == pattern[:-1] or rel.startswith(pattern)
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatchcase(rel, pattern)
    return rel == pattern


def protected_match(rel: str, patterns: ProtectedPatterns) -> str | None:
    """Return the matching protected pattern for a repository-relative path, else None."""
    if any(_match(rel, ex) for ex in patterns.exclude):
        return None
    for pat in patterns.include:
        if _match(rel, pat):
            return pat
    return None


# --------------------------------------------------------------------------- Bash policies
_SEGMENT_SPLIT = re.compile(r"\|\||&&|;|\||\n")

# Commands no agent may run, whatever its role.
FORBIDDEN_FOR_ALL: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bgit\s+push\b.*(\s--force\b|\s-f\b|--force-with-lease|\s\+\S)"), "force push"),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "git reset --hard"),
    (re.compile(r"\bgit\s+(rebase|filter-branch|filter-repo|replace)\b"), "history rewrite"),
    (re.compile(r"\bgit\s+commit\b.*--amend\b"), "amending a commit"),
    (re.compile(r"\bgit\s+tag\b.*(\s-d\b|--delete\b|\s-f\b|--force\b)"), "deleting/moving a tag"),
    (re.compile(r"\bgit\s+branch\b.*(\s-D\b|--delete\s+--force)"), "force-deleting a branch"),
    (re.compile(r"\bgit\s+clean\b.*-\w*f"), "git clean -f"),
    (re.compile(r"--no-verify\b"), "skipping git hooks"),
    (re.compile(r"\bgit\s+config\b.*\bcore\.hooksPath\b"), "changing the hooks path"),
    (re.compile(OWNER_OVERRIDE_ENV), "the owner override is for the human owner only"),
    (re.compile(r"\brm\s+(-\w*r\w*f|-\w*f\w*r)\b"), "rm -rf"),
    (re.compile(r"\balembic\b.*\b(downgrade|stamp)\b"), "alembic downgrade/stamp"),
    (
        re.compile(r"\bruff\s+format\b(?![^\n]*--check)(?![^\n]*--diff)(\s+\.)?\s*($|[;&|])"),
        "whole-repository ruff format (reformats approved files)",
    ),
)

_WRITE_HINT = re.compile(
    r"(>|\btee\b|\bsed\b[^|;&]*\s-i|\bperl\b[^|;&]*\s-i|\bmv\b|\bcp\b|\brm\b|\btruncate\b|"
    r"\bgit\s+(checkout|restore|rm|mv)\b|\bSet-Content\b|\bOut-File\b|\bRemove-Item\b)"
)

# Read-only allowlist for reviewer agents (each pipeline segment must match one entry).
_UV_OPTS = r"(--(frozen|locked|no-sync|offline|quiet)\s+|-q\s+)*"
_READ_ONLY_ALLOW: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        # git: inspection subcommands only; no file output, no pager/external commands.
        r"git\s+(status|diff|log|show|blame|ls-files|ls-tree|rev-parse|cat-file|describe|"
        r"merge-base|shortlog|grep|branch\s+(--list|-a|-v|-vv|-r|--show-current)|"
        r"tag\s+(--list|-l)|worktree\s+list|stash\s+list)\b"
        r"(?!.*(--output|--open-files-in-pager|\s-O|--ext-diff|--textconv)).*",
        r"git\s+(branch|tag)\s*",
        # tests and static checks (pytest executes test code by design; QA runs it read-only)
        rf"uv\s+run\s+{_UV_OPTS}(python\s+-m\s+)?pytest\b.*",
        rf"uv\s+run\s+{_UV_OPTS}ruff\s+check\b(?!.*(--fix|--unsafe-fixes|--add-noqa|--output-file|\s-o\b)).*",
        rf"uv\s+run\s+{_UV_OPTS}ruff\s+format\s+.*(--check|--diff).*",
        rf"uv\s+run\s+{_UV_OPTS}mypy\b(?!.*(--install-types|-report|--junit-xml)).*",
        rf"uv\s+run\s+{_UV_OPTS}alembic\s+(current|history|heads|check|show)\b.*",
        r"uv\s+(tree|pip\s+list|pip\s+show)\b.*",
        r"npm\s+(run\s+(typecheck|lint|test)|test|ls)\b(?!.*(\bfix\b|\s-u\b|--update)).*",
        # plain file inspection
        r"(ls|dir|pwd|cat|head|tail|wc|grep|egrep|cut|diff|cmp|stat|file|which|echo|true|"
        r"sha256sum|md5sum|basename|dirname|realpath)\b.*",
        r"sort\b(?!.*(\s-o|--output)).*",
        r"rg\b(?!.*--pre).*",
        r"sed\s+-n\s+'?\d+(,\d+)?p'?(\s+\S+)+",
        r"find\s+(?!.*(-delete|-exec|-execdir|-ok|-fprint|-fls)).*",
        r"cd\s+\S+",
        r"python\s+scripts/governance/check_review_evidence\.py\b.*",
        rf"uv\s+run\s+{_UV_OPTS}(--no-project\s+)?python\s+scripts/governance/check_review_evidence\.py\b.*",
    )
)


def _segments(command: str) -> list[str]:
    # Allow the harmless stderr merge, then refuse any other redirection or substitution.
    cleaned = command.replace("2>&1", " ").replace("2>/dev/null", " ")
    return [s.strip() for s in _SEGMENT_SPLIT.split(cleaned) if s.strip()]


def forbidden_for_all(command: str) -> str | None:
    for pattern, label in FORBIDDEN_FOR_ALL:
        if pattern.search(command):
            return label
    return None


def read_only_violation(command: str) -> str | None:
    """Return a reason if ``command`` is not on the reviewer read-only allowlist."""
    cleaned = command.replace("2>&1", " ").replace("2>/dev/null", " ")
    if re.search(r"[<>]|`|\$\(|<\(", cleaned):
        return "redirection or command substitution is not allowed for read-only reviewers"
    for seg in _segments(command):
        seg = re.sub(r"^(\w+=\S*\s+)+", "", seg)  # leading VAR=value assignments
        if not any(p.fullmatch(seg) for p in _READ_ONLY_ALLOW):
            return f"command not on the read-only allowlist: {seg[:120]!r}"
    return None


def bash_protected_write(command: str, patterns: ProtectedPatterns) -> str | None:
    """Heuristic: a write-like Bash command that names a protected path."""
    if not _WRITE_HINT.search(command):
        return None
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    for tok in tokens:
        tok = tok.strip("\"'")
        if not tok or tok.startswith("-"):
            continue
        rel = to_repo_relative(tok)
        if rel is None or rel == "":
            continue
        pat = protected_match(rel, patterns)
        if pat:
            return f"{rel} (protected by '{pat}')"
    return None


# --------------------------------------------------------------------------- secrets
SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"), "GitHub token"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "API secret key"),
    (re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}\b"), "Slack token"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|api[_-]?secret|secret[_-]?key|access[_-]?token|auth[_-]?token|"
            r"password|passwd)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
        ),
        "hard-coded credential",
    ),
    (
        re.compile(r"(?i)postgres(ql)?(\+\w+)?://[^:/\s]+:[^@/\s]{8,}@"),
        "database URL with password",
    ),
)


def find_secrets(lines: Iterable[str]) -> list[str]:
    hits: list[str] = []
    for i, line in enumerate(lines, 1):
        for pattern, label in SECRET_PATTERNS:
            if pattern.search(line):
                hits.append(f"line {i}: {label}")
    return hits


# --------------------------------------------------------------------------- commit messages
CONVENTIONAL = re.compile(
    r"^(feat|fix|docs|refactor|test|chore|build|ci|perf|style|revert)(\([\w./-]+\))?!?: \S.*"
)
APPROVAL_CLAIM = re.compile(
    r"(?im)^\s*(approved[- ]by|architect[- ]approved|sprint\s+\S+\s+approved)\s*:?\s*"
    r"(?!.*\bowner\b)"
)


def commit_message_problems(message: str) -> list[str]:
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["empty commit message"]
    problems: list[str] = []
    subject = lines[0].rstrip()
    if subject.startswith(("Merge ", 'Revert "')):
        return problems
    if not CONVENTIONAL.match(subject):
        problems.append(
            "subject must follow Conventional Commits, e.g. 'feat(orderflow): ...' "
            "(types: feat fix docs refactor test chore build ci perf style revert)"
        )
    if len(subject) > 100:
        problems.append(f"subject is {len(subject)} characters (max 100)")
    if APPROVAL_CLAIM.search("\n".join(lines[1:])):
        problems.append(
            "approval claims in commit messages must name the human owner "
            "(agents cannot approve; see docs/governance/AGENT_GOVERNANCE.md §2)"
        )
    return problems


def staged_protected(paths: Sequence[str], patterns: ProtectedPatterns) -> list[str]:
    out = []
    for rel in paths:
        pat = protected_match(rel, patterns)
        if pat:
            out.append(f"{rel} (protected by '{pat}')")
    return out
