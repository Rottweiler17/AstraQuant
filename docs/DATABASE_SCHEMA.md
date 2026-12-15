# AstraQuant — Database & Storage Schema

**Status:** Implemented through Sprint 3A Final NULL Provenance Guard (`20261208_0011`; Sprint 0, Sprint 1 & Sprint 2 Approved; Sprint 3A Awaiting Final Acceptance; Sprint 3B+ Target Schema)  
**Storage Engines:** PostgreSQL + TimescaleDB (Relational, Metadata, Capability Profiles, Aggregated Series, Virtual Ledger) & Apache Parquet + DuckDB (High-Density Ticks, L2 Depth Snapshots, L3 Order Events, Sub-Minute Option Chains)  
**Migrations:** Alembic (for all PostgreSQL/TimescaleDB DDL)

> **Design Note on Normalization vs. Hypertable JSONB:** Frequently queried numeric, timestamp, and categorical fields are strongly typed and indexed. Child-level granularity (`footprint_price_levels`, `volume_profile_buckets`) may be materialized either as JSONB level arrays on parent hypertables (default for Sprint 1–4 read throughput) or normalized child tables if later cross-level SQL queries require it. Raw data is stored immutably; all derived records carry `calculation_version`.

---

## 1. Hybrid Storage Architecture

| Workload | Engine | Rationale |
| :--- | :--- | :--- |
| Instrument Master & Snapshots, Calendars, Capability Profiles, Entitlements | **PostgreSQL** | ACID integrity, foreign keys, point-in-time contract identity, auditability |
| Canonical `OHLCV`, Baseline `1m`/`5m` Option Chains, Derived Footprint/Profiles/CVD/Events | **TimescaleDB** | Time-partitioned hypertables, compression, fast UI/API serving |
| Dense Tick Trades (`L1`+), `L2` Depth Snapshots, `L3` Order Events, Sub-Minute Option Chains | **Parquet + DuckDB** | Columnar compression, immutable raw event storage, zero-copy Polars/DuckDB scans |
| Strategies, ML Metadata, Virtual Portfolios/Orders/Fills/Positions, Risk & System Events | **PostgreSQL** | Transactional consistency, deterministic validation, immutable audit trail |

---

## 2. PostgreSQL / TimescaleDB Relational & Hypertable Schema

### 2.1 Reference, Instrument Master & Historical Snapshots

