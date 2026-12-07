> [!NOTE]
> **HISTORICAL REFERENCE ONLY — SUPERSEDED DOCUMENT**
>
> This file is the preserved archive of the original root Master_Architecture.md (1,229 lines) created prior to Sprint 0 consolidation.
>
> **The current authoritative master architecture is [docs/MASTER_ARCHITECTURE.md](../MASTER_ARCHITECTURE.md)** (see [ADR-004](../ADR/004-architecture-authority-and-consolidation.md) and [ADR-005](../ADR/005-technology-stack-and-deferrals.md)).
> Outdated decisions in this archive (such as committing to a specific broker candidate before verification, Level A–D capability naming, or placing Next.js UI scaffolding in Sprint 1) have been superseded. Detailed preserved requirements have been traced in [docs/REQUIREMENTS_TRACEABILITY_REPORT.md](../REQUIREMENTS_TRACEABILITY_REPORT.md).

---
# Multi-Asset Quantitative Research Platform
## Updated Master Architecture — Indian Order Flow Edition

**Project scope:** NIFTY and BANKNIFTY futures and options  
**Development environment:** Antigravity IDE with an autonomous coding agent  
**Initial deployment:** Local development  
**Trading mode:** Research, backtesting and virtual trading only  
**Live broker execution:** Strictly prohibited

---

# 1. Product vision

Build a professional, modular quantitative research platform that combines:

- Market data acquisition and normalisation.
- Futures and options analytics.
- Order Flow and Market Microstructure.
- Auction Market Theory and Volume Profile.
- Systematic strategy research.
- Statistical modelling and machine learning.
- Multi-agent research orchestration.
- Historical replay and backtesting.
- Risk management and virtual trading.
- Performance analytics and audit trails.

The initial market is NSE India, with NIFTY and BANKNIFTY futures and options.

The architecture must remain extensible to global equities, forex, commodities and crypto without rewriting the shared research engine.

The platform is not intended to copy any particular trading bot or dashboard. It must use reproducible research and validated market data.

# 2. Non-negotiable operating restrictions

1. Research and virtual trading only.
2. No live order placement, modification, cancellation or execution.
3. No broker order-management API integration.
4. No broker order credentials or trading permissions are required.
5. Market-data authentication must be isolated from order execution.
6. ML and AI agents cannot bypass deterministic risk checks.
7. All backtests must include realistic fees, spread, slippage and execution assumptions.
8. Every research result must be reproducible.
9. Missing or stale data must be visible and must invalidate affected calculations.
10. Never describe an inferred event as confirmed institutional activity.

The backend must not expose order-placement endpoints, and the application must not contain a hidden live-execution mode.

# 3. Overall architecture

```text
                    DATA PROVIDERS
       Broker APIs | Licensed Exchange Data | Files
                         |
                         v
                 DATA CONNECTOR LAYER
       Authentication | Streaming | Historical Import
                         |
                         v
                MARKET DATA NORMALISER
      Instrument Mapping | Timestamps | Validation
                         |
             +-----------+-----------+
             |                       |
             v                       v
       TRADE DATA                ORDER BOOK DATA
       Trade Events              Depth Updates
       Trade Classification     Book Snapshots
             |                       |
             +-----------+-----------+
                         |
                         v
              ORDER FLOW ENGINE
       +------------------------------------+
       | Footprint and Bid/Ask Delta        |
       | Cumulative Volume Delta             |
       | Volume Profile and Auction Theory   |
       | Absorption and Exhaustion           |
       | Large Trade Detection               |
       | Liquidity Heatmap                   |
       | Order Book Imbalance                |
       | Liquidity Pulling / Adding          |
       +------------------------------------+
                         |
                         v
              MARKET INTELLIGENCE
       +------------------------------------+
       | Market Structure                    |
       | Volatility and Regime                |
       | Options Greeks and IV               |
       | Futures/Options Relative Analysis    |
       | Hurst and Statistical Features       |
       +------------------------------------+
                         |
                         v
               QUANT RESEARCH ENGINE
       +------------------------------------+
       | Strategy Definitions                |
       | Strategy Experiments                |
       | Statistical Validation              |
       | ML Training and Evaluation           |
       | Event Studies                        |
       | Monte Carlo Simulation               |
       +------------------------------------+
                         |
                         v
                DECISION VALIDATION
       Signal Evidence | Data Quality | Risk Gates
                         |
                         v
                VIRTUAL TRADING ENGINE
                         |
                         v
             ANALYTICS AND RESEARCH TERMINAL
```

