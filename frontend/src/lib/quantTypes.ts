/**
 * Sprint 3B.5 typed contracts for the read-only `/api/v1/quant` endpoints.
 *
 * The response interfaces below mirror the backend Pydantic response models exactly (they were
 * generated from the backend OpenAPI document; `tests/test_sprint3b5_quant_api.py` fails if a
 * backend field is missing here). Every field is always serialized by the backend, so none is
 * optional; `null` means "not computed" and must be shown as such, never replaced by a number.
 */

/** HTTP 422 envelope for invalid/unsupported requests (`status: "INVALID_INPUT"`) and for missing
 * data, rates, entitlements or capabilities (`status: "UNAVAILABLE"`). */
export interface QuantErrorEnvelope {
  readonly error: string;
  readonly message: string;
  readonly status: "INVALID_INPUT" | "UNAVAILABLE";
  readonly details?: Readonly<Record<string, unknown>>;
  readonly feature?: string | null;
  readonly required_tier?: string | null;
  readonly actual_tier?: string | null;
}

export interface QuantValidationIssue {
  readonly loc: readonly string[];
  readonly msg: string;
  readonly type: string | null;
}

export type AnalyticsDisclosure =
  | "PARKINSON_DOWNWARD_BIAS_UNDER_GAPS_AND_DISCRETE_SAMPLING"
  | "OVERNIGHT_RETURN_EXCLUDED_FROM_INTRADAY_RV"
  | "HURST_IS_DESCRIPTIVE_NOT_A_DIRECTIONAL_OR_MEAN_REVERSION_SIGNAL"
  | "DFA_INPUT_IS_INCREMENTS_INTEGRATED_ONCE"
  | "RS_HURST_UPWARD_BIASED_IN_SMALL_SAMPLES"
  | "STATIONARY_BOOTSTRAP_CI_PRESERVES_ONLY_BLOCK_SCALE_DEPENDENCE"
  | "IV_SURFACE_NO_WING_EXTRAPOLATION"
  | "IV_SURFACE_NO_CROSS_MATURITY_INTERPOLATION";

export interface AnalyticsProvenance {
  readonly calculation_version: string;
  readonly estimator: string;
  readonly parameters: Readonly<Record<string, string | number | boolean | null>>;
  readonly inputs_sha256: string;
  readonly n_input: number;
  readonly n_used: number;
}

export type AnalyticsStatus =
  | "VALID"
  | "DEGRADED"
  | "INSUFFICIENT_SAMPLE"
  | "INVALID_INPUT"
  | "UNAVAILABLE";

export type AnalyticsWarning =
  | "LOW_CONFIDENCE_SAMPLE"
  | "STALE_DATA"
  | "DATA_GAP"
  | "INCOMPLETE_SESSION_COVERAGE"
  | "ZERO_RANGE_BARS"
  | "DEGRADED_SOURCE_IV"
  | "STALE_QUOTES_EXCLUDED"
  | "UNUSABLE_IV_EXCLUDED"
  | "FUTURE_DATED_QUOTES_EXCLUDED"
  | "POOR_SCALING_FIT"
  | "BOOTSTRAP_FAILURES"
  | "BOOTSTRAP_CI_UNAVAILABLE";

export interface AutocorrelationResult {
  readonly status: AnalyticsStatus;
  readonly warnings: readonly AnalyticsWarning[];
  readonly disclosures: readonly AnalyticsDisclosure[];
  readonly reason: string | null;
  readonly provenance: AnalyticsProvenance;
  readonly n: number;
  readonly acf: readonly number[];
  readonly ljung_box_lags: readonly number[];
  readonly ljung_box_stat: readonly number[];
  readonly ljung_box_pvalue: readonly number[];
}

export interface BacktestResponse {
  readonly data: DataWindowView;
  readonly method: "ROLLING_HISTORICAL_SINGLE_PERIOD";
  readonly quantity: number;
  readonly estimation_window: number;
  readonly n_forecasts_attempted: number;
  readonly n_forecasts_used: number;
  readonly forecast_statuses: Readonly<Record<string, number>>;
  readonly first_forecast_ts_utc: string | null;
  readonly last_forecast_ts_utc: string | null;
  readonly conventions: Readonly<Record<string, string>>;
  readonly result: BacktestResult;
}