```sql
CREATE TABLE instruments (
    instrument_id       UUID PRIMARY KEY,
    canonical_symbol    TEXT NOT NULL UNIQUE,      -- e.g. 'NSE:FUTURE:NIFTY:2026-12-31'
    venue               TEXT NOT NULL,             -- 'NSE', 'BSE', future: 'NASDAQ', 'BINANCE'
    segment             TEXT NOT NULL,             -- 'NFO', 'INDICES', 'EQ'
    asset_class         TEXT NOT NULL CHECK (asset_class IN ('INDEX', 'EQUITY', 'FUTURE', 'OPTION', 'CURRENCY', 'COMMODITY', 'CRYPTO')),
    base_symbol         TEXT NOT NULL,             -- 'NIFTY', 'BANKNIFTY'
    quote_currency      TEXT NOT NULL DEFAULT 'INR',
    tick_size           NUMERIC(18, 8) NOT NULL,
    contract_multiplier NUMERIC(18, 6) NOT NULL DEFAULT 1,
    valid_from_date     DATE,
    valid_to_date       DATE,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE instrument_snapshots (
    snapshot_id         UUID PRIMARY KEY,
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    as_of_date          DATE NOT NULL,
    provider_id         TEXT NOT NULL,
    provider_token      TEXT,
    lot_size            INTEGER NOT NULL CHECK (lot_size > 0),
    tick_size           NUMERIC(18, 8) NOT NULL,
    source_sha256       TEXT,
    source_reference    TEXT,
    verification_status TEXT NOT NULL DEFAULT 'VERIFIED',
    metadata_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    UNIQUE (instrument_id, as_of_date, provider_id)
);

CREATE TABLE derivatives_contracts (
    instrument_id       UUID PRIMARY KEY REFERENCES instruments(instrument_id),
    underlying_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    contract_type       TEXT NOT NULL CHECK (contract_type IN ('FUT', 'CE', 'PE')),
    expiry_date         DATE NOT NULL,
    expiry_cycle        TEXT NOT NULL CHECK (expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')),
    strike_price        NUMERIC(18, 4),            -- NULL for FUT
    exercise_style      TEXT NOT NULL DEFAULT 'EUROPEAN',
    listing_date        DATE,
    is_expired          BOOLEAN NOT NULL DEFAULT FALSE,
    source_reference    TEXT,
    verification_status TEXT NOT NULL DEFAULT 'VERIFIED'
);

CREATE TABLE lot_size_history (
    id                   BIGSERIAL PRIMARY KEY,
    venue                TEXT NOT NULL,
    base_symbol          TEXT NOT NULL,
    expiry_cycle         TEXT NOT NULL DEFAULT 'ALL' CHECK (expiry_cycle IN ('ALL', 'WEEKLY', 'MONTHLY', 'QUARTERLY', 'HALF_YEARLY')),
    effective_from       DATE NOT NULL,
    effective_to         DATE,                     -- NULL if current
    contract_expiry_from DATE,                     -- matches expiry_date >= bound when set
    contract_expiry_to   DATE,                     -- matches expiry_date <= bound when set
    lot_size             INTEGER NOT NULL CHECK (lot_size > 0),
    source_circular_ref  TEXT,
    verification_status  TEXT NOT NULL DEFAULT 'VERIFIED',
    notes                TEXT NOT NULL DEFAULT '',
    UNIQUE (venue, base_symbol, expiry_cycle, effective_from, contract_expiry_from)
);

CREATE TABLE tick_size_history (
    id                   BIGSERIAL PRIMARY KEY,
    venue                TEXT NOT NULL,
    base_symbol          TEXT NOT NULL,
    contract_type        TEXT NOT NULL CHECK (contract_type IN ('FUT', 'CE', 'PE', 'OPT')),
    effective_from       DATE NOT NULL,
    effective_to         DATE,
    min_underlying_level NUMERIC(18, 4) NOT NULL DEFAULT 0,
    max_underlying_level NUMERIC(18, 4),
    tick_size            NUMERIC(18, 8) NOT NULL CHECK (tick_size > 0),
    source_circular_ref  TEXT,
    verification_status  TEXT NOT NULL DEFAULT 'VERIFIED',
    notes                TEXT NOT NULL DEFAULT '',
    UNIQUE (venue, base_symbol, contract_type, effective_from, min_underlying_level)
);

CREATE TABLE monthly_index_tick_determinations (
    id                     BIGSERIAL PRIMARY KEY,
    venue                  TEXT NOT NULL,
    base_symbol            TEXT NOT NULL,
    applicable_year        INTEGER NOT NULL,
    applicable_month       INTEGER NOT NULL CHECK (applicable_month >= 1 AND applicable_month <= 12),
    observation_date       DATE NOT NULL,          -- strictly prior month-end close date
    underlying_close_level NUMERIC(18, 4) NOT NULL CHECK (underlying_close_level > 0),
    determined_tick_size   NUMERIC(18, 8) NOT NULL CHECK (determined_tick_size > 0),
    source_circular_ref    TEXT NOT NULL DEFAULT 'NSE/FAOP/67135',
    observation_source     TEXT NOT NULL,
    source_reference       TEXT NOT NULL DEFAULT '',
    verification_status    TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK (verification_status IN ('VERIFIED', 'UNVERIFIED')),
    notes                  TEXT NOT NULL DEFAULT '',
    CONSTRAINT ck_monthly_tick_verified_requires_ref CHECK (
        verification_status != 'VERIFIED' OR (
            source_reference IS NOT NULL
            AND observation_source IS NOT NULL
            AND LENGTH(TRIM(source_reference)) > 0
            AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE')
            AND LENGTH(TRIM(observation_source)) > 0
            AND UPPER(TRIM(observation_source)) NOT IN ('UNKNOWN', 'N/A', 'NONE')
        )
    ),
    UNIQUE (venue, base_symbol, applicable_year, applicable_month)
);

CREATE TABLE contract_specifications (
    id                      BIGSERIAL PRIMARY KEY,
    venue                   TEXT NOT NULL,
    base_symbol             TEXT NOT NULL,
    effective_from          DATE NOT NULL,
    effective_to            DATE,
    expiry_weekday          TEXT NOT NULL,
    holiday_adjustment_rule TEXT NOT NULL DEFAULT 'PRECEDING_TRADING_DAY',
    weekly_enabled          BOOLEAN NOT NULL DEFAULT TRUE,
    monthly_enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    quarterly_enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    exercise_style          TEXT NOT NULL DEFAULT 'EUROPEAN',
    source_circular_ref     TEXT NOT NULL,
    verification_status     TEXT NOT NULL DEFAULT 'VERIFIED',
    notes                   TEXT NOT NULL DEFAULT '',
    UNIQUE (venue, base_symbol, effective_from)
);

CREATE TABLE expiry_calendar (
    id                  BIGSERIAL PRIMARY KEY,
    venue               TEXT NOT NULL,
    base_symbol         TEXT NOT NULL,
    expiry_date         DATE NOT NULL,
    scheduled_date      DATE NOT NULL,
    expiry_cycle        TEXT NOT NULL CHECK (expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')),
    is_holiday_adjusted BOOLEAN NOT NULL DEFAULT FALSE,
    adjustment_reason   TEXT,
    source_circular_ref TEXT,
    verification_status TEXT NOT NULL DEFAULT 'VERIFIED',
    UNIQUE (venue, base_symbol, expiry_date, expiry_cycle)
);

CREATE TABLE strike_schemes (
    id                  BIGSERIAL PRIMARY KEY,
    venue               TEXT NOT NULL,
    base_symbol         TEXT NOT NULL,
    expiry_cycle        TEXT NOT NULL CHECK (expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')),
    effective_from      DATE NOT NULL,
    effective_to        DATE,
    strike_interval     NUMERIC(18, 4) NOT NULL CHECK (strike_interval > 0),
    itm_count           INTEGER,
    atm_count           INTEGER NOT NULL DEFAULT 1,
    otm_count           INTEGER,
    milestone_interval  NUMERIC(18, 4),
    source_circular_ref TEXT,
    verification_status TEXT NOT NULL DEFAULT 'VERIFIED',
    notes               TEXT NOT NULL DEFAULT '',
    UNIQUE (venue, base_symbol, expiry_cycle, effective_from)
);

CREATE TABLE futures_options_links (
    link_id               UUID PRIMARY KEY,
    underlying_id         UUID NOT NULL REFERENCES instruments(instrument_id),
    expiry_date           DATE NOT NULL,
    expiry_cycle          TEXT NOT NULL CHECK (expiry_cycle IN ('WEEKLY', 'MONTHLY', 'QUARTERLY')),
    strike_price          NUMERIC(18, 4) NOT NULL,
    futures_instrument_id UUID REFERENCES instruments(instrument_id),
    ce_instrument_id      UUID REFERENCES instruments(instrument_id),
    pe_instrument_id      UUID REFERENCES instruments(instrument_id),
    verification_status   TEXT NOT NULL DEFAULT 'VERIFIED',
    UNIQUE (underlying_id, expiry_date, expiry_cycle, strike_price)
);

CREATE TABLE exchange_sessions (
    id                  BIGSERIAL PRIMARY KEY,
    venue               TEXT NOT NULL,
    session_date        DATE NOT NULL,
    session_type        TEXT NOT NULL,             -- 'REGULAR', 'SPECIAL_MUHURAT', 'HOLIDAY'
    preopen_start_utc   TIMESTAMPTZ,
    regular_start_utc   TIMESTAMPTZ,
    regular_end_utc     TIMESTAMPTZ,
    notes               TEXT,
    UNIQUE (venue, session_date)
);
```

