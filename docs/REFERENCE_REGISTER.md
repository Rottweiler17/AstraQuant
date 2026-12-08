# AstraQuant — Reference Register

**Purpose:** Centralized, auditable register for all external technical references—regulatory circulars, exchange specifications, official benchmark rates, academic PDFs, videos, and vendor API specifications—used to inform AstraQuant's quantitative models, contract master, order-flow algorithms, and market rules.

> **Integrity Rule:** Only record verified references actually reviewed against official portals or authoritative primary documents. Never fabricate URLs, paper citations, circular numbers, or historical effective values. Explicitly mark any missing or unverified historical item as `UNVERIFIED` or `PENDING_VERIFICATION` with the exact gap recorded.

---

## 1. Entry Schema

Every entry added to this register must include:
- **ID:** Unique identifier (`REF-EXCH-*`, `REF-REG-*`, `REF-RATE-*`, `REF-VID-*`, `REF-PDF-*`, `REF-REPO-*`, `REF-VEND-*`)
- **Title / Subject:** Exact circular/document title and issuing authority
- **Location:** Verified official portal or archive path (never commit licensed/copyrighted dumps to Git)
- **Domain:** `Order-Flow` | `Derivatives/Options` | `Quant/Stats` | `Backtesting/ML` | `NSE Market Rules` | `Research Rates` | `Architecture`
- **Status:** `VERIFIED` | `UNVERIFIED` | `PENDING_VERIFICATION` | `PENDING_ENTRY` | `DEPRECATED`
- **Key Takeaways & Decisions:** Rules, formulas, effective dates, edge cases, or unverified historical gaps
- **Linked Docs/ADRs:** e.g., `DATA_REQUIREMENTS.md`, `DATABASE_SCHEMA.md`, `ORDERFLOW_SPECIFICATION.md`

---

## 2. Regulatory & Exchange Circulars (`VERIFIED` in Sprint 3A + Pending Downstream Placeholders)