export interface BacktestResult {
  readonly status: RiskStatus;
  readonly warnings: readonly RiskWarning[];
  readonly disclosures: readonly RiskDisclosure[];
  readonly reason: string | null;
  readonly provenance: RiskProvenance;
  readonly confidence_level: number;
  readonly n_observations: number;
  readonly n_exceptions: number;
  readonly expected_exceptions: number;
  readonly exception_rate: number | null;
  readonly kupiec_lr: number | null;
  readonly kupiec_pvalue: number | null;
  readonly christoffersen_ind_lr: number | null;
  readonly christoffersen_ind_pvalue: number | null;
  readonly conditional_coverage_lr: number | null;
  readonly conditional_coverage_pvalue: number | null;
  readonly transition_counts: Readonly<Record<string, number>>;
  readonly exception_timestamps: readonly string[];
}

export type ContractType = "FUT" | "CE" | "PE";

export interface ConvergencePoint {
  readonly n_paths: number;
  readonly estimate: number;
  readonly standard_error: number | null;
}

export interface DataWindowView {
  readonly canonical_symbol: string;
  readonly asset_class: string;
  readonly underlying_kind: UnderlyingKind | null;
  readonly timeframe: string;
  readonly source_id: string;
  readonly provider_name: string;
  readonly is_synthetic: boolean;
  readonly entitlement_id: string;
  readonly permitted_use: string;
  readonly as_of_utc: string;
  readonly n_bars: number;
  readonly first_bar_ts_utc: string;
  readonly last_bar_ts_utc: string;
  readonly quality_flagged_bars: number;
  readonly source_reference: string;
  readonly facade_version: string;
}

export interface DistributionSummary {
  readonly status: AnalyticsStatus;
  readonly warnings: readonly AnalyticsWarning[];
  readonly disclosures: readonly AnalyticsDisclosure[];
  readonly reason: string | null;
  readonly provenance: AnalyticsProvenance;
  readonly return_type: ReturnType;
  readonly n: number;
  readonly mean: number | null;
  readonly std: number | null;
  readonly skewness: number | null;
  readonly excess_kurtosis: number | null;
  readonly jarque_bera_stat: number | null;
  readonly jarque_bera_pvalue: number | null;
}

export interface Greeks {
  readonly status: QuantStatus;
  readonly delta: number | null;
  readonly gamma: number | null;
  readonly theta_annual: number | null;
  readonly theta_daily: number | null;
  readonly vega_unit: number | null;
  readonly vega_1pct: number | null;
  readonly rho_unit: number | null;
  readonly rho_1pct: number | null;
  readonly delta_reference: string | null;
  readonly rho_convention: string | null;
  readonly reason: string | null;
  readonly warnings: readonly RateQualityWarning[];
}

export interface HistoricalVolatilityResponse {
  readonly data: DataWindowView;
  readonly periods_per_year: number;
  readonly time_basis: string;
  readonly close_to_close: VolatilityEstimate | null;
  readonly parkinson: VolatilityEstimate | null;
}

export type HorizonMethod =
  | "SINGLE_PERIOD"
  | "OVERLAPPING_H_PERIOD"
  | "SQRT_TIME_IID"
  | "SIMULATED_HORIZON";

export interface HurstEstimate {
  readonly status: AnalyticsStatus;
  readonly warnings: readonly AnalyticsWarning[];
  readonly disclosures: readonly AnalyticsDisclosure[];
  readonly reason: string | null;
  readonly provenance: AnalyticsProvenance;
  readonly method: string;
  readonly n: number;
  readonly hurst: number | null;
  readonly fit_r_squared: number | null;
  readonly scales: readonly number[];
  readonly fluctuations: readonly number[];
  readonly ci_lower: number | null;
  readonly ci_upper: number | null;
  readonly ci_level: number | null;
  readonly ci_status: AnalyticsStatus | null;
  readonly ci_reason: string | null;
  readonly ci_n_failed: number;
}

