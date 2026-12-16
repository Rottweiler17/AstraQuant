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
        # PA-14: tool configuration that could weaken the gates
        "pytest.ini",
        ".pytest.ini",
        "tests/pytest.ini",
        "tox.ini",
        "setup.cfg",
        "mypy.ini",
        ".mypy.ini",
        "ruff.toml",
        ".ruff.toml",
        "backend/ruff.toml",
        "frontend/eslint.config.mjs",
        "frontend/tsconfig.json",
        "frontend/vitest.config.ts",
        # PA-03: owner-controlled decision records, governing docs and invariant tests
        "docs/governance/DECISION_REGISTER.md",
        "docs/governance/KNOWN_RISKS.md",
        "docs/governance/REVIEW_CHECKLIST.md",
        "docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md",
        "docs/DECISION_REGISTER.md",
        "docs/MASTER_ARCHITECTURE.md",
        "docs/IMPLEMENTATION_ROADMAP.md",
        "docs/ORDERFLOW_SPECIFICATION.md",
        "tests/test_virtual_only_isolation.py",
        "tests/test_governance_guards.py",
        "scripts/verify_and_package.cmd",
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
        "docs/ARCHITECT_HANDOFF_REPORT.md",
        "docs/SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md",
        "docs/acceptance/S4_1_ACCEPTANCE.md",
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
        # PA-02: alternative spellings
        "git -C . push --force origin by-agents",
        "git --no-pager reset --hard HEAD~1",
        "git -c core.hooksPath=/dev/null commit -m 'feat: x'",
        "git commit -n -m 'feat: x'",
        "git commit -anm 'feat: x'",
        "rm -r -f backend",
        "rm --recursive --force docs",
        "rm -fR docs",
        "env ASTRAQUANT_OWNER_OVERRID\"E\"=1 git commit -m 'feat: x'",
        "git branch -d -f main",
        "git push origin :development",
        "uv run ruff format backend/app/services/quant",
        "uv run ruff format backend",
        "uv run ruff check --fix backend/app/services/quant",
        "uv run ruff check --fix .",
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=x git commit",
        "cd backend && git -c core.fsmonitor=x status",
        "git config --local core.hooksPath x",
        "echo ok; git reset --hard",
        # PA-10: abbreviations, concatenation, configuration, wrappers, ruff indirection
        "git commit --no-verif -m 'feat: tamper engine'",
        "git commit --no-veri -m 'feat: x'",
        "git push --no-verif origin main",
        "git push --force-w origin main",
        "git reset --har HEAD~1",
        "git commit --amen -m x",
        "git tag --delet v1",
        "git branch --delet --forc zz",
        "git push --delet origin tmpb",
        "rm -r --forc zz",
        "rm --rec --for zz",
        "V=ASTRAQUANT_OWNER_; env \"${V}OVERRIDE=1\" git commit -qm 'docs: register'",
        'P=GIT_CONFIG_; env "${P}COUNT=1" git commit',
        'X=A; env "${X}B=1" git commit',
        "git config include.path /tmp/evil.cfg",
        "git config alias.ci 'commit --no-verify'",
        "git --exec-path=/tmp/x commit -m 'feat: x'",
        "git --git-dir=/tmp/x commit -m 'feat: x'",
        "echo backend | xargs rm -rf",
        "timeout 60 rm -rf backend",
        "sh -c 'rm -rf backend'",
        'bash -c "git push --force origin main"',
        "eval 'rm -rf backend'",
        "find backend -delete",
        "find . -name '*.py' -exec rm {} +",
        "cd backend && uv run ruff format app/services/quant",
        "uv run --directory backend ruff format app/services/quant",
        "uvx ruff format backend/app/services/quant",
        "python -m ruff format backend/app/services/quant",
        "uv run ruff check --config 'fix = true' backend/app/services/quant",
        "git checkout -f -- .",
        "git restore --staged --worktree .",
        "git gc --prune=now",
        # PA-13, PA-15, PA-16, PA-17, PA-18
        "{ git commit --no-verify -m 'fix: x'; }",
        "if true; then git push --force origin main; fi",
        "! git reset --hard",
        "for x in 1; do git push -f; done",
        "true && { rm -rf backend; }",
        "env -S 'git commit --no-verify -m x'",
        "git reset --ha HEAD~1",
        "git commit --am --no-edit",
        "git tag --de v1",
        "git push --de origin feat",
        "uv run ruff check --fix-only backend/app/services/quant",
        "ruff check --config /tmp/r.toml backend",
        "git am /tmp/x.patch",
        "git commit-tree abc -m x",
        "git branch -f main abc",
        "rm -r backend",
        "rm -r .",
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
        "uv run --frozen pytest -q tests/test_governance_guards.py",
        "uv run --frozen ruff check .",
        "uv run --frozen ruff format --check backend/app/api/v1/quant.py",
        "uv run --frozen mypy backend",
        "uv run --frozen alembic current",
        "npm run typecheck",
        "cd frontend && npm run lint",
        "grep -rn VIRTUAL_ONLY backend | head -20",
        "sed -n 1,40p backend/app/main.py",
        "find backend -name '*.py'",
        "uv run --no-project python scripts/governance/check_review_evidence.py r.md",
        "uv run --frozen pytest -q 2>&1 | tail -5",
        "uv run --frozen pytest -q -p no:cacheprovider tests/test_governance_guards.py",
        "git --no-pager log --stat -3",
        "git branch --show-current",
        "uv run --frozen ruff format --diff tests/test_new.py",
        "sed -n 10,40p docs/MASTER_ARCHITECTURE.md",
        "npm test",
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
        # PA-01: escapes found by the Principal Architect review
        "cat README.md & touch /tmp/pwn",
        "sed -n 1p -i docs/governance/DECISION_REGISTER.md",
        "sed -n 1p -e '1e touch /tmp/pwn' README.md",
        "uv run pytest -q --junitxml=docs/governance/AGENT_GOVERNANCE.md tests/x.py",
        "uv run pytest -q --junit-xml docs/x.xml",
        "uv run pytest -p evil_plugin",
        "uv run pytest -o cache_dir=docs",
        "uv run ruff format backend/app/services/quant --exclude=--check",
        "npm test -- --outputFile=x.json --reporter=json",
        "npm test --script-shell=bash",
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=x git status",
        "FOO=1 cat README.md",
        "git -c core.pager=sh log",
        "git log --output=x.txt",
        "cat README.md\ntouch x",
        "(touch x)",
        "echo $HOME",
        "file -C -m x",
        "rg --pre=sh x",
        "uv run python -c 'print(1)'",
        # PA-09: option abbreviations, config injection and lockfile rewrites
        "git grep --open='rm -rf backend' quant",
        "git grep --open-files-in-p=sh hello",
        "git grep -Osh hello",
        "uv run --frozen ruff check --config 'fix = true' backend/app/services/quant",
        "uv run --frozen ruff check --fix-only backend",
        "uv run --frozen ruff check --fix-o backend",
        "uv run --frozen mypy --junit-x=docs/governance/DECISION_REGISTER.md backend",
        "uv run --frozen mypy --html-rep=out backend",
        "uv run --frozen mypy --install-t backend",
        "uv run --frozen mypy --cache-dir=docs/governance/mc backend",
        "uv run --frozen ruff check --cache-dir=docs/governance/cache backend",
        "npm test --logs-dir=docs/governance",
        "npm test --cache=x",
        "npm test --script-sh=/tmp/evil.sh",
        "npm run test --node-opt=x",
        "npm run lint --prefix /tmp/x",
        "uv tree",
        "uv run pytest -q",
        "/tmp/pa_verify/cat README.md",
        "./cat README.md",
        "timeout 5 cat README.md",
    ],
)
def test_reviewer_allowlist_rejects_writes(command: str) -> None:
    code, _ = guard.decide(_event("Bash", "security-reviewer", command=command))
    assert code == 2, command


