"use client";

import { useEffect, useState } from "react";

import { fetchDataCapabilities } from "@/lib/api";
import type { CapabilityCoverageResponse } from "@/lib/types";

const STATUS_STYLE: Record<string, string> = {
  AVAILABLE_OBSERVED: "border-emerald-700 bg-emerald-950 text-emerald-200",
  AVAILABLE_INFERRED: "border-amber-700 bg-amber-950 text-amber-200",
  UNAVAILABLE: "border-rose-800 bg-rose-950 text-rose-300",
};

export function CapabilityCoveragePanel() {
  const [data, setData] = useState<CapabilityCoverageResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchDataCapabilities()
      .then((res) => {
        if (active) {
          setData(res);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load capabilities");
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return <p className="text-sm text-slate-400">Loading Capability Coverage Matrix...</p>;
  }

  if (error || !data) {
    return (
      <div
        role="alert"
        className="rounded border border-rose-800 bg-rose-950/60 p-4 text-sm text-rose-200"
      >
        Capability Coverage unavailable: {error ?? "No response"}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Capability Coverage Dashboard</h1>
        <p className="text-sm text-slate-400">
          Verified OHLCV, L1, L2, and L3 capabilities per data source. Unsupported features fail
          closed as UNAVAILABLE.
        </p>
      </div>

      {data.sources.length === 0 ? (
        <p className="text-sm text-slate-400">No data capability profiles registered.</p>
      ) : (
        <div className="space-y-4">
          {data.sources.map((src) => (
            <section
              key={src.source_id}
              className="rounded border border-slate-800 bg-slate-900 p-4"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold text-white">{src.provider_name}</h2>
                  <span className="rounded border border-cyan-700 bg-cyan-950 px-2 py-0.5 font-mono text-xs text-cyan-200">
                    Tier: {src.capability_tier}
                  </span>
                  {src.is_synthetic ? (
                    <span className="rounded border border-amber-700 bg-amber-950 px-2 py-0.5 text-xs font-semibold text-amber-200">
                      SYNTHETIC
                    </span>
                  ) : null}
                </div>
                <div className="flex flex-wrap gap-3 text-xs text-slate-300">
                  <span>Aggressor: {src.aggressor_classification_mode}</span>
                  <span>Depth Levels: {src.depth_levels}</span>
                  <span>L3 Events: {src.order_event_stream_available ? "Yes" : "No"}</span>
                  <span>
                    Option Chain:{" "}
                    {src.option_chain_available
                      ? `Yes (${src.supported_option_chain_cadences_sec.map((c) => `${c}s`).join(", ")})`
                      : "UNAVAILABLE"}
                  </span>
                  <span className="text-cyan-300">
                    Capability Verification: {src.capability_verification_status}
                  </span>
                  <span
                    className={
                      src.contractual_approval_status === "APPROVED" && src.entitlement_active
                        ? "text-emerald-300"
                        : "text-rose-300"
                    }
                  >
                    Contractual Approval: {src.contractual_approval_status}
                    {src.entitlement_active ? "" : " (INACTIVE)"}
                  </span>
                  <span>Storage: {src.permitted_storage ? "Permitted" : "Blocked"}</span>
                  <span>Display: {src.permitted_display ? "Permitted" : "Blocked"}</span>
                </div>
              </div>

              {src.has_unresolved_sequence_gaps ? (
                <div className="mb-3 rounded border border-rose-700 bg-rose-950/70 px-3 py-2 text-xs text-rose-200">
                  UNRESOLVED SEQUENCE GAP: Stream invalidated until explicit resynchronization for:{" "}
                  {src.unresolved_sequence_gap_streams &&
                  src.unresolved_sequence_gap_streams.length > 0
                    ? src.unresolved_sequence_gap_streams
                        .map((s) => `${s.dataset_type} (${s.canonical_symbol})`)
                        .join(", ")
                    : src.unresolved_sequence_gap_symbols.join(", ")}
                </div>
              ) : null}

              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {src.features.map((feat) => (
                  <div
                    key={feat.feature}
                    className={`rounded border px-3 py-2 text-xs ${
                      STATUS_STYLE[feat.status] ?? "border-slate-700 bg-slate-950 text-slate-200"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 font-mono font-semibold">
                      <span>{feat.feature}</span>
                      <span>{feat.status}</span>
                    </div>
                    {feat.reason ? <p className="mt-1 opacity-90">{feat.reason}</p> : null}
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
