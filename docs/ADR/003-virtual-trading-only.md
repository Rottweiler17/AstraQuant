# ADR-003: Strict Research-First, Virtual-Trading-Only Isolation

- **Status:** Proposed (Sprint 0)
- **Date:** 2026-12-07
- **Deciders:** AstraQuant Architecture Team

---

## Context

Quantitative research platforms often suffer from scope creep toward live automated execution, which introduces severe financial risk, SEBI/exchange regulatory obligations (e.g., algo registration, static IP whitelisting, audit-trail rules), credential-management hazards, and architectural complexity (order state reconciliation, fail-safe kill switches, broker retry handling).

AstraQuant's mission is quantitative research, order-flow analytics, backtesting, agentic hypothesis validation, and virtual portfolio simulation—not live brokerage execution.

## Decision

1. **Zero Execution Connectivity:**
   - AstraQuant shall contain **zero** broker order-placement adapters, **zero** order-routing endpoints, and **zero** live trading credential fields in configuration schemas.
   - Any external market-data adapter permitted for historical/research ingestion must be strictly read-only.

2. **Isolated Virtual Portfolio Ledger:**
   - All simulated trades reside in `virtual_portfolios`, `virtual_orders`, `virtual_fills`, and `virtual_positions`.
   - The `virtual_portfolios` table enforces `execution_mode = 'VIRTUAL_ONLY'` at the database schema level (`CHECK (execution_mode = 'VIRTUAL_ONLY')`) and Pydantic domain layer.
   - Every virtual fill records its `simulation_model` (slippage, spread crossing, and India F&O statutory fee model).

3. **Architectural & CI Guardrails:**
   - Permanent project rules in `AGENTS.md` prohibit adding broker execution SDKs, order-routing endpoints, or live capital risk modules without an explicit, formal architectural supersession of this ADR.

## Consequences

- **Positive:** Eliminates real-money execution bugs; keeps regulatory scope strictly within private/internal research and virtual simulation; allows rapid iteration on agentic research orchestration and backtesting without live-execution safety bottlenecks.
- **Negative:** Users cannot click a button in AstraQuant to send real orders to an Indian broker.
- **Mitigation:** Intended by design. Export of validated research reports or virtual trade logs (subject to data licensing rules) remains clean and auditable.
