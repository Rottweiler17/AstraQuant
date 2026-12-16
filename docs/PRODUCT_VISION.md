# AstraQuant — Master Project Vision & Technical Blueprint

> **NON-AUTHORITATIVE PRODUCT VISION.** Stored by owner decision D5 (2026-12-16, `docs/DECISION_REGISTER.md`). This document describes the intended long-term product. It does **not** authorize any feature, and it does **not** override `docs/MASTER_ARCHITECTURE.md`, the ADRs, approved specifications or `docs/IMPLEMENTATION_ROADMAP.md`, which remain authoritative for implementation governance. Where this document differs from them, see `docs/PRODUCT_VISION_RECONCILIATION.md`. In particular, ADR-003 (virtual trading only) is binding for the current development phase (D2): no broker order execution is authorized in current sprints.
>
> Text below is the owner-supplied blueprint as received on 2026-12-16, with Markdown headings and list formatting added. Header values ("current approved milestone", "next development milestone") are as of that date.

**Document purpose:** Establish the complete product vision, functional requirements, architecture principles, market-data requirements, module relationships, development direction and long-term product goals.
**Project:** AstraQuant
**Product category:** Quantitative Intelligence, Research and Trading Platform
**Initial market:** Indian NSE Futures and Options
**Long-term scope:** Multi-asset global markets
**Current approved milestone:** Sprint 3B.5
**Next development milestone:** Sprint 4 — Basic Order Flow

---

## 1. What is AstraQuant?

AstraQuant is a professional quantitative market intelligence, research, strategy validation and eventually broker-connected trading platform.

It is designed to bring together multiple dimensions of financial-market information and convert them into structured, evidence-based trading decisions.

It is not intended to be another charting application containing conventional indicators such as RSI, MACD, Bollinger Bands and moving averages.

The core idea is to combine:

1. Market data.
2. Futures and options analytics.
3. Order-flow intelligence.
4. Market liquidity and depth.
5. Volume profile.
6. Quantitative and statistical research.
7. Volatility modelling.
8. Risk analytics.
9. Strategy research.
10. Historical backtesting.
11. Virtual trading.
12. Machine-learning-assisted research.
13. Eventually, broker-connected live trading.

All these components must work together through a unified research and decision-making architecture.

The system should understand the market through multiple independent data sources and analytical engines.

It should evaluate whether a trading opportunity satisfies predefined conditions, explain why it qualifies or fails, identify its invalidation conditions, calculate risk and manage its lifecycle.

The platform must be capable of returning:

- LONG opportunity.
- SHORT opportunity.
- WAIT.
- NO TRADE.
- UNAVAILABLE — insufficient data.
- DEGRADED — data or calculation limitations.

AstraQuant must never manufacture a signal simply because the user expects one.

**Product identity:** AstraQuant — Multi-Asset Quantitative Intelligence & Trading Terminal.

**Long-term positioning:** A unified terminal where market data, quantitative research, derivatives, order flow, liquidity, risk management, strategy validation and execution infrastructure work together.

## 2. Long-Term Product Lifecycle

AstraQuant must evolve through four major stages.

### Stage 1 — Quantitative Research
Purpose: Understand market behaviour through reliable data and analytical engines.

Capabilities:
- Market data ingestion.
- Historical analysis.
- Futures and options analytics.
- Order flow.
- Liquidity.
- Volatility.
- Statistical research.
- Portfolio risk.

### Stage 2 — Strategy Research and Validation
Purpose: Convert research hypotheses into explicit, testable trading strategies.

Capabilities:
- Strategy definitions.
- Entry rules.
- Exit rules.
- Stop-loss rules.
- Position sizing.
- Risk limits.
- Historical backtesting.
- Walk-forward validation.
- Out-of-sample validation.
- Performance attribution.

### Stage 3 — Virtual Trading
Purpose: Evaluate strategies under realistic simulated execution conditions.

Capabilities:
- Virtual positions.
- Simulated orders.
- Bid/ask execution assumptions.
- Slippage.
- Partial fills where justified.
- Transaction costs.
- Portfolio exposure.
- Virtual trade management.
- Trade journals.
- Strategy performance.

