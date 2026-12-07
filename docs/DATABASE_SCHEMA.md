# AstraQuant — Database & Storage Schema

**Status:** Draft (Sprint 0 — Awaiting Review & Approval)  
**Storage Engines:** PostgreSQL + TimescaleDB (Relational, Metadata, Aggregated Series, Virtual Ledger) & Apache Parquet + DuckDB (High-Density Tick, L2 Depth, Historical Option Chains)  
**Migrations:** Alembic (for all PostgreSQL/TimescaleDB DDL)

---

## 1. Hybrid Storage Architecture Rationale

| Workload | Engine | Rationale |
| :--- | :--- | :--- |
| Instrument Master, Calendars, Entitlements, Provenance | **PostgreSQL** | ACID integrity, foreign keys, complex joins, auditability |
| Canonical OHLCV (`1s`/`1m`/`1d`), Footprint Bars, Option Chain Summaries | **TimescaleDB** | Time-partitioned hypertables, native compression, fast range queries for UI |
| High-Frequency Trades, L1 Quotes, L2 Order-Book Snapshots, Full Tick Option Chains | **Parquet + DuckDB** | 10x+ columnar compression on disk, zero-copy Polars/PyArrow reads, vectorized analytical scans without bloating PostgreSQL |
| Virtual Portfolios, Orders, Fills, Experiment Metadata | **PostgreSQL** | Transactional consistency, deterministic reproducibility tracking |

---

## 2. PostgreSQL / TimescaleDB Relational & Hypertable Schema

### 2.1 Reference & Instrument Master

```sql
CREATE TABLE instruments (
    instrument_id       UUID PRIMARY KEY,
    canonical_symbol    TEXT NOT NULL UNIQUE,      -- e.g. 'NSE:FUTIDX:NIFTY:2026-12-31'
    venue               TEXT NOT NULL,             -- 'NSE', 'BSE', future: 'NASDAQ', 'BINANCE'
    asset_class         TEXT NOT NULL,             -- 'INDEX', 'FUTURES', 'OPTIONS', 'EQUITY', 'FX', 'CRYPTO'
    base_symbol         TEXT NOT NULL,             -- 'NIFTY', 'BANKNIFTY'
    quote_currency      TEXT NOT NULL DEFAULT 'INR',
    tick_size           NUMERIC(18, 8) NOT NULL,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
    is_expired          BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE lot_size_history (
    id                  BIGSERIAL PRIMARY KEY,
    venue               TEXT NOT NULL,
    base_symbol         TEXT NOT NULL,
    effective_from      DATE NOT NULL,
    effective_to        DATE,                      -- NULL if current
    lot_size            INTEGER NOT NULL CHECK (lot_size > 0),
    source_circular_ref TEXT,
    UNIQUE (venue, base_symbol, effective_from)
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

### 2.2 Data Provenance, Entitlements & Ingestion Audit

```sql
CREATE TABLE data_sources (
    source_id               UUID PRIMARY KEY,
    provider_name           TEXT NOT NULL,         -- e.g. 'NSE_DOTEX_TBT', 'VENDOR_X', 'SYNTHETIC_FIXTURE'
    fidelity_tier           TEXT NOT NULL CHECK (fidelity_tier IN ('L3_MBO', 'L2_MBP', 'L1_TRADE', 'OHLCV_1S', 'OHLCV_1M', 'OHLCV_1D')),
    aggressor_native        BOOLEAN NOT NULL,      -- TRUE only if feed explicitly supplies aggressor side
    depth_levels_max        INTEGER NOT NULL DEFAULT 0,
    redistribution_allowed  BOOLEAN NOT NULL DEFAULT FALSE,
    retention_limit_days    INTEGER,               -- NULL if perpetual licensed archive
    license_notes           TEXT NOT NULL
);