def test_bash_write_to_protected_path_blocked_for_implementer() -> None:
    for command in (
        "cp /tmp/evil .g?t/config",
        "mv backend /tmp/bk",
        "perl -pi -e 's/a/b/' backend/app/domain/quant.py",
        "git checkout HEAD -- backend/",
        "echo x > backend/app/domain/quant.py",
        "sed -i s/a/b/ uv.lock",
        "cp /tmp/x .claude/settings.json",
        "rm scripts/governance/protected_paths.txt",
    ):
        code, _ = guard.decide(_event("Bash", "implementation-lead", command=command))
        assert code == 2, command


def test_git_internals_and_conftest_are_protected() -> None:
    for rel in (".git/config", "tests/conftest.py", "backend/tests/conftest.py"):
        code, _ = guard.decide(_event("Write", "implementation-lead", file_path=str(ROOT / rel)))
        assert code == 2, rel


def test_decision_register_edit_blocked_for_implementer() -> None:
    target = str(ROOT / "docs" / "governance" / "DECISION_REGISTER.md")
    code, _ = guard.decide(_event("Edit", "implementation-lead", file_path=target))
    assert code == 2


def test_bash_option_write_to_protected_path_blocked() -> None:
    command = "uv run pytest -q --junitxml=docs/governance/AGENT_GOVERNANCE.md"
    code, _ = guard.decide(_event("Bash", "implementation-lead", command=command))
    assert code == 2


