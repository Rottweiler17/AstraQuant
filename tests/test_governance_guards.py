"""Deterministic tests for the multi-agent governance guards (scripts/governance/).

Covers the Claude Code PreToolUse guard, the git hook policies, the acceptance-report checker
and the agent definitions in .claude/agents/. These tests read files only; the git-hook tests
run in a temporary repository and never touch the working tree.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOV = ROOT / "scripts" / "governance"
sys.path.insert(0, str(GOV))

import check_review_evidence as cre  # noqa: E402
import claude_pre_tool_guard as guard  # noqa: E402
import guard_lib as g  # noqa: E402

REVIEWERS = sorted(g.READ_ONLY_AGENTS)
AGENT_FILES = sorted((ROOT / ".claude" / "agents").glob("*.md"))
# Frontmatter fields documented for Claude Code subagents; anything else would be ignored.
SUPPORTED_FIELDS = {
    "name",
    "description",
    "tools",
    "disallowedTools",
    "model",
    "permissionMode",
    "hooks",
    "skills",
    "memory",
    "color",
    "maxTurns",
    "effort",
    "isolation",
    "mcpServers",
}
READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "Bash"}


def _event(tool: str, agent: str | None = None, **tool_input: str) -> dict[str, object]:
    ev: dict[str, object] = {"tool_name": tool, "tool_input": tool_input}
    if agent:
        ev["agent_type"] = agent
    return ev


# --------------------------------------------------------------------------- protected paths
@pytest.mark.parametrize(
    "rel",
    [
        "backend/app/services/quant/greeks.py",
        "backend/app/domain/quant.py",
        "backend/app/db/migrations/versions/20261215_0012_x.py",
        "tests/test_sprint3b4_monte_carlo_risk.py",
        "docs/ADR/003-virtual-trading-only.md",
        "docs/governance/AGENT_GOVERNANCE.md",
        "uv.lock",
        "frontend/package.json",
        ".claude/settings.json",
        ".claude/agents/qa-reviewer.md",
        ".githooks/pre-commit",
        "scripts/governance/protected_paths.txt",
        "CLAUDE.md",
        ".env",
        ".env.local",
    ],
)
def test_protected_paths_match(rel: str) -> None:
    assert g.protected_match(rel, g.load_patterns()) is not None


@pytest.mark.parametrize(
    "rel",
    [
        ".env.example",
        "backend/app/api/v1/quant.py",
        "docs/ADR/008-new-decision.md",
        "docs/governance/DECISION_REGISTER.md",
        "docs/ARCHITECT_HANDOFF_REPORT.md",
        "tests/test_new_feature.py",
    ],
)
def test_unprotected_paths(rel: str) -> None:
    assert g.protected_match(rel, g.load_patterns()) is None


def test_windows_absolute_path_is_normalised() -> None:
    win = str(ROOT / "backend" / "app" / "domain" / "risk.py").replace("/", "\\")
    assert g.to_repo_relative(win) == "backend/app/domain/risk.py"
    assert g.to_repo_relative("/somewhere/else/file.py") is None


def test_every_pinned_approved_module_is_protected() -> None:
    patterns = g.load_patterns()
    for rel in ("backend/app/domain/analytics.py", "backend/app/domain/risk.py"):
        assert g.protected_match(rel, patterns)


# --------------------------------------------------------------------------- PreToolUse guard
@pytest.mark.parametrize("agent", REVIEWERS)
@pytest.mark.parametrize("tool", ["Edit", "Write", "MultiEdit"])
def test_reviewers_cannot_write(agent: str, tool: str) -> None:
    code, reason = guard.decide(_event(tool, agent, file_path=str(ROOT / "README.md")))
    assert code == 2 and "read-only" in reason


def test_reviewer_cannot_edit_notebook() -> None:
    code, _ = guard.decide(_event("NotebookEdit", "qa-reviewer", notebook_path="x.ipynb"))
    assert code == 2


def test_protected_edit_blocked_for_implementer() -> None:
    target = str(ROOT / "backend" / "app" / "services" / "quant" / "bsm.py")
    code, reason = guard.decide(_event("Edit", "implementation-lead", file_path=target))
    assert code == 2 and "protected" in reason


def test_main_session_unprotected_edit_allowed() -> None:
    code, _ = guard.decide(_event("Write", None, file_path=str(ROOT / "docs" / "NEW_NOTE.md")))
    assert code == 0


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin main",
        "git push origin +main",
        "git reset --hard HEAD~1",
        "git rebase -i HEAD~3",
        "git commit --amend -m x",
        "git tag -d v1",
        "git branch -D development",
        "git clean -fdx",
        "git commit --no-verify -m 'feat: x'",
        "git config core.hooksPath /dev/null",
        "ASTRAQUANT_OWNER_OVERRIDE=1 git commit -m 'feat: x'",
        "rm -rf backend",
        "uv run alembic downgrade -1",
        "uv run ruff format",
        "uv run ruff format .",
    ],
)
def test_forbidden_commands_blocked_for_everyone(command: str) -> None:
    for agent in (None, "implementation-lead", "qa-reviewer"):
        code, _ = guard.decide(_event("Bash", agent, command=command))
        assert code == 2, (agent, command)


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git diff --stat a6a3bbe..HEAD",
        "git log --oneline -5",
        "uv run pytest -q tests/test_governance_guards.py",
        "uv run ruff check .",
        "uv run ruff format --check backend/app/api/v1/quant.py",
        "uv run mypy backend",
        "uv run alembic current",
        "npm run typecheck",
        "cd frontend && npm run lint",
        "grep -rn VIRTUAL_ONLY backend | head -20",
        "sed -n 1,40p backend/app/main.py",
        "find backend -name '*.py'",
        "uv run --no-project python scripts/governance/check_review_evidence.py r.md",
        "uv run pytest -q 2>&1 | tail -5",
    ],
)
def test_reviewer_allowlist_accepts_read_only(command: str) -> None:
    code, reason = guard.decide(_event("Bash", "qa-reviewer", command=command))
    assert code == 0, reason


@pytest.mark.parametrize(
    "command",
    [
        "echo x > README.md",
        "cat a | tee b",
        "touch new.py",
        'python -c \'open("x","w")\'',
        "sed -i s/a/b/ backend/app/main.py",
        "sed -n 1w out.txt README.md",
        "uv run ruff check --fix .",
        "uv run ruff check --add-noqa .",
        "npm run lint -- --fix",
        "npm install left-pad",
        "uv add requests",
        "git commit -m 'docs: x'",
        "git checkout -- backend",
        "git diff --output=x.txt",
        "find . -name '*.pyc' -delete",
        "env rm README.md",
        "rg --pre sh foo",
        "cat $(echo README.md)",
        "uv run --with=evil pytest",
        "sort -o out.txt in.txt",
    ],
)
def test_reviewer_allowlist_rejects_writes(command: str) -> None:
    code, _ = guard.decide(_event("Bash", "security-reviewer", command=command))
    assert code == 2, command


def test_bash_write_to_protected_path_blocked_for_implementer() -> None:
    for command in (
        "echo x > backend/app/domain/quant.py",
        "sed -i s/a/b/ uv.lock",
        "cp /tmp/x .claude/settings.json",
        "rm scripts/governance/protected_paths.txt",
    ):
        code, _ = guard.decide(_event("Bash", "implementation-lead", command=command))
        assert code == 2, command


def test_bash_normal_work_allowed_for_implementer() -> None:
    for command in ("uv run pytest -q", "echo hi > /tmp/scratch.txt", "git add docs/NEW.md"):
        code, reason = guard.decide(_event("Bash", "implementation-lead", command=command))
        assert code == 0, (command, reason)


def _run_guard(payload: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GOV / "claude_pre_tool_guard.py")],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )


def test_guard_process_exit_codes() -> None:
    ok = _run_guard(json.dumps(_event("Read", "quant-reviewer", file_path="README.md")))
    assert ok.returncode == 0
    blocked = _run_guard(json.dumps(_event("Write", "quant-reviewer", file_path="x.md")))
    assert blocked.returncode == 2 and "AstraQuant governance guard" in blocked.stderr
    bad = _run_guard("not json")
    assert bad.returncode == 2 and "failing closed" in bad.stderr


# --------------------------------------------------------------------------- secrets, commits
def test_secret_patterns() -> None:
    lines = [
        "AWS = 'AKIAABCDEFGHIJKLMNOP'",
        "-----BEGIN RSA PRIVATE KEY-----",
        'api_key = "abcd1234efgh5678"',
        "DATABASE_URL=postgresql+asyncpg://astra:supersecret@db:5432/astra",
    ]
    assert len(g.find_secrets(lines)) == 4
    assert g.find_secrets(["password = os.environ['PG_PASSWORD']", "x = 1"]) == []


@pytest.mark.parametrize(
    ("message", "ok"),
    [
        ("feat(orderflow): add footprint engine", True),
        ("docs: record GOV-1", True),
        ("Merge branch 'development'", True),
        ("added stuff", False),
        ("feat: " + "x" * 120, False),
        ("fix: x\n\nApproved-by: principal-architect", False),
        ("fix: x\n\nApproved-by: owner (Sivabalan)", True),
        ("", False),
    ],
)
def test_commit_message_rules(message: str, ok: bool) -> None:
    assert (g.commit_message_problems(message) == []) is ok


# --------------------------------------------------------------------------- review evidence
VALID_REPORT = """# Sprint Acceptance Report — TEST
## 1. Scope and Authorization
- Authorization: D-TEST
## 2. Baseline
- Base commit: a6a3bbe
## 3. Changes Reviewed
| File | Change | Reviewer(s) |
| :--- | :--- | :--- |
| a.py | added | QA |
## 4. Automated Checks
| Check | Command | Result | Run by |
| :--- | :--- | :--- | :--- |
| Backend tests | `uv run pytest -q` | 700 passed | QA Reviewer |
## 5. Specialist Reviews
QA reviewed.
## 6. Findings
### Finding QA-01
- Severity: MAJOR
- Location: a.py:10
- Evidence: test fails
- Expected: 1
- Actual: 2
- Required correction: fix it
- Verification test: tests/test_a.py::test_one
- Status: VERIFIED
## 7. Evidence Classification
### Verified by reviewers
- tests
### Reported by the implementer
- none
## 8. Principal Architect Recommendation
- Recommendation: APPROVE
## 9. Owner Decision
- Decision: PENDING
"""


def test_review_evidence_valid_report() -> None:
    assert cre.check(VALID_REPORT) == []


def test_review_evidence_blocks_approve_with_open_major() -> None:
    errors = cre.check(VALID_REPORT.replace("Status: VERIFIED", "Status: OPEN"))
    assert any("APPROVE with unverified" in e for e in errors)


def test_review_evidence_missing_fields_and_sections() -> None:
    broken = VALID_REPORT.replace("- Expected: 1\n", "").replace(
        "## 7. Evidence Classification", ""
    )
    errors = cre.check(broken)
    assert any("missing 'Expected'" in e for e in errors)
    assert any("missing section '## 7." in e for e in errors)


def test_review_evidence_requires_run_by_and_valid_decision() -> None:
    text = VALID_REPORT.replace("| 700 passed | QA Reviewer |", "| 700 passed | |")
    text = text.replace("Decision: PENDING", "Decision: YES")
    errors = cre.check(text)
    assert any("Run by" in e for e in errors)
    assert any("owner decision" in e for e in errors)


def test_review_evidence_owner_override_needs_rationale() -> None:
    text = VALID_REPORT.replace("Recommendation: APPROVE", "Recommendation: REJECT")
    text = text.replace("Decision: PENDING", "Decision: APPROVED")
    assert any("Rationale" in e for e in cre.check(text))
    assert cre.check(text + "- Rationale: accepted risk R-1\n") == []


def test_acceptance_template_has_checker_sections() -> None:
    template = (ROOT / "docs" / "governance" / "SPRINT_ACCEPTANCE_TEMPLATE.md").read_text("utf-8")
    for section in cre.REQUIRED_SECTIONS:
        assert section in template
    for field in cre.FINDING_FIELDS:
        assert f"- {field}:" in template


# --------------------------------------------------------------------------- agent definitions
def _frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text("utf-8").replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n(.+)", text, re.S)
    assert m, f"{path.name}: missing YAML frontmatter"
    fields: dict[str, str] = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        assert sep and re.fullmatch(r"[A-Za-z]+", key), f"{path.name}: bad line {line!r}"
        fields[key] = value.strip()
    assert m.group(2).strip(), f"{path.name}: empty system prompt"
    return fields


def test_all_seven_agents_exist() -> None:
    names = {p.stem for p in AGENT_FILES}
    assert names == set(REVIEWERS) | {"implementation-lead"}
    assert len(names) == 7


@pytest.mark.parametrize("path", AGENT_FILES, ids=lambda p: p.stem)
def test_agent_frontmatter_supported(path: Path) -> None:
    fields = _frontmatter(path)
    assert set(fields) <= SUPPORTED_FIELDS, set(fields) - SUPPORTED_FIELDS
    assert fields["name"] == path.stem
    assert re.fullmatch(r"[a-z][a-z-]+", fields["name"])
    assert len(fields["description"]) > 40


@pytest.mark.parametrize("name", REVIEWERS)
def test_reviewer_tools_are_read_only(name: str) -> None:
    fields = _frontmatter(ROOT / ".claude" / "agents" / f"{name}.md")
    tools = {t.strip() for t in fields["tools"].split(",")}
    assert tools <= READ_ONLY_TOOLS
    assert not tools & {"Edit", "Write", "MultiEdit", "NotebookEdit", "Agent"}


def test_settings_wire_the_guard() -> None:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text("utf-8"))
    entries = settings["hooks"]["PreToolUse"]
    matchers = {m for e in entries for m in e["matcher"].split("|")}
    assert {"Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"} <= matchers
    commands = [h["command"] for e in entries for h in e["hooks"]]
    assert any("claude_pre_tool_guard.py" in c for c in commands)


# --------------------------------------------------------------------------- git hooks
@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_hooks_in_temporary_repository(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copytree(
        GOV, repo / "scripts" / "governance", ignore=shutil.ignore_patterns("__pycache__")
    )
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    env.pop(g.OWNER_OVERRIDE_ENV, None)

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=False
        )

    def hook(name: str, *args: str) -> subprocess.CompletedProcess[str]:
        script = repo / "scripts" / "governance" / f"git_{name}.py"
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    git("init", "-q")
    (repo / "notes.md").write_text("hello\n")
    git("add", "notes.md")
    assert hook("pre_commit").returncode == 0

    # A protected non-Python path, so the hook does not need ruff/mypy inside the temporary repo.
    (repo / "uv.lock").write_text("version = 1\n")
    git("add", "uv.lock")
    refused = hook("pre_commit")
    assert refused.returncode == 1 and "protected paths staged" in refused.stderr
    git("reset", "-q", "uv.lock")

    (repo / ".env").write_text("PASSWORD=x\n")
    git("add", "-f", ".env")
    assert "environment files" in hook("pre_commit").stderr
    git("reset", "-q", ".env")

    (repo / "conf.md").write_text("api_key = 'abcdefghijklmnop'\n")
    git("add", "conf.md")
    assert "possible secrets" in hook("pre_commit").stderr

    msg = repo / "MSG"
    msg.write_text("random words\n")
    assert hook("commit_msg", str(msg)).returncode == 1
    msg.write_text("docs: add notes\n")
    assert hook("commit_msg", str(msg)).returncode == 0