CREATE TABLE ingestion_batches (
    batch_id            UUID PRIMARY KEY,
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    storage_backend     TEXT NOT NULL CHECK (storage_backend IN ('TIMESCALEDB', 'PARQUET')),
    storage_uri         TEXT NOT NULL,             -- Table name or Parquet partition root
    data_start_utc      TIMESTAMPTZ NOT NULL,
    data_end_utc        TIMESTAMPTZ NOT NULL,
    row_count           BIGINT NOT NULL,
    checksum_sha256     TEXT NOT NULL,
    quality_summary     JSONB NOT NULL DEFAULT '{}'::JSONB,
    ingested_at_utc     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 2.3 Time-Series Hypertables (TimescaleDB)

```sql
CREATE TABLE ohlcv_bars (
    ts_utc              TIMESTAMPTZ NOT NULL,
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    timeframe           TEXT NOT NULL,             -- '1s', '1m', '5m', '15m', '1d'
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    open                NUMERIC(18, 6) NOT NULL,
    high                NUMERIC(18, 6) NOT NULL,
    low                 NUMERIC(18, 6) NOT NULL,
    close               NUMERIC(18, 6) NOT NULL,
    volume              BIGINT NOT NULL CHECK (volume >= 0),
    open_interest       BIGINT,
    vwap                NUMERIC(18, 6),
    quality_flags       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (instrument_id, timeframe, ts_utc, source_id)
);
-- SELECT create_hypertable('ohlcv_bars', 'ts_utc');

CREATE TABLE footprint_bars (
    ts_utc              TIMESTAMPTZ NOT NULL,
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    timeframe           TEXT NOT NULL,
    price_step          NUMERIC(18, 6) NOT NULL,
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
    aggressor_inferred  BOOLEAN NOT NULL,
    inference_method    TEXT,                      -- 'OBSERVED', 'QUOTE_RULE', 'LEE_READY', 'TICK_RULE'
    bar_delta           BIGINT NOT NULL,
    total_volume        BIGINT NOT NULL,
    poc_price           NUMERIC(18, 6) NOT NULL,
    levels_json         JSONB NOT NULL,            -- [{px, bid_vol, ask_vol, imb_flag}]
    PRIMARY KEY (instrument_id, timeframe, price_step, ts_utc, source_id)
);
-- SELECT create_hypertable('footprint_bars', 'ts_utc');

CREATE TABLE option_chain_snapshots (
    ts_utc              TIMESTAMPTZ NOT NULL,
    instrument_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    underlying_id       UUID NOT NULL REFERENCES instruments(instrument_id),
    source_id           UUID NOT NULL REFERENCES data_sources(source_id),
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
    greeks_inferred     BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (instrument_id, ts_utc, source_id)
);
-- SELECT create_hypertable('option_chain_snapshots', 'ts_utc');
```

### 2.4 Research Experiments & Deterministic Validation

```sql
CREATE TABLE research_experiments (
    experiment_id       UUID PRIMARY KEY,
    name                TEXT NOT NULL,
    hypothesis          TEXT NOT NULL,
    orchestrator_type   TEXT NOT NULL CHECK (orchestrator_type IN ('HUMAN', 'AGENT_ASSISTED')),
    code_commit_sha     TEXT NOT NULL,
    dataset_manifest    JSONB NOT NULL,            -- source_ids, checksums, date ranges, fidelity tiers
    parameters_json     JSONB NOT NULL,
    validation_status   TEXT NOT NULL CHECK (validation_status IN ('PENDING', 'PASSED', 'REJECTED')),
    validation_report   JSONB NOT NULL,            -- leakage checks, capability checks, FDR/DSR
    metrics_json        JSONB,
    created_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 2.5 Virtual Portfolio Ledger (Isolated — Non-Executable)

```sql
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
    simulation_model    TEXT NOT NULL              -- e.g. 'BBO_CROSS_INDIA_FO_V1'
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
```

---

## 3. Parquet + DuckDB Analytical Archive Schemas

**Partitioning Layout:**  
`data/parquet/{dataset_type}/venue={venue}/symbol={base_symbol}/year={YYYY}/month={MM}/day={DD}/part-*.parquet`

### 3.1 `tick_trades` Parquet Schema
- `ts_exchange_ns` (`int64`, UTC epoch nanoseconds)
- `ts_receipt_ns` (`int64`, nullable)
- `exchange_seq_id` (`int64`, nullable)
- `canonical_symbol` (`string`)
- `price` (`float64` / `decimal128(18,6)`)
- `qty` (`int64`)
- `aggressor_side` (`int8`: `1` = buyer-initiated, `-1` = seller-initiated, `0` = unknown)
- `aggressor_is_inferred` (`bool`)
- `inference_method` (`string`)
- `source_id` (`string`)
- `quality_flags` (`uint32`)

### 3.2 `l2_orderbook_snapshots` Parquet Schema
- `ts_exchange_ns` (`int64`)
- `canonical_symbol` (`string`)
- `depth_levels` (`int16`: e.g., `5` or `20`)
- `snapshot_cadence_ms` (`int32`, nominal interval)
- `bid_prices` (`list<float64>`)
- `bid_qtys` (`list<int64>`)
- `ask_prices` (`list<float64>`)
- `ask_qtys` (`list<int64>`)
- `total_bid_qty` (`int64`, optional exchange-reported total book depth)
- `total_ask_qty` (`int64`, optional exchange-reported total book depth)
- `source_id` (`string`)
- `quality_flags` (`uint32`)
