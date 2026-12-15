# AstraQuant — Sprint 3B Reference Rate Verification & Discounting Methodology

**Document Status:** Sprint 3B Planning Deliverable — planning completed; Slices 3B.1/3B.2 implemented and awaiting independent architect approval (see `docs/SPRINT3B_ARCHITECT_REVIEW.md`). Implemented deviations: VERIFIED-only selection with default-off research override (IR1); benchmark-specific term matching — RBI 91d ±7 days, FBIL O/N only for 1-day contracts (IR2); FBIL requires an executed license `agreement_reference` (PR5).  
**Scope:** Primary-Source Audit of RBI 91-Day Treasury Bill & FBIL Overnight MIBOR, Legal/Licensing Restrictions, Fallback Rules, and Discounting Policy  

---

## 1. Decision Classification Summary

| Decision / Finding | Status | Basis |
| :--- | :--- | :--- |
| RBI 91-Day T-Bill weekly auction/T+1 schedule & `ACT/365` simple implicit yield formula | **`VERIFIED`** | Reserve Bank of India (RBI) Auction Releases & DBIE Portal |
| RBI DBIE non-commercial research use vs. commercial redistribution restrictions | **`VERIFIED`** | RBI Website & DBIE Metadata Policies |
| FBIL Overnight MIBOR `09:00–12:00 IST` window & `12:45 IST` publication shift effective `2025-08-04` | **`VERIFIED`** | FBIL Press Release No. `7/2025-26` (dated `2025-07-18`) |
| FBIL MIBOR minimum thresholds (`10` trades, `INR 500 Cr`), two 30-min extensions, 2-day repeat fallback, `ACT/365` OIS compounding across Mumbai holidays | **`VERIFIED`** | FBIL Overnight MIBOR Methodology & ISDA `INR-FBIL-MIBOR-OIS-COMPOUND` |
| FBIL Benchmarks License Agreement required for portfolio valuation, contract pricing & pricing curves (even on delayed data) | **`VERIFIED`** | FBIL Website Disclaimer & Licensing Policy |
| Automated external rate-feed ingestion or production pricing using live/cached FBIL data without executed license | **`BLOCKED`** | Pending `ProviderEntitlement` (`approval_status = 'APPROVED'`) & legal sign-off |
| Continuous zero-coupon yield curve interpolation across unobserved tenors from single O/N or 91d benchmarks | **`UNVERIFIED`** / **REJECTED** | No complete daily zero-coupon curve exists solely from 91d + O/N observations |
| Proposed dual-mode discounting (`Black-76` / `BSM` with explicit rate-basis & term-mismatch provenance, synthetic forward $F_{\text{syn}}$ sanity check, fail-closed `UNAVAILABLE` gate) | **`PROPOSED`** | Pending Principal Architect approval prior to Sprint 3B implementation |

---

## 2. Primary Source A — RBI 91-Day Treasury Bill