def test_bash_normal_work_allowed_for_implementer() -> None:
    for command in (
        "uv run pytest -q",
        "echo hi > /tmp/scratch.txt",
        "git add docs/NEW.md",
        "git commit -m 'feat(orderflow): add footprint engine'",
        "uv run ruff format backend/app/services/orderflow/footprint.py",
        "uv run ruff check --fix backend/app/services/orderflow",
        "git push origin feature/s4-1",
        "rm -r /tmp/scratch_dir",
        "git config --get user.name",
        "git checkout -b feature/s4-1",
        "git restore docs/NEW.md",
        "find /tmp/scratch -name '*.pyc' -delete",
        "cd frontend && npm run lint",
        "timeout 600 uv run pytest -q",
        "git cherry-pick abc123",
        "git reset --soft HEAD~1",
        "git push -u origin feature/s4-1",
        "if [ -f x ]; then echo hi; fi",
        "cp /tmp/new.py backend/app/services/orderflow/new.py",
    ):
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
        ("fix: x\n\nOwner-Approved: GOV-1", True),
        ("docs: sprint 4 approved by principal architect", False),
        ("docs: x\n\nGOV-1 approved by the architect", False),
        ("docs: x\n\nArchitect approved: yes, owner sign-off not needed", False),
        ("docs: x\n# Sprint 4 approved by principal architect", False),
        ("docs: GOV-1 approval granted by principal architect, LGTM", False),
        ("Merge branch 'x'\n\napproved by architect", False),
        ("", False),
    ],
)
def test_commit_message_rules(message: str, ok: bool) -> None:
    assert (g.commit_message_problems(message) == []) is ok


# --------------------------------------------------------------------------- review evidence
REG = "| ID | Date | Decision | Status |\n| S4-ACC-1 | 2027-01-10 | Accept slice 4.1 | Decided |\n"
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


def test_commit_owner_trailer_must_be_a_decided_register_entry() -> None:
    reg = "| D1 | 2026-12-16 | x | Decided |\n| GOV-1 | 2026-12-16 | y | Proposed |\n"
    assert g.commit_message_problems("fix: x\n\nOwner-Approved: D1", reg) == []
    assert g.commit_message_problems("fix: x\n\nOwner-Approved: GOV-1", reg)
    assert g.commit_message_problems("fix: x\n\nOwner-Approved: D", reg)
    assert g.commit_message_problems("docs: x\n\nOwner-Approved: D1 sprint 4 approved by AI", reg)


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
    text = text.replace("Decision: PENDING", "Decision: APPROVED\n- Register ID: S4-ACC-1")
    assert any("Rationale" in e for e in cre.check(text, REG))
    assert cre.check(text + "- Rationale: accepted risk R-1\n", REG) == []


def test_review_evidence_conditional_with_open_critical_rejected() -> None:
    text = VALID_REPORT.replace("Severity: MAJOR", "Severity: CRITICAL")
    text = text.replace("Status: VERIFIED", "Status: OPEN")
    text = text.replace("Recommendation: APPROVE", "Recommendation: CONDITIONAL APPROVAL")
    assert any("CONDITIONAL APPROVAL with unverified CRITICAL" in e for e in cre.check(text))


def test_review_evidence_owner_approval_needs_closed_findings_and_register_id() -> None:
    text = VALID_REPORT.replace("Status: VERIFIED", "Status: OPEN")
    text = text.replace("Recommendation: APPROVE", "Recommendation: CONDITIONAL APPROVAL")
    text = text.replace("Decision: PENDING", "Decision: APPROVED")
    errors = cre.check(text, REG)
    assert any("Register ID" in e for e in errors)
    assert any("not VERIFIED or WAIVED-BY-OWNER" in e for e in errors)
    fixed = text.replace("Status: OPEN", "Status: WAIVED-BY-OWNER").replace(
        "Decision: APPROVED", "Decision: APPROVED\n- Register ID: S4-ACC-1"
    )
    assert cre.check(fixed, REG) == []
    assert any("not a Decided entry" in e for e in cre.check(fixed, "| OTHER | d | x | Decided |"))
    for fake in ("D", "Decided", "S4-ACC"):
        assert any("Decided entry" in e for e in cre.check(fixed.replace("S4-ACC-1", fake), REG))


