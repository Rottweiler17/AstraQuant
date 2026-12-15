# ADR-006: Sprint 3B Reference Rate Benchmark Selection, Licensing & Discounting Policy

- **Status:** Proposed — implemented in Slices 3B.1/3B.2 with independent-review corrections (IR1–IR5, R6–R7); awaiting independent architect approval
- **Date:** 2026-12-08
- **Deciders:** Principal Architect & AstraQuant Engineering

---

## Context

Black-76 discounting, BSM spot carry discounting, and put-call parity forward computation ($F_{\text{syn}} = K + e^{rT}(C - P)$) require an auditable, point-in-time INR interest rate input without lookahead bias or unverified constants (`6%`). Primary-source research (`docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md`) verified key structural differences between RBI 91-Day Treasury Bills and FBIL Overnight MIBOR:

1. **RBI 91-Day Treasury Bill (`https://www.rbi.org.in` / `https://data.rbi.org.in`):** Weekly Wednesday auctions ($T+1$ Thursday settlement), `ACT/365` simple annualized cut-off yield, academic/non-commercial research permitted with attribution (`"Source: Database on Indian Economy, Reserve Bank of India"`), commercial redistribution restricted; represents a 91-day point benchmark rather than a full zero curve.
2. **FBIL Overnight MIBOR (`https://www.fbil.org.in`):** Unsecured overnight interbank call rate (`ACT/365`). Per **FBIL Press Release `7/2025-26`** (dated `2025-07-18`, effective `2025-08-04`), trading window expanded from `09:00–10:00 IST` to `09:00–12:00 IST` and publication shifted from `10:45 IST` to **`12:45 IST`**, with `10` trades / ₹500 crore thresholds, two 30-min extensions, and 2-day repeat fallback. Crucially, FBIL's **Benchmarks License Agreement** strictly requires a fee-liable license even on delayed data (`24h+`) when used for asset valuation, contract pricing, or pricing curves.

## Decision (`PROPOSED`)

1. **Zero Silent Substitutions or Unverified Curve Extrapolation:** Neither O/N MIBOR nor 91d T-Bill constitutes a complete sovereign zero curve. AstraQuant will **never** silently interpolate/extrapolate curves across missing tenors or silently swap FBIL O/N MIBOR for a missing RBI T-Bill auction.
2. **Entitlement-Gated Rate Resolution (`macro_rates`):** Persist `benchmark_id`, `raw_yield_pct`, `rate_cc` (`ACT/365` continuous conversion), `observation_date`, `effective_date`, `publication_ts_utc`, `methodology_version` (`FBIL_MIBOR_PRE_20250804_1H` vs `FBIL_MIBOR_20250804_3H`), `is_fallback_repeat`, `source_reference`, and `verification_status`.
3. **FBIL License Hard Gate:** Until an executed FBIL Benchmarks License Agreement is registered in `provider_entitlements` (`approval_status = 'APPROVED'`), automated FBIL storage/pricing remains **`BLOCKED`** (`CapabilityError` / `422`).
4. **Explicit Rate Policy per Experiment (amended 2026-12-15, reviews IR1/IR2/R6/R7 — supersedes the earlier "RBI 91-day default" wording):**
   - **Explicit policy per research experiment:** every pricing/IV request names one `RatePolicy` (`RBI_TBILL_91D_LATEST_PUBLISHED`, `FBIL_ON_MIBOR_LATEST_PUBLISHED`, or `USER_EXPLICIT_CONSTANT`). There is **no universal default benchmark** and no fallback chain; a missing, stale, unverified or unlicensed selection fails closed (`422`).
   - **Benchmark-specific term matching:** `RBI_TBILL_91D` is maturity-matched only when `|contract_days − 91| ≤ 7` (one weekly auction cycle); `FBIL_ON_MIBOR` only when `contract_days = 1`. `contract_days = ceil(T·365)`. Anything else is an explicit term proxy (`is_term_proxy = True`, `tenor_mismatch_days` recorded). `USER_EXPLICIT_CONSTANT` has no tenor and is never term-matched. A proxy is never labelled maturity-matched (enforced by a `RateProvenance` validator).
   - **Source provenance ≠ maturity suitability:** `verification_status = VERIFIED` says the observation is a verified published record; `is_term_matched` says its tenor suits the contract. They are independent; both are required for `VALID`.
   - **DEGRADED propagation:** price, Greeks and IV are `VALID` only with a VERIFIED **and** term-matched rate. Otherwise the computed result is kept (never silently discarded) but marked `DEGRADED` with every applicable warning: `UNVERIFIED_RATE_PROVENANCE`, `RESEARCH_OVERRIDE_UNVERIFIED_RATE`, `RATE_TERM_MISMATCH` (and, for IV called with a raw rate and no provenance, `RATE_PROVENANCE_MISSING`). A provenance resolved for a different maturity is rejected (`RATE_CONTRACT_DAYS_MISMATCH`, `INVALID_INPUT`).
   - **No silent interpolation or substitution:** no curve fitting/interpolation between O/N and 91-day points, and no automatic swap of one benchmark for another.
   - Selection rules: latest observation with `publication_ts_utc <= pricing_ts_utc`, `VERIFIED` only unless the separately named, default-off `allow_unverified_research_override` is set, max staleness `14` days, explicit `USER_EXPLICIT_CONSTANT` tagged `is_synthetic_or_manual = True`.

## Consequences

- **Positive:** Eliminates intra-day `12:45 IST` lookahead leakage, prevents unlicensed commercial IP violations against FBIL, and keeps every option valuation auditable back to raw RBI auction releases.
- **Negative:** Short-dated (e.g., 7-day weekly) and monthly options priced off the 91-day T-Bill, and any multi-day option priced off O/N MIBOR, are term proxies and therefore always `DEGRADED` (`RATE_TERM_MISMATCH`), even with VERIFIED data. Rate sensitivity is small relative to volatility/futures uncertainty, but the result is never presented as `VALID`. A maturity-matched curve (e.g. licensed T-Bill/OIS curve) would be a separate, future ADR.
