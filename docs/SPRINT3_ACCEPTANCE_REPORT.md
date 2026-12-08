# AstraQuant — Sprint 3A Acceptance Report

**Phase:** Sprint 3A — NSE Futures & Options Reference Verification and Contract Master Foundation  
**Status:** Final Review Corrections Applied & Verified — Awaiting Principal Architect Sign-Off Before Sprint 3B  
**Authoritative Architecture:** `docs/MASTER_ARCHITECTURE.md`  

---

## 1. Official References Verified & Unverified Gaps (`docs/REFERENCE_REGISTER.md`)

- **SEBI Regulatory Mandate:** `SEBI/HO/MRD/TPD/P/CIR/2024/132` (`2024-10-01`) verified (`REF-REG-001`).
- **NSE Historical Contract-Specific Lot Sizes:**
  - `NSE/FAOP/64625` (`NIFTY 75`, `BANKNIFTY 30`, `2024-11-20` -> `2025-10-28` / `2025-04-24`).
  - `NSE/FAOP/67372` (`BANKNIFTY 35`, `2025-04-25` -> `2025-10-28`).
  - `NSE/FAOP/70616` (`2025-10-28` EOD staggered transition):
    - Existing weekly/monthly contracts expiring `<= 2025-12-30`: `NIFTY = 75` (`23-Dec-2025` weekly, `30-Dec-2025` monthly), `BANKNIFTY = 35` (`30-Dec-2025` monthly).
    - New Jan-2026+ weekly/monthly contracts (`>= 2025-12-31` expiry): `NIFTY = 65` (`06-Jan-2026` weekly, `27-Jan-2026` monthly), `BANKNIFTY = 30` (`27-Jan-2026` monthly).
    - Existing quarterly/half-yearly contracts (`2026-03-31` etc.): retain `NIFTY = 75` / `BANKNIFTY = 35` through `2025-12-30`, rolling at `2025-12-30` EOD (`2025-12-31` onward) to `65` / `30`.
  - Pre-`2024-11-20` circulars (`REF-GAP-001`) marked `UNVERIFIED`; discovery returns `None` (`UNVERIFIED`) unless an authoritative verified contract-master snapshot exists.
- **NSE Expiry Day, Calendar Coverage & Holiday Rules:**
  - `NSE/FAOP/64506` (`BANKNIFTY` weekly discontinued after `2024-11-13`) and `NSE/FAOP/68589`/`68685`/`68747` (Tuesday expiry effective `2025-09-01`, preceding trading day holiday rule) verified.
  - Holiday validation is **strictly fail-closed** against explicit `exchange_sessions` evidence (`_derive_holiday_adjusted_expiry`): missing scheduled-date sessions or missing preceding trading sessions fail closed as `UNVERIFIED`/`UNAVAILABLE` (never assuming trading days via weekday heuristics).
- **NSE Historical Strike Scheme Provenance:**
  - `NSE/FAOP/55756` (`BANKNIFTY` weekly `100` interval `12-1-12` effective `2023-03-24..2024-11-13`) is `VERIFIED`.
  - Current `NIFTY` (`50`, `35-1-35`) and `BANKNIFTY` (`100` `50-1-50` / `1000` `5-1-5`) strike schemes lack verified historical effective-date circular numbers (`REF-GAP-003`) and are explicitly marked **`UNVERIFIED`**, surfaced via `unavailable_reasons`, and never used to fabricate strikes.