| ID | Title / Circular | Source & Verified Portal | Domain | Status | Effective Rules, Provenance & Recorded Gaps |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-REG-001` | **SEBI/HO/MRD/TPD/P/CIR/2024/132** (Dated `2024-10-01`) — *Measures to Strengthen Equity Index Derivatives Framework for Increased Investor Protection and Market Stability* | SEBI (`https://www.sebi.gov.in`) | NSE Market Rules | `VERIFIED` | Phased enforcement: (1) Minimum contract value at introduction raised to INR 15-20 lakh & weekly benchmark index options rationalized to one benchmark index per exchange + `+2%` short-option ELM on expiry day effective `2024-11-20`; (2) Upfront option premium collection & calendar-spread removal on expiry day effective `2025-02-01`; (3) Intraday monitoring of index derivative position limits effective `2025-04-01`. Linked: `DATA_REQUIREMENTS.md`. |
| `REF-EXCH-001A` | **NSE/FAOP/64625** (Dated `2024-10-18`) — *Revision in Market Lot Size of Index Derivatives* | NSE India Circulars (`https://www.nseindia.com/resources/exchange-communication-circulars`) | NSE Market Rules | `VERIFIED` | Pursuant to `SEBI/HO/MRD/TPD/P/CIR/2024/132`, effective `2024-11-20` for new weekly/monthly contracts and existing series rollovers: `NIFTY` lot size `25 -> 75`; `BANKNIFTY` lot size `15 -> 30`. Transition details for existing long-dated series governed by circular text. Linked: `lot_size_history`, `contract_specifications`. |
| `REF-EXCH-001B` | **NSE/FAOP/67372** (April 2025) — *Periodic Review of Index Derivatives Lot Size (`BANKNIFTY`)* | NSE India Circulars (`https://www.nseindia.com/resources/exchange-communication-circulars`) | NSE Market Rules | `VERIFIED` | Periodic review revision effective `2025-04-25`: `BANKNIFTY` market lot revised `30 -> 35`. Linked: `lot_size_history`. |
| `REF-EXCH-001C` | **NSE/FAOP/70616** (Dated `2025-10-03`) — *Revision in Market Lot Size of Index Derivatives* | NSE India Circulars (`https://www.nseindia.com/resources/exchange-communication-circulars`) | NSE Market Rules | `VERIFIED` | Contract-specific staggered rollout effective `2025-10-28` EOD: (a) existing weekly & monthly contracts expiring `<= 2025-12-30` retain `NIFTY = 75`, `BANKNIFTY = 35` (e.g., `23-Dec-2025` NIFTY weekly, `30-Dec-2025` NIFTY/BANKNIFTY monthly); (b) new Jan-2026+ weekly & monthly contracts (`>= 2025-12-31` expiry) adopt `NIFTY = 65`, `BANKNIFTY = 30` immediately; (c) existing quarterly & half-yearly contracts retain `75` / `35` through `2025-12-30` and transition at `2025-12-30` EOD (`2025-12-31` onward). Linked: `lot_size_history` (`expiry_cycle`, `contract_expiry_from`, `contract_expiry_to`). |
| `REF-EXCH-001D` | **NSE/FAOP/64506** (October 2024) — *Discontinuation of Weekly Index Derivatives (`BANKNIFTY`)* | NSE India Circulars (`https://www.nseindia.com/resources/exchange-communication-circulars`) | NSE Market Rules | `VERIFIED` | Under SEBI weekly rationalization (`SEBI/HO/MRD/TPD/P/CIR/2024/132`), discontinued `BANKNIFTY` weekly options after the final weekly expiry on `2024-11-13`, retaining `BANKNIFTY` monthly and quarterly expiries while retaining `NIFTY` weekly options as NSE's benchmark index weekly contract. Linked: `expiry_calendar`, `contract_specifications`. |
| `REF-EXCH-001E` | **NSE/FAOP/68589**, **NSE/FAOP/68685**, **NSE/FAOP/68747** (June 2025) — *Alignment of Expiry Day to Tuesday (`NIFTY` & `BANKNIFTY`)* | NSE India Circulars (`https://www.nseindia.com/resources/exchange-communication-circulars`) | NSE Market Rules | `VERIFIED` | Aligned NSE index derivatives expiry day to **Tuesday** effective `2025-09-01` (`NIFTY` weekly/monthly/quarterly/half-yearly to Tuesday / last Tuesday; `BANKNIFTY` monthly/quarterly to last Tuesday; contracts expiring `<= 2025-08-31` kept prior schedule). **Holiday rule:** If Tuesday is an exchange trading holiday, expiry moves to the immediately preceding trading day. Linked: `expiry_calendar`, `exchange_sessions`. |
| `REF-EXCH-001F` | **NSE/FAOP/67135** (Effective `2025-04-15`) — *Tiered Tick Size Framework for Index Futures (`FUTIDX`) & Uniform Tick for Options (`OPTIDX`)* | NSE India (`https://www.nseindia.com/products-services/equity-derivatives-contract-specification`) | NSE Market Rules | `VERIFIED` | `FUTIDX` dynamic **monthly review** determined strictly from the underlying closing level on the **actual final verified trading session of the preceding month** (validated against `exchange_sessions` including holiday-adjusted month-ends; missing final-session evidence fails closed; earlier-than-final observations are rejected; caller inputs default to `UNVERIFIED` and require traceable `observation_source` + `source_reference`): `0 to 15,000 -> INR 0.05`, `> 15,000 to 30,000 -> INR 0.10`, `> 30,000 -> INR 0.20`. Observed futures snapshot tick sizes are cross-checked against the monthly determination (`MATCHED_VERIFIED`, `MISMATCH`, `UNVERIFIED`, `MONTHLY_UNAVAILABLE`) without overwriting either value. `OPTIDX` tick size remains uniform `INR 0.05`. Linked: `tick_size_history`, `monthly_index_tick_determinations`. |
| `REF-EXCH-001G` | **NSE/FAOP/55756** (`2023-02-24`, effective `2023-03-24`) & **NSE Options Strike Price Scheme Spec** | NSE India (`https://www.nseindia.com/products-services/equity-derivatives-contract-specification`) | NSE Market Rules | `VERIFIED` *(Historical Effective Dates Unverified Post-55756)* | `NSE/FAOP/55756` revised `BANKNIFTY` weekly/monthly scheme from `25-1-25` to `12-1-12` at `100` strike interval (effective `2023-03-24` -> `2024-11-13`, `VERIFIED`). Current NSE contract specs display `NIFTY` interval `50` (`35-1-35`) and `BANKNIFTY` `100` monthly (`50-1-50`) / `1000` quarterly (`5-1-5`); because exact superseding historical circular IDs are not verified (`REF-GAP-003`), those historical `strike_schemes` rows are marked `UNVERIFIED` and never used to fabricate strikes. |
| `REF-EXCH-001H` | **NSE NEATFO Contract Master (`contract.gz` / `contract.txt`) Core Specification** | NSE Extranet `/faoftp/faocommon` & NSE Protocol Specs (`https://www.nseindia.com`) | NSE Market Rules | `UNVERIFIED` *(Core 0..9 Verified; Trailing >=10 Unverified)* | Pipe-delimited (`|`) daily master starting with header `NEATFO|VV.RR.SS`. Core columns 0..9 verified: `0:Token`, `1:AssetToken`, `2:InstrumentName`, `3:Symbol`, `4:Series`, `5:ExpiryDate` (seconds since `1980-01-01 00:00:00 UTC`), `6:StrikePrice` (paise `/ 100`), `7:OptionType` (`CE`/`PE`/blank/`XX`), `8:Category`, `9:CALevel`, with `NSETEST` trailing-symbol filtering. Exact column indices `>= 10` (`BoardLotQuantity`, `MinimumLotQuantity`, `TickSize`, `DeleteFlag`) vary by NNF protocol version and remain **`UNVERIFIED`** pending direct primary NNF documentation; parser compatibility is explicitly stamped `UNVERIFIED`. |
| `REF-EXCH-002` | *Placeholder — NSE Tick-by-Tick (TBT) / Market Data Protocol Specification* | NSE Data & Analytics (DotEx) | Order-Flow / Data | `PENDING_ENTRY` | Verify exact message fields (`L3_MBO` vs `L2_MBP`) before Sprint 4 if TBT data is licensed. |
| `REF-EXCH-003` | *Placeholder — NSE Clearing Margin & Statutory Charges Schedule (STT, Stamp Duty, Exchange Fees)* | NSE / SEBI | Virtual Cost Model | `PENDING_ENTRY` | Required before Sprint 6 virtual cost simulator. |

