import type {
  CapabilityCoverageResponse,
  ContractDiscoveryResult,
  DataHealthResponse,
  HealthResponse,
  InstrumentExplorerResponse,
  OptionChainRowView,
  OptionChainScanResult,
  UnderlyingIndexSpec,
} from "./types";
import type {
  BacktestResponse,
  HistoricalVolatilityResponse,
  ImpliedVolatilityResponse,
  MonteCarloResponse,
  PriceAndGreeksResponse,
  QuantErrorEnvelope,
  QuantValidationIssue,
  RateResolveResponse,
  StatisticsResponse,
  VaRESResponse,
} from "./quantTypes";

const DEFAULT_API_BASE = "http://127.0.0.1:8000/api/v1";

export function getApiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_BASE_URL ?? DEFAULT_API_BASE;
}

async function fetchJson<T>(path: string): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const response = await fetch(url, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
  });

  if (!response.ok) {
    const bodyText = await response.text().catch(() => "");
    throw new Error(
      `API request failed (${response.status} ${response.statusText}) for ${path}${
        bodyText ? `: ${bodyText}` : ""
      }`
    );
  }
  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return fetchJson<HealthResponse>("/health");
}

export function fetchDataHealth(): Promise<DataHealthResponse> {
  return fetchJson<DataHealthResponse>("/data-health");
}

export function fetchDataCapabilities(): Promise<CapabilityCoverageResponse> {
  return fetchJson<CapabilityCoverageResponse>("/data-capabilities");
}

export function fetchInstruments(params?: {
  base_symbol?: string;
  asset_class?: string;
}): Promise<InstrumentExplorerResponse> {
  const qs = new URLSearchParams();
  if (params?.base_symbol) {
    qs.set("base_symbol", params.base_symbol);
  }
  if (params?.asset_class) {
    qs.set("asset_class", params.asset_class);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<InstrumentExplorerResponse>(`/instruments${suffix}`);
}

export function fetchOptionChain(cadenceSec: number): Promise<OptionChainRowView[]> {
  return fetchJson<OptionChainRowView[]>(
    `/market-data/option-chain?cadence_sec=${encodeURIComponent(String(cadenceSec))}`
  );
}

export function fetchContractUnderlyings(venue = "NSE"): Promise<UnderlyingIndexSpec[]> {
  return fetchJson<UnderlyingIndexSpec[]>(
    `/contracts/underlyings?venue=${encodeURIComponent(venue)}`
  );
}

export function fetchContractDiscovery(params: {
  base_symbol: string;
  as_of_date?: string;
  expiry_date?: string;
  strikes_above?: number;
  strikes_below?: number;
  reference_price?: string;
  include_expired?: boolean;
}): Promise<ContractDiscoveryResult> {
  const qs = new URLSearchParams();
  qs.set("base_symbol", params.base_symbol);
  if (params.as_of_date) qs.set("as_of_date", params.as_of_date);
  if (params.expiry_date) qs.set("expiry_date", params.expiry_date);
  if (params.strikes_above !== undefined) {
    qs.set("strikes_above", String(params.strikes_above));
  }
  if (params.strikes_below !== undefined) {
    qs.set("strikes_below", String(params.strikes_below));
  }
  if (params.reference_price) qs.set("reference_price", params.reference_price);
  if (params.include_expired !== undefined) {
    qs.set("include_expired", String(params.include_expired));
  }
  return fetchJson<ContractDiscoveryResult>(`/contracts/discover?${qs.toString()}`);
}

export function fetchOptionChainScan(params: {
  base_symbol: string;
  expiry_date?: string;
  cadence_sec: number;
  strikes_around_atm?: number;
  reference_price?: string;
  as_of_date?: string;
}): Promise<OptionChainScanResult> {
  const qs = new URLSearchParams();
  qs.set("base_symbol", params.base_symbol);
  qs.set("cadence_sec", String(params.cadence_sec));
  if (params.expiry_date) qs.set("expiry_date", params.expiry_date);
  if (params.strikes_around_atm !== undefined) {
    qs.set("strikes_around_atm", String(params.strikes_around_atm));
  }
  if (params.reference_price) qs.set("reference_price", params.reference_price);
  if (params.as_of_date) qs.set("as_of_date", params.as_of_date);
  return fetchJson<OptionChainScanResult>(`/contracts/option-chain/scan?${qs.toString()}`);
}

// --------------------------------------------------------------------------------------------
// Sprint 3B.5 read-only quant analytics (`/api/v1/quant`). GET only; nothing is written.
// --------------------------------------------------------------------------------------------

/** A structured `/quant` failure. `kind` separates bad requests from missing data/entitlements. */
export class QuantApiError extends Error {
  readonly httpStatus: number;
  readonly code: string;
  readonly kind: "INVALID_INPUT" | "UNAVAILABLE" | "SERVER_ERROR" | "NETWORK";
  readonly issues: readonly QuantValidationIssue[];

  constructor(
    message: string,
    options: {
      httpStatus: number;
      code: string;
      kind: QuantApiError["kind"];
      issues?: readonly QuantValidationIssue[];
    }
  ) {
    super(message);
    this.name = "QuantApiError";
    this.httpStatus = options.httpStatus;
    this.code = options.code;
    this.kind = options.kind;
    this.issues = options.issues ?? [];
  }
}

export type QuantParamValue = string | number | boolean | readonly string[] | null | undefined;
export type QuantParams = Readonly<Record<string, QuantParamValue>>;

function isEnvelope(value: unknown): value is QuantErrorEnvelope {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.error === "string" && typeof v.message === "string";
}

function issuesOf(envelope: QuantErrorEnvelope): QuantValidationIssue[] {
  const raw = envelope.details?.["errors"];
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((item: unknown): QuantValidationIssue[] => {
    if (typeof item !== "object" || item === null) return [];
    const e = item as Record<string, unknown>;
    const loc = Array.isArray(e.loc) ? e.loc.map((p) => String(p)) : [];
    return [{ loc, msg: String(e.msg ?? ""), type: typeof e.type === "string" ? e.type : null }];
  });
}

/** Build a query string; empty / undefined values are omitted, never defaulted. */
export function buildQuantQuery(params: QuantParams): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) qs.append(key, String(item));
    } else {
      qs.set(key, String(value));
    }
  }
  return qs.toString();
}

