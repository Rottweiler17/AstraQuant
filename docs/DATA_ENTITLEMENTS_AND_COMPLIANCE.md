# AstraQuant — Data Entitlements & Compliance Policy

**Status:** Draft (Consolidated Sprint 0 — Awaiting Architect Sign-Off)  
**Scope:** Vendor-Independent Entitlement Enforcement, Provider Verification Rules, Broker API Limitations, and Regulatory Hygiene

---

## 1. Purpose & Vendor-Independence Rule

AstraQuant does **not** commit to any specific market-data vendor or retail broker API prior to verifying:
1. **Actual data capabilities** (`OHLCV`, `L1`, `L2`, or `L3`—strictly distinguishing `L2` depth snapshots from `L3` order-by-order events).
2. **Historical coverage depth** (candles vs. ticks vs. depth vs. expired options contracts).
3. **API rate limits, WebSocket throttling, and sequence guarantees.**
4. **Contractual licensing, storage retention, simulation, and display/redistribution permissions.**

Before implementing any live or historical order-flow ingestion adapter, engineers must explicitly document and distinguish:
- **Trades vs. Quotes**
- **Observed Trade Aggressor Side vs. Inferred Aggressor Side**
- **L2 Depth Snapshots vs. L3 Order-Book Events**
- **Historical Candles vs. Historical Trades**
- **Historical Trades vs. Historical Order Events**
- **Current Verified Data Entitlement vs. Assumed Entitlement**

---

## 2. Market-Data Provider Landscape & Technical Reality

### 2.1 Official Exchange Historical Data (e.g., NSE Data & Analytics / DotEx)
- **Potential Capabilities:** Tick-by-Tick (`L3` MBO) order and trade dumps with sequence numbers and high-resolution timestamps, plus official EOD Bhavcopy, contract master, and circular history.
- **Compliance Constraints:** Commercial licensing costs, strict non-redistribution clauses, and local security/retention obligations.

### 2.2 Authorized Commercial Data Vendors
- **Potential Capabilities:** Depending on verified license tier, may supply historical `OHLCV`, `1m`/`5m`/sub-minute option chain snapshots, `L1` trades, or `L2` snapshots.
- **Mandatory Pre-Ingestion Verification Checklist:**
  - Are trades true individual fills or sampled snapshots?
  - Is aggressor side natively emitted or must it be inferred (retaining `UNKNOWN` where ambiguous)?
  - If depth is provided, is it `L2` snapshots ($k$ levels at interval $\Delta t$) or true sequenced `L3` order events?
  - Does the license permit historical archival, backtesting, and virtual simulation?

### 2.3 Retail Broker APIs (General Industry Reality)
Before considering any retail broker API purely as a read-only research feed, verify and enforce these baseline realities:
1. **No Complete Historical Tick Trades:** Retail broker REST APIs typically supply historical `OHLCV` candles—not historical individual trade prints or exchange sequence IDs.
2. **No Historical `L2`/`L3` Order Books:** Retail broker APIs generally do not provide historical order-book depth replays or order-by-order event streams.
3. **Throttled Live WebSockets:** Live WebSocket streams commonly coalesce updates into periodic snapshots (e.g., top 5 or 20 depth levels) rather than lossless `L3` event feeds; inter-snapshot cancellations and queue position changes are unobserved.
4. **Terms-of-Service & Redistribution Limits:** Many retail broker agreements prohibit commercial redistribution, multi-user re-broadcasting, or scraping. **Broker order-placement/execution permissions are strictly excluded** across all AstraQuant environments.

---

## 3. Runtime Entitlement & Capability Enforcement

Every dataset is governed by `data_capability_profiles` and `provider_entitlements`:
- **Capability Enforcement:** Analytical endpoints validate `capability_tier` (`OHLCV`, `L1`, `L2`, `L3`) and fail closed (`CapabilityError` / HTTP `422`) when unsupported operations (e.g., `L3` queue reconstruction on `L2` snapshots, or `L2` heatmap on `OHLCV`) are requested.
- **Entitlement Enforcement:**
  - `permitted_storage`, `permitted_display`, `permitted_simulation`, and `redistribution_allowed` are checked before enabling storage archival, UI rendering, or virtual trading against a source.
  - **Virtual-Trading Gate:** Virtual trading must **not** be enabled with any provider's data until its license and intended-use terms have been checked and `approval_status = 'APPROVED'`.
- **Prohibited Actions:** Zero terminal scraping (Playwright/Selenium), zero bypassing vendor authentication/rate limits, and zero unauthorized storage or redistribution beyond agreement scope.
