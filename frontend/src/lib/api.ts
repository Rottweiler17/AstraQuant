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
