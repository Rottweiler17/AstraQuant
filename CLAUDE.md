# AstraQuant — Claude Code instructions

Permanent engineering rules: @AGENTS.md

Governance (binding once the owner approves GOV-1 in the decision register):
@docs/governance/AGENT_GOVERNANCE.md

## Always
- Only the human owner authorizes sprints, scope, migrations, dependencies, infrastructure, broker functionality and releases. Agents recommend; they never approve.
- Work only inside the scope recorded in `docs/governance/DECISION_REGISTER.md`. Stop at every gate and wait for the owner.
- Never edit paths listed in `scripts/governance/protected_paths.txt`; never bypass the governance hooks.
- Never run `ruff format` on the whole repository; format only new files.
- Never claim a check passed unless it was executed; record exact commands, exit codes and counts.
- After each round, add a new "Latest Report" at the top of `docs/ARCHITECT_HANDOFF_REPORT.md` and archive the previous one below it.
- Virtual trading only (ADR-003). Do not implement broker connectivity or live execution.

## Agents
`.claude/agents/`: principal-architect, implementation-lead, quant-reviewer, market-data-reviewer, security-reviewer, qa-reviewer, frontend-reviewer. See `docs/governance/AGENT_GOVERNANCE.md` §3 and §11.
