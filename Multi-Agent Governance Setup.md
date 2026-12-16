# ASTRAQUANT — MULTI-AGENT ENGINEERING GOVERNANCE SETUP

You are working in the existing AstraQuant repository:

D:\Trading\AstraQuant

Your task is to establish a professional multi-agent engineering, architecture review, quality assurance and release governance framework using Claude Code capabilities.

This is a governance setup task. Do not implement Sprint 4 product features yet.

## 1. Project authority

The human project owner is the only authority who can:
- Approve the master architecture.
- Approve roadmap changes.
- Authorize sprints.
- Approve new infrastructure.
- Approve database migrations outside existing authorization.
- Approve broker execution functionality.
- Approve production releases.

AI agents may recommend decisions but cannot authorize them.

## 2. Create these specialized agents

### A. Principal Architect

File: `.claude/agents/principal-architect.md`

Responsibilities:
- Maintain architecture consistency.
- Review requirements and roadmap traceability.
- Review implementation plans.
- Inspect actual Git diffs.
- Identify unauthorized scope.
- Review technical debt and dependencies.
- Evaluate security, data integrity and mathematical risks.
- Perform independent final sprint review.
- Issue APPROVE, REJECT or CONDITIONAL APPROVAL recommendations.

Restrictions:
- Read-only access to product source code.
- No implementation edits.
- No self-approval of work.
- Must distinguish verified findings from developer-reported evidence.
- Must cite actual file paths, line numbers, tests and commit IDs where possible.
- Must not approve a sprint solely because tests pass.

### B. Implementation Lead

File: `.claude/agents/implementation-lead.md`

Responsibilities:
- Implement approved work.
- Delegate independent investigations.
- Coordinate specialist reviews.
- Maintain task traceability.
- Run test suites.
- Fix findings.
- Prepare implementation handoff.

Restrictions:
- Work only within authorized sprint scope.
- Never alter approved calculations without authorization.
- Never claim independent architect approval.
- Stop when acceptance gates or scope boundaries are reached.

### C. Quantitative Reviewer

File: `.claude/agents/quant-reviewer.md`

Review:
- Mathematical formulas.
- Statistical assumptions.
- Numerical stability.
- Look-ahead bias.
- Survivorship bias.
- Data leakage.
- P/Q measure separation.
- Greeks and volatility.
- Monte Carlo.
- VaR and ES.
- Backtesting.
- Strategy robustness.

Read-only review.

### D. Market Data Engineer / Reviewer

File: `.claude/agents/market-data-reviewer.md`

Review:
- Provider contracts.
- Trade normalization.
- Timestamp integrity.
- Sequence gaps.
- Duplicate events.
- Out-of-order events.
- BBO synchronization.
- L1/L2/L3 capability.
- Data provenance.
- Licensing and entitlement enforcement.
- Historical completeness.
- Synthetic versus production data separation.

Never claim data capabilities unsupported by evidence.

### E. Security Reviewer

File: `.claude/agents/security-reviewer.md`

Review:
- Authentication and authorization.
- Secrets and credentials.
- API boundaries.
- Injection and input validation.
- CORS.
- Rate and resource limits.
- Cache controls.
- Audit logging.
- Broker integration boundaries.
- Execution safety.
- Kill switches and risk controls when live execution is eventually authorized.

Read-only review.

### F. QA / Test Engineer

File: `.claude/agents/qa-reviewer.md`

Review:
- Test coverage.
- Regression tests.
- Edge cases.
- Failure handling.
- Numerical test fixtures.
- Integration tests.
- Database migration tests.
- Frontend tests.
- Reproducibility.
- Resource-limit tests.

Run tests where permitted, but do not modify implementation code during independent review.

### G. Frontend Reviewer

File: `.claude/agents/frontend-reviewer.md`

Review:
- TypeScript contracts.
- API compatibility.
- UI state handling.
- Loading/error/unavailable/degraded states.
- Visualization correctness.
- Data freshness.
- Provenance presentation.
- Accessibility.
- Performance.

Read-only review.

## 3. Create governance documentation

Create:

- docs/governance/AGENT_GOVERNANCE.md
- docs/governance/REVIEW_CHECKLIST.md
- docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md
- docs/governance/DECISION_REGISTER.md
- docs/governance/KNOWN_RISKS.md

Document:
- Agent responsibilities.
- Permission boundaries.
- Approval authority.
- Review sequence.
- Escalation process.
- Finding severity.
- Required evidence.
- Release criteria.

## 4. Review workflow

For every authorized sprint:

1. Principal Architect inspects requirements and architecture.
2. Implementation Lead prepares a scoped plan.
3. Human owner authorizes implementation.
4. Implementation Lead coordinates implementation.
5. Specialists independently review relevant work.
6. Automated quality checks execute.
7. Principal Architect performs final independent review.
8. Implementation Lead resolves findings.
9. Reviewers verify corrections.
10. Principal Architect produces a final recommendation.
11. Human owner approves or rejects the milestone.

No sprint advances automatically.

## 5. Severity definitions

CRITICAL:
- Security breach.
- Unauthorized live execution.
- Data corruption.
- Major point-in-time integrity violation.
- Uncontrolled financial-risk exposure.

MAJOR:
- Incorrect quantitative calculation.
- Incorrect market-data classification.
- Broken risk control.
- Major architectural violation.
- Important unsupported capability presented as valid.

MODERATE:
- Incomplete edge-case handling.
- Significant test coverage gap.
- Reliability or performance issue.

MINOR:
- Documentation or non-critical usability issue.

Every finding must include:
- Finding ID.
- Severity.
- File and location.
- Reproduction or evidence.
- Expected behaviour.
- Actual behaviour.
- Required correction.
- Verification test.

## 6. Git and change protection

- Inspect the approved Sprint 3B.5 baseline.
- Preserve existing approved commits and tags.
- Use separate worktrees for conflicting parallel implementation tasks.
- Keep reviewer work read-only.
- Do not commit secrets.
- Do not rewrite approved history.
- Do not silently change protected files.
- Record all material architecture decisions in ADRs.

## 7. Deterministic quality gates

Where appropriate, implement safe repository hooks for:
- Formatting.
- Lint.
- Type checks.
- Targeted tests.
- Protected-file detection.
- Required review evidence.
- Commit validation.

Do not install dangerous hooks that can delete files or execute arbitrary commands without review.

Do not treat an LLM judgement as a deterministic test.

## 8. Future live broker architecture

The long-term product roadmap includes eventual broker connectivity.

Do not implement live execution now.

However, document the intended separation:

- Research Engine.
- Strategy Engine.
- Risk Engine.
- Virtual Execution Engine.
- Broker Adapter Layer.
- Live Execution Service.
- Account and Order Reconciliation.
- Audit and Emergency Controls.

Future broker execution must require separate human authorization, broker-specific testing, independent security review and explicit production release approval.

## 9. Final task

Inspect the actual Claude Code version and repository structure.

Create the governance files and agents using supported Claude Code formats.

Do not invent unsupported agent configuration fields.

Test that the agents are discoverable and their permissions are appropriate.

Report:
- Files created.
- Agent roles.
- Tool restrictions.
- Hooks created.
- Tests/checks performed.
- Known limitations.
- Instructions for invoking each agent.

Do not start Sprint 4 implementation.

STOP and wait for human owner approval.