### Stage 4 — Broker-Connected Live Trading
Purpose: Allow separately approved strategies to interact with supported broker accounts.

Capabilities:
- Broker connectivity.
- Account authorization.
- Instrument and contract validation.
- Order placement.
- Order modification and cancellation.
- Execution management.
- Position reconciliation.
- Pre-trade risk checks.
- Post-trade monitoring.
- Emergency shutdown.
- Complete audit logs.

**IMPORTANT:** Live execution is part of the long-term product vision, not the currently authorized development scope.

It must be designed as a separate, isolated execution subsystem.

No live broker execution should be implemented until the human project owner explicitly authorizes its dedicated architecture, security, testing and release stages.

Research, strategy and risk engines must remain independent of the broker adapter.

## 3. Initial Market and Long-Term Market Expansion

### Phase 1 — Indian F&O
The initial market is NSE.

Initial instruments:
- NIFTY futures.
- NIFTY options.
- BANKNIFTY futures.
- BANKNIFTY options.
- Additional eligible NSE equity derivatives in later extensions.

Initial research requirements:
- Futures analytics.
- Options analytics.
- Option-chain analytics.
- Greeks.
- Implied volatility.
- Historical volatility.
- Volatility statistics.
- Order flow.
- Footprint.
- Delta and CVD.
- Volume profile.
- Liquidity analysis.
- Strategy research.
- Risk analysis.

All NSE-specific contract rules, lot sizes, tick sizes, expiry rules, holidays, trading sessions and statutory costs must be handled through effective-dated reference data.

### Phase 2 — Forex and precious metals
Future instruments:
- XAUUSD.
- XAGUSD.
- EURUSD.
- GBPUSD.
- USDJPY.
- AUDUSD.
- USDCAD.
- Other supported currency pairs.

Required market-specific capabilities:
- Pip and tick calculations.
- Contract specifications.
- Currency conversion.
- Broker quote handling.
- Trading sessions.
- Spread modelling.
- Swap/financing where applicable.
- Market-specific risk.

### Phase 3 — US indices
Future instruments:
- NASDAQ 100.
- S&P 500.
- Dow Jones / US30.
- Supported index futures and derivatives.

Required:
- Exchange-specific contract specifications.
- Tick and point values.
- Market sessions.
- Historical and live data.
- Index and futures analytics.

### Phase 4 — Cryptocurrency
Future instruments:
- BTC.
- ETH.
- Additional supported digital assets.

Required:
- Exchange-specific instrument rules.
- 24/7 sessions.
- Funding rates where applicable.
- Spot and derivatives distinctions.
- Market-depth analytics.
- Exchange-specific data adapters.

### Phase 5 — Global equities
Future capabilities:
- US equities.
- International equities.
- Equity derivatives where supported.
- Cross-market quantitative research.

**IMPORTANT ARCHITECTURAL RULE:** Build a shared quantitative core with market-specific adapters. Do not hardcode NSE-specific assumptions into every module. Do not assume all markets have identical data, sessions, tick rules, contract structures, execution behaviour or licensing permissions.

## 4. Complete Product Architecture

AstraQuant must be divided into clearly separated architectural layers.

- LAYER 1 — Market Data Providers
- LAYER 2 — Data Ingestion
- LAYER 3 — Data Normalization
- LAYER 4 — Data Quality and Entitlement
- LAYER 5 — Market Data Storage
- LAYER 6 — Reference and Contract Data
- LAYER 7 — Quantitative Analytics
- LAYER 8 — Order Flow and Liquidity
- LAYER 9 — Strategy Research
- LAYER 10 — Risk Management
- LAYER 11 — Backtesting
- LAYER 12 — Virtual Execution
- LAYER 13 — Future Broker Execution
- LAYER 14 — API and Application Services
- LAYER 15 — Research Terminal Frontend
- LAYER 16 — AI/ML Research Assistance
- LAYER 17 — Monitoring, Audit and Governance

Every layer must have explicit contracts and responsibilities.

No frontend component should implement quantitative calculations independently.
No API route should duplicate service-layer mathematics.
No strategy should bypass data-quality or risk validation.
No broker adapter should bypass execution controls.

## 5. Market Data Infrastructure

Market data is the foundation of the entire system.

AstraQuant must support a provider-agnostic architecture.