### 2.2 Capability Profiles, Provider Entitlements, Ingestion & Quality Events

```sql
CREATE TABLE data_sources (
    source_id               UUID PRIMARY KEY,
    provider_name           TEXT NOT NULL,
    capability_tier         TEXT NOT NULL CHECK (capability_tier IN ('OHLCV', 'L1', 'L2', 'L3')),
    default_granularity     TEXT NOT NULL,         -- e.g. '1m', '1s', 'TICK', 'MBP_20', 'MBO'
    is_synthetic            BOOLEAN NOT NULL DEFAULT FALSE,
    notes                   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE data_capability_profiles (
    profile_id                  UUID PRIMARY KEY,
    source_id                   UUID NOT NULL REFERENCES data_sources(source_id),
    venue                       TEXT NOT NULL,
    segment                     TEXT NOT NULL,
    instrument_id               UUID REFERENCES instruments(instrument_id),
    capability_tier             TEXT NOT NULL CHECK (capability_tier IN ('OHLCV', 'L1', 'L2', 'L3')),
    trade_data_available        BOOLEAN NOT NULL DEFAULT FALSE,
    bbo_quotes_available        BOOLEAN NOT NULL DEFAULT FALSE, -- distinguishes BBO-only vs trade+BBO L1
    aggressor_side_available    BOOLEAN NOT NULL DEFAULT FALSE,
    depth_levels                INTEGER NOT NULL DEFAULT 0,
    snapshot_cadence_ms         INTEGER,           -- NULL if event-driven or N/A
    order_event_stream_avail    BOOLEAN NOT NULL DEFAULT FALSE, -- TRUE only for verified L3 MBO
    option_chain_available      BOOLEAN NOT NULL DEFAULT FALSE,
    supported_option_chain_cadences_sec JSONB NOT NULL DEFAULT '[]'::JSONB,
    historical_depth_available  BOOLEAN NOT NULL DEFAULT FALSE,
    historical_trade_available  BOOLEAN NOT NULL DEFAULT FALSE,
    effective_from              DATE NOT NULL,
    effective_to                DATE,
    entitlement_status          TEXT NOT NULL CHECK (entitlement_status IN ('VERIFIED', 'PENDING_VERIFICATION', 'REVOKED'))
);

CREATE TABLE provider_entitlements (
    entitlement_id          UUID PRIMARY KEY,
    source_id               UUID NOT NULL REFERENCES data_sources(source_id),
    data_product            TEXT NOT NULL,
    permitted_use           TEXT NOT NULL,         -- e.g. 'INTERNAL_RESEARCH_ONLY'
    permitted_storage       BOOLEAN NOT NULL DEFAULT TRUE,
    permitted_display       BOOLEAN NOT NULL DEFAULT TRUE,
    permitted_simulation    BOOLEAN NOT NULL DEFAULT FALSE,
    redistribution_allowed  BOOLEAN NOT NULL DEFAULT FALSE,
    retention_limit_days    INTEGER,
    agreement_reference     TEXT,
    approval_status         TEXT NOT NULL CHECK (approval_status IN ('APPROVED', 'PENDING_REVIEW', 'DENIED')),
    effective_from          DATE NOT NULL,
    effective_to            DATE
);

CREATE TABLE ingestion_batches (
    batch_id            UUID PRIMARY KEY,
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    storage_backend     TEXT NOT NULL CHECK (storage_backend IN ('TIMESCALEDB', 'PARQUET')),
    storage_uri         TEXT NOT NULL,
    data_start_utc      TIMESTAMPTZ NOT NULL,
    data_end_utc        TIMESTAMPTZ NOT NULL,
    row_count           BIGINT NOT NULL,
    checksum_sha256     TEXT NOT NULL,
    publication_status  TEXT NOT NULL DEFAULT 'COMMITTED' CHECK (publication_status IN ('STAGED', 'COMMITTED', 'ROLLED_BACK', 'ORPHANED')),
    file_manifest       JSONB NOT NULL DEFAULT '[]'::JSONB,
    quality_summary     JSONB NOT NULL DEFAULT '{}'::JSONB,
    ingested_at_utc     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE data_quality_events (
    quality_event_id    UUID PRIMARY KEY,
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    instrument_id       UUID REFERENCES instruments(instrument_id),
    dataset_type        TEXT,
    canonical_symbol    TEXT,
    event_ts_utc        TIMESTAMPTZ NOT NULL,
    event_type          TEXT NOT NULL,             -- 'SEQ_GAP', 'STALE_QUOTE', 'CROSSED_BOOK', 'MISSING_BARS', 'DISCONNECT'
    severity            TEXT NOT NULL CHECK (severity IN ('INFO', 'WARN', 'ERROR', 'CRITICAL')),
    description         TEXT NOT NULL,
    affected_range      TSTZRANGE,
    recovery_status     TEXT NOT NULL DEFAULT 'OPEN',
    resolved_ts_utc     TIMESTAMPTZ,
    resync_ref          TEXT
);
```

