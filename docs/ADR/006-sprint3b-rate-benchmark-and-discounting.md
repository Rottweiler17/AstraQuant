# ADR-006: Sprint 3B Reference Rate Benchmark Selection, Licensing & Discounting Policy

- **Status:** Proposed (Sprint 3B Planning Gate — Awaiting Architect Sign-Off)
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
4. **Default Research Rate Mode:** Use latest published RBI 91-Day T-Bill Cut-Off Yield (`RBI_TBILL_91D_LATEST_PUBLISHED`, `publication_ts_utc <= pricing_ts_utc`, max staleness `14` days) tagged explicitly with `is_term_proxy = True` and `tenor_mismatch_days` when pricing weekly/monthly options, or explicit caller constant (`USER_EXPLICIT_CONSTANT`, tagged `is_synthetic_or_manual = True`). Fail closed (`UNAVAILABLE`) when absent.

## Consequences

- **Positive:** Eliminates intra-day `12:45 IST` lookahead leakage, prevents unlicensed commercial IP violations against FBIL, and keeps every option valuation auditable back to raw RBI auction releases.
- **Negative:** Short-dated (e.g., 7-day weekly) options carry explicit `is_term_proxy = True` flags (though rate sensitivity is small compared to volatility/futures uncertainty, making Black-76 with observed futures $F$ ideal).
