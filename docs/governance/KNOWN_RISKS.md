# AstraQuant — Known Risks

**Purpose:** risks known at the time of writing, with their mitigations and owners. Reviewers add risks they find; only the owner closes or accepts a risk.
**Last updated:** 2026-12-16 (governance setup round).

| ID | Area | Risk | Severity if realised | Mitigation now | Owner action / status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| R-DATA-1 | Market data | No real market-data source exists; all analytics run on synthetic fixtures. Results could be mistaken for market evidence. | MAJOR | Synthetic provenance labels; D-S1 forbids purchase/ingestion before licence verification | Open: provider evaluation (D-S1) |
| R-DATA-2 | Market data | Order-match-derived aggressor side could be presented as observed. | MAJOR | D-S2: label `INFERRED`, own method name; market-data reviewer checklist | Open until Sprint 4.1 spec review |
| R-DATA-3 | Licensing | Vendor licence may not allow storage, display or derived analytics. | MAJOR | D-S1 gate; `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` | Open |
| R-RATE-1 | Quant | Risk-free rates are not ingested from RBI/FBIL; unverified rates return `DEGRADED`. | MODERATE | VERIFIED-only default (IR1); `DEGRADED` status | Open |
| R-EXEC-1 | Execution | Pressure to add broker execution before isolation, risk and audit controls exist. | CRITICAL | ADR-003 binding (D2); `AGENT_GOVERNANCE.md` §10; virtual-only isolation tests in the pre-push hook | Not authorized |
| R-PIT-1 | Quant | Lookahead bias in future features/backtests. | CRITICAL | `AGENTS.md` point-in-time rule; quant reviewer checklist | Ongoing |

## Governance

| ID | Risk | Mitigation now | Residual |
| :--- | :--- | :--- | :--- |
| G-1 | Reviewer subagents invoked from the Implementation Lead's session share its context, so they are not fully independent. | Run the Principal Architect as its own session (`claude --agent principal-architect`); keep the external independent architect. | Medium |
| G-2 | The Bash protected-write check in the Claude Code hook is a heuristic (pattern-based). A determined or unusual command could write a protected file. | Reviewer Bash is allowlisted (deny by default); the git `pre-commit` hook re-checks protected paths at commit time. | Low–medium |
| G-3 | The Claude Code hook needs `uv` on PATH. If the hook command itself fails to start, Claude Code treats it as a non-blocking error and the tool call proceeds (fail-open). Malformed hook input fails closed. | `uv` is a project prerequisite; reviewers additionally lack Edit/Write tools in their `tools` list. | Low |
| G-4 | Git hooks are inactive until the owner runs `git config core.hooksPath .githooks`, and any human can bypass them with `--no-verify`. Agents are blocked from both. | Owner activation step; agent-side block on bypass flags. | Medium until activated |
| G-5 | Project hooks in `.claude/settings.json` run only after the folder is trusted in Claude Code. | Owner trusts the folder once. | Low |
| G-6 | The PC's Claude Code version was not verified in this round (the setup was tested with Claude Code 2.1.348 in the build container). Older versions may not read every field. | Agents use only `name`, `description`, `tools`, `model`, `color`. | Low |
| G-7 | Dependency manifests are protected, so approved dependency work (for example Lightweight Charts, D-S5) needs an owner unlock first. | Owner unlock procedure, `AGENT_GOVERNANCE.md` §8.4. | Process cost only |
| G-8 | No Git tags mark the approved baseline. | Recommended owner tags in `AGENT_GOVERNANCE.md` §8.1. | Open until tagged |
| G-9 | LLM reviewers can be wrong or overconfident. | Findings need reproducible evidence; LLM judgement is never recorded as a deterministic test; owner decides. | Inherent |