# 4. Instrument architecture

Create a common instrument model.

Required instrument types:

- INDEX
- EQUITY
- FUTURE
- OPTION
- CURRENCY
- COMMODITY
- CRYPTO

Initial instruments:

**Underlying indices**
- NIFTY
- BANKNIFTY

**Futures**
- Relevant current and next-expiry NIFTY futures.
- Relevant current and next-expiry BANKNIFTY futures.

**Options**
- NIFTY CE and PE.
- BANKNIFTY CE and PE.
- Configurable expiry selection.
- ATM and configurable surrounding strikes.

Each instrument must have:

- Exchange.
- Segment.
- Trading symbol.
- Instrument token.
- Underlying identifier.
- Instrument type.
- Expiry.
- Strike.
- Option type.
- Lot size.
- Tick size.
- Contract multiplier.
- Currency.
- Trading calendar.
- Validity dates.

Never hardcode expiry dates, lot sizes or tick sizes.

Archive instrument-master snapshots to preserve historical contract identity.

# 5. Market data acquisition requirements

Implement provider adapters rather than coupling the system to one broker.

Initial provider candidate:
- Zerodha Kite Connect for supported live quotes, depth and historical candles.

Additional providers:
- Licensed exchange feeds.
- Authorised market-data vendors.
- Historical market-data files supplied under appropriate licence.
- Other broker adapters later.

The normalised data model must support:

1. OHLCV candles.
2. Last traded price.
3. Individual trade events.
4. Last trade quantity.
5. Bid and ask quotes.
6. Order-book depth.
7. Order-book update events where supplied.
8. Open interest.
9. Exchange timestamps.
10. Source timestamps.
11. Instrument metadata.

Every incoming record must preserve:

- Provider.
- Exchange.
- Instrument.
- Exchange timestamp.
- Received timestamp.
- Sequence number if supplied.
- Data type.
- Data quality status.
- Raw-source reference.

## Data capability levels

Create a `DataCapabilityProfile` for each provider, instrument and data period.

**Level A — Candle data**
- OHLCV.
- Basic volume profile approximations.
- Price structure.
- No genuine footprint reconstruction.

**Level B — Quote and depth snapshots**
- Best bid/ask.
- Available market depth levels.
- Spread.
- Depth imbalance.
- Snapshot-based liquidity monitoring.

**Level C — Individual trade data**
- Trade-level volume.
- Footprint construction.
- Trade-size distribution.
- Aggressor classification where possible.

**Level D — Sequenced order-book events**
- Book reconstruction.
- Liquidity additions and cancellations.
- Queue and liquidity persistence analysis.
- Historical heatmap replay, subject to feed completeness.

Do not claim Level D capabilities when only Level B data is available.

The engine must display unsupported features as unavailable, not fabricate values.

# 6. Order Flow and Market Microstructure Engine

Create a dedicated module:

`services/orderflow/`

Recommended internal structure:

```text
orderflow/
├── ingestion/
│   ├── trade_normalizer.py
│   ├── book_normalizer.py
│   ├── sequence_validator.py
│   └── data_quality.py
├── classification/
│   ├── aggressor_classifier.py
│   └── trade_size_classifier.py
├── footprint/
│   ├── footprint_builder.py
│   ├── imbalance_detector.py
│   └── delta_calculator.py
├── volume_profile/
│   ├── profile_builder.py
│   ├── value_area.py
│   ├── poc.py
│   └── hvn_lvn.py
├── cvd/
│   ├── cvd_calculator.py
│   └── divergence_detector.py
├── absorption/
│   ├── absorption_detector.py
│   └── exhaustion_detector.py
├── liquidity/
│   ├── depth_analyzer.py
│   ├── liquidity_tracker.py
│   └── heatmap_builder.py
├── large_trades/
│   ├── trade_anomaly_detector.py
│   └── cluster_detector.py
├── events/
│   ├── event_classifier.py
│   └── event_registry.py
└── tests/
```

## 6.1 Footprint engine

Implement:

- Bid volume per price level.
- Ask volume per price level.
- Total volume per price.
- Delta per price.
- Total bar delta.
- Volume imbalance.
- Stacked imbalance.
- Diagonal imbalance.
- Configurable imbalance thresholds.
- Configurable aggregation intervals.

Each footprint bar must reference the exact trades or classified events used to construct it.

If trade aggressor side is inferred, mark it as inferred and store the classification method and confidence.

Unknown-side volume must remain visible.

## 6.2 Volume Profile and Auction Market Theory

Implement:

- Session Volume Profile.
- Developing Session Profile.
- Fixed Range Volume Profile.
- Composite Volume Profile.
- Previous Session Profile.
- Weekly Profile.
- Monthly Profile.
- Point of Control (POC).
- Value Area High (VAH).
- Value Area Low (VAL).
- High Volume Nodes (HVN).
- Low Volume Nodes (LVN).
- Initial Balance.
- Value Area Migration.
- Single-print or low-volume zone analysis where supported by data resolution.

Use configurable value-area percentage, with 70% as the initial default.

Use tick-size-aware price buckets.

Define deterministic rules for calculating POC and value area. Handle ties and incomplete profiles consistently.

Do not mix different contracts or expiry periods in a profile without an explicit aggregation rule.

## 6.3 Cumulative Volume Delta

Implement:

- Ask-aggressor volume.
- Bid-aggressor volume.
- Unknown-side volume.
- Bar delta.
- Session cumulative delta.
- Configurable anchored CVD.
- Price versus CVD divergence.
- CVD momentum.
- Delta acceleration.

Never silently convert unknown-side trades into buy or sell volume.

## 6.4 Absorption and exhaustion

Implement separate event detectors.

Potential buying absorption:
- Significant aggressive buying.
- Limited upward price progress.
- Repeated trading near a price zone.
- Evidence of replenishing passive sell liquidity, if the feed supports it.

Potential selling absorption:
- Significant aggressive selling.
- Limited downward price progress.
- Repeated trading near a price zone.
- Evidence of replenishing passive buy liquidity, if the feed supports it.

Potential exhaustion:
- Declining aggressive participation.
- Reduced follow-through.
- Weakening trade intensity.
- Failed continuation near an important auction level.

These are statistical event definitions, not proof of institutional intent.

Store:
- Event type.
- Detection time.
- Instrument.
- Price zone.
- Evidence features.
- Threshold configuration.
- Data capability level.
- Confidence.
- Invalidation condition.
- Subsequent market outcome.

## 6.5 Large trade detection

Implement:

- Relative trade-size thresholds.
- Rolling percentile thresholds.
- Time-of-day normalisation.
- Trade clusters.
- Unusual transaction intensity.
- Large-trade direction when classifiable.
- Large-trade price impact.

Do not use one fixed quantity threshold across all instruments.

Do not assume every large trade is institutional.

## 6.6 Liquidity heatmap

Support:

- Historical bid liquidity.
- Historical ask liquidity.
- Price-level depth.
- Liquidity additions.
- Liquidity cancellations.
- Liquidity persistence.
- Liquidity pulling.
- Price interaction with liquidity zones.

Store actual book updates where available.

A snapshot-only feed may support a snapshot heatmap, but not accurate reconstruction of all additions and cancellations between snapshots.

Label snapshot-derived and event-derived heatmaps differently.

## 6.7 Order-book analytics

Implement:

- Best bid/ask spread.
- Depth imbalance.
- Bid/ask quantity distribution.
- Order-count distribution if available.
- Depth-weighted mid-price.
- Microprice where its required inputs exist.
- Book pressure.
- Liquidity concentration.
- Stale-book detection.
- Crossed or invalid book detection.

All derived metrics must expose their input data coverage and freshness.

# 7. Futures and options combined analysis

The futures and options must be independently analysed and then linked.

For each underlying:

1. Analyse the relevant futures contract's price, volume, trade flow and depth.
2. Analyse selected CE and PE contracts.
3. Compare option premium behaviour with underlying movement.
4. Calculate Greeks and implied volatility where inputs permit.
5. Track expiry and time-to-expiry.
6. Compare option activity with futures activity.
7. Detect divergence between underlying order flow and option premium movement.

Do not assume options volume or OI identifies buyer/seller direction.

Do not aggregate all option contracts into one order-flow series without preserving strike, expiry and option type.

# 8. Market regime and quant research