export interface ImpliedVolResult {
  readonly status: QuantStatus;
  readonly model: PricingModel;
  readonly contract_type: ContractType;
  readonly implied_vol: number | null;
  readonly market_price: number | null;
  readonly price_source: PriceSource | null;
  readonly iterations: number | null;
  readonly price_residual: number | null;
  readonly lower_bound: number | null;
  readonly upper_bound: number | null;
  readonly time_to_expiry_years: number | null;
  readonly rate_provenance: RateProvenance | null;
  readonly calculation_version: string;
  readonly reason: string | null;
  readonly warnings: readonly RateQualityWarning[];
}

export interface ImpliedVolatilityResponse {
  readonly contract_days: number;
  readonly quote_ts_utc: string;
  readonly quote_age_seconds: number;
  readonly quote_is_stale: boolean;
  readonly result: ImpliedVolResult;
}

export interface MCValuationResult {
  readonly status: RiskStatus;
  readonly warnings: readonly RiskWarning[];
  readonly disclosures: readonly RiskDisclosure[];
  readonly reason: string | null;
  readonly provenance: RiskProvenance;
  readonly contract_type: ContractType;
  readonly strike: number;
  readonly value: number | null;
  readonly standard_error: number | null;
  readonly ci95_low: number | null;
  readonly ci95_high: number | null;
  readonly discount_factor: number | null;
  readonly n_paths: number;
}

export interface MonteCarloResponse {
  readonly measure: ProbabilityMeasure;
  readonly measure_note: string;
  readonly summary: SimulationSummary;
  readonly rate_provenance: RateProvenance | null;
  readonly valuation: MCValuationResult | null;
}

export interface OptionValuation {
  readonly status: QuantStatus;
  readonly model: PricingModel;
  readonly contract_type: ContractType;
  readonly theoretical_price: number | null;
  readonly intrinsic_value: number | null;
  readonly time_to_expiry_years: number | null;
  readonly volatility: number | null;
  readonly greeks: Greeks;
  readonly rate_provenance: RateProvenance | null;
  readonly calculation_version: string;
  readonly reason: string | null;
  readonly warnings: readonly RateQualityWarning[];
}

export interface PositionPnL {
  readonly position_id: string;
  readonly value_t0: number;
  readonly mean_pnl: number;
  readonly min_pnl: number;
  readonly max_pnl: number;
}

export interface PriceAndGreeksResponse {
  readonly contract_days: number;
  readonly underlying: number;
  readonly strike: number;
  readonly pricing_ts_utc: string;
  readonly expiry_ts_utc: string;
  readonly greek_conventions: Readonly<Record<string, string>>;
  readonly valuation: OptionValuation;
}

export type PriceSource = "BBO_MID" | "LTP_EXPLICIT" | "EXPLICIT_PRICE";

export type PricingModel = "BLACK76" | "BSM";

export type ProbabilityMeasure = "P" | "Q";

export type QuantStatus =
  | "VALID"
  | "DEGRADED"
  | "INVALID_INPUT"
  | "OUT_OF_BOUNDS"
  | "NO_CONVERGENCE"
  | "EXPIRED"
  | "UNAVAILABLE";

export type RateBenchmarkId =
  | "RBI_TBILL_91D"
  | "FBIL_ON_MIBOR"
  | "USER_EXPLICIT_CONSTANT"
  | "UNAVAILABLE";

export type RatePolicy =
  | "RBI_TBILL_91D_LATEST_PUBLISHED"
  | "FBIL_ON_MIBOR_LATEST_PUBLISHED"
  | "USER_EXPLICIT_CONSTANT";

export interface RateProvenance {
  readonly benchmark_id: RateBenchmarkId;
  readonly policy: RatePolicy;
  readonly rate_cc: number;
  readonly raw_yield_pct: string | null;
  readonly day_count_basis: string;
  readonly compounding: string;
  readonly observation_date: string | null;
  readonly effective_date: string | null;
  readonly publication_ts_utc: string | null;
  readonly methodology_version: string | null;
  readonly is_fallback_repeat: boolean;
  readonly is_term_matched: boolean;
  readonly is_term_proxy: boolean;
  readonly tenor_mismatch_days: number | null;
  readonly is_synthetic_or_manual: boolean;
  readonly is_research_override: boolean;
  readonly verification_status: VerificationStatus;
  readonly source_reference: string;
  readonly contract_days: number;
}

