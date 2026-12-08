import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CapabilityCoveragePanel } from "@/components/CapabilityCoveragePanel";
import { ContractCoveragePanel } from "@/components/ContractCoveragePanel";
import { DataHealthPanel } from "@/components/DataHealthPanel";
import { InstrumentExplorerPanel } from "@/components/InstrumentExplorerPanel";
import * as api from "@/lib/api";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Sprint 2 Research Terminal Panels", () => {
  it("renders DataHealthPanel from backend API and displays SYNTHETIC badge", async () => {
    vi.spyOn(api, "fetchDataHealth").mockResolvedValue({
      status: "ok",
      database: {
        status: "ok",
        dialect: "postgresql",
        timescaledb_installed: true,
        timescaledb_version: "2.20.3",
      },
      total_batches: 1,
      total_quality_events: 0,
      contains_synthetic_data: true,
      batches: [
        {
          batch_id: "b1",
          source_id: "s1",
          provider_name: "SYNTHETIC_OHLCV_FIXTURE",
          capability_tier: "OHLCV",
          is_synthetic: true,
          storage_backend: "TIMESCALEDB",
          storage_uri: "table://ohlcv_bars",
          data_start_utc: "2026-12-07T03:45:00Z",
          data_end_utc: "2026-12-07T03:49:00Z",
          row_count: 5,
          checksum_sha256: "abcdef1234567890abcdef1234567890",
          quality_summary: { is_clean: true },
          ingested_at_utc: "2026-12-07T04:00:00Z",
        },
      ],
      quality_events: [],
      parquet_datasets: [
        {
          dataset_type: "tick_trades",
          file_count: 1,
          row_count: 3,
          min_ts_exchange_ns: 1000,
          max_ts_exchange_ns: 2000,
        },
      ],
      ts_utc: "2026-12-07T04:00:00Z",
    });

    render(<DataHealthPanel />);
    await waitFor(() => {
      expect(screen.getByText("Data Health Dashboard")).toBeInTheDocument();
    });
    expect(screen.getByText("SYNTHETIC DATASETS PRESENT")).toBeInTheDocument();
    expect(screen.getByText("SYNTHETIC_OHLCV_FIXTURE")).toBeInTheDocument();
    expect(screen.getByText("SYNTHETIC")).toBeInTheDocument();
    expect(screen.getByText(/TimescaleDB: v2\.20\.3/)).toBeInTheDocument();
  });

  it("renders DataHealthPanel orphaned Parquet alert when uncommitted files exist", async () => {
    vi.spyOn(api, "fetchDataHealth").mockResolvedValue({
      status: "degraded",
      database: {
        status: "ok",
        dialect: "postgresql",
        timescaledb_installed: true,
        timescaledb_version: "2.20.3",
      },
      total_batches: 0,
      total_quality_events: 0,
      contains_synthetic_data: false,
      orphaned_batch_count: 1,
      incomplete_batch_count: 0,
      missing_committed_file_count: 0,
      orphaned_files: [
        {
          relative_path: "l3_orderbook_events/venue=NSE/part-orphan.parquet",
          dataset_type: "l3_orderbook_events",
          batch_id_hint: "00000000-0000-0000-0000-000000000099",
          status: "UNCOMMITTED_ORPHAN",
          sha256: "deadbeef",
          size_bytes: 512,
        },
      ],
      batches: [],
      quality_events: [],
      parquet_datasets: [],
      ts_utc: "2026-12-08T04:00:00Z",
    });

    render(<DataHealthPanel />);
    await waitFor(() => {
      expect(
        screen.getByText(/UNCOMMITTED \/ ORPHANED PARQUET ARTIFACTS DETECTED/)
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/UNCOMMITTED_ORPHAN/)).toBeInTheDocument();
    expect(screen.getByText(/part-orphan\.parquet/)).toBeInTheDocument();
  });

  it("fails visibly without fake fallback data when Data Health API errors", async () => {
    vi.spyOn(api, "fetchDataHealth").mockRejectedValue(new Error("Connection refused"));

    render(<DataHealthPanel />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Connection refused");
    });
  });

  it("renders CapabilityCoveragePanel with explicit UNAVAILABLE and INFERRED statuses", async () => {
    vi.spyOn(api, "fetchDataCapabilities").mockResolvedValue({
      sources: [
        {
          source_id: "s-bbo",
          provider_name: "SYNTHETIC_L1_BBO_FIXTURE",
          capability_tier: "L1",
          default_granularity: "1m",
          is_synthetic: true,
          venue: "NSE",
          segment: "NFO",
          trade_data_available: false,
          bbo_quotes_available: true,
          aggressor_side_available: false,
          aggressor_classification_mode: "UNAVAILABLE",
          depth_levels: 1,
          snapshot_cadence_ms: null,
          order_event_stream_available: false,
          option_chain_available: false,
          supported_option_chain_cadences_sec: [],
          capability_verification_status: "VERIFIED",
          contractual_approval_status: "APPROVED",
          entitlement_active: true,
          permitted_storage: true,
          permitted_display: true,
          permitted_simulation: false,
          redistribution_allowed: false,
          has_unresolved_sequence_gaps: false,
          unresolved_sequence_gap_symbols: [],
          effective_from: "2026-01-01",
          features: [
            {
              feature: "SPREAD_QUOTE_MONITORING",
              status: "AVAILABLE_OBSERVED",
              reason: null,
            },
            {
              feature: "FOOTPRINT",
              status: "UNAVAILABLE",
              reason: "BBO quotes alone do not provide trade volume or genuine footprint",
            },
          ],
        },
      ],
      ts_utc: "2026-12-07T04:00:00Z",
    });

    render(<CapabilityCoveragePanel />);
    await waitFor(() => {
      expect(screen.getByText("SYNTHETIC_L1_BBO_FIXTURE")).toBeInTheDocument();
    });
    expect(screen.getByText("Capability Verification: VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("Contractual Approval: APPROVED")).toBeInTheDocument();
    expect(screen.getByText("UNAVAILABLE")).toBeInTheDocument();
    expect(screen.getByText(/BBO quotes alone do not provide trade volume/)).toBeInTheDocument();
  });

  it("renders unresolved sequence gap invalidation and inactive contractual approval", async () => {
    vi.spyOn(api, "fetchDataCapabilities").mockResolvedValue({
      sources: [
        {
          source_id: "s-l3-gap",
          provider_name: "SYNTHETIC_L3_MBO_FIXTURE",
          capability_tier: "L3",
          default_granularity: "MBO",
          is_synthetic: true,
          venue: "NSE",
          segment: "NFO",
          trade_data_available: true,
          bbo_quotes_available: true,
          aggressor_side_available: true,
          aggressor_classification_mode: "OBSERVED",
          depth_levels: 20,
          snapshot_cadence_ms: 0,
          order_event_stream_available: true,
          option_chain_available: true,
          supported_option_chain_cadences_sec: [60, 300],
          capability_verification_status: "VERIFIED",
          contractual_approval_status: "DENIED",
          entitlement_active: false,
          permitted_storage: true,
          permitted_display: false,
          permitted_simulation: false,
          redistribution_allowed: false,
          has_unresolved_sequence_gaps: true,
          unresolved_sequence_gap_symbols: ["NSE:FUTURE:NIFTY:2026-12-31"],
          unresolved_sequence_gap_streams: [
            {
              dataset_type: "l3_orderbook_events",
              canonical_symbol: "NSE:FUTURE:NIFTY:2026-12-31",
            },
          ],
          effective_from: "2026-01-01",
          features: [
            {
              feature: "L3_BOOK_RECONSTRUCTION",
              status: "UNAVAILABLE",
              reason:
                "L3 order-book state invalidated by unresolved sequence gap until explicit resynchronization",
            },
          ],
        },
      ],
      ts_utc: "2026-12-07T04:00:00Z",
    });

    render(<CapabilityCoveragePanel />);
    await waitFor(() => {
      expect(screen.getByText("SYNTHETIC_L3_MBO_FIXTURE")).toBeInTheDocument();
    });
    expect(screen.getByText("Capability Verification: VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("Contractual Approval: DENIED (INACTIVE)")).toBeInTheDocument();
    expect(screen.getByText(/Option Chain: Yes \(60s, 300s\)/)).toBeInTheDocument();
    expect(screen.getByText(/UNRESOLVED SEQUENCE GAP/)).toBeInTheDocument();
    expect(screen.getByText(/l3_orderbook_events/)).toBeInTheDocument();
    expect(screen.getByText(/NSE:FUTURE:NIFTY:2026-12-31/)).toBeInTheDocument();
  });

  it("renders InstrumentExplorerPanel with instruments and option-chain rows", async () => {
    vi.spyOn(api, "fetchInstruments").mockResolvedValue({
      instruments: [
        {
          instrument_id: "i1",
          canonical_symbol: "NSE:FUTURE:NIFTY:2026-12-31",
          venue: "NSE",
          segment: "NFO",
          asset_class: "FUTURE",
          base_symbol: "NIFTY",
          quote_currency: "INR",
          tick_size: "0.05000000",
          is_active: true,
          contract_type: "FUT",
          expiry_date: "2026-12-31",
          expiry_cycle: "MONTHLY",
          strike_price: null,
          lot_size: 75,
          is_synthetic: true,
        },
      ],
      lot_size_history: [],
      exchange_sessions: [],
      ts_utc: "2026-12-07T04:00:00Z",
    });
    vi.spyOn(api, "fetchOptionChain").mockResolvedValue([
      {
        ts_exchange_utc: "2026-12-07T03:45:00Z",
        ts_receipt_utc: "2026-12-07T03:45:00.035Z",
        canonical_symbol: "NSE:OPTION:NIFTY:2026-12-31:24000:CE",
        cadence_sec: 60,
        expiry_date: "2026-12-31",
        strike_price: "24000.0000",
        contract_type: "CE",
        underlying_spot: "24095.500000",
        bid_px: "245.500000",
        ask_px: "246.000000",
        last_px: "245.750000",
        volume: 45000,
        open_interest: 2500000,
        source_id: "s1",
        provider_name: "SYNTHETIC_OHLCV_FIXTURE",
        is_synthetic: true,
        storage_backend: "TIMESCALEDB",
      },
    ]);

    render(<InstrumentExplorerPanel />);
    await waitFor(() => {
      expect(screen.getByText("NSE:FUTURE:NIFTY:2026-12-31")).toBeInTheDocument();
    });
    expect(screen.getByText("NSE:OPTION:NIFTY:2026-12-31:24000:CE")).toBeInTheDocument();
    expect(screen.getAllByText("SYNTHETIC").length).toBeGreaterThanOrEqual(2);
  });

  it("renders ContractCoveragePanel with futures roles, separated CE/PE options, lot size & QA status", async () => {
    vi.spyOn(api, "fetchContractUnderlyings").mockResolvedValue([
      {
        instrument_id: "u-nifty",
        canonical_symbol: "NSE:INDEX:NIFTY",
        venue: "NSE",
        segment: "CM",
        base_symbol: "NIFTY",
        quote_currency: "INR",
        is_active: true,
      },
      {
        instrument_id: "u-bn",
        canonical_symbol: "NSE:INDEX:BANKNIFTY",
        venue: "NSE",
        segment: "CM",
        base_symbol: "BANKNIFTY",
        quote_currency: "INR",
        is_active: true,
      },
    ]);
    vi.spyOn(api, "fetchContractDiscovery").mockResolvedValue({
      as_of_date: "2026-01-15",
      underlying: {
        instrument_id: "u-nifty",
        canonical_symbol: "NSE:INDEX:NIFTY",
        venue: "NSE",
        segment: "CM",
        base_symbol: "NIFTY",
        quote_currency: "INR",
        is_active: true,
      },
      active_spec_rule: {
        venue: "NSE",
        base_symbol: "NIFTY",
        effective_from: "2025-09-01",
        effective_to: null,
        expiry_weekday: "TUESDAY",
        holiday_adjustment_rule: "PRECEDING_TRADING_DAY",
        weekly_enabled: true,
        monthly_enabled: true,
        quarterly_enabled: true,
        exercise_style: "EUROPEAN",
        source_circular_ref: "NSE/FAOP/68747",
        verification_status: "VERIFIED",
        notes: "",
      },
      active_lot_size: {
        venue: "NSE",
        base_symbol: "NIFTY",
        expiry_cycle: "ALL",
        effective_from: "2025-12-31",
        effective_to: null,
        contract_expiry_from: "2025-12-31",
        contract_expiry_to: null,
        lot_size: 65,
        source_circular_ref: "NSE/FAOP/70616",
        verification_status: "VERIFIED",
        lot_size_source: "CIRCULAR_RULE",
        notes: "",
      },
      monthly_fut_tick_determination: {
        venue: "NSE",
        base_symbol: "NIFTY",
        applicable_year: 2026,
        applicable_month: 1,
        observation_date: "2025-12-31",
        underlying_close_level: "24500.0000",
        determined_tick_size: "0.10",
        source_circular_ref: "NSE/FAOP/67135",
        observation_source: "SYNTHETIC_FIXTURE",
        source_reference: "SYNTH_EOD_2025_12_31",
        verification_status: "VERIFIED",
        notes: "",
      },
      active_tick_rules: [
        {
          venue: "NSE",
          base_symbol: "NIFTY",
          contract_type: "FUT",
          effective_from: "2025-04-15",
          effective_to: null,
          min_underlying_level: "15000.0001",
          max_underlying_level: "30000.0000",
          tick_size: "0.10",
          source_circular_ref: "NSE/FAOP/67135",
          verification_status: "VERIFIED",
          notes: "",
        },
      ],
      active_strike_schemes: [],
      lot_size_history: [
        {
          venue: "NSE",
          base_symbol: "NIFTY",
          expiry_cycle: "ALL",
          effective_from: "2025-12-31",
          effective_to: null,
          contract_expiry_from: "2025-12-31",
          contract_expiry_to: null,
          lot_size: 65,
          source_circular_ref: "NSE/FAOP/70616",
          verification_status: "VERIFIED",
          lot_size_source: "CIRCULAR_RULE",
          notes: "",
        },
      ],
      expiry_calendar: [],
      futures_contracts: [
        {
          instrument_id: "f-cur",
          underlying_id: "u-nifty",
          canonical_symbol: "NSE:FUTURE:NIFTY:2026-01-27",
          venue: "NSE",
          segment: "NFO",
          asset_class: "FUTURE",
          base_symbol: "NIFTY",
          contract_type: "FUT",
          expiry_date: "2026-01-27",
          expiry_cycle: "MONTHLY",
          strike_price: null,
          exercise_style: "EUROPEAN",
          listing_date: null,
          is_expired: false,
          as_of_date: "2026-01-15",
          provider_id: "SYNTH_MASTER",
          provider_token: "F1",
          lot_size: 65,
          tick_size: "0.10",
          source_reference: "NSE/FAOP/70616",
          verification_status: "VERIFIED",
          is_synthetic: true,
          series_role: "CURRENT",
          monthly_determined_tick_size: "0.10",
          tick_size_alignment_status: "MATCHED_VERIFIED",
          tick_size_alignment_notes: "Snapshot tick matches monthly determination.",
        },
      ],
      available_option_expiries: ["2026-01-27"],
      selected_option_expiry: "2026-01-27",
      atm_resolution: {
        reference_price: "24515",
        reference_source: "POINT_IN_TIME_OPTION_CHAIN_SPOT",
        atm_strike: "24500",
        strike_step_used: "50",
        strikes_above: 2,
        strikes_below: 2,
        available_strikes_in_master: ["24500"],
        selected_strikes: ["24500"],
      },
      ce_contracts: [
        {
          instrument_id: "ce-24500",
          underlying_id: "u-nifty",
          canonical_symbol: "NSE:OPTION:NIFTY:2026-01-27:24500:CE",
          venue: "NSE",
          segment: "NFO",
          asset_class: "OPTION",
          base_symbol: "NIFTY",
          contract_type: "CE",
          expiry_date: "2026-01-27",
          expiry_cycle: "MONTHLY",
          strike_price: "24500",
          exercise_style: "EUROPEAN",
          listing_date: null,
          is_expired: false,
          as_of_date: "2026-01-15",
          provider_id: "SYNTH_MASTER",
          provider_token: "CE1",
          lot_size: 65,
          tick_size: "0.05",
          source_reference: "NSE/FAOP/70616",
          verification_status: "VERIFIED",
          is_synthetic: true,
          matched_futures_symbol: "NSE:FUTURE:NIFTY:2026-01-27",
        },
      ],
      pe_contracts: [
        {
          instrument_id: "pe-24500",
          underlying_id: "u-nifty",
          canonical_symbol: "NSE:OPTION:NIFTY:2026-01-27:24500:PE",
          venue: "NSE",
          segment: "NFO",
          asset_class: "OPTION",
          base_symbol: "NIFTY",
          contract_type: "PE",
          expiry_date: "2026-01-27",
          expiry_cycle: "MONTHLY",
          strike_price: "24500",
          exercise_style: "EUROPEAN",
          listing_date: null,
          is_expired: false,
          as_of_date: "2026-01-15",
          provider_id: "SYNTH_MASTER",
          provider_token: "PE1",
          lot_size: 65,
          tick_size: "0.05",
          source_reference: "NSE/FAOP/70616",
          verification_status: "VERIFIED",
          is_synthetic: true,
          matched_futures_symbol: "NSE:FUTURE:NIFTY:2026-01-27",
        },
      ],
      linkages: [],
      unavailable_reasons: [],
    });
    vi.spyOn(api, "fetchOptionChainScan").mockResolvedValue({
      underlying_symbol: "NSE:INDEX:NIFTY",
      expiry_date: "2026-01-27",
      cadence_sec: 60,
      source_id: "s1",
      source_name: "SYNTH_AUTHORIZED_CHAIN",
      total_rows: 1,
      unavailable_reason: null,
      rows: [
        {
          ts_exchange_utc: "2026-01-15T05:30:00Z",
          ts_receipt_utc: "2026-01-15T05:30:01Z",
          underlying_symbol: "NSE:INDEX:NIFTY",
          canonical_symbol: "NSE:OPTION:NIFTY:2026-01-27:24500:CE",
          expiry_date: "2026-01-27",
          strike_price: "24500",
          contract_type: "CE",
          underlying_spot: "24515",
          bid_px: "180.10",
          ask_px: "181.20",
          last_px: "180.50",
          volume: 1200,
          open_interest: 54000,
          source_id: "s1",
          source_name: "SYNTH_AUTHORIZED_CHAIN",
          cadence_sec: 60,
          data_quality_status: "CLEAN",
          quality_notes: "No open data-quality alerts",
          historical_lot_size: 65,
          lot_size_source: "MASTER_SNAPSHOT",
          expiry_cycle: "MONTHLY",
          verification_status: "VERIFIED",
          is_synthetic: true,
        },
      ],
    });

    render(<ContractCoveragePanel />);
    await waitFor(() => {
      expect(screen.getByText("NSE:OPTION:NIFTY:2026-01-27:24500:CE")).toBeInTheDocument();
    });
    expect(screen.getByText("NSE:OPTION:NIFTY:2026-01-27:24500:PE")).toBeInTheDocument();
    expect(screen.getByText("65 units")).toBeInTheDocument();
    expect(screen.getAllByText(/NSE\/FAOP\/70616/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("CLEAN")).toBeInTheDocument();
  });
});