Do not permanently commit to one data provider until its historical coverage, live capability, licensing and technical quality are verified.

### 5.1 Data Tier 0 — OHLCV
Required fields:
- Instrument ID.
- Exchange.
- Timestamp.
- Open.
- High.
- Low.
- Close.
- Volume.
- Session ID.
- Source.
- Provenance.

Supports:
- Candlestick charts.
- Historical returns.
- Basic volatility.
- Statistical calculations.
- Some backtesting.
- Historical trend analysis.

Does not support genuine tick-exact footprint or bid/ask delta.

### 5.2 Data Tier 1 — Trades and BBO
Trade data:
- Instrument ID.
- Exchange timestamp.
- Provider receive timestamp.
- Trade price.
- Trade quantity.
- Trade ID or sequence number.
- Aggressor side, if genuinely provided.
- Source.
- Data-quality status.

BBO data:
- Best bid.
- Best bid quantity.
- Best ask.
- Best ask quantity.
- Exchange timestamp.
- Sequence information where available.

Supports:
- Individual trade analysis.
- Footprint aggregation.
- Bid/ask volume.
- Delta.
- CVD.
- Trade intensity.
- Spread analysis.
- Quote-based inferred aggressor classification.

Observed aggressor side and inferred aggressor side must remain separate.

Unknown side must remain UNKNOWN.

### 5.3 Data Tier 2 — L2 Market-by-Price
Required:
- Instrument.
- Timestamp.
- Sequence.
- Bid levels and quantities.
- Ask levels and quantities.
- Snapshot completeness.
- Source.

Supports:
- Order-book depth.
- Liquidity heatmaps.
- Order-book imbalance.
- Depth snapshots.
- Snapshot-based liquidity replay.

Does not provide individual order identity or exact order add/cancel reconstruction.

### 5.4 Data Tier 3 — L3 Market-by-Order
Required:
- Instrument.
- Timestamp.
- Sequence number.
- Order ID where licensed.
- Add.
- Modify.
- Cancel.
- Execution.
- Side.
- Price.
- Quantity.
- Source.

Supports:
- Detailed book reconstruction.
- Order lifecycle analysis.
- Liquidity persistence.
- More advanced queue-related analysis, subject to feed completeness.

Never claim exact queue position or fill prediction without sufficient data and validated methodology.

### 5.5 Data quality
Every feed must be validated for:
- Missing records.
- Duplicate records.
- Out-of-order records.
- Sequence gaps.
- Invalid prices.
- Invalid quantities.
- Incorrect instrument mapping.
- Stale observations.
- Timestamp errors.
- Session inconsistencies.
- Incomplete snapshots.
- Source entitlement.

Data quality must be observable throughout the system.

## 6. Market Reference Data and Contract Intelligence

The platform needs reliable reference data.

For NSE:
- Instrument master.
- Contract master.
- Expiry history.
- Lot-size history.
- Tick-size history.
- Strike schemes.
- Trading calendar.
- Holiday calendar.
- Effective-dated exchange rules.
- Contract eligibility.
- Settlement and currency rules.

Every record must have provenance and effective dates.

Historical contract resolution must use historical evidence.

Do not apply today's contract specifications to historical periods without justification.

If a rule cannot be verified, return UNVERIFIED or UNAVAILABLE.

## 7. Futures and Options Analytics

Futures and options are separate analytical domains that must also work together.

### Futures analytics
Required capabilities:
- Futures price analysis.
- Volume.
- Open interest where licensed and available.
- Basis.
- Premium/discount.
- Expiry analysis.
- Contract comparison.
- Historical volatility.
- Futures market structure.
- Futures order flow.

### Options analytics
Required capabilities:
- Option chain.
- Strike-wise analytics.
- Call and put analysis.
- Greeks.
- Delta.
- Gamma.
- Theta.
- Vega.
- Implied volatility.
- Historical volatility.
- Volatility statistics.
- Expiry analysis.
- Strike distribution.
- Option volume and open-interest analysis where data supports it.

### Advanced derivatives analytics
Potential future capabilities:
- Volatility surface.
- Skew.
- Smile.
- Term structure.
- Risk reversals.
- Butterfly analysis.
- Put-call parity.
- Forward estimation.
- Futures/options relationships.
- Scenario repricing.

