// Sprint 4 slice 4.4: response types of the read-only order-flow API (slice 4.3).
// `/api/v1/orderflow/{footprint,delta,cvd}` and `/api/v1/volume-profile[/levels]`.
// Prices are integer minor units (paise); exact rationals arrive as decimal strings.

export type OrderFlowStatus = "OK" | "DEGRADED" | "UNAVAILABLE";

/** Where the data came from. `null` when the request failed before the source was resolved. */
export interface OrderFlowProvenance {
  readonly canonical_symbol: string;
  readonly source_id: string;
  readonly provider_name: string;
  readonly capability_tier: string;
  readonly entitlement_id: string;
  readonly is_synthetic: boolean;
  readonly facade_version: string;
}

/** Common envelope of every order-flow response; `result` is null when UNAVAILABLE. */
export interface OrderFlowEnvelope<R> {
  readonly status: OrderFlowStatus;
  readonly reasons: readonly string[];
  readonly request: Readonly<Record<string, unknown>>;
  readonly provenance: OrderFlowProvenance | null;
  readonly result: R | null;
  readonly failed_session_date?: string;
}

/** Fields every engine result carries (spec §9). */
export interface EngineResultBase {
  readonly status: OrderFlowStatus;
  readonly reasons: readonly string[];
  readonly capability_tier: string;
  readonly input_hash: string;
  readonly is_synthetic: boolean;
  readonly calculation_version: string;
}

export interface SessionView {
  readonly session_date: string;
  readonly session_type: string;
  readonly regular_start_utc: string;
  readonly regular_end_utc: string;
  readonly tick_minor: number;
  readonly lot_size: number;
  readonly tick_verified: boolean;
  readonly lot_size_verified: boolean;
}

export interface FootprintLevelView {
  readonly k: number;
  readonly price_minor: number;
  readonly buy_volume: number;
  readonly sell_volume: number;
  readonly unknown_volume: number;
  readonly delta: number;
  readonly buy_imbalance: boolean;
  readonly sell_imbalance: boolean;
  readonly unknown_at_buy_test_level: number;
  readonly unknown_at_sell_test_level: number;
}

export interface StackedImbalanceView {
  readonly direction: string;
  readonly k_low: number;
  readonly k_high: number;
  readonly length: number;
}

export interface FootprintBarView {
  readonly start_utc: string;
  readonly end_utc: string;
  readonly buy_volume: number;
  readonly sell_volume: number;
  readonly unknown_volume: number;
  readonly total_volume: number;
  readonly delta: number;
  readonly delta_ratio: string | null;
  readonly high_minor: number | null;
  readonly low_minor: number | null;
  readonly flags: readonly string[];
  /** Absent on `/orderflow/delta` (bars only). */
  readonly levels?: readonly FootprintLevelView[];
  readonly stacks?: readonly StackedImbalanceView[];
}

export interface FootprintResultView extends EngineResultBase {
  readonly canonical_symbol: string | null;
  readonly session: SessionView | null;
  readonly tick_minor: number | null;
  readonly bars: readonly FootprintBarView[];
  readonly inference_methods: Readonly<Record<string, string>>;
  readonly method_volumes: Readonly<Record<string, number>>;
  readonly unknown_share: string | null;
  readonly source_coverage: Readonly<Record<string, number>>;
  readonly parameters: Readonly<Record<string, unknown>>;
}

export interface CVDPointView {
  readonly session_date: string;
  readonly start_utc: string;
  readonly end_utc: string;
  readonly buy_volume: number;
  readonly sell_volume: number;
  readonly unknown_volume: number;
  readonly delta: number;
  readonly delta_ratio: string | null;
  readonly cvd: number;
  readonly cumulative_unknown: number;
  readonly high_minor: number | null;
  readonly low_minor: number | null;
  readonly bearish_divergence: boolean | null;
  readonly bullish_divergence: boolean | null;
  readonly flags: readonly string[];
}

export interface CVDResultView extends EngineResultBase {
  readonly canonical_symbol: string | null;
  readonly anchor_utc: string | null;
  readonly span_sessions: boolean;
  readonly lookback: number;
  readonly points: readonly CVDPointView[];
  readonly inference_methods: Readonly<Record<string, string>>;
  readonly unknown_share: string | null;
  readonly source_coverage: Readonly<Record<string, number>>;
  readonly parameters: Readonly<Record<string, unknown>>;
}

export interface ExcludedSession {
  readonly session_date: string;
  readonly reason: string;
}

export interface CVDEnvelope extends OrderFlowEnvelope<CVDResultView> {
  readonly excluded_sessions?: readonly ExcludedSession[];
  readonly effective_anchor?: string | null;
}

export type ProfileFidelity = "EXACT_TICK" | "INFERRED_COARSE";

export interface ProfileLevelView {
  readonly k: number;
  readonly price_minor: number;
  readonly volume: number;
}

export interface ValueAreaView {
  readonly poc_minor: number;
  readonly vah_minor: number;
  readonly val_minor: number;
  readonly volume: number;
  readonly target: number;
}

export interface VolumeNodeView {
  readonly price_minor: number;
  readonly smoothed_volume: string;
  readonly prominence: string;
}

/** Fields shared by the full profile and the `/levels` summary. */
export interface ProfileSummaryView extends EngineResultBase {
  readonly profile_fidelity: ProfileFidelity;
  readonly grid_minor: number | null;
  readonly total_volume: number;
  readonly value_area: ValueAreaView | null;
  readonly hvn: readonly VolumeNodeView[];
  readonly lvn: readonly VolumeNodeView[];
  readonly nodes_status: OrderFlowStatus;
  readonly nodes_reasons: readonly string[];
  readonly developing: boolean;
}

export interface ProfileResultView extends ProfileSummaryView {
  readonly canonical_symbol: string | null;
  readonly levels: readonly ProfileLevelView[];
  readonly inference_methods: Readonly<Record<string, string>>;
  readonly unknown_share: string | null;
  readonly source_coverage: Readonly<Record<string, number>>;
  readonly parameters: Readonly<Record<string, unknown>>;
}

export interface InitialBalanceView extends EngineResultBase {
  readonly high_minor: number | null;
  readonly low_minor: number | null;
  readonly start_utc: string | null;
  readonly end_utc: string | null;
  readonly developing: boolean;
}

export interface LevelsEnvelope extends OrderFlowEnvelope<ProfileSummaryView> {
  readonly initial_balance?: InitialBalanceView | null;
  readonly initial_balance_reasons?: readonly string[];
  readonly previous_session_date?: string | null;
  readonly value_area_migration?: string | null;
  readonly migration_status?: OrderFlowStatus;
  readonly migration_reasons?: readonly string[];
  readonly poc_shift_minor?: number | null;
}

export type FootprintEnvelope = OrderFlowEnvelope<FootprintResultView>;
export type ProfileEnvelope = OrderFlowEnvelope<ProfileResultView>;
