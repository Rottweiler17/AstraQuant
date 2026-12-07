"use client";

import { useEffect, useState } from "react";

import { fetchInstruments, fetchOptionChain } from "@/lib/api";
import type { InstrumentExplorerResponse, OptionChainRowView } from "@/lib/types";

export function InstrumentExplorerPanel() {
  const [symbolFilter, setSymbolFilter] = useState<string>("");
  const [assetFilter, setAssetFilter] = useState<string>("");
  const [cadenceSec, setCadenceSec] = useState<number>(60);
  const [explorer, setExplorer] = useState<InstrumentExplorerResponse | null>(null);
  const [optionChain, setOptionChain] = useState<OptionChainRowView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([
      fetchInstruments({
        base_symbol: symbolFilter || undefined,
        asset_class: assetFilter || undefined,
      }),
      fetchOptionChain(cadenceSec),
    ])
      .then(([instRes, chainRes]) => {
        if (active) {
          setExplorer(instRes);
          setOptionChain(chainRes);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load instruments");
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
  }, [symbolFilter, assetFilter, cadenceSec]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">Instrument Master Explorer</h1>
          <p className="text-sm text-slate-400">
            Canonical NSE instruments, historical lot sizes, exchange sessions, and option-chain
            snapshots.
          </p>
        </div>

        <div className="flex flex-wrap gap-3">
          <label className="text-xs text-slate-300">
            Base Symbol
            <select
              aria-label="Base Symbol Filter"
              value={symbolFilter}
              onChange={(e) => setSymbolFilter(e.target.value)}
              className="mt-1 block rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-sm text-white"
            >
              <option value="">All Symbols</option>
              <option value="NIFTY">NIFTY</option>
              <option value="BANKNIFTY">BANKNIFTY</option>
            </select>
          </label>

          <label className="text-xs text-slate-300">
            Asset Class
            <select
              aria-label="Asset Class Filter"
              value={assetFilter}
              onChange={(e) => setAssetFilter(e.target.value)}
              className="mt-1 block rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-sm text-white"
            >
              <option value="">All Classes</option>
              <option value="INDEX">INDEX</option>
              <option value="FUTURE">FUTURE</option>
              <option value="OPTION">OPTION</option>
            </select>
          </label>

          <label className="text-xs text-slate-300">
            Option-Chain Cadence
            <select
              aria-label="Option-Chain Cadence"
              value={String(cadenceSec)}
              onChange={(e) => setCadenceSec(Number(e.target.value))}
              className="mt-1 block rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-sm text-white"
            >
              <option value="60">1m Baseline (60s)</option>
              <option value="300">5m (300s)</option>
              <option value="10">10s Sub-Minute (Parquet)</option>
            </select>
          </label>
        </div>
      </div>

      {loading ? <p className="text-sm text-slate-400">Loading Instrument Master...</p> : null}

      {error ? (
        <div
          role="alert"
          className="rounded border border-rose-800 bg-rose-950/60 p-4 text-sm text-rose-200"
        >
          Instrument Explorer unavailable: {error}
        </div>
      ) : null}

      {explorer ? (
        <>
          <section className="rounded border border-slate-800 bg-slate-900 p-4">
            <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
              Canonical Instruments ({explorer.instruments.length})
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                  <tr>
                    <th className="py-2 pr-4">Canonical Symbol</th>
                    <th className="py-2 pr-4">Class</th>
                    <th className="py-2 pr-4">Expiry</th>
                    <th className="py-2 pr-4">Strike</th>
                    <th className="py-2 pr-4">Tick</th>
                    <th className="py-2">Lot Size</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {explorer.instruments.map((inst) => (
                    <tr key={inst.instrument_id}>
                      <td className="py-2 pr-4 font-mono text-xs text-cyan-200">
                        {inst.canonical_symbol}
                        {inst.is_synthetic ? (
                          <span className="ml-2 rounded border border-amber-700 bg-amber-950 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                            SYNTHETIC
                          </span>
                        ) : null}
                      </td>
                      <td className="py-2 pr-4">{inst.asset_class}</td>
                      <td className="py-2 pr-4 font-mono text-xs">{inst.expiry_date ?? "—"}</td>
                      <td className="py-2 pr-4 font-mono text-xs">{inst.strike_price ?? "—"}</td>
                      <td className="py-2 pr-4 font-mono text-xs">{inst.tick_size}</td>
                      <td className="py-2 font-mono text-xs">{inst.lot_size ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="rounded border border-slate-800 bg-slate-900 p-4">
            <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
              Option-Chain Snapshots ({optionChain.length} rows @ {cadenceSec}s)
            </h2>
            {optionChain.length === 0 ? (
              <p className="text-sm text-slate-400">No option-chain rows for selected cadence.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                    <tr>
                      <th className="py-2 pr-4">Timestamp (UTC)</th>
                      <th className="py-2 pr-4">Symbol</th>
                      <th className="py-2 pr-4">Type</th>
                      <th className="py-2 pr-4">Strike</th>
                      <th className="py-2 pr-4">Bid / Ask</th>
                      <th className="py-2 pr-4">Backend</th>
                      <th className="py-2">Provider</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {optionChain.map((row, idx) => (
                      <tr key={`${row.canonical_symbol}-${row.ts_exchange_utc}-${idx}`}>
                        <td className="py-2 pr-4 font-mono text-xs">{row.ts_exchange_utc}</td>
                        <td className="py-2 pr-4 font-mono text-xs text-cyan-200">
                          {row.canonical_symbol}
                        </td>
                        <td className="py-2 pr-4">{row.contract_type}</td>
                        <td className="py-2 pr-4 font-mono text-xs">{row.strike_price}</td>
                        <td className="py-2 pr-4 font-mono text-xs">
                          {row.bid_px ?? "—"} / {row.ask_px ?? "—"}
                        </td>
                        <td className="py-2 pr-4 font-mono text-xs">{row.storage_backend}</td>
                        <td className="py-2 text-xs">
                          {row.provider_name}
                          {row.is_synthetic ? (
                            <span className="ml-1.5 rounded border border-amber-700 bg-amber-950 px-1 py-0.5 text-[10px] font-semibold text-amber-300">
                              SYNTHETIC
                            </span>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