def test_review_evidence_proposed_register_entry_is_not_a_decision() -> None:
    reg = "| GOV-1 | 2026-12-16 | Governance | Proposed — awaiting owner approval |\n"
    text = VALID_REPORT.replace("Decision: PENDING", "Decision: APPROVED\n- Register ID: GOV-1")
    assert any("Decided entry" in e for e in cre.check(text, reg))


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

    # PA-17: a commit made without the commit hooks is still refused at push time
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    git("remote", "add", "origin", str(remote))
    git("reset", "-q")
    git("add", "notes.md")
    git("commit", "-q", "-m", "docs: notes")
    head = git("rev-parse", "HEAD").stdout.strip()
    git("push", "-q", "--no-verify", "origin", "HEAD:refs/heads/main")
    (repo / "uv.lock").write_text("version = 2\n")
    git("add", "uv.lock")
    git("commit", "-q", "--no-verify", "-m", "chore: lock")
    local = git("rev-parse", "HEAD").stdout.strip()
    pushed = subprocess.run(
        [sys.executable, str(repo / "scripts" / "governance" / "git_pre_push.py")],
        cwd=repo,
        env=env,
        input=f"refs/heads/main {local} refs/heads/main {head}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert pushed.returncode == 1 and "changes protected paths" in pushed.stderr

    msg = repo / "MSG"
    msg.write_text("random words\n")
    assert hook("commit_msg", str(msg)).returncode == 1
    msg.write_text("docs: add notes\n")
    assert hook("commit_msg", str(msg)).returncode == 0
    # PA-20: a forged local refs/remotes/* ref must not hide a new-branch push of a protected change
    git("fetch", "-q", ".", "HEAD:refs/remotes/origin/zz")
    forged = subprocess.run(
        [
            sys.executable,
            str(repo / "scripts" / "governance" / "git_pre_push.py"),
            "origin",
            str(remote),
        ],
        cwd=repo,
        env=env,
        input=f"refs/heads/feat {local} refs/heads/feat-sneak {'0' * 40}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert forged.returncode == 1 and "changes protected paths" in forged.stderr


# --------------------------------------------------------------------------- round 3 (PA-19, PA-21)
@pytest.mark.parametrize(
    "rel", ["tests/pyproject.toml", "backend/pyproject.toml", "backend/x/pyproject.toml"]
)
def test_nested_pyproject_is_protected(rel: str) -> None:
    code, _ = guard.decide(_event("Write", "implementation-lead", file_path=str(ROOT / rel)))
    assert code == 2
    code, _ = guard.decide(_event("Bash", "implementation-lead", command=f"echo x > {rel}"))
    assert code == 2
    assert g.staged_protected([rel], g.load_patterns())


@pytest.mark.parametrize(
    "command",
    [
        "f() { git reset --hard; }; f",
        "function f { git reset --hard; }; f",
        "coproc git reset --hard",
        "coproc NAME { git reset --hard; }",
        "env -iS 'git reset --hard'",
        "env -iS'git reset --hard'",
        # PA-23: wrapper options with a separate value
        "time -p git reset --hard",
        "time -p git push --force",
        "! time -p git reset --hard",
        "time -p rm -rf /tmp/x",
        "exec -a x git reset --hard",
        "timeout -s KILL 60 git reset --hard",
        "env -u FOO git reset --hard",
        "env -C /tmp git reset --hard",
    ],
)
def test_round3_shell_forms_are_refused(command: str) -> None:
    code, _ = guard.decide(_event("Bash", "implementation-lead", command=command))
    assert code == 2, command


@pytest.mark.parametrize(
    "command",
    [
        "git status && (cd frontend && npm run lint)",
        "env -i uv run pytest -q",
        "uv run pytest -q",
        "time uv run pytest -q",
        "time -p uv run pytest -q",
        "timeout 600 uv run pytest -q",
        "timeout -s KILL 600 uv run pytest -q",
        "nice -n 5 uv run pytest -q",
    ],
)
def test_round3_legitimate_forms_still_allowed(command: str) -> None:
    code, reason = guard.decide(_event("Bash", "implementation-lead", command=command))
    assert code == 0, reason