A feature must not be implemented using an unapproved formula or missing forward-reference dependency.

Unsupported calculations must fail closed.

## 8. Order-Flow Intelligence

Order flow is one of AstraQuant's major intended differentiators.

### 8.1 Trade normalization
Convert raw provider records into canonical trade events.

Handle:
- Exchange timestamps.
- Receive timestamps.
- Trade IDs.
- Sequence numbers.
- Price.
- Quantity.
- Side.
- Source.
- Data-quality status.

### 8.2 Aggressor classification
Classify:
- BUY.
- SELL.
- UNKNOWN.

Use exchange-observed aggressor side where genuinely supplied.

If inferred from quote or trade rules, preserve the inference method.

Never transform unknown side into a fabricated BUY or SELL.

### 8.3 Footprint
Required outputs:
- Bid volume.
- Ask volume.
- Total volume.
- Delta.
- Price-level aggregation.
- Imbalance.
- Stacked imbalance.
- Candle-level statistics.

Footprint must be derived from appropriate individual trade prints and justified side classification.

OHLCV bars cannot manufacture tick-exact footprint.

### 8.4 Delta and CVD
Delta: Ask-aggressor volume minus bid-aggressor volume, under the documented classification convention.

CVD: Cumulative aggregation of delta over the selected interval and session rules.

Support:
- Session CVD.
- Anchored CVD.
- Divergence research.
- Multi-timeframe analysis.

Clearly disclose unknown-side and inferred-side treatment.

### 8.5 Absorption
Research potential conditions where aggressive trading activity is met by limited price movement.

Must distinguish:
- Observed volume.
- Price response.
- Inference.
- Statistical confidence.
- Data limitations.

Do not claim that actual hidden institutional orders have been identified.

### 8.6 Exhaustion
Analyse potential weakening in aggressive activity, volume and price response.

It must be a measurable condition, not a visual guess.

### 8.7 Large trades
Detect unusual trade sizes using configurable thresholds and statistical context.

Distinguish:
- Absolute large trades.
- Relative large trades.
- Unusual trade intensity.
- Aggregated trade activity.

### 8.8 Volume profile
Required:
- POC.
- VAH.
- VAL.
- HVN.
- LVN.
- Session profile.
- Composite profile.
- Anchored profile.
- Developing profile.

Document volume-at-price methodology and value-area calculation.

## 9. Liquidity and Market-Depth Intelligence

Advanced liquidity analysis must use appropriate market-depth data.

Capabilities:
- Depth visualization.
- Bid/ask imbalance.
- Liquidity concentration.
- Depth changes.
- Liquidity withdrawal.
- Liquidity replenishment.
- Heatmap.
- Depth replay.
- Historical liquidity comparison.

L2 limitations must be clearly disclosed.

L3 reconstruction is required for order-level lifecycle analysis.

Do not infer hidden orders or actual institutional intent from a simple displayed liquidity level.

## 10. Quantitative and Statistical Research Engine

This engine converts market observations into measurable quantitative information.

Existing approved capabilities include:
- Pricing.
- Greeks.
- Implied volatility.
- Historical volatility.
- Parkinson volatility.
- Statistical moments.
- Ljung-Box.
- ADF/KPSS.
- Hurst DFA.
- Hurst R/S.
- Variance ratio.
- Monte Carlo GBM.
- Historical VaR.
- Parametric VaR.
- Monte Carlo VaR.
- Expected Shortfall.
- Risk backtesting.

Future extensions may include:
- Regime detection.
- Correlation.
- Cointegration.
- Volatility forecasting.
- Distribution analysis.
- Extreme-value analysis.
- Cross-asset statistical relationships.

Every model must document assumptions, input requirements, sample sufficiency and limitations.

## 11. Market Regime Engine

A future regime engine should classify market conditions.

Potential regimes:
- Trending.
- Ranging.
- High volatility.
- Low volatility.
- Volatility expansion.
- Volatility contraction.
- Breakout conditions.
- Mean-reverting conditions.
- Uncertain regime.

Use measurable features.

