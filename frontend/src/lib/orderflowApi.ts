// Sprint 4 slice 4.4: client for the read-only order-flow API (slice 4.3). GET only.
//
// Contract (backend/app/api/v1/orderflow.py):
// - HTTP 200 with `status` OK / DEGRADED / UNAVAILABLE: returned as the envelope. UNAVAILABLE
//   is a normal answer (missing capability, entitlement, reference data or trades), not an error.
// - HTTP 422 `{"error", "message", "status": "INVALID_INPUT", "details": [...]}`: thrown as a
//   QuantApiError of kind INVALID_INPUT with the sanitized issues.
// - Anything else (500, network): thrown as SERVER_ERROR / NETWORK without the response body.

import { buildQuantQuery, getApiBaseUrl, QuantApiError, type QuantParams } from "./api";
import type {
  CVDEnvelope,
  FootprintEnvelope,
  LevelsEnvelope,
  ProfileEnvelope,
} from "./orderflowTypes";
import type { QuantValidationIssue } from "./quantTypes";

function issuesOf(details: unknown): QuantValidationIssue[] {
  if (!Array.isArray(details)) return [];
  return details.flatMap((item: unknown): QuantValidationIssue[] => {
    if (typeof item !== "object" || item === null) return [];
    const e = item as Record<string, unknown>;
    const loc = Array.isArray(e.loc) ? e.loc.map((p) => String(p)) : [];
    return [{ loc, msg: String(e.msg ?? ""), type: typeof e.type === "string" ? e.type : null }];
  });
}

function isEnvelope(value: unknown): value is { status: string; reasons: unknown } {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    (v.status === "OK" || v.status === "DEGRADED" || v.status === "UNAVAILABLE") &&
    Array.isArray(v.reasons)
  );
}

/** GET an order-flow path (relative to the API base, e.g. `/orderflow/footprint`). */
export async function fetchOrderFlow<T>(path: string, params: QuantParams): Promise<T> {
  const query = buildQuantQuery(params);
  const url = `${getApiBaseUrl()}${path}${query ? `?${query}` : ""}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
  } catch {
    throw new QuantApiError("Order-flow API unreachable", {
      httpStatus: 0,
      code: "NETWORK_ERROR",
      kind: "NETWORK",
    });
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.ok) {
    if (!isEnvelope(body)) {
      throw new QuantApiError("Order-flow response was not in the expected format", {
        httpStatus: response.status,
        code: "BAD_RESPONSE",
        kind: "SERVER_ERROR",
      });
    }
    return body as T;
  }
  if (response.status === 422 && typeof body === "object" && body !== null) {
    const b = body as Record<string, unknown>;
    if (typeof b.error === "string" && typeof b.message === "string") {
      throw new QuantApiError(b.message, {
        httpStatus: 422,
        code: b.error,
        kind: "INVALID_INPUT",
        issues: issuesOf(b.details),
      });
    }
  }
  throw new QuantApiError(`Order-flow request failed (HTTP ${response.status})`, {
    httpStatus: response.status,
    code: "HTTP_ERROR",
    kind: "SERVER_ERROR",
  });
}

export function fetchFootprint(params: QuantParams): Promise<FootprintEnvelope> {
  return fetchOrderFlow<FootprintEnvelope>("/orderflow/footprint", params);
}

export function fetchDelta(params: QuantParams): Promise<FootprintEnvelope> {
  return fetchOrderFlow<FootprintEnvelope>("/orderflow/delta", params);
}

export function fetchCvd(params: QuantParams): Promise<CVDEnvelope> {
  return fetchOrderFlow<CVDEnvelope>("/orderflow/cvd", params);
}

export function fetchVolumeProfile(params: QuantParams): Promise<ProfileEnvelope> {
  return fetchOrderFlow<ProfileEnvelope>("/volume-profile", params);
}

export function fetchVolumeProfileLevels(params: QuantParams): Promise<LevelsEnvelope> {
  return fetchOrderFlow<LevelsEnvelope>("/volume-profile/levels", params);
}