### 2.3 Time-Series Hypertables (TimescaleDB)

```sql
CREATE TABLE ohlcv_bars (
    ts_exchange_utc     TIMESTAMPTZ NOT NULL,
    ts_receipt_utc      TIMESTAMPTZ,
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    timeframe           TEXT NOT NULL,             -- '1s', '1m', '5m', '15m', '1d'
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    raw_source_ref      TEXT,
    open                NUMERIC(18, 6) NOT NULL,
    high                NUMERIC(18, 6) NOT NULL,
    low                 NUMERIC(18, 6) NOT NULL,
    close               NUMERIC(18, 6) NOT NULL,
    volume              BIGINT NOT NULL CHECK (volume >= 0),
    open_interest       BIGINT,
    vwap                NUMERIC(18, 6),
    quality_flags       INTEGER NOT NULL DEFAULT 0,
    is_synthetic        BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (instrument_id, timeframe, ts_exchange_utc, source_id)
);
-- SELECT create_hypertable('ohlcv_bars', 'ts_exchange_utc');

CREATE TABLE option_chain_snapshots (
    ts_exchange_utc     TIMESTAMPTZ NOT NULL,
    ts_receipt_utc      TIMESTAMPTZ,
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    underlying_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    cadence_sec         INTEGER NOT NULL DEFAULT 60 CHECK (cadence_sec > 0), -- 60 = 1m baseline; supports 300 (5m) and <60 (sub-minute)
    expiry_date         DATE NOT NULL,
    strike_price        NUMERIC(18, 4) NOT NULL,
    contract_type       TEXT NOT NULL CHECK (contract_type IN ('CE', 'PE')),
    underlying_spot     NUMERIC(18, 6) NOT NULL,
    synthetic_fut       NUMERIC(18, 6),
    bid_px              NUMERIC(18, 6),
    ask_px              NUMERIC(18, 6),
    last_px             NUMERIC(18, 6),
    volume              BIGINT,
    open_interest       BIGINT,
    iv                  NUMERIC(10, 6),
    delta               NUMERIC(10, 6),
    gamma               NUMERIC(12, 8),
    theta               NUMERIC(12, 6),
    vega                NUMERIC(12, 6),
    rho                 NUMERIC(12, 6),
    greeks_inferred     BOOLEAN NOT NULL DEFAULT TRUE,
    calculation_version TEXT NOT NULL,
    is_synthetic        BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (instrument_id, cadence_sec, ts_exchange_utc, source_id)
);
-- SELECT create_hypertable('option_chain_snapshots', 'ts_exchange_utc');

CREATE TABLE footprint_bars (
    ts_start_utc            TIMESTAMPTZ NOT NULL,
    ts_end_utc              TIMESTAMPTZ NOT NULL,
    instrument_id           UUID NOT NULL REFERENCES instruments(instrument_id),
    timeframe               TEXT NOT NULL,
    price_step              NUMERIC(18, 6) NOT NULL,
    source_id               UUID NOT NULL REFERENCES data_sources(source_id),
    capability_tier         TEXT NOT NULL CHECK (capability_tier IN ('L1', 'L2', 'L3')),
    aggressor_inferred      BOOLEAN NOT NULL,
    inference_method        TEXT NOT NULL,         -- 'OBSERVED', 'QUOTE_RULE', 'LEE_READY', 'TICK_RULE'
    buy_volume              BIGINT NOT NULL CHECK (buy_volume >= 0),
    sell_volume             BIGINT NOT NULL CHECK (sell_volume >= 0),
    unknown_volume          BIGINT NOT NULL CHECK (unknown_volume >= 0),
    total_volume            BIGINT NOT NULL CHECK (total_volume >= 0),
    bar_delta               BIGINT NOT NULL,
    poc_price               NUMERIC(18, 6) NOT NULL,
    classification_quality  NUMERIC(5, 4),
    source_coverage         NUMERIC(5, 4),
    calculation_version     TEXT NOT NULL,
    levels_json             JSONB NOT NULL,        -- [{px, bid_vol, ask_vol, unknown_vol, imb_ratio, stacked}]
    PRIMARY KEY (instrument_id, timeframe, price_step, ts_start_utc, source_id, calculation_version)
);
-- SELECT create_hypertable('footprint_bars', 'ts_start_utc');

CREATE TABLE cvd_series (
    ts_utc                  TIMESTAMPTZ NOT NULL,
    instrument_id           UUID NOT NULL REFERENCES instruments(instrument_id),
    timeframe               TEXT NOT NULL,
    source_id               UUID NOT NULL REFERENCES data_sources(source_id),
    anchor_mode             TEXT NOT NULL,         -- 'SESSION', 'ANCHORED', 'CONTINUOUS'
    buy_volume              BIGINT NOT NULL CHECK (buy_volume >= 0),
    sell_volume             BIGINT NOT NULL CHECK (sell_volume >= 0),
    unknown_volume          BIGINT NOT NULL CHECK (unknown_volume >= 0),
    delta                   BIGINT NOT NULL,
    cumulative_delta        BIGINT NOT NULL,
    aggressor_inferred      BOOLEAN NOT NULL,
    calculation_version     TEXT NOT NULL,
    PRIMARY KEY (instrument_id, timeframe, anchor_mode, ts_utc, source_id, calculation_version)
);
-- SELECT create_hypertable('cvd_series', 'ts_utc');

CREATE TABLE volume_profiles (
    profile_id              UUID NOT NULL,
    instrument_id           UUID NOT NULL REFERENCES instruments(instrument_id),
    source_id               UUID NOT NULL REFERENCES data_sources(source_id),
    profile_type            TEXT NOT NULL,         -- 'SESSION', 'DEVELOPING', 'FIXED_RANGE', 'COMPOSITE', 'WEEKLY', 'MONTHLY'
    ts_start_utc            TIMESTAMPTZ NOT NULL,
    ts_end_utc              TIMESTAMPTZ NOT NULL,
    profile_fidelity        TEXT NOT NULL CHECK (profile_fidelity IN ('EXACT_TICK', 'INFERRED_COARSE')),
    value_area_pct          NUMERIC(5, 2) NOT NULL DEFAULT 70.00,
    poc_price               NUMERIC(18, 6) NOT NULL,
    vah_price               NUMERIC(18, 6) NOT NULL,
    val_price               NUMERIC(18, 6) NOT NULL,
    calculation_version     TEXT NOT NULL,
    buckets_json            JSONB NOT NULL,
    PRIMARY KEY (profile_id, ts_start_utc)
);
-- SELECT create_hypertable('volume_profiles', 'ts_start_utc');

CREATE TABLE order_flow_features (
    ts_utc                  TIMESTAMPTZ NOT NULL,
    instrument_id           UUID NOT NULL REFERENCES instruments(instrument_id),
    source_id               UUID NOT NULL REFERENCES data_sources(source_id),
    feature_name            TEXT NOT NULL,
    feature_value           DOUBLE PRECISION NOT NULL,
    confidence              NUMERIC(5, 4),
    data_quality_status     TEXT NOT NULL,
    calculation_version     TEXT NOT NULL,
    PRIMARY KEY (instrument_id, feature_name, ts_utc, source_id, calculation_version)
);
-- SELECT create_hypertable('order_flow_features', 'ts_utc');

CREATE TABLE order_flow_events (
    event_id                UUID NOT NULL,
    instrument_id           UUID NOT NULL REFERENCES instruments(instrument_id),
    source_id               UUID NOT NULL REFERENCES data_sources(source_id),
    event_type              TEXT NOT NULL,         -- 'ABSORPTION_BUY', 'ABSORPTION_SELL', 'EXHAUSTION', 'LARGE_TRADE', 'SWEEP'
    detection_ts_utc        TIMESTAMPTZ NOT NULL,
    price_low               NUMERIC(18, 6) NOT NULL,
    price_high              NUMERIC(18, 6) NOT NULL,
    capability_tier         TEXT NOT NULL CHECK (capability_tier IN ('L1', 'L2', 'L3')),
    confidence              NUMERIC(5, 4) NOT NULL,
    evidence_json           JSONB NOT NULL,
    invalidation_ts_utc     TIMESTAMPTZ,
    calculation_version     TEXT NOT NULL,
    PRIMARY KEY (event_id, detection_ts_utc)
);
-- SELECT create_hypertable('order_flow_events', 'detection_ts_utc');

CREATE TABLE order_flow_event_outcomes (
    outcome_id              UUID PRIMARY KEY,
    event_id                UUID NOT NULL,
    event_detection_ts_utc  TIMESTAMPTZ NOT NULL,
    horizon                 TEXT NOT NULL,         -- e.g. '5m', '15m', '60m', 'SESSION_END'
    forward_return          DOUBLE PRECISION,
    mfe                     DOUBLE PRECISION,
    mae                     DOUBLE PRECISION,
    time_to_target_sec      INTEGER,
    time_to_invalidation_sec INTEGER,
    outcome_label           TEXT NOT NULL,
    evaluation_version      TEXT NOT NULL
);
```