Possible inputs:
- Price returns.
- Realized volatility.
- ATR.
- ADX.
- Trend strength.
- Volume.
- Delta.
- CVD.
- Market depth.
- Statistical persistence.
- Correlation.

Regime classification must be point-in-time and reproducible.

Do not treat a regime label as a guaranteed prediction.

## 12. Strategy Research Engine

This is a core part of the final AstraQuant product.

The system must allow users to create predefined strategy logic.

Every strategy must specify:

1. Market.
2. Instrument.
3. Timeframe.
4. Data dependencies.
5. Regime filters.
6. Entry conditions.
7. Confirmation conditions.
8. Entry price methodology.
9. Stop/invalidation condition.
10. Exit conditions.
11. Targets.
12. Position sizing.
13. Maximum risk.
14. Maximum exposure.
15. Time-based exit.
16. Backtest assumptions.
17. Strategy version.
18. Configuration hash.

Example strategy concept — ORDER-FLOW REVERSAL

Market: NIFTY futures.

Conditions:
- Price reaches a defined support region.
- Order-flow conditions satisfy the strategy's absorption criteria.
- Delta/CVD confirms the predefined direction.
- Volatility and market-regime filters are satisfied.
- Risk/reward is acceptable.

Entry: Only when all mandatory conditions are true.
Stop: Defined invalidation level.
Exit: Predefined target, invalidation or time-based exit.

The example is illustrative, not an approved production strategy.

The strategy engine must support:
- Multiple independent conditions.
- AND/OR logic.
- Thresholds.
- Confirmation windows.
- Time filters.
- Regime filters.
- Risk constraints.
- Exit conditions.
- Strategy versioning.

The engine must explain which conditions passed and failed.

It must support NO TRADE.

## 13. Entry and Exit Decision Engine

The final objective is not simply displaying market indicators.

The platform should combine validated information to evaluate potential opportunities.

Decision pipeline:

1. Identify eligible instrument.
2. Validate market data.
3. Determine market regime.
4. Evaluate futures context.
5. Evaluate options context.
6. Evaluate order flow.
7. Evaluate liquidity.
8. Evaluate statistical conditions.
9. Evaluate strategy conditions.
10. Calculate potential entry.
11. Calculate invalidation.
12. Calculate targets.
13. Calculate position sizing.
14. Validate portfolio risk.
15. Produce decision and evidence.

Possible outputs: LONG. SHORT. WAIT. NO TRADE. UNAVAILABLE. DEGRADED.

Every output should include:
- Strategy ID and version.
- Instrument.
- Timestamp.
- Entry logic.
- Exit logic.
- Stop/invalidation.
- Target levels.
- Risk/reward.
- Position size assumptions.
- Data provenance.
- Conditions passed.
- Conditions failed.
- Limitations.

No signal should be presented as certain or guaranteed.

## 14. Risk Management Engine

The risk engine must be independent of the strategy engine.

It must validate proposed trades before virtual or eventual live execution.

Required capabilities:
- Per-trade risk.
- Portfolio risk.
- Maximum exposure.
- Position concentration.
- Drawdown controls.
- Daily loss limits.
- Instrument limits.
- Correlation exposure.
- Volatility-adjusted sizing.
- Stop distance.
- Margin requirements where applicable.
- Scenario analysis.
- VaR and ES.

A strategy must not bypass risk validation.

The future live execution service must have its own final pre-trade risk gate.

## 15. Backtesting and Validation Engine

Backtesting must be realistic and reproducible.

Required:
- Historical data.
- Point-in-time contract specifications.
- Point-in-time features.
- No future information leakage.
- Transaction costs.
- Bid/ask spreads.
- Slippage.
- Partial fills where justified.
- Session and expiry rules.
- Position sizing.
- Risk constraints.

Validation:
- In-sample testing.
- Out-of-sample testing.
- Walk-forward validation.
- Parameter sensitivity.
- Robustness testing.
- Market-regime analysis.
- Drawdown analysis.
- Sample sufficiency.

Metrics:
- Net return.
- Sharpe.
- Sortino.
- Maximum drawdown.
- Profit factor.
- Win rate.
- Expectancy.
- Average win/loss.
- Trade count.
- Turnover.
- Exposure.
- Risk-adjusted performance.

Never select a strategy solely because its historical backtest looks profitable.

