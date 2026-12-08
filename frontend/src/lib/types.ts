export type CapabilityTier = "OHLCV" | "L1" | "L2" | "L3";

export interface HealthResponse {
  status: string;
  app_name: string;
  version: string;
  environment: string;
  execution_mode: "VIRTUAL_ONLY";
  ts_utc: string;
}

export interface DatabaseHealthView {
  status: string;
  dialect: string;
  timescaledb_installed: boolean;
  timescaledb_version?: string | null;
  error?: string;
}

export interface IngestionBatchView {
  batch_id: string;
  source_id: string;
  provider_name: string;
  capability_tier: CapabilityTier | string;
  is_synthetic: boolean;
  storage_backend: "TIMESCALEDB" | "PARQUET" | string;
  storage_uri: string;
  data_start_utc: string;
  data_end_utc: string;
  row_count: number;
  checksum_sha256: string;
  publication_status?: string;
  file_manifest?: Array<{
    relative_path: string;
    day_key?: string;
    row_count: number;
    sha256: string;
  }>;
  quality_summary: Record<string, unknown>;
  ingested_at_utc: string;
}

export interface QualityEventView {
  quality_event_id: string;
  source_id: string;
  provider_name: string;
  is_synthetic: boolean;
  dataset_type?: string | null;
  canonical_symbol?: string | null;
  event_ts_utc: string;
  event_type: string;
  severity: string;
  description: string;
  recovery_status: string;
  resolved_ts_utc?: string | null;
  resync_ref?: string | null;
}

export interface ParquetDatasetSummaryView {
  dataset_type: string;
  file_count: number;
  row_count: number;
  min_ts_exchange_ns: number | null;
  max_ts_exchange_ns: number | null;
}

export interface OrphanedParquetFileView {
  relative_path: string;
  dataset_type: string;
  batch_id_hint?: string | null;
  status: string;
  sha256: string;
  size_bytes: number;
}

export interface DataHealthResponse {
  status: string;
  database: DatabaseHealthView;
  total_batches: number;
  total_quality_events: number;
  contains_synthetic_data: boolean;
  orphaned_batch_count?: number;
  incomplete_batch_count?: number;
  missing_committed_file_count?: number;
  orphaned_files?: OrphanedParquetFileView[];
  batches: IngestionBatchView[];
  quality_events: QualityEventView[];
  parquet_datasets: ParquetDatasetSummaryView[];
  ts_utc: string;
}

export interface FeatureSupportStatusView {
  feature: string;
  status: "AVAILABLE_OBSERVED" | "AVAILABLE_INFERRED" | "UNAVAILABLE";
  reason: string | null;
}

export interface SourceCapabilityCoverageView {
  source_id: string;
  provider_name: string;
  capability_tier: CapabilityTier;
  default_granularity: string;
  is_synthetic: boolean;
  venue: string;
  segment: string;
  trade_data_available: boolean;
  bbo_quotes_available: boolean;
  aggressor_side_available: boolean;
  aggressor_classification_mode: "OBSERVED" | "INFERRED" | "UNAVAILABLE";
  depth_levels: number;
  snapshot_cadence_ms: number | null;
  order_event_stream_available: boolean;
  option_chain_available: boolean;
  supported_option_chain_cadences_sec: number[];
  capability_verification_status: string;
  contractual_approval_status: string;
  entitlement_active: boolean;
  permitted_storage: boolean;
  permitted_display: boolean;
  permitted_simulation: boolean;
  redistribution_allowed: boolean;
  has_unresolved_sequence_gaps: boolean;
  unresolved_sequence_gap_symbols: string[];
  unresolved_sequence_gap_streams?: Array<{
    dataset_type: string;
    canonical_symbol: string;
  }>;
  effective_from: string;
  features: FeatureSupportStatusView[];
}

export interface CapabilityCoverageResponse {
  sources: SourceCapabilityCoverageView[];
  ts_utc: string;
}