Keep the previously designed quantitative research engine.

Add the following research modules:

- Hurst exponent estimation.
- Volatility regime detection.
- Trend and range classification.
- Mean-reversion research.
- Momentum research.
- Statistical arbitrage experiments.
- Factor models.
- Monte Carlo simulations.
- Black-Scholes valuation and Greeks.
- Value at Risk.
- Expected Shortfall.
- Confidence intervals.
- Bayesian probability updates.
- Regression and classification models.

Each method must have:
- A documented mathematical definition.
- Input requirements.
- Parameter configuration.
- Test cases.
- Limitations.
- Validation results.

Hurst exponent must be a research feature, not a standalone buy/sell signal.

# 9. Event-study research

This is a key feature.

For each detected event, measure future outcomes across configurable horizons.

Examples:

- Price movement after absorption.
- Price movement after exhaustion.
- Outcome after stacked imbalance.
- Reversal probability near VAH and VAL.
- Continuation probability after POC acceptance.
- Price reaction to liquidity removal.
- Outcome after CVD divergence.
- Interaction between futures order flow and options movement.

Track:

- Forward return.
- Maximum favourable excursion.
- Maximum adverse excursion.
- Time to target.
- Time to invalidation.
- Event frequency.
- Win rate.
- Expected return.
- Confidence interval.
- Performance by regime.
- Performance by time of day.
- Performance after estimated costs.

Use chronological splits and avoid overlapping-label leakage.

Do not train on information that was unavailable at event time.

# 10. Strategy and signal architecture

Strategy modules should combine:

- Market structure.
- Volume profile.
- Order flow.
- Trend and volatility regime.
- Options and futures relationship.
- Liquidity.
- Statistical models.
- Risk validation.

Potential research strategies:

1. VAH/VAL rejection.
2. POC acceptance and rejection.
3. Opening range breakout with order-flow confirmation.
4. Absorption reversal.
5. CVD divergence.
6. Stacked imbalance continuation.
7. Liquidity sweep and failed auction.
8. Futures-to-options confirmation.
9. Mean reversion around volume-profile extremes.
10. Volatility expansion after compression.

Every strategy must be configurable and independently backtestable.

Signal lifecycle:

`DETECTED → DATA_VALIDATED → CONTEXT_EVALUATED → RULES_VALIDATED → MODEL_EVALUATED → RISK_APPROVED → VIRTUAL_ENTRY → ACTIVE → EXITED`

A rejection must record its reason.

AI-generated strategies must be treated as hypotheses until tested.

# 11. Virtual trading engine

The virtual trading engine must support:

- Virtual entries.
- Virtual exits.
- Stop-loss.
- Target.
- Trailing stop.
- Time-based exit.
- Position sizing.
- Lot-size validation.
- Maximum exposure.
- Daily loss limit.
- Maximum drawdown.
- Session-end exit.
- Slippage.
- Bid/ask-aware execution simulation.
- Brokerage and exchange charges where configured.
- Immutable trade ledger.

No broker order execution endpoints.

For long options, simulate entry at the ask and exit at the bid, adjusted for configurable slippage and costs.

Do not assume every trade fills at LTP.

If the quote is stale or data is unavailable, block new virtual entries.

# 12. Database architecture

Use PostgreSQL and TimescaleDB for structured time-series data.

Use Parquet for bulk historical event storage and DuckDB for analytical research.

Recommended schema:

## Existing core tables

- instruments
- instrument_snapshots
- market_ticks
- market_candles
- option_quotes
- liquidity_metrics
- market_features
- market_regimes
- strategy_definitions
- strategy_versions
- research_signals
- experiments
- experiment_results
- ml_datasets
- ml_models
- virtual_positions
- virtual_trades
- risk_events
- system_events

## New order-flow tables

### market_trades

Fields:
- id
- instrument_id
- exchange_timestamp
- received_timestamp
- trade_price
- trade_quantity
- trade_id, if supplied
- exchange_sequence, if supplied
- provider_id
- source_record_id
- data_quality_status

### trade_classifications

Fields:
- id
- trade_id
- aggressor_side: BUY / SELL / UNKNOWN
- classification_method
- confidence
- reference_bid
- reference_ask
- classification_timestamp

### order_book_events