| Attribute | Verified Specification & Provenance |
| :--- | :--- |
| **Issuing Authority & Portal** | Reserve Bank of India (RBI) Press Releases & Database on Indian Economy (**DBIE**), `https://www.rbi.org.in` / `https://data.rbi.org.in` (observed Dec 2026 auction publication sample: `2026-12-02` auction / `2026-12-03` settlement) |
| **Auction & Settlement Cadence** | Weekly competitive/non-competitive primary auctions typically held on **Wednesdays**, with settlement on **$T+1$ (typically Thursday)**. |
| **Holiday Handling** | If a scheduled Wednesday auction or Thursday settlement falls on a declared bank/public holiday under the Negotiable Instruments Act (or second/fourth Saturday/Sunday), auction/settlement shifts to the next working day. Exact historical maturity tenor (`91` calendar days to actual maturity) governs the calculation. |
| **Auction vs. Effective Date** | Two distinct timestamps must be persisted: `auction_date` (Wednesday price discovery) and `settlement_date` (Thursday $T+1$, effective economic start of the 91-day bill). Point-in-time backtests at timestamp $t$ may only consume auctions whose publication timestamp $\le t$ (never peeking at Wednesday intra-day pre-release cut-offs). |
| **Yield Definition & Formula** | Simple annualized **Implicit Yield at Cut-Off Price** on an **`ACT/365`** day-count basis per ₹100 face value: $$y_{91} = \left(\frac{100 - P_{\text{cutoff}}}{P_{\text{cutoff}}}\right) \times \left(\frac{365}{91}\right) \times 100\%$$ Both Cut-off Yield (`YTM`) and Weighted Average Yield (`WAY`) are published alongside Cut-off Price. |
| **Missing Observations** | Weeks with cancelled/skipped auctions or uningested DBIE windows leave no fabricated fill-in rows. Queries requiring a rate when no valid prior observation exists within the configured staleness bound return **`UNAVAILABLE`**. |
| **Licensing, Storage & Display** | RBI DBIE permits extraction/download for **academic, analytical, and non-commercial research** provided explicit attribution is displayed (*"Source: Database on Indian Economy, Reserve Bank of India"*). Commercial redistribution or commercial product packaging without prior RBI authorization is restricted under RBI copyright/website policy. Therefore, raw exports respect `ProviderEntitlement.redistribution_allowed`. |
| **Domain Limitation** | **CRITICAL:** A single weekly 91-day primary T-Bill auction yield is **NOT** a daily zero-coupon yield curve and does not reflect 7-day weekly or 30-day monthly risk-free term premiums on non-auction days without term-structure assumptions. |

---

## 3. Primary Source B — FBIL Overnight MIBOR

| Attribute | Verified Specification & Provenance |
| :--- | :--- |
| **Administrator & Portal** | Financial Benchmarks India Private Limited (**FBIL**), `https://www.fbil.org.in` |
| **Underlying Market & Thresholds** | Computed from actual **$T+0$** call-money trades ($\ge$ ₹5 crore per trade, excluding reciprocal and reported deals) executed on CCIL's **NDS-Call** platform. Minimum publication criteria: **$\ge 10$ trades** and **$\ge$ ₹500 crore** aggregate traded value. |
| **Methodology Shift Effective `2025-08-04`** | Per **FBIL Press Release No. `7/2025-26`** (dated **`2025-07-18`**), effective **Monday `2025-08-04`**: **(1)** NDS-Call calculation window expanded from the first **1 hour (`09:00–10:00 IST`)** to the first **3 hours (`09:00–12:00 IST`)**, capturing ~70–80% of daily call money volume; **(2)** benchmark publication time shifted from **`10:45 IST`** to **`12:45 IST`**. All pre-`2025-08-04` and post-`2025-08-04` series must persist `methodology_version` (`FBIL_MIBOR_PRE_20250804_1H` vs. `FBIL_MIBOR_20250804_3H`) and exact `publication_time_utc`. |
| **Extensions & Repeat Fallback** | If `< 10` trades or `<` ₹500 crore volume at window close, FBIL applies up to **two consecutive 30-minute extensions**. If thresholds still fail after the second extension, FBIL repeats the **previous working day's** Overnight MIBOR (`is_fallback_repeat = TRUE`) for up to **two consecutive working days** before suspending dissemination. |
| **Calendar & Accrual Basis** | Computed only on Mumbai business working days (excluding Sundays, bank Saturdays, and local **Mumbai** banking holidays — which can differ from NSE equity F&O holidays!). Accrues on **`ACT/365` (Fixed)** where overnight rate $R_i$ governs $n_i$ calendar days across weekends/holidays (`INR-FBIL-MIBOR-OIS-COMPOUND`). |
| **Licensing, Storage & Display** | **CRITICAL LEGAL GATE:** Per FBIL's Website Disclaimer and **Benchmarks License Agreement** terms (`https://www.fbil.org.in`), FBIL owns all IP/data feeds; **even 24-hour delayed data requires an executed fee-liable Benchmarks License Agreement** whenever used for **valuation of portfolios/assets, pricing of products/contracts, pricing curves, or financial contract reference rates**, and unauthorized caching or commercial redistribution is prohibited. Until an executed FBIL license is recorded in `provider_entitlements` (`approval_status = 'APPROVED'`), automated FBIL storage, pricing use, or UI display remains **`BLOCKED`**. |
| **Domain Limitation** | **CRITICAL:** Overnight MIBOR is an **unsecured overnight interbank borrowing rate**, **NOT** a risk-free 7-day, 30-day, or 90-day option discount rate, and using it at `12:45 IST` in intra-day historical replay before `12:45 IST` introduces **lookahead leakage** if stamped on date rather than `publication_ts_utc`! |

