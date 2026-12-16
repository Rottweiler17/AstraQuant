# AstraQuant: Sprint 4 Data Requirements

**Date:** 2026-12-16
**Status:** **PROPOSED, for owner approval.** Sprint 4 implementation is not authorized. Complements `DATA_REQUIREMENTS.md` (unchanged) for the order-flow scope.

## 1. Required data by feature
| Feature | Required | Optional | Without it |
|---|---|---|---|
| Footprint, imbalance, delta, CVD | Every trade print: time, price, quantity, instrument; an aggressor source | Trade number | `UNAVAILABLE` |
| Order-match classification | Order log (entry, modify, cancel with order number and time) + trades with buy/sell order numbers | Stop, spread, disclosed-quantity flags (full layout) | Falls back per spec §3.1 precedence |
| Quote rule | Point-in-time BBO | | Tick rule |
| Exact volume profile | Every trade print | | Coarse profile from OHLCV |
| Coarse volume profile | OHLCV bars with volume | | `UNAVAILABLE` |
| All | Tick size, lot size (effective-dated), exchange sessions, contract master | | `UNAVAILABLE` |

## 2. Reference data (already modelled in Sprint 3A)
- `tick_size_history`: venue, symbol, contract type, effective dates, underlying-level tiers. **Must be populated for every date in a requested window**; verified against NSE circulars (`source_circular_ref`).
- `lot_size_history`: effective-dated lot sizes per underlying.
- `exchange_sessions`: pre-open start, regular start and end, per date. Special sessions (for example Muhurat trading) and holidays must be present; a missing date gives `NO_SESSION`.
- Contract master: expiry, strike, option type for each instrument.

**Gap G-REF-1:** the population process and its verification for these tables over a historical range is not specified. A reference-data loading procedure is needed before slice 4.5 (synthetic tests in 4.1–4.4 use fixture rows).

## 3. Quality requirements
| Check | Rule |
|---|---|
| File integrity | MD5 and size match the trigger file; else day `SEQUENCE_UNCERTAIN` |
| Referential | Every trade's buy and sell order numbers exist in the order log with entry before the trade; misses counted per day; above 0.1% (proposal) → day `DEGRADED` |
| Monotonic time | Within a stream, times non-decreasing; violations flagged |
| Price grid | Off-tick prints flagged `OFF_TICK` |
| Quantity | Positive integer lots; conversion with lot size as of the date |
| Duplicates | Same trade number (full) or identical record twice → flagged and de-duplicated with a count |
| Coverage | Expected streams per day present; else `DEGRADED` |

## 4. Time conversion (NSE files)
UTC time $= 1980\text{-}01\text{-}01\,00{:}00{:}00 + \text{jiffies} / 65536$ s. **UNVERIFIED:** whether the 1980 epoch is UTC or IST-based. The spec's worked example converts to GMT and then IST, which suggests UTC, but this must be confirmed on a sample file by checking that regular-market trades fall inside 09:15–15:30 IST. Integer arithmetic: microseconds $= \lfloor \text{jiffies} \times 10^6 / 65536 \rfloor$, keeping the raw jiffies value for ordering ties.

## 5. Volumes and storage estimates
**UNVERIFIED:** daily FAO file sizes and record counts are not stated in the documents read. To be measured on a sample before storage planning. Storage uses the existing Parquet layout with manifests and checksums; no new database tables (D-S4).

## 6. Synthetic fixtures (slices 4.1–4.4)
- Extend the existing `SyntheticMarketDataAdapter` fixtures (in test code only) with: an order log consistent with trades; modifications that do and do not reset priority; pre-open trades; stop and spread orders; ties; missing orders; off-tick prints; a tick-size tier change; a session with a special timetable; a sequence-gap day.
- Every fixture is labelled `is_synthetic = true`; no real or realistic-looking proprietary data is committed.

## 7. Licensing controls before any real data
From D-S1 and `DATA_ENTITLEMENTS_AND_COMPLIANCE.md`: a `ProviderEntitlement` row with verified storage, display and derived-analytics permissions; a usage log; real data excluded from git, zips and any review package; no redistribution.

## 8. Open items
| ID | Item |
|---|---|
| DR-1 | Jiffies epoch timezone (UNVERIFIED) |
| DR-2 | Daily volumes and file sizes (UNVERIFIED) |
| DR-3 | Reference-data population and verification procedure (G-REF-1) |
| DR-4 | Thresholds for referential misses and coverage (proposals above) |
