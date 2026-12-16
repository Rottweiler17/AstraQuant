"""Deterministic governance checks shared by the Claude Code hook and the git hooks.

Standard library only (runs before any project dependency is installed). Nothing here deletes,
moves or rewrites files; every function only inspects text and returns findings.
"""

from __future__ import annotations

import fnmatch
import glob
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
# Best-effort, token-based checks of Bash commands proposed by agents. They are guard rails, not a
# sandbox: an agent that can run a shell on the owner's machine can, in principle, defeat any
# local check (an interpreter writing a file, for example). The controls that agents cannot reach
# are remote branch protection and the owner running scripts\verify_and_package.cmd on a clean
# checkout before each acceptance decision (docs/governance/KNOWN_RISKS.md G-2).

_OPERATORS = frozenset({"&&", "||", "|", ";", "&", ";;", "|&"})
_SAFE_STDERR = ("2>&1", "2>/dev/null", "2> /dev/null")
_WRAPPERS = frozenset(
    {
        "env",
        "command",
        "builtin",
        "exec",
        "nohup",
        "time",
        "sudo",
        "doas",
        "nice",
        "ionice",
        "stdbuf",
        "setsid",
        "timeout",
        "xargs",
        "busybox",
        "chronic",
        "unbuffer",
    }
)
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "pwsh", "powershell"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Shell grouping and reserved words that may precede a command (PA-13).
_TRANSPARENT = frozenset(
    {
        "{",
        "}",
        "!",
        "if",
        "then",
        "elif",
        "else",
        "fi",
        "do",
        "done",
        "while",
        "until",
        "time",
        "coproc",
    }
)
_PUNCT = set("();<>|&")
# Wrapper options whose value is a separate token (PA-23).
_WRAPPER_VALUE_OPTS: dict[str, frozenset[str]] = {
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "exec": frozenset({"-a"}),
    "timeout": frozenset({"-s", "--signal", "-k", "--kill-after"}),
    "sudo": frozenset({"-u", "--user", "-g", "--group", "-C", "-D", "--chdir", "-h", "-p"}),
    "doas": frozenset({"-u", "-C"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "--class", "-n", "--classdata", "-p", "-P", "-u"}),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "xargs": frozenset({"-I", "-L", "-n", "-P", "-s", "-d", "-E", "-a", "--arg-file"}),
    "busybox": frozenset(),
}
_DURATION = re.compile(r"^\d+(\.\d+)?[smhd]?$")


def _strip_safe_stderr(command: str) -> str:
    for safe in _SAFE_STDERR:
        command = command.replace(safe, " ")
    return command