---

## 4. Proposed Rate-Selection & Discount-Factor Methodology (`PROPOSED`)

Because neither 91-day T-Bill nor Overnight MIBOR alone forms a continuous zero-coupon Sovereign curve, Sprint 3B proposes a **strictly explicit, non-interpolating, provenance-tagged** discounting framework (`RateSelectionPolicy`):

1. **Zero Silent Substitution & Zero Silent Curve Interpolation:**
   - Never substitute Overnight MIBOR for a missing 91-day T-Bill observation (or vice versa) automatically.
   - Never fit an unverified cubic spline / Nelson-Siegel curve across a single maturity point.
   - Every pricing/Greeks/IV response explicitly returns `rate_provenance`:
     - `benchmark_id`: `'RBI_TBILL_91D'` | `'FBIL_ON_MIBOR'` | `'USER_EXPLICIT_CONSTANT'` | `'UNAVAILABLE'`
     - `is_term_matched`: benchmark-specific (implemented, IR2): `RBI_TBILL_91D` only when `abs(contract_days - 91) <= 7`; `FBIL_ON_MIBOR` only when `contract_days = 1`. Otherwise `is_term_proxy = True` with `tenor_mismatch_days` recorded. *(The original generic ±7-day rule wrongly matched O/N MIBOR to 7-day options and is superseded.)*
     - `observation_date`, `effective_date`, `publication_ts_utc`, `methodology_version`, `is_fallback_repeat`.