export type RateQualityWarning =
  | "UNVERIFIED_RATE_PROVENANCE"
  | "RESEARCH_OVERRIDE_UNVERIFIED_RATE"
  | "RATE_TERM_MISMATCH"
  | "RATE_PROVENANCE_MISSING";

export interface RateResolveResponse {
  readonly status: "VALID" | "DEGRADED";
  readonly warnings: readonly string[];
  readonly rate_provenance: RateProvenance;
}

export type ReturnType = "LOG" | "ARITHMETIC";

export type RiskDisclosure =
  | "SIMULATED_SCENARIO_NOT_FORECAST"
  | "Q_MEASURE_PATHS_ARE_FOR_VALUATION_ONLY_NOT_RISK"
  | "P_MEASURE_DRIFT_IS_A_CALLER_ASSUMPTION_NOT_AN_ESTIMATE"
  | "GBM_ASSUMES_CONSTANT_VOLATILITY_AND_LOGNORMAL_RETURNS"
  | "OPTIONS_FULLY_REPRICED_PER_SCENARIO"
  | "OPTION_IV_HELD_CONSTANT_OVER_HORIZON_STICKY_STRIKE"
  | "DISCOUNT_RATE_HELD_CONSTANT_OVER_HORIZON"
  | "HISTORICAL_SCENARIOS_ASSUME_PAST_RETURNS_REPRESENTATIVE"
  | "SQRT_TIME_IID_APPROXIMATION"
  | "ANTITHETIC_VARIATES_PATHS_ARE_PAIRED_NOT_INDEPENDENT";

export type RiskMethod =
  | "HISTORICAL"
  | "PARAMETRIC_NORMAL"
  | "PARAMETRIC_STUDENT_T"
  | "MONTE_CARLO_GBM";

export interface RiskProvenance {
  readonly calculation_version: string;
  readonly estimator: string;
  readonly parameters: Readonly<Record<string, string | number | boolean | null>>;
  readonly inputs_sha256: string;
  readonly rng_algorithm: string | null;
  readonly seed: number | null;
  readonly software_versions: Readonly<Record<string, string>>;
  readonly source_references: readonly string[];
  readonly n_input: number;
  readonly n_used: number;
}

export type RiskStatus =
  | "VALID"
  | "DEGRADED"
  | "INSUFFICIENT_SAMPLE"
  | "INVALID_INPUT"
  | "UNAVAILABLE"
  | "UNSUPPORTED_ASSUMPTION";

export type RiskWarning =
  | "UNVERIFIED_RATE_PROVENANCE"
  | "RESEARCH_OVERRIDE_UNVERIFIED_RATE"
  | "RATE_TERM_MISMATCH"
  | "LOW_TAIL_SAMPLE"
  | "OVERLAPPING_RETURNS"
  | "BELOW_RECOMMENDED_SAMPLE"
  | "MC_CONVERGENCE_NOT_REACHED"
  | "MC_MEAN_OUTSIDE_ANALYTIC_CI";

export interface SimulationSummary {
  readonly status: RiskStatus;
  readonly warnings: readonly RiskWarning[];
  readonly disclosures: readonly RiskDisclosure[];
  readonly reason: string | null;
  readonly provenance: RiskProvenance;
  readonly measure: ProbabilityMeasure;
  readonly underlying_kind: UnderlyingKind;
  readonly is_simulation: true;
  readonly is_forecast: false;
  readonly s0: number;
  readonly drift_annual: number | null;
  readonly sigma_annual: number;
  readonly horizon_years: number;
  readonly time_basis: string;
  readonly n_paths: number;
  readonly n_steps: number;
  readonly antithetic: boolean;
  readonly mean_terminal: number | null;
  readonly std_terminal: number | null;
  readonly standard_error: number | null;
  readonly ci95_low: number | null;
  readonly ci95_high: number | null;
  readonly analytic_mean_terminal: number | null;
  readonly mean_z_score: number | null;
  readonly discount_factor: number | null;
  readonly quantiles: Readonly<Record<string, number>>;
  readonly max_drawdown_quantiles: Readonly<Record<string, number>>;
  readonly convergence: readonly ConvergencePoint[];
}