### 2.4 Strategy, ML, Research Experiments, Virtual Ledger & Audit Tables

```sql
CREATE TABLE strategy_definitions (
    strategy_id         UUID PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,
    description         TEXT NOT NULL,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE strategy_versions (
    version_id          UUID PRIMARY KEY,
    strategy_id         UUID NOT NULL REFERENCES strategy_definitions(strategy_id),
    version_tag         TEXT NOT NULL,
    parameters_schema   JSONB NOT NULL,
    code_commit_sha     TEXT NOT NULL,
    UNIQUE (strategy_id, version_tag)
);

CREATE TABLE research_signals (
    signal_id           UUID PRIMARY KEY,
    strategy_version_id UUID NOT NULL REFERENCES strategy_versions(version_id),
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    signal_ts_utc       TIMESTAMPTZ NOT NULL,
    direction           TEXT NOT NULL CHECK (direction IN ('LONG', 'SHORT', 'NEUTRAL')),
    lifecycle_state     TEXT NOT NULL,             -- 'DETECTED'..'EXITED' or 'REJECTED'
    rejection_reason    TEXT,
    evidence_json       JSONB NOT NULL DEFAULT '{}'::JSONB
);

CREATE TABLE ml_datasets (
    dataset_id          UUID PRIMARY KEY,
    name                TEXT NOT NULL,
    manifest_json       JSONB NOT NULL,
    checksum_sha256     TEXT NOT NULL,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE ml_models (
    model_id            UUID PRIMARY KEY,
    dataset_id          UUID NOT NULL REFERENCES ml_datasets(dataset_id),
    model_family        TEXT NOT NULL,             -- 'SKLEARN', 'XGBOOST', 'LIGHTGBM'
    hyperparams_json    JSONB NOT NULL,
    metrics_json        JSONB NOT NULL,
    artifact_uri        TEXT NOT NULL,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE research_experiments (
    experiment_id       UUID PRIMARY KEY,
    name                TEXT NOT NULL,
    hypothesis          TEXT NOT NULL,
    orchestrator_type   TEXT NOT NULL CHECK (orchestrator_type IN ('HUMAN', 'AGENT_ASSISTED')),
    code_commit_sha     TEXT NOT NULL,
    dataset_manifest    JSONB NOT NULL,
    parameters_json     JSONB NOT NULL,
    validation_status   TEXT NOT NULL CHECK (validation_status IN ('PENDING', 'PASSED', 'REJECTED')),
    validation_report   JSONB NOT NULL,
    metrics_json        JSONB,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE virtual_portfolios (
    portfolio_id        UUID PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,
    base_currency       TEXT NOT NULL DEFAULT 'INR',
    initial_capital     NUMERIC(18, 2) NOT NULL CHECK (initial_capital > 0),
    execution_mode      TEXT NOT NULL DEFAULT 'VIRTUAL_ONLY' CHECK (execution_mode = 'VIRTUAL_ONLY'),
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE virtual_orders (
    order_id            UUID PRIMARY KEY,
    portfolio_id        UUID NOT NULL REFERENCES virtual_portfolios(portfolio_id),
    experiment_id       UUID REFERENCES research_experiments(experiment_id),
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    side                TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    qty                 INTEGER NOT NULL CHECK (qty > 0),
    order_type          TEXT NOT NULL CHECK (order_type IN ('MARKET_SIM', 'LIMIT_SIM')),
    limit_price         NUMERIC(18, 6),
    submitted_ts_utc    TIMESTAMPTZ NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('SIM_FILLED', 'SIM_PARTIAL', 'SIM_CANCELLED', 'SIM_REJECTED'))
);

CREATE TABLE virtual_fills (
    fill_id             UUID PRIMARY KEY,
    order_id            UUID NOT NULL REFERENCES virtual_orders(order_id),
    portfolio_id        UUID NOT NULL REFERENCES virtual_portfolios(portfolio_id),
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    fill_ts_utc         TIMESTAMPTZ NOT NULL,
    fill_price          NUMERIC(18, 6) NOT NULL,
    fill_qty            INTEGER NOT NULL CHECK (fill_qty > 0),
    slippage_cost       NUMERIC(18, 4) NOT NULL DEFAULT 0,
    statutory_fees      NUMERIC(18, 4) NOT NULL DEFAULT 0,
    simulation_model    TEXT NOT NULL
);

CREATE TABLE virtual_positions (
    portfolio_id        UUID NOT NULL REFERENCES virtual_portfolios(portfolio_id),
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    net_qty             INTEGER NOT NULL,
    avg_entry_price     NUMERIC(18, 6) NOT NULL,
    realized_pnl        NUMERIC(18, 4) NOT NULL DEFAULT 0,
    unrealized_pnl      NUMERIC(18, 4) NOT NULL DEFAULT 0,
    updated_ts_utc      TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (portfolio_id, instrument_id)
);

CREATE TABLE risk_events (
    risk_event_id       UUID PRIMARY KEY,
    portfolio_id        UUID REFERENCES virtual_portfolios(portfolio_id),
    event_ts_utc        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    rule_name           TEXT NOT NULL,             -- 'MAX_DRAWDOWN', 'DAILY_LOSS_LIMIT', 'STALE_DATA_BLOCK', 'LOT_SIZE_CHECK'
    action_taken        TEXT NOT NULL,             -- 'BLOCKED_ENTRY', 'KILL_SWITCH_TRIGGERED', 'WARN'
    details_json        JSONB NOT NULL
);

CREATE TABLE system_events (
    event_id            UUID PRIMARY KEY,
    event_ts_utc        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    category            TEXT NOT NULL,             -- 'RISK_GATE', 'KILL_SWITCH', 'CAPABILITY_REJECT', 'AUDIT'
    severity            TEXT NOT NULL,
    payload_json        JSONB NOT NULL
);
```