export interface InstrumentView {
  instrument_id: string;
  canonical_symbol: string;
  venue: string;
  segment: string;
  asset_class: string;
  base_symbol: string;
  quote_currency: string;
  tick_size: string;
  is_active: boolean;
  contract_type: string | null;
  expiry_date: string | null;
  expiry_cycle: string | null;
  strike_price: string | null;
  lot_size: number | null;
  is_synthetic: boolean;
}

export interface LotSizeHistoryView {
  venue: string;
  base_symbol: string;
  effective_from: string;
  effective_to: string | null;
  lot_size: number;
  source_circular_ref: string | null;
}

export interface ExchangeSessionView {
  venue: string;
  session_date: string;
  session_type: string;
  regular_start_utc: string | null;
  regular_end_utc: string | null;
  notes: string | null;
}

export interface InstrumentExplorerResponse {
  instruments: InstrumentView[];
  lot_size_history: LotSizeHistoryView[];
  exchange_sessions: ExchangeSessionView[];
  ts_utc: string;
}

export interface OptionChainRowView {
  ts_exchange_utc: string;
  ts_receipt_utc: string | null;
  canonical_symbol: string;
  cadence_sec: number;
  expiry_date: string;
  strike_price: string;
  contract_type: string;
  underlying_spot: string;
  bid_px: string | null;
  ask_px: string | null;
  last_px: string | null;
  volume: number | null;
  open_interest: number | null;
  source_id: string;
  provider_name: string;
  is_synthetic: boolean;
  storage_backend: string;
}

export type VerificationStatus = "VERIFIED" | "UNVERIFIED";

export interface UnderlyingIndexSpec {
  instrument_id: string;
  canonical_symbol: string;
  venue: string;
  segment: string;
  base_symbol: string;
  quote_currency: string;
  is_active: boolean;
}

export interface ContractSpecificationRule {
  venue: string;
  base_symbol: string;
  effective_from: string;
  effective_to: string | null;
  expiry_weekday: string;
  holiday_adjustment_rule: string;
  weekly_enabled: boolean;
  monthly_enabled: boolean;
  quarterly_enabled: boolean;
  exercise_style: string;
  source_circular_ref: string;
  verification_status: VerificationStatus;
  notes: string;
}

export interface LotSizeRevision {
  venue: string;
  base_symbol: string;
  expiry_cycle: "ALL" | "WEEKLY" | "MONTHLY" | "QUARTERLY" | "HALF_YEARLY" | string;
  effective_from: string;
  effective_to: string | null;
  contract_expiry_from: string | null;
  contract_expiry_to: string | null;
  lot_size: number;
  source_circular_ref: string | null;
  verification_status: VerificationStatus;
  lot_size_source: string;
  notes: string;
}

export interface MonthlyTickDetermination {
  venue: string;
  base_symbol: string;
  applicable_year: number;
  applicable_month: number;
  observation_date: string;
  underlying_close_level: string;
  determined_tick_size: string;
  source_circular_ref: string;
  observation_source: string;
  source_reference: string;
  verification_status: VerificationStatus;
  notes: string;
}

export interface TickSizeRule {
  venue: string;
  base_symbol: string;
  contract_type: string;
  effective_from: string;
  effective_to: string | null;
  min_underlying_level: string;
  max_underlying_level: string | null;
  tick_size: string;
  source_circular_ref: string | null;
  verification_status: VerificationStatus;
  notes: string;
}

export interface StrikeSchemeRule {
  venue: string;
  base_symbol: string;
  expiry_cycle: string;
  effective_from: string;
  effective_to: string | null;
  strike_interval: string;
  itm_count: number | null;
  atm_count: number;
  otm_count: number | null;
  milestone_interval: string | null;
  source_circular_ref: string | null;
  verification_status: VerificationStatus;
  notes: string;
}

export interface ExpiryCalendarEntry {
  venue: string;
  base_symbol: string;
  expiry_date: string;
  scheduled_date: string;
  expiry_cycle: string;
  is_holiday_adjusted: boolean;
  adjustment_reason: string | null;
  source_circular_ref: string | null;
  verification_status: VerificationStatus;
}

