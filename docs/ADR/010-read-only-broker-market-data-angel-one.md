# ADR-010: Read-only Broker Market Data from Angel One SmartAPI (OHLCV tier)

- **Status:** Accepted by the owner on 2026-12-18 (DEC-2026-12-18-ADR10). The owner chose Angel One as a free, data-only source the same day. Principal Architect review round 1 (ADR10-01..11) is incorporated. Phase 1 implementation notes are at the end.
- **Date:** 2026-12-18
- **Deciders:** Project owner, on the recommendation of the Principal Architect role
- **Numbering:** ADR-009 stays reserved for NSE order/trade ingestion (D-S1 path A, Sprint 5 plan S5-F).
- **Relation to other ADRs:** clarifies ADR-003 for read-only broker data (ADR-003 is protected and is not edited); extends ADR-001 with a first real provider; leaves D-S1 unchanged for tick data.

---

## Context
No real market data exists in AstraQuant yet. Every-trade data is paid: NSE Historical Order & Trade Data for F&O costs INR 12.5 lakh a year, and NSE's research-data list (SEBI circular) puts tick-by-tick data in the chargeable group. The owner asked for a free source and chose Angel One SmartAPI over the Dhan Data API (INR 499 + GST a month), keeping Dhan as a possible later addition.

Checked on 2026-12-18 (sources at the end):
- SmartAPI is free, including historical candle data. Historical candles cover NSE equity and NFO futures; NFO options history is "being evaluated".
- SmartAPI apps have separate API types, including market-feed and historical-data types, distinct from the trading type (forum thread on generating those keys).
- `getCandleData` limits: 3 per second, 180 per minute, 5000 per hour. A moderator says one request returns up to 30 days of 1-minute or 100 days of 5-minute candles (**UNVERIFIED** until the first real responses).
- From 1 April 2026, SmartAPI **orders** are accepted only from a registered static IP.
- The live WebSocket feed gives snapshots (price, quote, best-5 depth; a 20-level depth feed was in beta), not every trade.
- Angel One's API terms for market-data use were not found in public pages.

## Decision (proposed)
1. **Scope:** phase 1 is historical NFO futures candles only, into canonical `OHLCVRecord`, capability tier `OHLCV`. The only order-flow result possible is the `INFERRED_COARSE` volume profile (1m–1h bars; daily bars may be stored but are not used by the profile). Footprint, delta and CVD stay `UNAVAILABLE` on this source. Tick data stays under D-S1 (NSE first).
2. **Execution isolation, in layers:**
   1. Key type: the owner creates a SmartAPI app of the **historical-data type** (and later, for phase 2, the market-feed type), never the trading type.
   2. No static IP is registered for these apps, so since April 2026 Angel One itself refuses orders from them.
   3. No SDK: the `smartapi` package stays forbidden (existing protected isolation test).
   4. Transport guard: the adapter has a single HTTP function that allows only a fixed host and exact method/path pairs (login, token refresh, instrument master, `getCandleData`) and refuses everything else before any network call; a test proves the refusal.
   5. Import boundary: a new test checks that nothing under `backend/app/api/`, `backend/app/services/` or any virtual-trading module imports the adapter; only the owner-run CLI does.
   6. A source scan test also fails on any order, position, holdings, funds or GTT endpoint name.
3. **Credentials (clarification of ADR-003):**
   - Only the API key and client code are stored, in the local git-ignored `.env`, as `ASTRAQUANT_ANGEL_API_KEY` and `ASTRAQUANT_ANGEL_CLIENT_CODE`.
   - They are loaded by a separate `AngelOneCredentials` settings class used only by the CLI, never by the global `Settings` that the API process loads.
   - The PIN and the 6-digit TOTP code are typed by the owner at each run (hidden input) and are never stored; the TOTP seed never enters AstraQuant.
   - Session, refresh and feed tokens live in memory only and are never written to disk.
   - Log redaction is extended to `jwtToken`, `refreshToken`, `feedToken`, `X-PrivateKey`, `totp`, `clientcode` and `password`, with a test that passes a fake login exchange through logging and exception output.
   - Nothing secret appears in code, tests, logs, error messages, reports or zips, and nothing is sent in chat.
4. **HTTP without new dependencies:** `httpx` is a dev-only dependency today, so the adapter uses the standard library (`urllib.request`). `pyproject.toml` and `uv.lock` stay unchanged in phase 1. Phase 2 (WebSocket) needs an explicit dependency and therefore a protected-file unlock.
5. **Entitlement gate (owner):**
   - The owner downloads the actual SmartAPI developer terms from the portal and records document, version and date as `agreement_reference`.
   - The `ProviderEntitlement` is created as `PENDING_REVIEW` with `permitted_use = PERSONAL_RESEARCH`, `permitted_storage = true`, `permitted_display = true`, `permitted_simulation = false`, `redistribution_allowed = false`.
   - Only after those terms confirm personal research, local storage and derived analytics does the owner set it to `APPROVED` and the capability profile to `VERIFIED`.
   - Until then every Angel One path answers `UNAVAILABLE` (`NOT_ENTITLED`), as today.
   - A decision-register entry (text drafted for the owner) names Angel One as the provider for the OHLCV tier and states that D-S1 still governs tick data.