- **NSE Monthly `FUTIDX` Tick Size Determination (`NSE/FAOP/67135`):**
  - Stored in `monthly_index_tick_determinations` keyed by `(venue, base_symbol, applicable_year, applicable_month)` with explicit `source_reference`, `observation_source`, DB `server_default = 'UNVERIFIED'`, and DB CHECK constraints (`ck_monthly_tick_verif_status`, `ck_monthly_tick_verified_requires_ref` requiring explicit `source_reference IS NOT NULL`, `observation_source IS NOT NULL`, non-empty trimmed values, and rejecting `'UNKNOWN'`/`'N/A'`/`'NONE'` in BOTH `observation_source` and `source_reference` on `VERIFIED` rows) enforced via forward-only Alembic migrations `20261208_0008`–`20261208_0011`.
  - Forward-only migrations `20261208_0009`–`20261208_0011` safely downgrade any legacy `VERIFIED` rows with NULL/blank/sentinel `observation_source` or `source_reference` to `UNVERIFIED`, preserve existing valid rows without auto-promotion, and provide safe non-destructive downgrade behavior.
  - `record_monthly_tick_determination()` validates `observation_date` strictly against verified `exchange_sessions` records for the preceding month: requires complete trailing calendar proof, handles holiday-adjusted month-ends cleanly, rejects earlier-than-final-session observations, fails closed on missing final-session calendar evidence, requires non-empty `observation_source` + traceable `source_reference`, and never auto-promotes caller inputs to `VERIFIED`.
  - During futures discovery (`discover_contracts()`), each `FuturesContractSpec` compares its observed snapshot `tick_size` against the applicable month's `MonthlyTickDetermination` (`tick_size_alignment_status`: `MATCHED_VERIFIED`, `MISMATCH`, `UNVERIFIED`, `MONTHLY_UNAVAILABLE`), preserving both values untouched, flagging conflicts explicitly in `unavailable_reasons`, and never claiming verified agreement on mismatch or unverified inputs; `OPTIDX` tick size remains separately uniform `0.05`.
- **NEATFO Parser Status (`REF-EXCH-001H`):**
  - Core columns `0..9` (`Token`, `AssetToken`, `InstrumentName`, `Symbol`, `Series`, `ExpiryDate` epoch seconds since `1980-01-01 00:00:00 UTC`, `StrikePrice` paise `/100`, `OptionType` `CE`/`PE`/blank/`XX`, `Category`, `CALevel`) and trailing `NSETEST` filtering match verified NSE specs; trailing lot/tick column indices (`>= 10`) vary across NNF `VV.RR.SS` versions and were NOT independently verified against a primary NNF PDF. Therefore `parse_neatfo_contract_txt()` explicitly marks parser compatibility **`UNVERIFIED`** (`MasterIngestionSummary.parser_compatibility_status`) and rejects malformed or unmapped inputs.
- **Deferred Sprint 3B Rate Benchmarks:** RBI 91-day T-Bill (`REF-RATE-001`) and FBIL Overnight MIBOR (`REF-RATE-002`) remain pending dependencies with zero pricing/rate/Greeks/order-flow code in Sprint 3A.

## 2. Verification & Observed Outputs

- **Backend Automated Suite (`PYTHONDONTWRITEBYTECODE=1`):** `uv run pytest -q` -> **`65 passed, 1 warning in 16.98s`** (`StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`; covers `test_migration_0009_*`, `test_migration_0010_*`, and `test_migration_0011_explicit_null_and_sentinel_provenance_guards` in `tests/test_database_and_migrations.py`, `tests/test_sprint3a_contract_master.py`, `tests/test_sprint3a_discovery_and_scanner.py`, plus all Sprint 1 & Sprint 2 tests); `uv run ruff check .` -> `All checks passed!`; `uv run mypy backend` -> `Success: no issues found in 54 source files`.
- **Frontend Automated Suite:** `npm run typecheck` (`tsc --noEmit`) -> Exit `0`; `npm run lint` (`eslint .`) -> Exit `0`; `npm test` (`vitest run`) -> `Test Files 1 passed (1)`, `Tests 7 passed (7)` in `275ms`; `npm run build` (`next build`) -> Exit `0`, `8/8` static routes compiled (`/`, `/_not-found`, `/capabilities`, `/contracts`, `/data-health`, `/instruments`).
- **Live PostgreSQL / TimescaleDB Verification (`5433 -> 5432`):**
  - `uv run alembic upgrade head` -> `Running upgrade 20261208_0010 -> 20261208_0011`; `uv run alembic current` -> `20261208_0011 (head)`.
  - `seed_nse_reference_rules` + `resolve_contract_lot_size` on `2025-12-15`: `NIFTY WEEKLY 2025-12-23 -> 75`, `NIFTY WEEKLY 2026-01-06 -> 65`, `BANKNIFTY MONTHLY 2025-12-30 -> 35`, `BANKNIFTY MONTHLY 2026-01-27 -> 30`, `NIFTY QUARTERLY 2026-03-31` (`2025-12-30 -> 75` vs `2025-12-31 -> 65`).
