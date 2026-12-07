# AstraQuant — Data Entitlements & Compliance Policy

**Status:** Draft (Sprint 0 — Awaiting Review & Approval)  
**Scope:** Market-Data Permissions, Licensing Boundaries, Broker API Limitations, and Regulatory Hygiene

---

## 1. Purpose

Quantitative and order-flow research platforms frequently fail or incur compliance risk when teams assume that retail broker APIs provide institutional-grade historical data or unrestricted redistribution rights. This document defines what different data tiers legally and technically supply, what they **cannot** supply, and how AstraQuant enforces those boundaries in code.

---

## 2. Market-Data Provider Landscape (NSE India & Global)

### 2.1 Official Exchange Historical Data (NSE Data & Analytics / DotEx)
- **Capabilities:**
  - Tick-by-Tick (TBT) / Order & Trade dumps (`L3_MBO`) contain individual order additions, modifications, cancellations, and trades with exchange sequence numbers and high-resolution timestamps.
  - Official EOD Bhavcopy, contract master, lot-size circulars, and historical 1-minute/snapshot products.
- **Constraints & Compliance:**
  - Subject to formal licensing agreements, high commercial cost (especially multi-year NFO TBT archives), and **strict non-redistribution** clauses unless specifically licensed for display/distribution.
  - Requires secure local storage and access controls ensuring raw vendor files are never exposed publicly.

### 2.2 Authorized Commercial Data Vendors (India & Global)
- **Capabilities:** Depending on contract tier, vendors (e.g., authorized NSE data redistributors for India; Databento/Polygon/exchange feeds for future global markets) may offer historical `1m` OHLCV, `1s` snapshots, option chain snapshots, or L1/L2 tick archives.
- **Verification Required Before Ingestion:**
  - Does the vendor supply **true individual trades**, or **1-second/snapshot sampled last-traded prices**?
  - Does the vendor supply **exchange-tagged aggressor side**, or must aggressor side be inferred?
  - How many **L2 depth levels** are preserved historically (0, 5, 20), and at what **snapshot interval**?
  - What are the exact **retention** and **redistribution** terms?

### 2.3 Retail Broker APIs (e.g., Zerodha Kite Connect, Upstox, Dhan, Fyers, ICICI Breeze, etc.)
- **Explicit Technical Limitations (Do NOT Assume Otherwise):**
  1. **No Complete Historical Tick-by-Tick Trades:** Retail broker REST APIs generally return historical **OHLCV candles** (e.g., `1m`, `5m`, `1d`)—not raw historical trade prints or exchange sequence IDs.
  2. **No Historical L2/L3 Order-Book Logs:** Retail broker APIs do not provide historical order-book depth replays.
  3. **Live WebSocket Throttling & Packet Drops:** Live broker WebSockets typically broadcast **throttled snapshots** (e.g., ~1 update/sec or coalesced ticks with top 5—sometimes 20—depth levels), not every exchange matching event. Inter-snapshot trades and spoofed/cancelled resting orders are unobserved.
  4. **No Native Aggressor Flag:** Most retail feeds omit trade aggressor direction; any delta computed from live ticks must be tagged `INFERRED`.
- **Regulatory & Terms-of-Service Boundaries:**
  - Many Indian retail broker APIs prohibit commercial redistribution of market data, multi-user SaaS re-broadcasting of broker feeds, or automated scraping of web terminals.
  - In accordance with AstraQuant's **research-first, virtual-only** architecture, **broker execution/order APIs are never integrated**. Even for read-only research feeds, any broker-derived data must be explicitly tagged with its `EntitlementProfile`, restricted to personal/authorized internal research, and capability-gated to `OHLCV_1M` or `L2_SNAPSHOT_THROTTLED`.

---

## 3. Entitlement Enforcement in AstraQuant

Every `data_source` registered in PostgreSQL carries mandatory metadata:

| Field | Purpose |
| :--- | :--- |
| `fidelity_tier` | `L3_MBO`, `L2_MBP`, `L1_TRADE`, `OHLCV_1S`, `OHLCV_1M`, `OHLCV_1D` |
| `aggressor_native` | `true` only if feed provides exchange-sourced trade initiator side |
| `depth_levels_max` | Maximum observed book levels (`0` if none) |
| `snapshot_cadence_ms` | Nominal depth sampling interval (`0` if event-driven TBT) |
| `redistribution_allowed` | `false` by default; blocks export/API sharing of raw licensed feeds |
| `retention_limit_days` | Enforces automated purge jobs if a vendor agreement caps local caching |
| `allowed_environments` | e.g., `LOCAL_RESEARCH_ONLY` vs `MULTI_USER_INTERNAL` |

### Hard Runtime Guards
1. **No Silent Feature Fabrication:** If `depth_levels_max == 0`, API endpoints for Liquidity Heatmap and L2 Order-Book Analytics return HTTP `422 Unprocessable Entity` with reason `CAPABILITY_NOT_SUPPORTED_BY_DATA_SOURCE`.
2. **Export & UI Watermarking:** Data derived from non-redistributable sources cannot be exported via bulk public download endpoints.
3. **No Unauthorized Scraping:** AstraQuant strictly forbids Playwright/Selenium terminal scraping, undocumented internal broker web-API reverse engineering, or bypassing vendor rate limits/auth controls.
4. **Virtual-Only Compliance:** Zero SEBI algorithmic-execution approval is needed while AstraQuant remains strictly analytical and virtual-only—provided it **never** places, routes, or modifies orders on any broker or exchange.