## 16. Virtual Trading Engine

Virtual trading must simulate a realistic strategy lifecycle.

Flow: Strategy signal → Risk validation → Virtual order creation → Simulated execution → Position management → Exit → P&L calculation → Performance attribution → Trade journal.

It should support:
- Virtual accounts.
- Positions.
- Orders.
- Order states.
- Entry/exit.
- Stop and targets.
- Slippage.
- Transaction costs.
- Portfolio exposure.
- Trade history.
- Performance analytics.

Virtual trading must be completely isolated from live broker execution.

## 17. Future Broker Integration and Live Execution

Broker connectivity is part of the long-term product vision.

It is not part of the currently approved development sprint.

The architecture must eventually support a separate execution subsystem.

Proposed components:

1. Broker adapter interface.
2. Broker authentication.
3. Account discovery.
4. Instrument validation.
5. Order validation.
6. Pre-trade risk checks.
7. Order management.
8. Order placement.
9. Order modification.
10. Order cancellation.
11. Execution reports.
12. Position reconciliation.
13. P&L reconciliation.
14. Audit logging.
15. Emergency kill switch.

Execution flow: Validated strategy proposal → Human/strategy authorization → Broker account authorization → Pre-trade risk validation → Instrument and market validation → Order validation → Broker submission → Execution confirmation → Position reconciliation → Continuous risk monitoring.

Requirements:
- Separate paper and live environments.
- No accidental live/paper mode confusion.
- Idempotent order handling.
- Duplicate-order protection.
- Retry protection.
- Rate-limit handling.
- Broker disconnect handling.
- Partial-fill management.
- Reconciliation after reconnect.
- Maximum order size.
- Maximum daily loss.
- Maximum exposure.
- Emergency shutdown.
- Complete audit history.

No AI agent can bypass these controls.

This entire phase requires separate architectural approval, implementation authorization, security review and production acceptance.

## 18. AI and Machine-Learning Research

AI should assist quantitative researchers, not replace deterministic calculations.

Future capabilities:
- Feature generation.
- Experiment suggestions.
- Regime classification.
- Strategy hypothesis generation.
- Parameter research.
- Model comparisons.
- Experiment tracking.
- Research summaries.
- Explainability.

Agents may propose:
- New hypotheses.
- Alternative strategy conditions.
- Statistical experiments.
- Model candidates.

Deterministic validation must evaluate:
- Data.
- Methodology.
- Point-in-time correctness.
- Statistical significance.
- Risk.
- Reproducibility.

No agent may bypass data entitlements, risk controls or broker authorization.

## 19. User Interface and Research Terminal

The final product should have one unified interface.

Proposed navigation:

1. Market Overview.
2. Market Watch.
3. Futures Analytics.
4. Options Analytics.
5. Option Chain.
6. Order Flow.
7. Footprint.
8. Volume Profile.
9. Liquidity Heatmap.
10. Quant Research.
11. Statistical Analytics.
12. Strategy Lab.
13. Backtesting.
14. Risk Analytics.
15. Virtual Trading.
16. Portfolio.
17. Trade Journal.
18. ML Research.
19. Data Quality.
20. Settings and Provider Management.

The UI must clearly show:
- Selected market.
- Instrument.
- Timeframe.
- Data availability.
- Data freshness.
- Data source.
- Data tier.
- Observed versus inferred data.
- Calculation status.
- Strategy state.
- Risk state.

No fabricated values or mock production analytics.

Use explicit UNAVAILABLE and DEGRADED states.

## 20. Technical Stack

Preserve the approved stack.

Backend:
- Python 3.12.
- uv.
- FastAPI.
- Pydantic v2.
- SQLAlchemy.
- Alembic.
- Pytest.
- Ruff.
- Mypy.

Storage:
- PostgreSQL.
- TimescaleDB.
- Parquet.
- DuckDB.

Frontend:
- Next.js.
- TypeScript strict.
- Tailwind.
- TradingView Lightweight Charts.
- Existing custom chart components.

Infrastructure:
- Docker Compose.
- Git.

Do not add Redis, Kafka, Rust, microservices or other infrastructure without a demonstrated technical requirement and human approval.

## 21. Data Storage and Provenance