Fields:
- id
- instrument_id
- exchange_timestamp
- received_timestamp
- sequence_number
- event_type
- side
- price
- quantity
- order_count, if supplied
- provider_id
- source_record_id
- data_quality_status

### order_book_snapshots

Fields:
- id
- instrument_id
- exchange_timestamp
- received_timestamp
- snapshot_type
- sequence_number
- bid_levels
- ask_levels
- checksum
- data_quality_status

### order_book_levels

Fields:
- id
- snapshot_id
- side
- level
- price
- quantity
- order_count

### footprint_bars

Fields:
- id
- instrument_id
- timeframe
- start_timestamp
- end_timestamp
- total_volume
- buy_volume
- sell_volume
- unknown_volume
- delta
- classification_quality
- source_coverage

### footprint_price_levels

Fields:
- id
- footprint_bar_id
- price
- bid_volume
- ask_volume
- delta
- imbalance_ratio
- stacked_imbalance

### volume_profiles

Fields:
- id
- instrument_id
- profile_type
- start_timestamp
- end_timestamp
- value_area_percentage
- poc_price
- vah_price
- val_price
- calculation_version

### volume_profile_buckets

Fields:
- id
- profile_id
- price
- volume
- buy_volume
- sell_volume
- unknown_volume

### cvd_series

Fields:
- id
- instrument_id
- timestamp
- timeframe
- buy_volume
- sell_volume
- unknown_volume
- delta
- cumulative_delta
- calculation_version

### order_flow_features

Fields:
- id
- instrument_id
- timestamp
- feature_name
- feature_value
- confidence
- data_quality_status
- calculation_version

### order_flow_events

Fields:
- id
- instrument_id
- event_type
- detection_timestamp
- price_low
- price_high
- evidence_json
- confidence
- data_capability_level
- calculation_version
- invalidation_timestamp

### order_flow_event_outcomes

Fields:
- id
- event_id
- horizon
- forward_return
- mfe
- mae
- time_to_target
- time_to_invalidation
- outcome_label
- evaluation_version

### data_capability_profiles

Fields:
- id
- provider_id
- exchange
- segment
- instrument_id, nullable
- capability_level
- trade_data_available
- aggressor_side_available
- depth_levels
- order_event_stream_available
- historical_depth_available
- historical_trade_available
- effective_from
- effective_to
- entitlement_status

### data_quality_events

Fields:
- id
- provider_id
- instrument_id
- event_timestamp
- event_type
- severity
- description
- affected_data_range
- recovery_status

### provider_entitlements

Fields:
- id
- provider_id
- data_product
- permitted_use
- permitted_storage
- permitted_display
- permitted_simulation
- redistribution_allowed
- agreement_reference
- approval_status
- effective_from
- effective_to

Use JSONB only for variable provider-specific metadata. Keep frequently queried numeric and timestamp fields typed and indexed.

Partition high-volume trade and book data by trading date and instrument strategy where appropriate.

Store raw data immutably. Derived calculations must be versioned.

# 13. API design

Add the following read-only endpoints:

```text
GET /api/v1/orderflow/footprint
GET /api/v1/orderflow/delta
GET /api/v1/orderflow/cvd
GET /api/v1/orderflow/absorption
GET /api/v1/orderflow/exhaustion
GET /api/v1/orderflow/large-trades
GET /api/v1/orderflow/heatmap
GET /api/v1/orderflow/orderbook
GET /api/v1/volume-profile
GET /api/v1/volume-profile/levels
GET /api/v1/orderflow/events
GET /api/v1/orderflow/data-capabilities
GET /api/v1/orderflow/data-quality
GET /api/v1/research/event-studies
```

WebSocket channels:

```text
/ws/v1/market
/ws/v1/orderflow
/ws/v1/footprint
/ws/v1/heatmap
/ws/v1/signals
/ws/v1/positions
/ws/v1/system-events
```

All endpoints are for market-data reading, research, analytics and virtual positions.

Do not add `/orders`, `/place-order`, `/modify-order` or `/cancel-order` execution endpoints.

# 14. Frontend pages

Build a professional dark trading research terminal.

Required pages:

1. Market Overview.
2. Futures and Options Scanner.
3. Options Chain.
4. Footprint Terminal.
5. Volume Profile.
6. Liquidity Heatmap.
7. CVD and Delta Analytics.
8. Absorption and Exhaustion Events.
9. Large Trade Monitor.
10. Market Structure.
11. Strategy Lab.
12. Quant Research.
13. ML Experiments.
14. Event Studies.
15. Backtesting.
16. Virtual Positions.
17. Performance Analytics.
18. Data Health.
19. Configuration and Audit.

The interface must clearly show:
- Data source.
- Data capability level.
- Last update time.
- Data freshness.
- Missing data warnings.
- Inferred versus confirmed classifications.
- Calculation version.
- Whether a feature is unavailable because of source limitations.

# 15. Reliability and safety

Implement:

- Provider disconnect detection.
- WebSocket reconnect.
- Duplicate event detection.
- Sequence gap detection.
- Out-of-order event handling.
- Clock and timestamp validation.
- Invalid book detection.
- Stale quote detection.
- Missing trade detection where measurable.
- Instrument mapping validation.
- Historical replay integrity.
- Data entitlement enforcement.
- Immutable raw-data storage.
- Calculation versioning.
- Research kill switch.
- Virtual trading kill switch.

If the order book has a sequence gap, do not continue treating the reconstructed book as complete. Wait for a valid snapshot/resynchronisation or mark it degraded.

If data quality is insufficient, suspend affected event detection and virtual entries.

# 16. Technology stack

Frontend:
- Next.js
- TypeScript
- Tailwind CSS
- TradingView Lightweight Charts
- A dedicated footprint/heatmap visualisation component

Backend:
- Python
- FastAPI
- Pydantic
- Async WebSocket services

Data:
- PostgreSQL
- TimescaleDB
- Parquet
- DuckDB
- Redis only where caching is justified

Research:
- NumPy
- Pandas
- Polars
- SciPy
- Statsmodels
- scikit-learn
- XGBoost
- LightGBM
- MLflow later

Infrastructure:
- Docker Compose
- Pytest
- Git
- Structured logging
- Alembic migrations

Do not introduce Rust or a distributed streaming platform in the first implementation without demonstrated performance requirements. Keep the ingestion interface replaceable so a high-performance component can be introduced later.

# 17. Implementation roadmap

## Sprint 1 — Project foundation
- Repository structure.
- FastAPI application.
- Next.js application.
- PostgreSQL and TimescaleDB.
- Docker Compose.
- Logging and configuration.
- Core instrument schema.
- Data capability and entitlement schemas.
- Health endpoints.
- Automated tests.

No broker integration yet.

## Sprint 2 — Market data infrastructure
- Provider interface.
- Instrument master ingestion.
- Historical candle import.
- Live quote adapter.
- Timestamp normalisation.
- Data-quality framework.
- Raw data archive.

## Sprint 3 — Futures and options market coverage
- NIFTY and BANKNIFTY futures.
- Options contract discovery.
- Expiry mapping.
- Strike selection.
- Options-chain scanner.
- Futures/options linkage.

## Sprint 4 — Basic Order Flow
- Trade normalisation.
- Quote normalisation.
- Trade classification with UNKNOWN support.
- Depth snapshots.
- Spread and depth imbalance.
- Capability display.

## Sprint 5 — Volume Profile and Footprint
- Session volume profile.
- POC, VAH and VAL.
- HVN/LVN.
- Footprint bars.
- Delta and imbalance.
- CVD.

## Sprint 6 — Advanced Order Flow
- Large-trade detection.
- Absorption and exhaustion events.
- Liquidity additions and removals where supported.
- Heatmap.
- Book replay.
- Sequence recovery.

This sprint depends on appropriate order/trade and depth data access.

## Sprint 7 — Market Intelligence
- Market regime.
- Hurst research.
- Volatility.
- Options Greeks and IV.
- Futures/options confirmation.

## Sprint 8 — Strategy Research
- Strategy definitions.
- Event studies.
- Backtesting.
- Cost modelling.
- MFE/MAE.
- Walk-forward testing.

## Sprint 9 — Virtual Trading
- Virtual order lifecycle.
- Bid/ask-aware fills.
- Stops and targets.
- Risk limits.
- Immutable ledger.
- Performance reporting.

## Sprint 10 — ML and Agentic Research
- Feature datasets.
- Model training.
- Experiment tracking.
- Model evaluation.
- Research agents.
- Independent backtest auditor.
- Research reproducibility.