### 2.x Sprint 3B Additions (Alembic `20261215_0012`)

```sql
-- Point-in-time published discount-rate benchmarks (ADR-006). No hard-coded fallback rates.
CREATE TABLE macro_rates (
    id                  SERIAL PRIMARY KEY,
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    benchmark_id        TEXT NOT NULL CHECK (benchmark_id IN ('RBI_TBILL_91D', 'FBIL_ON_MIBOR')),
    raw_yield_pct       NUMERIC(12,6) NOT NULL CHECK (raw_yield_pct > -5 AND raw_yield_pct < 50),
    rate_cc             NUMERIC(18,12) NOT NULL,   -- (365/d) * ln(1 + y*d/365)
    tenor_days          INTEGER NOT NULL CHECK (tenor_days > 0),
    observation_date    DATE NOT NULL,
    effective_date      DATE NOT NULL CHECK (effective_date >= observation_date),
    publication_ts_utc  TIMESTAMPTZ NOT NULL,      -- selection requires publication_ts_utc <= pricing_ts_utc
    methodology_version TEXT NOT NULL,             -- FBIL_MIBOR_PRE_20250804_1H | FBIL_MIBOR_20250804_3H | ...
    is_fallback_repeat  BOOLEAN NOT NULL DEFAULT FALSE,
    source_reference    TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK (verification_status IN ('VERIFIED','UNVERIFIED')),
    ingested_at_utc     TIMESTAMPTZ NOT NULL,
    CONSTRAINT ck_macro_rates_verified_ref CHECK (verification_status != 'VERIFIED' OR (
        source_reference IS NOT NULL AND LENGTH(TRIM(source_reference)) > 0
        AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN','N/A','NONE'))),
    UNIQUE (benchmark_id, observation_date, methodology_version)
);
CREATE INDEX ix_macro_rates_benchmark_publication ON macro_rates (benchmark_id, publication_ts_utc);

-- Deterministic replay/audit cache for expensive quant runs (no Redis, ADR-005).
CREATE TABLE quant_calculation_runs (
    run_id              UUID PRIMARY KEY,
    calculation_kind    TEXT NOT NULL CHECK (LENGTH(TRIM(calculation_kind)) > 0),
    calculation_version TEXT NOT NULL CHECK (LENGTH(TRIM(calculation_version)) > 0),
    inputs_sha256       TEXT NOT NULL CHECK (LENGTH(inputs_sha256) = 64),
    seed                BIGINT,
    status              TEXT NOT NULL,
    result_summary      JSONB NOT NULL,
    created_at_utc      TIMESTAMPTZ NOT NULL,
    UNIQUE (calculation_kind, calculation_version, inputs_sha256)
);
```

