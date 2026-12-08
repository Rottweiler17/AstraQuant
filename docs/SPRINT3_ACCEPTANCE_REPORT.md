# AstraQuant — Sprint 3A Acceptance Report

**Phase:** Sprint 3A — NSE Futures & Options Reference Verification and Contract Master Foundation  
**Status:** Implemented & Verified — Awaiting Principal Architect Review Before Sprint 3B  
**Authoritative Architecture:** `docs/MASTER_ARCHITECTURE.md`  

---

## 1. Official References Verified & Pending Gaps (`docs/REFERENCE_REGISTER.md`)

- **SEBI Regulatory Mandate:** `SEBI/HO/MRD/TPD/P/CIR/2024/132` (`2024-10-01`) verified (`REF-REG-001`).
- **NSE Historical Lot Sizes:** `NSE/FAOP/64625` (`NIFTY 75`, `BANKNIFTY 30`, `2024-11-20`), `NSE/FAOP/67372` (`BANKNIFTY 35`, `2025-04-25`), `NSE/FAOP/70616` (`NIFTY 65`, `BANKNIFTY 30`, `2025-10-28` EOD / `2025-12-31` full rollover) verified (`REF-EXCH-001A`..`001C`). Pre-`2024-11-20` circular series explicitly recorded as `UNVERIFIED` (`REF-GAP-001`).
- **NSE Expiry Day & Weekly Rules:** `NSE/FAOP/64506` (`BANKNIFTY` weekly discontinued after `2024-11-13`) and `NSE/FAOP/68589` / `68685` / `68747` (Tuesday expiry alignment effective `2025-09-01` with preceding-trading-day holiday adjustment) verified (`REF-EXCH-001D`..`001E`). Pre-`2025-09-01` transition circular IDs and historical holidays recorded as `UNVERIFIED` (`REF-GAP-002`).
- **NSE Tick Sizes & Strike Schemes:** `NSE/FAOP/67135` (`FUTIDX` tiered slabs `0.05`/`0.10`/`0.20` and `OPTIDX` `0.05`, `2025-04-15`) and `NSE/FAOP/55756` (`BANKNIFTY` `12-1-12` weekly / NSE current `35-1-35` & `50-1-50`) verified (`REF-EXCH-001F`..`001G`); pre-`2025-04-15` tick & intermediate strike circular IDs marked `UNVERIFIED` (`REF-GAP-003`).
- **NEATFO Contract Master (`contract.gz` / `contract.txt`):** Pipe-delimited format, NNF epoch (`1980-01-01`), strike divisor `100`, and `NSETEST` filtering verified (`REF-EXCH-001H`).
- **Deferred Sprint 3B Rate Benchmarks:** RBI 91-day T-Bill (`REF-RATE-001`) and FBIL Overnight MIBOR (`REF-RATE-002`) registered as pending dependencies; zero rate math or option pricing implemented in Sprint 3A.

## 2. Implemented Architecture & Scope Compliance

- **Domain Models (`backend/app/domain/contracts.py`, `enums.py`):** `UnderlyingIndexSpec`, `ContractSpecificationRule`, `LotSizeRevision`, `TickSizeRule`, `StrikeSchemeRule`, `ExpiryCalendarEntry`, `DerivativeContractSpec`, `FuturesContractSpec`, `OptionsContractSpec`, `InstrumentMasterSnapshotRecord`, `FuturesOptionsLinkage`, `AtmResolution`, `ContractDiscoveryResult`, `OptionChainScanRow`, `OptionChainScanResult`.
- **Database Schema & Migration (`20261208_0006`):** Added provenance columns on `instrument_snapshots`, `derivatives_contracts`, and `lot_size_history`, plus normalized `tick_size_history`, `contract_specifications`, `expiry_calendar`, `strike_schemes`, and `futures_options_links` tables.
- **Services (`backend/app/services/`):**
  - `contract_master.py`: `seed_nse_reference_rules`, path-traversal-validated `ingest_master_file`, `NEATFO` parser filtering `NSETEST`, immutable historical `instrument_snapshots` persistence (`ImmutableBatchConflictError` on mutation conflict), and `futures_options_links` population.
  - `contract_discovery.py`: Point-in-time historical lot/tick/spec resolution, `CURRENT`/`NEXT`/`FAR`/`EXPIRED` futures series classification, exchange-holiday expiry adjustment, ATM resolution from point-in-time reference spot + real master strikes (`ATM ± N` without fabrication), and explicit `unavailable_reasons`.
  - `option_chain_scanner.py`: Capability- and entitlement-gated `1m`/`5m`/sub-minute option-chain scanner attaching historical lot size, QA status (`CLEAN`/`DEGRADED`/`STALE`/`GAP_AFFECTED`), and source provenance with zero Greeks/IV/signal fields.
- **Read-Only APIs (`backend/app/api/v1/contracts.py`):** `/api/v1/contracts/underlyings`, `/discover`, `/futures`, `/rules`, and `/option-chain/scan`.
- **Frontend (`frontend/src/components/ContractCoveragePanel.tsx`, `/contracts`):** Live selector controls (`NIFTY`/`BANKNIFTY`, `As-Of Date`, `Option Expiry`, `ATM ± N`, `Reference Spot`, `Cadence`), verification badges, separated `CE` and `PE` tables, historical lot-size & tick-rule tables, and fail-closed scanner error display.

## 3. Strict Sprint 3A Scope Boundary

- **Zero Quantitative Pricing:** Zero Black-76, BSM, implied volatility, Greeks, synthetic forward rate math, or RBI/MIBOR yield ingestion (deferred to Sprint 3B).
- **Zero Order-Flow Analytics or Live Execution:** `execution_mode = 'VIRTUAL_ONLY'` preserved across all modules and APIs.