---

## 3. Unverified Historical Gaps & Pending Research-Rate Dependencies

| ID | Subject / Gap | Status | Required Action & Scope Boundary |
| :--- | :--- | :--- | :--- |
| `REF-GAP-001` | Pre-`2024-11-20` historical `NIFTY` (`75 -> 50 -> 25`) and `BANKNIFTY` (`25 -> 15`) circular numbers and exact series-transition dates prior to `NSE/FAOP/64625` | `UNVERIFIED` | System marks pre-`2024-11-20` lot-size rules `UNVERIFIED` unless verified circular IDs or official historical `contract.txt` snapshots are imported. |
| `REF-GAP-002` | Exact pre-`2025-09-01` `BANKNIFTY` expiry-day transition circular details (`NSE/FAOP/60011`, `NSE/FAOP/65336`, earlier 2023 Wednesday/Thursday announcements) & historical NSE holiday override dates pre-2025 | `UNVERIFIED` | Store observed/verified holiday calendar entries per exchange year; do not extrapolate unverified historical holiday adjustments. |
| `REF-GAP-003` | Exact pre-`2025-04-15` `FUTIDX` tick-size circular ID & exact circular ID(s) modifying strike scheme counts between `NSE/FAOP/55756` (`12-1-12`) and current (`35-1-35` / `50-1-50`) | `UNVERIFIED` | Record historical `strike_schemes` and `tick_size_history` revisions with explicit `verification_status = 'UNVERIFIED'` whenever exact circular citation is missing. |
| `REF-RATE-001` | **RBI 91-Day Treasury Bill Auctions & DBIE Portal** (`https://www.rbi.org.in` / `https://data.rbi.org.in`) | `VERIFIED` *(Primary Methodology & Licensing Reviewed; Ingestion Deferred to Authorized Sprint 3B Code)* | Weekly Wednesday primary auctions (`T+1` Thursday settlement, shifted on NI Act / bank holidays); `ACT/365` simple implicit cut-off yield `((100 - P) / P) * (365 / 91) * 100`. DBIE permits non-commercial academic/analytical research with mandatory RBI attribution (`"Source: Database on Indian Economy, Reserve Bank of India"`); commercial redistribution restricted. Linked: `docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`. |
| `REF-RATE-002` | **FBIL Press Release No. `7/2025-26` (Dated `2025-07-18`, Effective `2025-08-04`) — FBIL Overnight MIBOR Timing & Window Revision** (`https://www.fbil.org.in`) | `VERIFIED` *(Primary Methodology)* | Expanded NDS-Call computation window from `09:00–10:00 IST` (1h) to `09:00–12:00 IST` (3h) and shifted publication from `10:45 IST` to `12:45 IST` effective `2025-08-04` (requires `>= 10` $T+0$ trades $\ge$ ₹5 Cr & $\ge$ ₹500 Cr value; two 30-min extensions; repeat previous working day up to 2 days; `ACT/365` OIS compounding across Mumbai business holidays). Linked: `docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`. |
| `REF-RATE-003` | **FBIL Website Disclaimer & Benchmarks License Agreement Policy** (`https://www.fbil.org.in`) | `VERIFIED` *(Legal Constraint — `BLOCKED` Pending License)* | "As is" disclaimer; FBIL owns all IP; **Benchmarks License Agreement required (fee-liable even for 24h+ delayed data)** for portfolio valuation, pricing of contracts, and pricing curves. Automated FBIL storage/pricing remains **`BLOCKED`** unless `ProviderEntitlement.approval_status = 'APPROVED'`. Linked: `docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`, `ADR-006`. |

