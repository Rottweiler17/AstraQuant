"use client";

import { useEffect, useState } from "react";

import { fetchDataHealth } from "@/lib/api";
import type { DataHealthResponse } from "@/lib/types";

export function DataHealthPanel() {
  const [data, setData] = useState<DataHealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchDataHealth()
      .then((res) => {
        if (active) {
          setData(res);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load data health");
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
    return <p className="text-sm text-slate-400">Loading Data Health from backend...</p>;
  }

  if (error || !data) {
    return (
      <div
        role="alert"
        className="rounded border border-rose-800 bg-rose-950/60 p-4 text-sm text-rose-200"
      >
        Data Health unavailable: {error ?? "No response"}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">Data Health Dashboard</h1>
          <p className="text-sm text-slate-400">
            Database readiness, SHA-256 batch audit, QA events, and DuckDB Parquet archive status.
          </p>
        </div>
        {data.contains_synthetic_data ? (
          <span className="rounded border border-amber-600 bg-amber-950 px-3 py-1 text-xs font-semibold text-amber-200">
            SYNTHETIC DATASETS PRESENT
          </span>
        ) : null}
      </div>

      <section className="grid gap-4 sm:grid-cols-4">
        <div className="rounded border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs uppercase text-slate-400">Overall Status</p>
          <p className="mt-1 text-lg font-semibold text-cyan-300">{data.status.toUpperCase()}</p>
        </div>
        <div className="rounded border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs uppercase text-slate-400">Database & TimescaleDB</p>
          <p className="mt-1 text-lg font-semibold text-white">
            {data.database.dialect} ({data.database.status})
          </p>
          <p className="text-xs text-slate-400">
            TimescaleDB:{" "}
            {data.database.timescaledb_installed
              ? `v${data.database.timescaledb_version ?? "installed"}`
              : "not active"}
          </p>
        </div>
        <div className="rounded border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs uppercase text-slate-400">Ingestion Batches</p>
          <p className="mt-1 text-lg font-semibold text-white">{data.total_batches}</p>
        </div>
        <div className="rounded border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs uppercase text-slate-400">QA Anomalies Logged</p>
          <p className="mt-1 text-lg font-semibold text-white">{data.total_quality_events}</p>
        </div>
      </section>

      {(data.orphaned_batch_count ?? 0) > 0 ||
      (data.incomplete_batch_count ?? 0) > 0 ||
      (data.missing_committed_file_count ?? 0) > 0 ? (
        <div
          role="status"
          className="rounded border border-rose-700 bg-rose-950/70 p-4 text-xs text-rose-200"
        >
          <p className="font-semibold uppercase">
            UNCOMMITTED / ORPHANED PARQUET ARTIFACTS DETECTED (EXCLUDED FROM QUERIES)
          </p>
          <p className="mt-1">
            Orphaned files: {data.orphaned_batch_count ?? 0} | Incomplete DB batches:{" "}
            {data.incomplete_batch_count ?? 0} | Missing committed files:{" "}
            {data.missing_committed_file_count ?? 0}
          </p>
          {data.orphaned_files && data.orphaned_files.length > 0 ? (
            <ul className="mt-2 list-disc space-y-1 pl-4 font-mono">
              {data.orphaned_files.map((orf) => (
                <li key={orf.relative_path}>
                  [{orf.status}] {orf.relative_path} ({orf.size_bytes} B)
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <section className="rounded border border-slate-800 bg-slate-900 p-4">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
          Parquet Analytical Archive (DuckDB)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
              <tr>
                <th className="py-2 pr-4">Dataset Type</th>
                <th className="py-2 pr-4">Files</th>
                <th className="py-2 pr-4">Rows</th>
                <th className="py-2">Min / Max Epoch (ns)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {data.parquet_datasets.map((ds) => (
                <tr key={ds.dataset_type}>
                  <td className="py-2 pr-4 font-mono text-cyan-200">{ds.dataset_type}</td>
                  <td className="py-2 pr-4">{ds.file_count}</td>
                  <td className="py-2 pr-4">{ds.row_count}</td>
                  <td className="py-2 font-mono text-xs text-slate-400">
                    {ds.min_ts_exchange_ns ?? "—"} / {ds.max_ts_exchange_ns ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rounded border border-slate-800 bg-slate-900 p-4">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
          Ingestion Batches & SHA-256 Checksums
        </h2>
        {data.batches.length === 0 ? (
          <p className="text-sm text-slate-400">No ingestion batches recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Provider</th>
                  <th className="py-2 pr-4">Tier</th>
                  <th className="py-2 pr-4">Backend</th>
                  <th className="py-2 pr-4">Rows</th>
                  <th className="py-2 pr-4">SHA-256</th>
                  <th className="py-2">Target URI</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {data.batches.map((b) => (
                  <tr key={b.batch_id}>
                    <td className="py-2 pr-4">
                      <span className="font-medium text-white">{b.provider_name}</span>
                      {b.is_synthetic ? (
                        <span className="ml-2 rounded border border-amber-700 bg-amber-950 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                          SYNTHETIC
                        </span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-4 font-mono text-xs">{b.capability_tier}</td>
                    <td className="py-2 pr-4 font-mono text-xs">{b.storage_backend}</td>
                    <td className="py-2 pr-4">{b.row_count}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-400">
                      {b.checksum_sha256.slice(0, 16)}...
                    </td>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-300">
                      {b.storage_uri}
                      {b.publication_status && b.publication_status !== "COMMITTED"
                        ? ` [${b.publication_status}]`
                        : ""}
                      {b.file_manifest && b.file_manifest.length > 1
                        ? ` (${b.file_manifest.length} partitions)`
                        : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded border border-slate-800 bg-slate-900 p-4">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
          Data Quality Events
        </h2>
        {data.quality_events.length === 0 ? (
          <p className="text-sm text-emerald-300">Zero data-quality anomalies recorded.</p>
        ) : (
          <div className="space-y-2">
            {data.quality_events.map((ev) => (
              <div
                key={ev.quality_event_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950 px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-semibold text-amber-300">[{ev.severity}]</span>{" "}
                  <span className="font-mono text-white">{ev.event_type}</span>{" "}
                  {ev.canonical_symbol ? (
                    <span className="font-mono text-cyan-300">({ev.canonical_symbol})</span>
                  ) : null}{" "}
                  — {ev.description}{" "}
                  <span className="ml-1 rounded border border-slate-700 px-1 py-0.5 text-[10px] text-slate-300">
                    {ev.recovery_status}
                  </span>
                </div>
                <span className="text-slate-400">{ev.provider_name}</span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