---

## 3. Parquet + DuckDB Analytical Archive Schemas

**Partitioning Layout:**  
`data/parquet/{dataset_type}/venue={venue}/symbol={base_symbol}/year={YYYY}/month={MM}/day={DD}/{batch_id}.parquet`

1. **`tick_trades` (`L1`+):** `ts_exchange_ns` (`int64`), `ts_receipt_ns` (`int64`), `exchange_seq_id` (`int64`, nullable), `trade_id` (`string`, nullable), `canonical_symbol` (`string`), `price` (`float64`), `qty` (`int64`), `aggressor_side` (`int8`: `1` = BUY, `-1` = SELL, `0` = **`UNKNOWN`**), `aggressor_is_inferred` (`bool`), `classification_method` (`string`), `confidence` (`float32`), `reference_bid` (`float64`), `reference_ask` (`float64`), `source_id` (`string`), `raw_source_ref` (`string`), `is_synthetic` (`bool`), `quality_flags` (`uint32`).
2. **`bbo_quotes` (`L1` BBO-only / `L1`+):** `ts_exchange_ns` (`int64`), `ts_receipt_ns` (`int64`), `exchange_seq_id` (`int64`, nullable), `canonical_symbol` (`string`), `bid_price` (`float64`), `bid_qty` (`int64`), `ask_price` (`float64`), `ask_qty` (`int64`), `source_id` (`string`), `raw_source_ref` (`string`), `is_synthetic` (`bool`), `quality_flags` (`uint32`).
3. **`l2_orderbook_snapshots` (`L2`+):** `ts_exchange_ns` (`int64`), `ts_receipt_ns` (`int64`), `canonical_symbol` (`string`), `snapshot_type` (`string`), `depth_levels` (`int16`), `snapshot_cadence_ms` (`int32`), `bid_prices` (`list<float64>`), `bid_qtys` (`list<int64>`), `ask_prices` (`list<float64>`), `ask_qtys` (`list<int64>`), `checksum` (`string`, nullable), `source_id` (`string`), `raw_source_ref` (`string`), `is_synthetic` (`bool`), `quality_flags` (`uint32`).
4. **`l3_orderbook_events` (`L3` only):** `ts_exchange_ns` (`int64`), `ts_receipt_ns` (`int64`), `sequence_number` (`int64`), `canonical_symbol` (`string`), `event_type` (`string`: `NEW`/`MODIFY`/`CANCEL`/`TRADE`), `side` (`int8`), `price` (`float64`), `qty` (`int64`), `order_id` (`string`), `source_id` (`string`), `raw_source_ref` (`string`), `is_synthetic` (`bool`), `quality_flags` (`uint32`).
5. **`option_chain_snapshots` / `option_chain_subminute` (`OPTION_CHAIN_SNAP`):** Same canonical fields (`cadence_sec = 60` baseline, `300`, or `< 60` sub-minute; `RAW_SNAPSHOT_ONLY` when uncomputed Greeks are absent), stored in columnar Parquet alongside PostgreSQL routing.