2. **Benchmark Policies — Explicitly Selected per Experiment, Never Silent (amended 2026-12-15, R7):**

   > **Superseded wording:** earlier drafts called `RBI_TBILL_91D_LATEST_PUBLISHED` the "default". As implemented there is **no universal default**: the caller must name a policy for every experiment. The implemented rules are:
   - **Explicit policy per research experiment:** every pricing/IV request names one `RatePolicy` (`RBI_TBILL_91D_LATEST_PUBLISHED`, `FBIL_ON_MIBOR_LATEST_PUBLISHED`, or `USER_EXPLICIT_CONSTANT`). There is **no universal default benchmark** and no fallback chain; a missing, stale, unverified or unlicensed selection fails closed (`422`).
   - **Benchmark-specific term matching:** `RBI_TBILL_91D` is maturity-matched only when `|contract_days − 91| ≤ 7` (one weekly auction cycle); `FBIL_ON_MIBOR` only when `contract_days = 1`. `contract_days = ceil(T·365)`. Anything else is an explicit term proxy (`is_term_proxy = True`, `tenor_mismatch_days` recorded). `USER_EXPLICIT_CONSTANT` has no tenor and is never term-matched. A proxy is never labelled maturity-matched (enforced by a `RateProvenance` validator).
   - **Source provenance ≠ maturity suitability:** `verification_status = VERIFIED` says the observation is a verified published record; `is_term_matched` says its tenor suits the contract. They are independent; both are required for `VALID`.
   - **DEGRADED propagation:** price, Greeks and IV are `VALID` only with a VERIFIED **and** term-matched rate. Otherwise the computed result is kept (never silently discarded) but marked `DEGRADED` with every applicable warning: `UNVERIFIED_RATE_PROVENANCE`, `RESEARCH_OVERRIDE_UNVERIFIED_RATE`, `RATE_TERM_MISMATCH` (and, for IV called with a raw rate and no provenance, `RATE_PROVENANCE_MISSING`). A provenance resolved for a different maturity is rejected (`RATE_CONTRACT_DAYS_MISMATCH`, `INVALID_INPUT`).
   - **No silent interpolation or substitution:** no curve fitting/interpolation between O/N and 91-day points, and no automatic swap of one benchmark for another.

   - **RBI T-Bill Policy (`RBI_TBILL_91D_LATEST_PUBLISHED`):** Use the latest **published** (`publication_ts_utc <= pricing_ts_utc`) RBI 91-Day T-Bill Cut-Off Yield (`RBI_TBILL_91D`), with `ProviderEntitlement` validated (`APPROVED` for non-commercial internal research / test fixtures with mandatory RBI DBIE attribution). Explicitly flagged as `is_term_proxy = True` when pricing non-91-day expiries (e.g., 7-day weekly or 30-day monthly NSE options) — such results are `DEGRADED` (`RATE_TERM_MISMATCH`) — plus `max_staleness_days = 14` (2 missed weekly auctions -> fail closed `UNAVAILABLE`).
   - **Optional Explicit Rate Policy (`USER_EXPLICIT_CONSTANT`):** Caller/researcher provides an explicit continuously compounded or annualized `r` for sensitivity sweeps, model unit testing, or what-if scenarios — tagged `rate_source = 'EXPLICIT_INPUT'`, `is_synthetic_or_manual = True`.
   - **Gated Overnight Policy (`FBIL_ON_MIBOR_LATEST_PUBLISHED`; originally drafted as `FBIL_ON_MIBOR_LICENSED_ONLY`):** Term-matched only for 1-day contracts; multi-day maturities are term proxies (`DEGRADED`). Strictly **`BLOCKED`** unless `ProviderEntitlement` for FBIL confirms `approval_status = 'APPROVED'`, `permitted_simulation = True`, `permitted_display = True`, respects `publication_ts_utc <= pricing_ts_utc` (respecting `10:45 IST` pre-`2025-08-04` vs `12:45 IST` post-`2025-08-04` cutoff!), and propagates `is_fallback_repeat`.
3. **Compounding Normalization to Continuous Rate $r_{\text{cc}}$:**
   - For simple money-market yield $y_{\text{dec}}$ over reference tenor $d_{\text{ref}} \in \{1, 91\}$ on `ACT/365`:
     $$1 + y_{\text{dec}} \cdot \frac{d_{\text{ref}}}{365} = e^{r_{\text{cc}} \cdot \frac{d_{\text{ref}}}{365}} \implies r_{\text{cc}} = \frac{365}{d_{\text{ref}}} \ln\!\left(1 + y_{\text{dec}} \cdot \frac{d_{\text{ref}}}{365}\right)$$
   - For pricing a European option with calendar time to expiry $T = \frac{\Delta t_{\text{calendar\_seconds}}}{365 \times 86400}$:
     $$DF(T) = e^{-r_{\text{cc}} T}$$
   - For short-dated `NIFTY` weekly options ($T \approx 7/365$), sensitivity of Black-76 option price to a `50 bps` ($0.005$) rate proxy mismatch at $K=25000, P=250$ is $\approx |\rho_{\text{1bp}}| \times 50 \approx 0.024 \text{ INR}$, making explicit `rate_provenance` transparency plus matched-expiry futures $F$ (for Black-76) far cleaner and distortion-free!
4. **Fail-Closed Gate:** If the selected benchmark has no valid published record $\le \text{pricing\_ts\_utc}$, has only UNVERIFIED records (without the research override), exceeds `max_staleness_days`, or fails `ProviderEntitlement`, rate selection fails with explicit **`UNAVAILABLE`** (or HTTP `422` `CapabilityError` on gated endpoints) — never silently substituting `r = 0.0` or `r = 0.06`.
