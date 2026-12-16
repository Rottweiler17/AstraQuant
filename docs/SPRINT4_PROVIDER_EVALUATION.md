# AstraQuant: Sprint 4 Provider Evaluation (NSE Historical Order & Trade Data, FAO)

**Date:** 2026-12-16
**Status:** **Evaluation only (decision D-S1).** No purchase, account, adapter, download or ingestion has been made or is authorized. Every statement is marked **VERIFIED-DOC** (read in the public NSE document cited, on 2026-12-16) or **UNVERIFIED** (needs written confirmation from NSE Data & Analytics, or a licence review). Nothing here is legal advice; the licence terms must be reviewed by the owner (and a qualified adviser if needed).

## 1. Sources read
| Ref | Document | Notes |
|---|---|---|
| S1 | [NSE Historical Order & Trade Data specification v1.19](https://nsearchives.nseindia.com//web/mediaattachment/2026-09/NSE_Hist_Order_Trade_Data_1.19_20260902144045.pdf) (dated 03 Aug 2026 in the document) | Earlier versions 1.15–1.18 also published |
| S2 | [NSE Data Usage and Data Sharing Policy](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/NSE_Data_Sharing%26Usage_Policy.pdf) | The retrieved copy starts at page 3; its date and version were not visible |
| S3 | [NSE Market Data Pricing, domestic clients](https://nsearchives.nseindia.com//web/mediaattachment/2026-03/NSE_Pricing_file_-_Domestic_clients_20260309171343.pdf) (effective 1 April 2026) | |

The documents were read through an automated fetch-and-summarize tool. Field names, sizes and prices below must be re-checked against the PDFs before any adapter design is approved.

## 2. What the data contains (S1, VERIFIED-DOC)
- Two file types per trading day: **Orders** and **Trades**, split into numbered streams, fixed-length records, gzip compressed, each with a trigger file carrying an MD5 sum and byte size.
- **Trim** files (current day, available the next morning, provisionally from about 01:00 IST) and **full** files (trades after 30 calendar days, orders after 90 calendar days). Trim files for FAO were introduced on 18 May 2026.
- Delivery by SFTP, cloud (AWS S3, Mumbai region) or NSE's downloader client.
- **Order record:** record indicator (`PO` pre-open, `RM` regular market), segment, order number, transaction time, buy/sell indicator, activity type (1 entry, 3 cancel, 4 modify), symbol, instrument (FUTIDX, OPTIDX, FUTSTK, OPTSTK), expiry, strike, option type, quantity, price, spread/combination type. The full layout adds disclosed and original volume, limit and trigger price, market/stop/IOC flags, algo indicator and client-type flag.
- **Trade record:** record indicator, trade time, contract fields, trade price, trade quantity, **buy order number and sell order number**. The full layout adds a trade number and algo/client-type flags per side.
- **No aggressor flag. No sequence number.** Ordering relies on timestamps, order numbers and (full layout only) trade numbers.
- **Time:** "jiffies", 65 536 per second, counted from 1 January 1980 00:00. Resolution about 15.3 µs.
- **Prices in paise; quantities in lots** (lot size from the contract master).
- Closing-auction marker `CA` exists only for the Cash Market (v1.19), not FAO.

## 3. Fit against Sprint 4 needs

| Need | Fit | Notes |
|---|---|---|
| Individual trade prints (footprint, profile, delta) | **Yes** (VERIFIED-DOC) | Every trade, not sampled |
| Aggressor side | **Inferred only**, via `INFERRED_ORDER_MATCH` (D-S2) | Spec §3.2 |
| Pre-open separation | Yes, `PO` indicator | Auction trades → `UNKNOWN` |
| Gap detection | **Weak.** No sequence numbers; only file integrity (MD5/size) and order-number referential checks | `L3OrderEventRecord.sequence_number` is required (≥ 1) in the domain model: a derived ordering key is needed (§6, O-3) |
| Stop-order activation | Not in trim; flag only in full | `UNKNOWN` (`STOP_ORDER`) |
| Point-in-time tick and lot size | Not in these files | Contract master (already modelled in Sprint 3A) |
| Same-day use | Trim files the next morning | Historical research only; no live use |

## 4. Licence and policy questions (S2)

| Topic | What S2 says (VERIFIED-DOC, summarized) | Status for AstraQuant |
|---|---|---|
| Agreement | Subscribers sign a "Relevant Agreement" with NSE Data covering use and handling; the policy is read with it (§6.3.1.2, §12) | **UNVERIFIED**: agreement text not public |
| Individual / personal research use | Not addressed; non-commercial users may get reduced fees or waivers and sign a confidentiality declaration (§8.3, §9.2–9.3) | **UNVERIFIED**: ask NSE Data whether an individual research licence exists |
| Storage | Data provided online from an NSE Data server; offline media need prior approval (§6.3.1.4) | **UNVERIFIED** whether local Parquet storage after download is permitted |
| Display | Governed by the agreement (§7.1) | **UNVERIFIED** |
| Derived analytics | Index creation or financial instruments need a separate licence; deriving the data's composition is prohibited (§7.1) | **UNVERIFIED** for footprint/profile analytics shown to the licensee only |
| Redistribution | Prohibited except as the agreement allows (§7.3) | AstraQuant must not redistribute; zips sent to reviewers must exclude real data |
| **Virtual trading / simulation** | Data **may not be provided for online gaming, virtual trading or simulation, fantasy games or similar** (§7.4) | **CONFLICT RISK (C-NEW-1):** AstraQuant's product vision includes backtesting and virtual trading. Whether personal backtesting counts as "simulation" under §7.4 must be confirmed in writing before any use beyond analytics |
| Cloud | Not addressed | **UNVERIFIED**: matters if data is stored or processed in a cloud service, including AI assistants |
| Audit | NSE/NSE Data may audit any data recipient (§11.3) | Keep an access and usage log |

## 5. Cost (S3, VERIFIED-DOC)
- Historical Order & Trade Data, Futures & Options, domestic clients: **INR 12,50,000 per year, single site**; INR 31,30,000 per year for global (multiple sites). Exclusive of taxes and levies. Each additional delivery channel adds 50% of the fixed fee.
- Per-day, per-month or sample pricing is **not shown** in S3 (UNVERIFIED whether available). A sample day or a shorter period should be requested before any decision.

## 6. Questions to send to NSE Data & Analytics (owner to send; nothing has been sent)
1. Is there a licence for an individual for non-commercial, personal research? Fee, term, and agreement text.
2. Are local storage (Parquet on the licensee's own PC), on-screen display to the licensee only, and derived analytics (footprint, volume profile, CVD) permitted?
3. Does §7.4 "virtual trading or simulation" cover personal backtesting and paper trading of the licensee's own strategies?
4. Can a sample (one or more trading days of trim FAO data) be provided for evaluation, and on what terms?
5. Can shorter periods (for example one month or one year of history) be bought?
6. Are processing or storage in cloud services, and use with AI assistants, permitted?
7. Confirm the NSE F&O time-priority rule on order modification and disclosed-quantity refills (assumption A-OM-1).

## 7. Other paths (unchanged from the readiness document)
- Real-time TBT feed: live, member/vendor oriented, beyond Sprint 4.
- Authorized vendors: unknown coverage; evaluate with `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` §2.2 if Path A is rejected.
- Retail broker WebSocket: sampled ticks, not every trade; **not acceptable** for footprint or CVD.
- OHLCV only: `INFERRED_COARSE` profile only.

## 8. Recommendation
1. Build slices 4.1–4.2 on synthetic fixtures only (allowed by D-S1).
2. The owner sends the §6 questions and asks for a sample.
3. No purchase until written answers cover storage, display, derived analytics and §7.4. Record the answers as a new decision in the register.
4. If approved, an ADR (proposed ADR-009) defines ingestion: jiffies conversion, lot conversion, file integrity, ordering key, licence controls (no redistribution, usage log, exclusion of real data from review zips).