export interface FuturesContractSpec {
  instrument_id: string;
  underlying_id: string;
  canonical_symbol: string;
  venue: string;
  segment: string;
  asset_class: string;
  base_symbol: string;
  contract_type: "FUT";
  expiry_date: string;
  expiry_cycle: string;
  strike_price: null;
  exercise_style: string;
  listing_date: string | null;
  is_expired: boolean;
  as_of_date: string | null;
  provider_id: string | null;
  provider_token: string | null;
  lot_size: number;
  tick_size: string;
  source_reference: string | null;
  verification_status: VerificationStatus;
  is_synthetic: boolean;
  series_role: "CURRENT" | "NEXT" | "FAR" | "EXPIRED";
  monthly_determined_tick_size: string | null;
  tick_size_alignment_status:
    | "MATCHED_VERIFIED"
    | "MISMATCH"
    | "UNVERIFIED"
    | "MONTHLY_UNAVAILABLE";
  tick_size_alignment_notes: string;
}

export interface OptionsContractSpec {
  instrument_id: string;
  underlying_id: string;
  canonical_symbol: string;
  venue: string;
  segment: string;
  asset_class: string;
  base_symbol: string;
  contract_type: "CE" | "PE";
  expiry_date: string;
  expiry_cycle: string;
  strike_price: string;
  exercise_style: string;
  listing_date: string | null;
  is_expired: boolean;
  as_of_date: string | null;
  provider_id: string | null;
  provider_token: string | null;
  lot_size: number;
  tick_size: string;
  source_reference: string | null;
  verification_status: VerificationStatus;
  is_synthetic: boolean;
  matched_futures_symbol: string | null;
}

export interface FuturesOptionsLinkage {
  underlying_symbol: string;
  expiry_date: string;
  expiry_cycle: string;
  futures_instrument_id: string | null;
  futures_canonical_symbol: string | null;
  strike_price: string;
  ce_instrument_id: string | null;
  ce_canonical_symbol: string | null;
  pe_instrument_id: string | null;
  pe_canonical_symbol: string | null;
  verification_status: VerificationStatus;
}

export interface AtmResolution {
  reference_price: string | null;
  reference_source: string;
  atm_strike: string | null;
  strike_step_used: string | null;
  strikes_above: number;
  strikes_below: number;
  available_strikes_in_master: string[];
  selected_strikes: string[];
}

export interface ContractDiscoveryResult {
  as_of_date: string;
  underlying: UnderlyingIndexSpec;
  active_spec_rule: ContractSpecificationRule | null;
  active_lot_size: LotSizeRevision | null;
  monthly_fut_tick_determination: MonthlyTickDetermination | null;
  active_tick_rules: TickSizeRule[];
  active_strike_schemes: StrikeSchemeRule[];
  lot_size_history: LotSizeRevision[];
  expiry_calendar: ExpiryCalendarEntry[];
  futures_contracts: FuturesContractSpec[];
  available_option_expiries: string[];
  selected_option_expiry: string | null;
  atm_resolution: AtmResolution;
  ce_contracts: OptionsContractSpec[];
  pe_contracts: OptionsContractSpec[];
  linkages: FuturesOptionsLinkage[];
  unavailable_reasons: string[];
}

export interface OptionChainScanRow {
  ts_exchange_utc: string;
  ts_receipt_utc: string | null;
  underlying_symbol: string;
  canonical_symbol: string;
  expiry_date: string;
  strike_price: string;
  contract_type: "CE" | "PE";
  underlying_spot: string;
  bid_px: string | null;
  ask_px: string | null;
  last_px: string | null;
  volume: number | null;
  open_interest: number | null;
  source_id: string;
  source_name: string;
  cadence_sec: number;
  data_quality_status: "CLEAN" | "DEGRADED" | "STALE" | "GAP_AFFECTED";
  quality_notes: string;
  historical_lot_size: number | null;
  lot_size_source: string;
  expiry_cycle: string | null;
  verification_status: VerificationStatus;
  is_synthetic: boolean;
}

export interface OptionChainScanResult {
  underlying_symbol: string;
  expiry_date: string | null;
  cadence_sec: number;
  source_id: string | null;
  source_name: string | null;
  total_rows: number;
  unavailable_reason: string | null;
  rows: OptionChainScanRow[];
}
