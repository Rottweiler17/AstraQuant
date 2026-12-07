import type {
  CapabilityCoverageResponse,
  DataHealthResponse,
  HealthResponse,
  InstrumentExplorerResponse,
  OptionChainRowView,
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