def _tokens(command: str) -> list[str] | None:
    """Shell-like tokens with operators split out, or None if the command cannot be parsed."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def _segments(command: str) -> list[list[str]] | None:
    toks = _tokens(_strip_safe_stderr(command.replace("\n", " ; ")))
    if toks is None:
        return None
    segs: list[list[str]] = [[]]
    for tok in toks:
        if tok in _OPERATORS or (set(tok) <= _PUNCT and ("(" in tok or ")" in tok)):
            segs.append([])  # also `()` of a function definition `f() { ...; }` (PA-21)
        else:
            segs[-1].append(tok)
    return [s for s in segs if s]


def _unwrap(seg: list[str]) -> tuple[list[str], list[str]]:
    """Split leading VAR=value assignments and wrappers (env, timeout, xargs, ...) off."""
    assigns: list[str] = []
    i = 0
    after_wrapper = False
    wrapper = ""
    while i < len(seg):
        tok = seg[i]
        base = os.path.basename(tok.replace("\\", "/"))
        if _ASSIGNMENT.match(tok):
            assigns.append(tok)
        elif tok == "function" and not after_wrapper:
            i += 1  # `function NAME { ...; }`: skip the name, scan the body (PA-21)
        elif tok == "coproc" and i + 2 < len(seg) and seg[i + 2] == "{":
            i += 1  # `coproc NAME { ...; }`
        elif base in _WRAPPERS:
            after_wrapper = True  # checked before _TRANSPARENT so `time -p` is unwrapped (PA-23)
            wrapper = base
        elif tok in _TRANSPARENT:
            pass
        elif after_wrapper and (tok.startswith("-") or _DURATION.match(tok)):
            # wrapper options and durations such as `timeout 60`, `nice -n 5`; options that take
            # a separate value (`exec -a NAME`, `env -u VAR`, `timeout -s SIG`) consume it (PA-23)
            if tok in _WRAPPER_VALUE_OPTS.get(wrapper, frozenset()) and "=" not in tok:
                i += 1
        else:
            break
        i += 1
    rest = seg[i:]
    if rest:
        rest = [os.path.basename(rest[0].replace("\\", "/")), *rest[1:]]
    return assigns, rest


def _short_cluster(tok: str) -> str:
    """Letters of a short-option cluster such as -fdx (empty for long options or arguments)."""
    if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
        return tok[1:]
    return ""


def _long_match(tok: str, opt: str) -> bool:
    """True if ``tok`` is ``opt`` or an abbreviation of it (git, nopt and argparse accept these)."""
    if not (tok.startswith("--") and opt.startswith("--")):
        return False
    name = tok.split("=", 1)[0]
    return name == opt or (len(name) >= 4 and opt.startswith(name))


def _has_flag(args: list[str], longs: Iterable[str], shorts: str = "") -> bool:
    longs = tuple(longs)
    for tok in args:
        if tok == "--":
            break
        if any(_long_match(tok, lg) for lg in longs):
            return True
        cluster = _short_cluster(tok)
        if cluster and shorts and any(ch in cluster for ch in shorts):
            return True
    return False


_GIT_VALUE_GLOBALS = frozenset(
    {
        "-C",
        "-c",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--config-env",
        "--exec-path",
        "--super-prefix",
    }
)
_GIT_FORBIDDEN_GLOBALS = ("--config-env", "--exec-path", "--git-dir", "--work-tree")


def _git_split(args: list[str]) -> tuple[list[str], str, list[str]]:
    """(global options, subcommand, subcommand arguments) for `git <globals> <sub> <args>`."""
    globals_: list[str] = []
    i = 0
    while i < len(args) and args[i].startswith("-"):
        tok = args[i]
        globals_.append(tok)
        if tok in _GIT_VALUE_GLOBALS and i + 1 < len(args):
            globals_.append(args[i + 1])
            i += 1
        i += 1
    sub = args[i] if i < len(args) else ""
    return globals_, sub, args[i + 1 :]


def _commit_no_verify(args: list[str]) -> bool:
    for tok in args:
        if tok == "--":
            break
        if _long_match(tok, "--no-verify"):
            return True
        for ch in _short_cluster(tok):  # options taking a value end the cluster
            if ch == "n":
                return True
            if ch in "mFCctS":
                break
    return False


_GIT_CONFIG_READ = ("--get", "--get-all", "--get-regexp", "--list", "--show-origin", "--show-scope")


def _git_forbidden(args: list[str]) -> str | None:
    globals_, sub, rest = _git_split(args)
    if any(g == "-c" or g.startswith("-c") and len(g) > 2 for g in globals_ if g.startswith("-c")):
        return "git -c (can disable hooks or run commands)"
    if any(_long_match(g, f) for g in globals_ for f in _GIT_FORBIDDEN_GLOBALS):
        return "git --config-env/--exec-path/--git-dir/--work-tree"
    if any(_long_match(a, "--no-verify") for a in args):
        return "skipping git hooks"
    lowered = " ".join(args).lower()
    if "hookspath" in lowered or "fsmonitor" in lowered:
        return "changing the hooks path or fsmonitor"
    if sub == "config" and not (
        _has_flag(rest, _GIT_CONFIG_READ, "l") or (len(rest) == 1 and not rest[0].startswith("-"))
    ):
        return "changing git configuration (aliases, include.path and hooks can bypass gates)"
    if sub == "push":
        if _has_flag(
            rest,
            (
                "--force",
                "--force-with-lease",
                "--force-if-includes",
                "--mirror",
                "--delete",
                "--prune",
            ),
            "fd",
        ):
            return "force push or remote deletion"
        if any(r.startswith(("+", ":")) or ":+" in r for r in rest if not r.startswith("-")):
            return "force push or remote deletion"
    if sub == "reset" and _has_flag(rest, ("--hard", "--merge", "--keep")):
        return "git reset --hard"
    if sub in ("rebase", "filter-branch", "filter-repo", "replace", "update-ref", "gc", "prune"):
        return "history rewrite or object pruning"
    if sub in ("am", "commit-tree"):
        return f"git {sub} (creates commits without running the commit hooks)"
    if sub == "reflog" and rest[:1] and rest[0] in ("expire", "delete"):
        return "reflog deletion"
    if sub == "commit":
        if _has_flag(rest, ("--amend",)):
            return "amending a commit"
        if _commit_no_verify(rest):
            return "skipping git hooks"
    if sub == "tag" and _has_flag(rest, ("--delete", "--force"), "df"):
        return "deleting/moving a tag"
    if sub == "branch":
        if _has_flag(rest, ("--force",), "DMCf"):
            return "force-deleting/moving a branch"
        if _has_flag(rest, ("--delete",), "d") and _has_flag(rest, ("--force",), "f"):
            return "force-deleting a branch"
    if sub == "clean" and _has_flag(rest, ("--force",), "f"):
        return "git clean -f"
    if sub == "stash" and rest[:1] and rest[0] in ("clear", "drop"):
        return "discarding stashes"
    if sub == "worktree" and rest[:1] == ["remove"] and _has_flag(rest, ("--force",), "f"):
        return "force-removing a worktree"
    if sub in ("checkout", "restore", "switch"):
        if _has_flag(rest, ("--force", "--discard-changes"), "f" if sub != "restore" else ""):
            return f"git {sub} --force (discards work)"
        targets = [a for a in rest if not a.startswith("-")]
        if any(a in (".", ":/", "*") for a in targets):
            return f"git {sub} of the whole tree (discards work)"
    return None


def _path_args(args: list[str]) -> list[str]:
    out: list[str] = []
    for tok in args:
        if tok.startswith("-"):
            if "=" in tok:
                out.append(tok.split("=", 1)[1])
            continue
        out.append(tok)
    return out


def _touches_protected_tree(
    targets: list[str], patterns: ProtectedPatterns, base: str | None = ""
) -> str | None:
    """A target that is protected, or a directory that contains a protected path."""
    if base is None:
        return "an unknown working directory"
    if not targets:
        targets = ["."]
    for raw in targets:
        joined = (
            raw
            if os.path.isabs(raw) or re.match(r"^[A-Za-z]:", raw)
            else (f"{base}/{raw}" if base else raw)
        )
        rel = to_repo_relative(joined)
        if rel is None:
            continue
        if rel == "":
            return "the whole repository"
        if protected_match(rel, patterns):
            return rel
        prefix = rel.rstrip("/").lower() + "/"
        for pat in patterns.include:
            if pat.lower().startswith(prefix):
                return f"{rel} (contains {pat})"
    return None


def _ruff_args(name: str, rest: list[str]) -> tuple[list[str], str | None] | None:
    """Arguments after `ruff` for ruff/uv run/uvx/python -m forms, plus a --directory override."""
    directory: str | None = None
    if name == "ruff":
        return rest, None
    if name in _SHELLS:
        return None
    if name in ("uvx",) and rest[:1] == ["ruff"]:
        return rest[1:], None
    if name in ("python", "python3", "py") and rest[:2] == ["-m", "ruff"]:
        return rest[2:], None
    if name == "uv" and "ruff" in rest:
        idx = rest.index("ruff")
        head = rest[:idx]
        for j, tok in enumerate(head):
            if _long_match(tok, "--directory") or _long_match(tok, "--project"):
                directory = (
                    tok.split("=", 1)[1]
                    if "=" in tok
                    else (head[j + 1] if j + 1 < len(head) else None)
                )
        return rest[idx + 1 :], directory
    return None


def _ruff_forbidden(sub: list[str], patterns: ProtectedPatterns, base: str | None) -> str | None:
    if not sub:
        return None
    config_fix = any(
        ("fix" in tok.lower())
        for i, tok in enumerate(sub)
        if _long_match(tok, "--config") or (i > 0 and _long_match(sub[i - 1], "--config"))
    )
    if sub[0] == "format" and not ({"--check", "--diff"} & set(sub)):
        hit = _touches_protected_tree(_path_args(sub[1:]), patterns, base)
        if hit:
            return f"ruff format on {hit} (reformats approved files)"
    config_file = any(
        "="
        not in (tok.split("=", 1)[1] if "=" in tok else (sub[i + 1] if i + 1 < len(sub) else ""))
        for i, tok in enumerate(sub)
        if _long_match(tok, "--config")
    )
    fixing = (
        _has_flag(sub, ("--fix", "--fix-only", "--unsafe-fixes", "--add-noqa"))
        or config_fix
        or config_file
    ) and "--no-fix" not in sub
    if sub[0] == "check" and fixing:
        hit = _touches_protected_tree(_path_args(sub[1:]), patterns, base)
        if hit:
            return f"ruff check --fix on {hit} (rewrites approved files)"
    return None


def _dynamic_assignment(seg: list[str]) -> bool:
    """A variable-built assignment or env argument (e.g. env "${V}OVERRIDE=1")."""
    for i, tok in enumerate(seg):
        if "$" in tok and ("=" in tok or (i > 0 and os.path.basename(seg[i - 1]) in _WRAPPERS)):
            return True
        if tok in ("export", "declare", "typeset", "readonly", "eval", "source", ".") and any(
            "$" in t for t in seg[i + 1 :]
        ):
            return True
    return False


def forbidden_for_all(
    command: str, patterns: ProtectedPatterns | None = None, _depth: int = 0
) -> str | None:
    """Reason if the command is forbidden for every agent, else None."""
    flat = re.sub(r"[\"'\\]", "", command).upper()
    if OWNER_OVERRIDE_ENV in flat or ("OWNER" in flat and "OVERRIDE" in flat):
        return "the owner override is for the human owner only"
    if "GIT_CONFIG" in flat:
        return "GIT_CONFIG_* environment overrides (can disable hooks)"
    segs = _segments(command)
    if segs is None:
        return "command could not be parsed (unbalanced quotes)"
    pats = patterns if patterns is not None else load_patterns()
    base: str | None = ""
    for seg in segs:
        if _dynamic_assignment(seg):
            return "variable-built assignments or eval/source of variables"
        for j, tok in enumerate(seg):  # env -S 'cmd args' / --split-string
            inner_cmd = None
            if tok == "-S" or _long_match(tok, "--split-string"):
                inner_cmd = (
                    tok.split("=", 1)[1]
                    if "=" in tok
                    else (seg[j + 1] if j + 1 < len(seg) else None)
                )
            elif "S" in _short_cluster(tok):  # -S... or a cluster such as -iS (PA-21)
                after = tok[tok.index("S") + 1 :]
                inner_cmd = after or (seg[j + 1] if j + 1 < len(seg) else None)
            if inner_cmd and _depth < 3 and any(os.path.basename(s) == "env" for s in seg[:j]):
                why = forbidden_for_all(inner_cmd, pats, _depth + 1)
                if why:
                    return why
        _, cmd = _unwrap(seg)
        if not cmd:
            continue
        name, rest = cmd[0], cmd[1:]
        if name == "cd":
            target = rest[0] if rest else None
            if target is None or target == "-" or "$" in target or target.startswith("~"):
                base = None
            elif base is not None:
                rel = to_repo_relative(
                    target if os.path.isabs(target) else (f"{base}/{target}" if base else target)
                )
                base = rel if rel is not None else None
            continue
        if name in _SHELLS or name in ("eval", "source", "."):
            inner: list[str] = []
            if name in _SHELLS:
                for j, tok in enumerate(rest):
                    if "c" in _short_cluster(tok) or tok == "-Command":
                        inner = rest[j + 1 : j + 2]
                        break
            else:
                inner = [" ".join(rest)]
            for text in inner:
                if _depth < 3:
                    why = forbidden_for_all(text, pats, _depth + 1)
                    if why:
                        return why
            continue
        if name == "git":
            why = _git_forbidden(rest)
            if why:
                return why
        elif (
            name == "rm"
            and _has_flag(rest, ("--recursive",), "rR")
            and _has_flag(rest, ("--force",), "f")
        ):
            return "rm -rf"
        elif name == "rm" and _has_flag(rest, ("--recursive",), "rR"):
            hit = _touches_protected_tree(_path_args(rest) or ["__none__"], pats, base)
            if hit:
                return f"rm -r on {hit}"
        elif name == "find" and {"-delete", "-exec", "-execdir", "-ok", "-okdir"} & set(rest):
            paths = []
            for tok in rest:
                if tok.startswith(("-", "(", "!")):
                    break
                paths.append(tok)
            hit = _touches_protected_tree(paths, pats, base)
            if hit:
                return f"find -delete/-exec on {hit}"
        if any(a in ("downgrade", "stamp") for a in rest) and (
            name == "alembic" or "alembic" in rest
        ):
            return "alembic downgrade/stamp"
        ruff = _ruff_args(name, rest)
        if ruff is not None:
            sub, directory = ruff
            eff = base
            if directory is not None and base is not None:
                eff = to_repo_relative(
                    directory
                    if os.path.isabs(directory)
                    else (f"{base}/{directory}" if base else directory)
                )
            why = _ruff_forbidden(sub, pats, eff)
            if why:
                return why
    return None


# ---- reviewer read-only allowlist ----------------------------------------------------------
_GIT_READ = frozenset(
    {
        "status",
        "diff",
        "log",
        "show",
        "blame",
        "ls-files",
        "ls-tree",
        "rev-parse",
        "cat-file",
        "describe",
        "merge-base",
        "shortlog",
        "rev-list",
        "name-rev",
        "for-each-ref",
    }
)
_GIT_DENY = (
    "--output",
    "--open-files-in-pager",
    "--ext-diff",
    "--textconv",
    "--exec",
    "--upload-pack",
    "-O",
)
_UV_SAFE_OPTS = frozenset({"--frozen", "--locked", "--no-sync", "--no-project"})
_UV_RUN_OPTS = _UV_SAFE_OPTS | {"--offline", "--quiet", "-q"}
_PYTEST_DENY = (
    "--junitxml",
    "--junit-xml",
    "--resultlog",
    "--result-log",
    "--debug",
    "--basetemp",
    "-p",
    "-o",
    "--override-ini",
    "--rootdir",
    "-c",
    "--config-file",
    "--confcutdir",
    "--pastebin",
    "--log-file",
    "--report-log",
    "--cov-report",
    "-W",
)
_MYPY_DENY = (
    "--install-types",
    "--junit-xml",
    "--html-report",
    "--xml-report",
    "--txt-report",
    "--linecount-report",
    "--linecoverage-report",
    "--lineprecision-report",
    "--any-exprs-report",
    "--cobertura-xml-report",
    "--xslt-html-report",
    "--xslt-txt-report",
    "--memory-xml-report",
    "--cache-dir",
    "--config-file",
    "--sqlite-cache",
)
_RUFF_DENY = (
    "--fix",
    "--fix-only",
    "--unsafe-fixes",
    "--add-noqa",
    "--output-file",
    "-o",
    "--watch",
    "--config",
    "--cache-dir",
    "--isolated",
    "--extension",
)
_READ_CMDS = frozenset(
    {
        "ls",
        "dir",
        "pwd",
        "cat",
        "head",
        "tail",
        "wc",
        "grep",
        "egrep",
        "fgrep",
        "cut",
        "diff",
        "cmp",
        "stat",
        "which",
        "echo",
        "true",
        "sha256sum",
        "md5sum",
        "basename",
        "dirname",
        "realpath",
    }
)
_FIND_DENY = frozenset(
    {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
)
_SED_RANGE = re.compile(r"\d+(,\d+)?p")
_EVIDENCE_SCRIPT = "scripts/governance/check_review_evidence.py"
_NPM_ALLOWED = (["run", "typecheck"], ["run", "lint"], ["run", "test"], ["test"], ["ls"])


def _denied(args: list[str], options: Iterable[str]) -> str | None:
    opts = tuple(options)
    for tok in args:
        for opt in opts:
            if opt.startswith("--"):
                if _long_match(tok, opt):
                    return tok
            elif tok == opt or (tok.startswith(opt) and not tok.startswith("--")):
                return tok  # short option, alone or with an attached value (-pfoo, -o/out)
    return None


def _pytest_ok(args: list[str]) -> str | None:
    cleaned: list[str] = []
    i = 0
    while i < len(args):  # the one allowed plugin switch
        if args[i] == "-p" and i + 1 < len(args) and args[i + 1] == "no:cacheprovider":
            i += 2
            continue
        if args[i] == "-pno:cacheprovider":
            i += 1
            continue
        cleaned.append(args[i])
        i += 1
    bad = _denied(cleaned, _PYTEST_DENY)
    return f"pytest option {bad!r} is not allowed for reviewers" if bad else None


def _uv_run_ok(args: list[str]) -> str | None:
    i = 0
    while i < len(args) and args[i] in _UV_RUN_OPTS:
        i += 1
    if not (_UV_SAFE_OPTS & set(args[:i])):
        return (
            "reviewers must use `uv run --frozen` (or --locked/--no-sync); uv.lock must not change"
        )
    rest = args[i:]
    if not rest:
        return "empty uv run"
    tool, targs = rest[0], rest[1:]
    if tool == "pytest":
        return _pytest_ok(targs)
    if tool == "python":
        if targs[:2] == ["-m", "pytest"]:
            return _pytest_ok(targs[2:])
        if len(targs) >= 1 and targs[0].replace("\\", "/").endswith(_EVIDENCE_SCRIPT):
            return None
        return "uv run python is limited to pytest and check_review_evidence.py"
    if tool == "ruff":
        if targs[:1] == ["check"]:
            bad = _denied(targs[1:], _RUFF_DENY)
            return f"ruff option {bad!r} is not allowed for reviewers" if bad else None
        if targs[:1] == ["format"]:
            if not ({"--check", "--diff"} & set(targs)):
                return "ruff format needs --check or --diff for reviewers"
            bad = _denied(targs[1:], _RUFF_DENY)
            return f"ruff option {bad!r} is not allowed for reviewers" if bad else None
        return "only ruff check and ruff format --check/--diff are allowed"
    if tool == "mypy":
        bad = _denied(targs, _MYPY_DENY)
        return f"mypy option {bad!r} is not allowed for reviewers" if bad else None
    if tool == "alembic":
        if targs[:1] and targs[0] in ("current", "history", "heads", "check", "show", "branches"):
            return None
        return "only read-only alembic commands are allowed"
    return f"uv run {tool!r} is not on the reviewer allowlist"


def _segment_violation(seg: list[str]) -> str | None:
    if "/" in seg[0] or "\\" in seg[0]:
        return "reviewers must call commands by bare name, not by path"
    assigns, cmd = _unwrap(seg)
    if assigns or os.path.basename(seg[0]) in _WRAPPERS:
        return "environment assignments and command wrappers are not allowed for reviewers"
    if not cmd:
        return None
    name, args = cmd[0], cmd[1:]
    if name == "git":
        globals_, sub, rest = _git_split(args)
        if globals_ and globals_ != ["--no-pager"]:
            return "git global options are not allowed for reviewers"
        bad = _denied(rest, _GIT_DENY)
        if bad:
            return f"git option {bad!r} is not allowed for reviewers"
        if sub in _GIT_READ:
            return None
        if sub == "branch" and all(
            a in ("--list", "-a", "-v", "-vv", "-r", "--show-current", "--all", "--remotes")
            for a in rest
        ):
            return None
        if sub == "tag" and (not rest or rest == ["--list"] or rest == ["-l"]):
            return None
        if sub in ("worktree", "stash") and rest == ["list"]:
            return None
        return f"git {sub!r} is not on the reviewer allowlist"
    if name == "uv":
        if args[:1] == ["run"]:
            return _uv_run_ok(args[1:])
        if args[:1] == ["tree"] and (_UV_SAFE_OPTS & set(args)):
            return None
        if args[:2] in (["pip", "list"], ["pip", "show"]):
            return None
        return "only uv run --frozen <checks>, uv tree --frozen and uv pip list/show are allowed"
    if name in ("python", "python3", "py"):
        if len(args) == 2 and args[0].replace("\\", "/").endswith(_EVIDENCE_SCRIPT):
            return None
        return "python is limited to check_review_evidence.py <report> for reviewers"
    if name == "npm":
        if args in _NPM_ALLOWED:
            return None
        return "only `npm run typecheck|lint|test`, `npm test` and `npm ls`, with no options"
    if name == "cd":
        return None if len(args) <= 1 else "cd takes one directory"
    if name == "sed":
        if (
            len(args) >= 3
            and args[0] == "-n"
            and _SED_RANGE.fullmatch(args[1])
            and not any(a.startswith("-") for a in args[2:])
        ):
            return None
        return "sed is limited to `sed -n 'N,Mp' FILE...` for reviewers"
    if name == "find":
        if _FIND_DENY & set(args):
            return "find actions that write or execute are not allowed"
        return None
    if name == "rg":
        bad = _denied(args, ("--pre", "--pre-glob", "--search-zip", "-z"))
        return f"rg option {bad!r} is not allowed" if bad else None
    if name in _READ_CMDS:
        return None
    return f"command {name!r} is not on the read-only allowlist"


def read_only_violation(command: str) -> str | None:
    """Return a reason if ``command`` is not on the reviewer read-only allowlist."""
    cleaned = _strip_safe_stderr(command)
    if re.search(r"[<>`$\n{}()]", cleaned):
        return (
            "redirection, substitution, variables, grouping and multi-line commands are not "
            "allowed for read-only reviewers"
        )
    segs = _segments(command)
    if segs is None:
        return "command could not be parsed (unbalanced quotes)"
    toks = _tokens(cleaned) or []
    if "&" in toks or "|&" in toks:
        return "background execution (&) is not allowed for read-only reviewers"
    for seg in segs:
        why = _segment_violation(seg)
        if why:
            return why
    return None


_WRITE_HINT = re.compile(
    r"(>|\btee\b|\bsed\b[^|;&]*\s-i|\bperl\b[^|;&]*\s-\w*i|\bmv\b|\bcp\b|\brm\b|\btruncate\b|"
    r"\btouch\b|\bln\b|\bchmod\b|\binstall\b|--junit-?xml|--output|--outputFile|--cache-dir|"
    r"\bgit\s+(checkout|restore|rm|mv|apply|am|stash\s+pop)\b|\bSet-Content\b|\bOut-File\b|"
    r"\bRemove-Item\b|\bdd\b)"
)


def _glob_may_hit(token: str, patterns: ProtectedPatterns) -> bool:
    """True if a glob token could match a protected path (compared component by component)."""
    rel = to_repo_relative(token)
    if rel is None or rel == "":
        return False
    tparts = rel.split("/")
    for pat in patterns.include:
        pparts = pat.rstrip("/").split("/")
        n = min(len(tparts), len(pparts))
        components_match = all(
            fnmatch.fnmatchcase(pparts[i], tparts[i]) or fnmatch.fnmatchcase(tparts[i], pparts[i])
            for i in range(n)
        )
        if components_match and (len(tparts) <= len(pparts) or pat.endswith("/")):
            return True
    return False


def bash_protected_write(command: str, patterns: ProtectedPatterns) -> str | None:
    """Heuristic: a write-like Bash command that names a protected path."""
    if not _WRITE_HINT.search(command):
        return None
    toks = _tokens(command) or command.split()
    for tok in toks:
        tok = tok.strip("\"'")
        if not tok or tok in _OPERATORS:
            continue
        if tok.startswith("-"):
            if "=" not in tok:
                continue
            tok = tok.split("=", 1)[1]
        if tok.startswith("of="):
            tok = tok[3:]
        if any(ch in tok for ch in "*?[") and _glob_may_hit(tok, patterns):
            return f"{tok} (glob may match a protected path)"
        candidates = [tok]
        if any(ch in tok for ch in "*?["):
            root = str(REPO_ROOT)
            candidates = [
                os.path.relpath(m, root)
                for m in glob.glob(os.path.join(root, tok), include_hidden=True)
            ] or [tok]
        for cand in candidates:
            rel = to_repo_relative(cand)
            if rel is None or rel == "":
                continue
            pat = protected_match(rel, patterns)
            if pat:
                return f"{rel} (protected by '{pat}')"
            prefix = rel.rstrip("/").lower() + "/"
            for inc in patterns.include:
                if inc.lower().startswith(prefix):
                    return f"{rel} (contains protected {inc})"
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
APPROVAL_WORD = re.compile(
    r"(?i)\b(approved|approves|approve|approval|signed[- ]off|sign[- ]off|lgtm|accepted by)\b"
)
OWNER_APPROVAL_TRAILER = re.compile(r"^Owner-Approved:\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*$")
_REGISTER_ROW = re.compile(r"^\|\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*\|(.*)$")


def decided_register_ids(register_text: str) -> set[str]:
    """IDs in the decision register index whose row status says Decided (owner decisions)."""
    ids: set[str] = set()
    for line in register_text.splitlines():
        m = _REGISTER_ROW.match(line.strip())
        if not m:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        status = cells[-2] if len(cells) >= 2 else ""
        if "decided" in status.lower() and "proposed" not in status.lower():
            ids.add(m.group(1))
    return ids


def commit_message_problems(message: str, register_text: str | None = None) -> list[str]:
    # Every line is checked, including '#' lines: with `git commit -m` they stay in the message.
    lines = message.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["empty commit message"]
    problems: list[str] = []
    subject = lines[0].rstrip()
    merge_or_revert = subject.startswith(("Merge ", 'Revert "'))
    if not merge_or_revert and not CONVENTIONAL.match(subject):
        problems.append(
            "subject must follow Conventional Commits, e.g. 'feat(orderflow): ...' "
            "(types: feat fix docs refactor test chore build ci perf style revert)"
        )
    if len(subject) > 100:
        problems.append(f"subject is {len(subject)} characters (max 100)")
    decided = decided_register_ids(register_text) if register_text is not None else None
    for line in lines:
        stripped = line.strip()
        trailer = OWNER_APPROVAL_TRAILER.match(stripped)
        if trailer:
            if decided is not None and trailer.group(1) not in decided:
                problems.append(
                    f"Owner-Approved trailer cites '{trailer.group(1)}', which is not a Decided "
                    "entry in docs/governance/DECISION_REGISTER.md"
                )
            continue
        if APPROVAL_WORD.search(stripped):
            problems.append(
                "approval wording is reserved for the human owner; use a trailer line that is "
                "exactly 'Owner-Approved: <decided register ID>' (agents cannot approve; see "
                "docs/governance/AGENT_GOVERNANCE.md §2)"
            )
            break
    return problems


def staged_protected(paths: Sequence[str], patterns: ProtectedPatterns) -> list[str]:
    out = []
    for rel in paths:
        pat = protected_match(rel, patterns)
        if pat:
            out.append(f"{rel} (protected by '{pat}')")
    return out