Separate:

1. Raw source data.
2. Normalized market data.
3. Reference data.
4. Derived quantitative features.
5. Research results.
6. Strategy definitions.
7. Backtest results.
8. Virtual trading records.
9. Future live execution records.

Every derived result should be traceable to:
- Source.
- Instrument.
- Time period.
- Data version.
- Calculation version.
- Configuration.
- Timestamp.
- Data quality.
- Entitlement.
- Provenance.

Where permitted by the data license, preserve raw source evidence.

Never confuse synthetic test fixtures with real market data.

## 22. Security, Compliance and Governance

Data permissions must be verified.

Before integrating any market-data provider, verify:
- Exchange authorization.
- Storage rights.
- Display rights.
- Derived analytics rights.
- Historical data rights.
- Redistribution restrictions.
- Research rights.
- Virtual trading rights.
- Commercial use rights.

Protect:
- Database credentials.
- Provider API keys.
- Broker credentials.
- User account data.
- Trading permissions.

No secrets in source code or Git.

Use separate environments for development, testing, virtual trading and eventual live execution.

## 23. Development Roadmap

Approved roadmap:
- Sprint 0 — Architecture and governance.
- Sprint 1 — Backend and database foundation.
- Sprint 2 — Market data infrastructure and frontend shell.
- Sprint 3A — NSE reference data, contracts and options discovery.
- Sprint 3B.1 — Rate infrastructure.
- Sprint 3B.2 — Pricing, Greeks and IV.
- Sprint 3B.3 — Volatility and statistical analytics.
- Sprint 3B.4 — Monte Carlo and risk analytics.
- Sprint 3B.5 — Quant API and frontend.
- Sprint 4 — Basic order flow.
- Sprint 5 — Advanced order flow and liquidity.
- Sprint 6 — Strategy research and backtesting.
- Sprint 7 — Virtual trading.
- Sprint 8 — ML and agentic research.
- Sprint 9 — Multi-asset expansion and production hardening.

Any additional Sprint 10 or Sprint 11 breakdown must be reconciled against the actual authoritative implementation roadmap. Do not invent or delete roadmap stages.

Live broker execution must be planned as a separately approved phase with its own acceptance criteria.

## 24. Success Criteria

AstraQuant should eventually satisfy the following:

1. Reliable market-data infrastructure.
2. Correct market reference data.
3. Futures and options analytics.
4. Data-backed order-flow intelligence.
5. Liquidity and market-depth analytics.
6. Reproducible quantitative calculations.
7. Configurable strategy definitions.
8. Defensible entry and exit logic.
9. Reliable backtesting.
10. Realistic virtual trading.
11. Independent risk validation.
12. Explainable trading decisions.
13. Multi-market extensibility.
14. Strong security and auditability.
15. Controlled future broker execution.
16. Research reproducibility.

The platform must be judged by data quality, mathematical correctness, strategy robustness, risk controls and reliability, not by the number of indicators or features.

## 25. Instructions to Claude Code

You are the engineering implementation system for AstraQuant.

You must first inspect the actual repository and all authoritative documents.

This blueprint explains the intended product and long-term direction. It does not override existing approved specifications, ADRs, contracts or roadmap decisions.

If conflicts exist:

1. Identify the exact conflict.
2. Cite the documents and code involved.
3. Explain the technical implications.
4. Propose a resolution.
5. Wait for human authorization where an approved decision must change.

Do not assume a feature is approved merely because it appears in this vision document.

Do not implement the entire product in one task.

Work only on the currently authorized sprint.

Use the specialist multi-agent engineering and review framework after it has been established.

The human project owner remains the final authority.

For the immediate next task:
- Verify the approved Sprint 3B.5 baseline.
- Reconcile this blueprint with the repository.
- Identify missing architecture documentation.
- Prepare Sprint 4 architecture and data readiness.
- Do not begin implementation until the owner authorizes it.

## Final Product Vision

AstraQuant should ultimately become a unified quantitative intelligence, research, strategy validation, virtual trading and broker-connected trading platform, initially focused on Indian F&O and designed to expand to global financial markets.

Build it incrementally, with correctness, data integrity, reproducibility, security and risk management as non-negotiable engineering principles.