## Sprint 11 — Advanced validation and hardening
- Historical order-flow replay.
- Performance testing.
- Recovery tests.
- Security review.
- Data entitlement audit.
- UI polish.
- Documentation.

Timeline estimates must be revised after data-provider capabilities and licensing are verified. Do not promise advanced historical heatmaps before obtaining suitable data.

# 18. Testing and acceptance criteria

Order-flow acceptance tests:

- A known trade dataset produces deterministic footprint bars.
- Buy, sell and unknown classifications reconcile to total volume.
- CVD resets and anchors correctly.
- POC, VAH and VAL match the documented calculation algorithm.
- Tick-size bucketing works across instruments.
- Stacked imbalance thresholds are configurable.
- Heatmap snapshots display only observed liquidity.
- Book sequence gaps invalidate affected book state.
- Absorption events can be reproduced from source evidence.
- Historical event studies do not use future information.
- Provider disconnection produces visible data-quality warnings.
- Unsupported features are clearly marked unavailable.

Research acceptance tests:

- Chronological training and test splits.
- No look-ahead leakage.
- Transaction costs included.
- Slippage assumptions documented.
- Out-of-sample performance reported.
- Confidence intervals and sample counts reported.
- Multiple-testing risks documented.
- Results reproducible from experiment configuration.

Virtual trading acceptance tests:

- No broker execution calls exist.
- No execution endpoints exist.
- Stale data blocks new virtual entries.
- Bid/ask and slippage are included.
- Risk limits cannot be bypassed by AI agents.

# 19. Antigravity coding-agent instructions

You are the senior software architect and implementation engineer for this project.

First inspect the existing repository. Do not delete, replace or rewrite working code without explaining why.

Read the project documentation and current code before proposing changes.

Create or update these files:

```text
docs/
├── MASTER_ARCHITECTURE.md
├── ORDERFLOW_SPECIFICATION.md
├── DATA_REQUIREMENTS.md
├── DATABASE_SCHEMA.md
├── RESEARCH_METHODOLOGY.md
├── DATA_ENTITLEMENTS_AND_COMPLIANCE.md
├── IMPLEMENTATION_ROADMAP.md
└── ADR/
    ├── 001-market-data-abstraction.md
    ├── 002-orderflow-data-model.md
    └── 003-virtual-trading-only.md

AGENTS.md
TASKS.md
```

## Required execution behaviour

1. Inspect the repository and report its current state.
2. Identify existing architecture that should be retained.
3. Produce a gap analysis against this specification.
4. Create the documentation above.
5. Propose the implementation plan.
6. Implement only the currently approved sprint.
7. Run automated tests.
8. Run database migrations in a safe development environment.
9. Run frontend build and backend tests.
10. Report files changed, commands run, results and known limitations.

Do not implement every sprint in one run.

## Data and compliance requirements

Before implementing live order-flow ingestion, document exactly what the selected provider supplies.

Distinguish:
- Trades versus quotes.
- Trade aggressor side versus inferred side.
- Depth snapshots versus order-book events.
- Historical candles versus historical trades.
- Historical trades versus historical order events.
- Current data entitlement versus assumed entitlement.

Do not scrape restricted exchange endpoints or bypass authentication.

Do not store or redistribute market data beyond the applicable agreement.

Do not enable virtual trading with a provider's data until its licence and intended-use terms have been checked and approved for that use.

## Security requirements

- Never print API secrets.
- Never commit `.env`.
- Use environment variables for credentials.
- No broker order permissions.
- No order-placement code.
- No hidden live-execution functionality.
- Require explicit user approval for destructive database operations, paid services and external deployments.

## Coding standards

- Python type hints.
- Pydantic validation.
- Small, independently testable services.
- Clear interfaces and dependency injection.
- Database migrations for schema changes.
- Unit and integration tests.
- Structured logs.
- No silent exception handling.
- No fabricated fallback market data.
- No hardcoded instrument or contract assumptions.

## First task

Start with Sprint 1 only.

Do not build the complete order-flow engine before the market-data abstraction, entitlement framework and core database foundation exist.

At the end of Sprint 1, provide:
- Architecture summary.
- Repository tree.
- Database migration summary.
- Test results.
- Remaining tasks.
- Risks and blockers.
- Confirmation that no live execution capability was introduced.

Wait for approval before proceeding to Sprint 2.