6. **Registration CLI (no migration):** a new owner-run command registers the Angel One source (deterministic UUID), the pending entitlement, the capability profile, and each NFO futures contract (instrument, snapshot with the Angel One token and lot size, derivatives contract), then prints every record for the owner to confirm. The existing tables hold all of these fields; no schema change.
7. **Source declarations with evidence:** the coarse profile needs the quantity unit and the bar-label convention (spec §7.6). For this source they come from a checked-in declarations file that also stores the evidence (sample response hash, contract-specification source, date). Changes to the file need a market-data review and the Principal Architect. Until it is verified, results stay `UNAVAILABLE` (`QTY_UNIT_UNKNOWN`, `BAR_LABEL_UNKNOWN`). Wiring it in replaces `NoSourceDeclarations` in `api/v1/orderflow.py` (not protected).
8. **Storage and packaging:** real data and raw-response caches go only under `data/`. That folder is git-ignored and excluded from review zips by the existing forbidden-entry check in `scripts/make_architect_zip.ps1` / `for Zip.md`. Tests use **synthetic** fixtures shaped like Angel One responses, never recorded real data. Verify runs and tests never call Angel One; only the owner-run fetch command does.
9. **Rate limits:** a client-side limiter at most 2 requests per second and 150 per minute, with date ranges chunked to the documented maximum. Throttle retries back off only on the confirmed throttle error codes. There is no retry after a login error or any other 4xx response.

## Data-correctness checks (acceptance for phase 1)
- **Time:** candle timestamps arrive with a +05:30 offset. They are converted to UTC, and the label convention (bar start or end) is verified against session open and close before `ohlcv_label_is_start` is declared.
- **Volume unit:** NFO volume is checked as contracts versus lots against `lot_size_history` before the quantity unit is declared.
- **Contracts:** one instrument per futures contract, mapped from the instrument master by date. No continuous series is stitched together, and roll handling is left to the analysis layer.
- **Revisions:** a re-fetch never silently overwrites stored bars. Each batch carries a source reference and time, and differences are reported as quality events.
- **Gaps:** missing candles inside a session emit `data_quality_events` and degrade affected results (invariant 7).
- **Prices:** converted to exact minor units (DC-5); a price that is not a whole number of paise flags `PRICE_NOT_EXACT`.

## Consequences
- First real data in AstraQuant: real futures candles and a real, inferred, coarse volume profile. Footprint and CVD stay synthetic-only.
- **Owner actions:**
  - accept this ADR, including the ADR-003 clarification;
  - create a historical-data-type SmartAPI app, with no static IP;
  - read and record the SmartAPI terms;
  - approve the entitlement;
  - approve the provider register entry;
  - put the API key and client code in `.env`;
  - run the register and fetch commands, typing the PIN and TOTP at each run;
  - approve phase 2 separately.
- **Delegated under DEC-2026-12-17-DEL, with Principal Architect review:** adapter code, transport guard, tests, register CLI, synthetic fixtures, declarations evidence.

## Alternatives considered
- Dhan Data API (INR 499 + GST a month): 5 years of intraday history, expired options and option chain. Not chosen for now because of the cost; it can be added later behind the same port.
- NSE Historical Order & Trade Data: the only every-trade source found. INR 12.5 lakh a year.
- Scraping NSE or broker web pages: prohibited (`DATA_ENTITLEMENTS_AND_COMPLIANCE.md` §3).

## Phase 1 implementation notes (2026-12-18, review AO-01..AO-13)
These record where the phase 1 code is narrower or stricter than the text above. None widens the decision.
1. **Allowlist:** login, logout, `getCandleData` and the scrip master. Token refresh is left out (narrower). Logout is added so the owner's session ends after each run. The guard also requires the URL to equal `https://<host><path>` exactly and refuses redirects.
2. **Prices:** a price that is not a whole number of paise rejects the whole response instead of flagging `PRICE_NOT_EXACT` (stricter).
3. **Retries:** none at all, including on throttling (stricter).
4. **Per-request day limits:** 1m 30, 5m 100 (forum); 15m 200, 1h 400, 1d 2000 are **UNVERIFIED** until the first real responses.
5. **Gaps:** in-session gaps between bars of the same IST day are stored as `MISSING_BARS` quality events. Gaps at session open or close need an official NSE session calendar and are deferred to phase 1b; results stay `UNAVAILABLE` until then anyway (no session rows, no source declarations).
6. **Revisions:** stored bars are never overwritten (insert-or-ignore); each differing bar is stored as a `BAR_REVISED` quality event under the new batch.
7. **Entitlement gate:** `master` and `fetch` refuse to contact Angel One unless the entitlement is APPROVED, active on the date and still carries exactly the §5 permissions, and the profile is VERIFIED. `approve` stamps the approval time into `agreement_reference`.
8. **Scrip master:** `tick_size` is read as paise and lot and tick are stored `UNVERIFIED` until checked against NSE contract specifications.
9. **Request headers:** the client IP and MAC headers are placeholders; whether Angel One needs real values for historical-data apps is UNVERIFIED.

## Sources (read 2026-12-18)
- Angel One, Detailed introduction to SmartAPI: https://angelone.in/knowledge-center/smartapi/detailed-introduction-to-smartapi
- SmartAPI forum, rate limits: https://smartapi.angelone.in/smartapi/forum/post/16438
- SmartAPI forum, max days per request: https://smartapi.angelone.in/smartapi/forum/post/17309
- SmartAPI forum, market and historical API key types: https://smartapi.angelone.in/smartapi/forum/post/18979
- Angel One, SmartAPI access changes from 1 April 2026: https://www.angelone.in/news/market-updates/what-s-changing-in-angel-one-s-smartapi-access-from-april-1-2026
- Dhan API plans: https://dhan.co/support/platforms/dhanhq-api/what-are-the-available-api-subscription-plans-and-how-can-i-subscribe-to-them/
- NSE data list for research under the SEBI circular: https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Data%20list%20under%20NSE%20Data%20Sharing%20Policy%20for%20Research%20and%20Analysis_20250728.pdf