---

## 4. Academic Papers, Books & PDFs

| ID | Title & Authors | Source / DOI / Path | Domain | Status | Key Concepts / Linked Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-PDF-001` | *Placeholder — Add verified aggressor-classification papers (e.g., Lee & Ready 1991, Easley et al. VPIN/Bulk Volume)* | User-supplied | Order-Flow | `PENDING_ENTRY` | `ORDERFLOW_SPECIFICATION.md` |
| `REF-PDF-002` | *Placeholder — Add verified purged CV / backtest overfitting papers (e.g., Bailey & López de Prado DSR)* | User-supplied | Backtesting / ML | `PENDING_ENTRY` | `RESEARCH_METHODOLOGY.md` |
| `REF-PDF-003` | *Placeholder — Add option pricing / IV surface / Hurst estimation references* | User-supplied | Derivatives / Quant | `PENDING_ENTRY` | `RESEARCH_METHODOLOGY.md` |

---

## 5. Videos, Courses & Technical Walkthroughs

| ID | Title & Creator | URL | Domain | Status | Key Takeaways / Linked Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-VID-001` | *Placeholder — Add order-flow footprint/absorption/exhaustion reference videos* | User-supplied | Order-Flow | `PENDING_ENTRY` | `ORDERFLOW_SPECIFICATION.md` |

---

## 6. Open-Source Repositories & Technical Docs

| ID | Repository / Library | URL | Domain | Status | Usage & License Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REF-REPO-001` | *Placeholder — TradingView Lightweight Charts (Custom Series / Primitives Docs)* | User-supplied | Frontend Charts | `PENDING_ENTRY` | Evaluate custom canvas primitives for footprint & heatmap |
| `REF-REPO-002` | *Placeholder — Market-Data Vendor SDKs / Reference Loaders* | User-supplied | Data Ingestion | `PENDING_ENTRY` | `DATA_ENTITLEMENTS_AND_COMPLIANCE.md` |