export interface StationarityTestResult {
  readonly status: AnalyticsStatus;
  readonly warnings: readonly AnalyticsWarning[];
  readonly disclosures: readonly AnalyticsDisclosure[];
  readonly reason: string | null;
  readonly provenance: AnalyticsProvenance;
  readonly n: number;
  readonly adf_stat: number | null;
  readonly adf_pvalue: number | null;
  readonly adf_used_lag: number | null;
  readonly kpss_stat: number | null;
  readonly kpss_pvalue: number | null;
  readonly kpss_pvalue_bound: string | null;
  readonly kpss_used_lag: number | null;
}

export interface StatisticsResponse {
  readonly data: DataWindowView;
  readonly return_type: ReturnType;
  readonly n_returns: number;
  readonly caveat: "DESCRIPTIVE_FEATURE_NOT_SIGNAL";
  readonly distribution: DistributionSummary;
  readonly autocorrelation: AutocorrelationResult;
  readonly stationarity: StationarityTestResult;
  readonly stationarity_series: "LOG_RETURNS";
  readonly hurst_dfa: HurstEstimate;
  readonly hurst_rs: HurstEstimate;
  readonly variance_ratio: VarianceRatioResult;
}

export type UnderlyingKind = "SPOT" | "FUTURES";

export interface VaRESResponse {
  readonly data: DataWindowView;
  readonly conventions: Readonly<Record<string, string>>;
  readonly result: VaRESResult;
  readonly simulation: SimulationSummary | null;
  readonly option_rates: Readonly<Record<string, RateProvenance>>;
}

export interface VaRESResult {
  readonly status: RiskStatus;
  readonly warnings: readonly RiskWarning[];
  readonly disclosures: readonly RiskDisclosure[];
  readonly reason: string | null;
  readonly provenance: RiskProvenance;
  readonly method: RiskMethod;
  readonly measure: ProbabilityMeasure;
  readonly confidence_level: number;
  readonly tail_probability: number;
  readonly horizon_method: HorizonMethod;
  readonly horizon_periods: number;
  readonly horizon_calendar_seconds: number;
  readonly var_loss: number | null;
  readonly es_loss: number | null;
  readonly var_ci_low: number | null;
  readonly var_ci_high: number | null;
  readonly es_standard_error: number | null;
  readonly n_scenarios: number;
  readonly n_tail: number;
  readonly mean_pnl: number | null;
  readonly portfolio_value_t0: number | null;
  readonly distribution_params: Readonly<Record<string, number>>;
  readonly ljung_box_pvalue: number | null;
  readonly outlier_count: number | null;
  readonly position_pnl: readonly PositionPnL[];
  readonly convergence: readonly ConvergencePoint[];
}

export interface VarianceRatioResult {
  readonly status: AnalyticsStatus;
  readonly warnings: readonly AnalyticsWarning[];
  readonly disclosures: readonly AnalyticsDisclosure[];
  readonly reason: string | null;
  readonly provenance: AnalyticsProvenance;
  readonly q: number;
  readonly n: number;
  readonly variance_ratio: number | null;
  readonly z_homoskedastic: number | null;
  readonly z_robust: number | null;
}

export type VerificationStatus = "VERIFIED" | "UNVERIFIED";

export interface VolatilityEstimate {
  readonly status: AnalyticsStatus;
  readonly warnings: readonly AnalyticsWarning[];
  readonly disclosures: readonly AnalyticsDisclosure[];
  readonly reason: string | null;
  readonly provenance: AnalyticsProvenance;
  readonly estimator: string;
  readonly sigma_annualized: number | null;
  readonly sigma_per_period: number | null;
  readonly periods_per_year: number;
  readonly time_basis: string;
  readonly n_returns: number;
  readonly window_start_utc: string | null;
  readonly window_end_utc: string | null;
}