export async function fetchQuant<T>(path: string, params: QuantParams): Promise<T> {
  const query = buildQuantQuery(params);
  const url = `${getApiBaseUrl()}/quant${path}${query ? `?${query}` : ""}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
  } catch {
    throw new QuantApiError("Analytics API unreachable", {
      httpStatus: 0,
      code: "NETWORK_ERROR",
      kind: "NETWORK",
    });
  }
  if (response.ok) {
    return (await response.json()) as T;
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.status === 422 && isEnvelope(body)) {
    throw new QuantApiError(body.message, {
      httpStatus: 422,
      code: body.error,
      kind: body.status === "UNAVAILABLE" ? "UNAVAILABLE" : "INVALID_INPUT",
      issues: issuesOf(body),
    });
  }
  throw new QuantApiError(`Analytics request failed (HTTP ${response.status})`, {
    httpStatus: response.status,
    code: isEnvelope(body) ? body.error : "HTTP_ERROR",
    kind: "SERVER_ERROR",
  });
}

export function fetchQuantRate(params: QuantParams): Promise<RateResolveResponse> {
  return fetchQuant<RateResolveResponse>("/rates/resolve", params);
}

export function fetchQuantPriceAndGreeks(params: QuantParams): Promise<PriceAndGreeksResponse> {
  return fetchQuant<PriceAndGreeksResponse>("/options/price-and-greeks", params);
}

export function fetchQuantImpliedVolatility(
  params: QuantParams
): Promise<ImpliedVolatilityResponse> {
  return fetchQuant<ImpliedVolatilityResponse>("/options/implied-volatility", params);
}

export function fetchQuantHistoricalVolatility(
  params: QuantParams
): Promise<HistoricalVolatilityResponse> {
  return fetchQuant<HistoricalVolatilityResponse>("/volatility/historical", params);
}

export function fetchQuantStatistics(params: QuantParams): Promise<StatisticsResponse> {
  return fetchQuant<StatisticsResponse>("/statistics/series", params);
}

export function fetchQuantMonteCarlo(params: QuantParams): Promise<MonteCarloResponse> {
  return fetchQuant<MonteCarloResponse>("/monte-carlo/simulate", params);
}

export function fetchQuantVarEs(params: QuantParams): Promise<VaRESResponse> {
  return fetchQuant<VaRESResponse>("/risk/var-es", params);
}

export function fetchQuantBacktest(params: QuantParams): Promise<BacktestResponse> {
  return fetchQuant<BacktestResponse>("/risk/backtest", params);
}
