"use client";

import { useEffect, useState } from "react";

import {
  fetchContractDiscovery,
  fetchContractUnderlyings,
  fetchOptionChainScan,
} from "@/lib/api";
import type {
  ContractDiscoveryResult,
  OptionChainScanResult,
  UnderlyingIndexSpec,
} from "@/lib/types";

export function ContractCoveragePanel() {
  const [underlyings, setUnderlyings] = useState<UnderlyingIndexSpec[]>([]);
  const [baseSymbol, setBaseSymbol] = useState<string>("NIFTY");
  const [asOfDate, setAsOfDate] = useState<string>("");
  const [selectedExpiry, setSelectedExpiry] = useState<string>("");
  const [strikesAroundAtm, setStrikesAroundAtm] = useState<number>(2);
  const [referencePriceInput, setReferencePriceInput] = useState<string>("");
  const [includeExpired, setIncludeExpired] = useState<boolean>(true);
  const [cadenceSec, setCadenceSec] = useState<number>(60);

  const [discovery, setDiscovery] = useState<ContractDiscoveryResult | null>(null);
  const [scanResult, setScanResult] = useState<OptionChainScanResult | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    let active = true;
    fetchContractUnderlyings("NSE")
      .then((list) => {
        if (active && list.length > 0) {
          setUnderlyings(list);
          const first = list[0];
          if (first && !list.some((item) => item.base_symbol === baseSymbol)) {
            setBaseSymbol(first.base_symbol);
          }
        }
      })
      .catch(() => {
        // Fallback options render from current baseSymbol if endpoint not yet ready
      });
    return () => {
      active = false;
    };
  }, [baseSymbol]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setScanError(null);

    const refPriceClean = referencePriceInput.trim();
    fetchContractDiscovery({
      base_symbol: baseSymbol,
      as_of_date: asOfDate || undefined,
      expiry_date: selectedExpiry || undefined,
      strikes_above: strikesAroundAtm,
      strikes_below: strikesAroundAtm,
      reference_price: refPriceClean || undefined,
      include_expired: includeExpired,
    })
      .then((res) => {
        if (!active) return;
        setDiscovery(res);
        setError(null);

        const expiryForScan = selectedExpiry || res.selected_option_expiry || undefined;
        fetchOptionChainScan({
          base_symbol: baseSymbol,
          expiry_date: expiryForScan,
          cadence_sec: cadenceSec,
          strikes_around_atm: strikesAroundAtm,
          reference_price: refPriceClean || undefined,
          as_of_date: asOfDate || undefined,
        })
          .then((scanRes) => {
            if (active) {
              setScanResult(scanRes);
              setScanError(null);
            }
          })
          .catch((scanErr: unknown) => {
            if (active) {
              setScanResult(null);
              setScanError(
                scanErr instanceof Error ? scanErr.message : "Option-chain scan unavailable"
              );
            }
          });
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load F&O contract discovery");
          setDiscovery(null);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [
    baseSymbol,
    asOfDate,
    selectedExpiry,
    strikesAroundAtm,
    referencePriceInput,
    includeExpired,
    cadenceSec,
  ]);

  const symbolChoices =
    underlyings.length > 0 ? underlyings.map((u) => u.base_symbol) : ["NIFTY", "BANKNIFTY"];

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 rounded-lg border border-slate-800 bg-slate-900 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold text-slate-100">
              NSE F&amp;O Contract Discovery &amp; Option-Chain Scanner
            </h2>
            <p className="text-xs text-slate-400">
              Point-in-time contract master explorer, historical lot sizes, futures-options
              linkage, and capability-gated option-chain snapshots (zero pricing/Greeks in 3A).
            </p>
          </div>
          {discovery ? (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded bg-slate-800 px-2 py-1 font-mono text-slate-200">
                As-Of: {discovery.as_of_date}
              </span>
              <span
                className={`rounded px-2 py-1 font-semibold ${
                  discovery.active_lot_size?.verification_status === "VERIFIED"
                    ? "border border-emerald-500/40 bg-emerald-950/60 text-emerald-300"
                    : "border border-amber-500/40 bg-amber-950/60 text-amber-300"
                }`}
              >
                {discovery.active_lot_size?.verification_status ?? "UNVERIFIED"}
              </span>
            </div>
          ) : null}
        </div>

        <div className="grid gap-3 pt-2 md:grid-cols-3 lg:grid-cols-6">
          <label className="flex flex-col gap-1 text-xs text-slate-300">
            Underlying
            <select
              aria-label="Underlying Index"
              value={baseSymbol}
              onChange={(e) => {
                setBaseSymbol(e.target.value);
                setSelectedExpiry("");
              }}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            >
              {symbolChoices.map((sym) => (
                <option key={sym} value={sym}>
                  {sym}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-300">
            As-Of Date (UTC/IST)
            <input
              aria-label="As-Of Date"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-300">
            Option Expiry
            <select
              aria-label="Option Expiry"
              value={selectedExpiry}
              onChange={(e) => setSelectedExpiry(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            >
              <option value="">Nearest Active / Latest</option>
              {(discovery?.available_option_expiries ?? []).map((exp) => (
                <option key={exp} value={exp}>
                  {exp}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-300">
            ATM &plusmn; N Strikes
            <select
              aria-label="ATM Strikes Range"
              value={strikesAroundAtm}
              onChange={(e) => setStrikesAroundAtm(Number(e.target.value))}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            >
              {[1, 2, 3, 5, 10].map((n) => (
                <option key={n} value={n}>
                  ATM &plusmn; {n}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-300">
            Reference Spot (Optional)
            <input
              aria-label="Reference Spot Price"
              type="text"
              placeholder="Auto (point-in-time)"
              value={referencePriceInput}
              onChange={(e) => setReferencePriceInput(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-slate-300">
            Scanner Cadence
            <select
              aria-label="Scanner Cadence"
              value={cadenceSec}
              onChange={(e) => setCadenceSec(Number(e.target.value))}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            >
              <option value={60}>1m Baseline (60s)</option>
              <option value={300}>5m Coarse (300s)</option>
              <option value={5}>5s Sub-Minute</option>
              <option value={1}>1s Sub-Minute (Test Gate)</option>
            </select>
          </label>
        </div>

        <label className="inline-flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={includeExpired}
            onChange={(e) => setIncludeExpired(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-700 bg-slate-950"
          />
          Include historical expired futures and expired option series
        </label>
      </div>

      {loading ? (
        <p className="text-sm text-slate-400">Loading NSE contract discovery from backend...</p>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-4 text-sm text-rose-200"
        >
          Contract discovery unavailable: {error}
        </div>
      ) : null}

      {discovery ? (
        <>
          {discovery.unavailable_reasons.length > 0 ? (
            <div
              role="status"
              className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200"
            >
              <div className="font-semibold uppercase tracking-wide">
                Explicit Unavailable / Unverified Gaps
              </div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {discovery.unavailable_reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="grid gap-4 md:grid-cols-3">
            <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
              <div className="text-xs uppercase text-slate-400">Active Spec &amp; Expiry Rule</div>
              {discovery.active_spec_rule ? (
                <div className="mt-2 space-y-1 text-xs">
                  <div className="text-sm font-semibold text-slate-100">
                    {discovery.active_spec_rule.expiry_weekday} Expiry (
                    {discovery.active_spec_rule.weekly_enabled ? "Weekly + Monthly" : "Monthly/Quarterly Only"})
                  </div>
                  <div className="text-slate-300">
                    Holiday Rule: {discovery.active_spec_rule.holiday_adjustment_rule}
                  </div>
                  <div className="font-mono text-slate-400">
                    Ref: {discovery.active_spec_rule.source_circular_ref}
                  </div>
                </div>
              ) : (
                <div className="mt-2 text-xs text-amber-300">UNAVAILABLE / UNVERIFIED</div>
              )}
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
              <div className="text-xs uppercase text-slate-400">
                Effective Lot Size &amp; Monthly FUTIDX Tick
              </div>
              {discovery.active_lot_size ? (
                <div className="mt-2 space-y-1 text-xs">
                  <div className="text-xl font-bold text-slate-100">
                    {discovery.active_lot_size.lot_size} units
                  </div>
                  <div className="font-mono text-slate-300">
                    Circular: {discovery.active_lot_size.source_circular_ref ?? "UNVERIFIED"} (
                    {discovery.active_lot_size.expiry_cycle})
                  </div>
                  <div className="text-slate-400">
                    Window: {discovery.active_lot_size.effective_from} &rarr;{" "}
                    {discovery.active_lot_size.effective_to ?? "Present"}
                  </div>
                </div>
              ) : (
                <div className="mt-2 text-xs text-amber-300">
                  Contract-specific or UNVERIFIED for date (check per-contract rows below)
                </div>
              )}
              <div className="mt-2 border-t border-slate-800 pt-2 text-xs text-slate-300">
                FUTIDX Month Tick:{" "}
                {discovery.monthly_fut_tick_determination ? (
                  <span className="font-mono text-emerald-300">
                    {discovery.monthly_fut_tick_determination.determined_tick_size} (obs{" "}
                    {discovery.monthly_fut_tick_determination.observation_date}:{" "}
                    {discovery.monthly_fut_tick_determination.underlying_close_level})
                  </span>
                ) : (
                  <span className="text-amber-300">UNAVAILABLE (missing prior month close)</span>
                )}
              </div>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
              <div className="text-xs uppercase text-slate-400">ATM Master Resolution</div>
              <div className="mt-2 space-y-1 text-xs">
                <div className="text-xl font-bold text-slate-100">
                  {discovery.atm_resolution.atm_strike ?? "UNAVAILABLE"}
                </div>
                <div className="text-slate-300">
                  Ref Price: {discovery.atm_resolution.reference_price ?? "None"} (
                  {discovery.atm_resolution.reference_source})
                </div>
                <div className="text-slate-400">
                  Selected Strikes: {discovery.atm_resolution.selected_strikes.join(", ") || "None"}
                </div>
              </div>
            </div>
          </div>

          <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
            <h3 className="text-sm font-semibold text-slate-100">
              Futures Contracts ({discovery.futures_contracts.length})
            </h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="py-2 pr-3">Canonical Symbol</th>
                    <th className="py-2 pr-3">Role</th>
                    <th className="py-2 pr-3">Expiry</th>
                    <th className="py-2 pr-3">Cycle</th>
                    <th className="py-2 pr-3">Lot</th>
                    <th className="py-2 pr-3">Tick</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2">Provenance</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {discovery.futures_contracts.map((fut) => (
                    <tr key={fut.instrument_id}>
                      <td className="py-2 pr-3 font-mono text-slate-100">{fut.canonical_symbol}</td>
                      <td className="py-2 pr-3">
                        <span
                          className={`rounded px-1.5 py-0.5 font-semibold ${
                            fut.series_role === "EXPIRED"
                              ? "bg-slate-800 text-slate-300"
                              : "bg-sky-950 text-sky-300"
                          }`}
                        >
                          {fut.series_role}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-slate-300">{fut.expiry_date}</td>
                      <td className="py-2 pr-3 text-slate-300">{fut.expiry_cycle}</td>
                      <td className="py-2 pr-3 font-mono text-slate-200">{fut.lot_size}</td>
                      <td className="py-2 pr-3 font-mono text-slate-200">
                        {fut.tick_size}{" "}
                        <span
                          className={`ml-1 rounded px-1 py-0.5 text-[10px] ${
                            fut.tick_size_alignment_status === "MISMATCH"
                              ? "bg-rose-950 text-rose-300"
                              : fut.tick_size_alignment_status === "MATCHED_VERIFIED"
                                ? "bg-emerald-950 text-emerald-300"
                                : "bg-amber-950 text-amber-300"
                          }`}
                          title={fut.tick_size_alignment_notes}
                        >
                          {fut.tick_size_alignment_status}
                        </span>
                      </td>
                      <td className="py-2 pr-3">
                        {fut.verification_status}
                        {fut.is_synthetic ? " (SYNTHETIC)" : ""}
                      </td>
                      <td className="py-2 text-slate-400">
                        {fut.source_reference ?? fut.provider_id ?? "MASTER"}
                      </td>
                    </tr>
                  ))}
                  {discovery.futures_contracts.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="py-3 text-slate-500">
                        No futures contracts registered for this as-of date.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
              <h3 className="text-sm font-semibold text-emerald-300">
                Call Options (CE) &mdash; Expiry {discovery.selected_option_expiry ?? "N/A"} (
                {discovery.ce_contracts.length})
              </h3>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="py-1.5 pr-2">Strike</th>
                      <th className="py-1.5 pr-2">Canonical Symbol</th>
                      <th className="py-1.5 pr-2">Lot</th>
                      <th className="py-1.5 pr-2">Matched Futures</th>
                      <th className="py-1.5">Verify</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {discovery.ce_contracts.map((ce) => (
                      <tr key={ce.instrument_id}>
                        <td className="py-1.5 pr-2 font-mono font-semibold text-slate-100">
                          {ce.strike_price}
                        </td>
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {ce.canonical_symbol}
                        </td>
                        <td className="py-1.5 pr-2 font-mono text-slate-200">{ce.lot_size}</td>
                        <td className="py-1.5 pr-2 font-mono text-slate-400">
                          {ce.matched_futures_symbol ?? "N/A"}
                        </td>
                        <td className="py-1.5 text-slate-300">{ce.verification_status}</td>
                      </tr>
                    ))}
                    {discovery.ce_contracts.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-3 text-slate-500">
                          No CE option contracts matched master filters.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
              <h3 className="text-sm font-semibold text-rose-300">
                Put Options (PE) &mdash; Expiry {discovery.selected_option_expiry ?? "N/A"} (
                {discovery.pe_contracts.length})
              </h3>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="py-1.5 pr-2">Strike</th>
                      <th className="py-1.5 pr-2">Canonical Symbol</th>
                      <th className="py-1.5 pr-2">Lot</th>
                      <th className="py-1.5 pr-2">Matched Futures</th>
                      <th className="py-1.5">Verify</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {discovery.pe_contracts.map((pe) => (
                      <tr key={pe.instrument_id}>
                        <td className="py-1.5 pr-2 font-mono font-semibold text-slate-100">
                          {pe.strike_price}
                        </td>
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {pe.canonical_symbol}
                        </td>
                        <td className="py-1.5 pr-2 font-mono text-slate-200">{pe.lot_size}</td>
                        <td className="py-1.5 pr-2 font-mono text-slate-400">
                          {pe.matched_futures_symbol ?? "N/A"}
                        </td>
                        <td className="py-1.5 text-slate-300">{pe.verification_status}</td>
                      </tr>
                    ))}
                    {discovery.pe_contracts.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-3 text-slate-500">
                          No PE option contracts matched master filters.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
            <h3 className="text-sm font-semibold text-slate-100">
              Historical Lot Size Timeline &amp; Tick Size Rules ({discovery.underlying.base_symbol})
            </h3>
            <div className="mt-3 grid gap-4 lg:grid-cols-2">
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="py-1.5 pr-2">Cycle</th>
                      <th className="py-1.5 pr-2">Effective Window</th>
                      <th className="py-1.5 pr-2">Expiry Bounds</th>
                      <th className="py-1.5 pr-2">Lot</th>
                      <th className="py-1.5 pr-2">Circular</th>
                      <th className="py-1.5">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {discovery.lot_size_history.map((rev) => (
                      <tr
                        key={`${rev.base_symbol}-${rev.expiry_cycle}-${rev.effective_from}-${rev.contract_expiry_from ?? "all"}`}
                      >
                        <td className="py-1.5 pr-2 font-mono">{rev.expiry_cycle}</td>
                        <td className="py-1.5 pr-2 font-mono">
                          {rev.effective_from} &rarr; {rev.effective_to ?? "Present"}
                        </td>
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {rev.contract_expiry_from ?? "*"} &ndash; {rev.contract_expiry_to ?? "*"}
                        </td>
                        <td className="py-1.5 pr-2 font-mono font-semibold">{rev.lot_size}</td>
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {rev.source_circular_ref ?? "UNVERIFIED"}
                        </td>
                        <td className="py-1.5">{rev.verification_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="py-1.5 pr-2">Type</th>
                      <th className="py-1.5 pr-2">Index Slab</th>
                      <th className="py-1.5 pr-2">Tick Size</th>
                      <th className="py-1.5 pr-2">Circular</th>
                      <th className="py-1.5">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {discovery.active_tick_rules.map((tick) => (
                      <tr
                        key={`${tick.contract_type}-${tick.effective_from}-${tick.min_underlying_level}`}
                      >
                        <td className="py-1.5 pr-2 font-mono">{tick.contract_type}</td>
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {tick.min_underlying_level} &ndash; {tick.max_underlying_level ?? "Inf"}
                        </td>
                        <td className="py-1.5 pr-2 font-mono font-semibold">{tick.tick_size}</td>
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {tick.source_circular_ref ?? "UNVERIFIED"}
                        </td>
                        <td className="py-1.5">{tick.verification_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-100">
                Capability-Gated Option-Chain Scanner (Cadence {cadenceSec}s)
              </h3>
              {scanResult ? (
                <span className="text-xs text-slate-400">
                  Rows: {scanResult.total_rows} | Source: {scanResult.source_name ?? "Authorized Pool"}
                </span>
              ) : null}
            </div>

            {scanError ? (
              <div
                role="alert"
                className="mt-3 rounded border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200"
              >
                UNAVAILABLE (Fail-Closed Capability Gate): {scanError}
              </div>
            ) : null}

            {scanResult ? (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="py-1.5 pr-2">Exchange UTC</th>
                      <th className="py-1.5 pr-2">Expiry</th>
                      <th className="py-1.5 pr-2">Strike</th>
                      <th className="py-1.5 pr-2">Type</th>
                      <th className="py-1.5 pr-2">Spot</th>
                      <th className="py-1.5 pr-2">Bid / Ask / LTP</th>
                      <th className="py-1.5 pr-2">Vol / OI</th>
                      <th className="py-1.5 pr-2">Lot</th>
                      <th className="py-1.5 pr-2">QA Status</th>
                      <th className="py-1.5">Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {scanResult.rows.map((row) => (
                      <tr
                        key={`${row.canonical_symbol}-${row.ts_exchange_utc}-${row.source_id}`}
                      >
                        <td className="py-1.5 pr-2 font-mono text-slate-300">
                          {row.ts_exchange_utc}
                        </td>
                        <td className="py-1.5 pr-2 font-mono">{row.expiry_date}</td>
                        <td className="py-1.5 pr-2 font-mono font-semibold">{row.strike_price}</td>
                        <td className="py-1.5 pr-2 font-mono">{row.contract_type}</td>
                        <td className="py-1.5 pr-2 font-mono">{row.underlying_spot}</td>
                        <td className="py-1.5 pr-2 font-mono">
                          {row.bid_px ?? "-"} / {row.ask_px ?? "-"} / {row.last_px ?? "-"}
                        </td>
                        <td className="py-1.5 pr-2 font-mono">
                          {row.volume ?? "-"} / {row.open_interest ?? "-"}
                        </td>
                        <td className="py-1.5 pr-2 font-mono">
                          {row.historical_lot_size ?? "UNVERIFIED"} ({row.lot_size_source})
                        </td>
                        <td className="py-1.5 pr-2">
                          <span
                            className={`rounded px-1.5 py-0.5 font-semibold ${
                              row.data_quality_status === "CLEAN"
                                ? "bg-emerald-950 text-emerald-300"
                                : "bg-amber-950 text-amber-300"
                            }`}
                          >
                            {row.data_quality_status}
                          </span>
                        </td>
                        <td className="py-1.5 text-slate-300">
                          {row.source_name}
                          {row.is_synthetic ? " (SYNTHETIC)" : ""}
                        </td>
                      </tr>
                    ))}
                    {scanResult.rows.length === 0 ? (
                      <tr>
                        <td colSpan={10} className="py-3 text-slate-500">
                          {scanResult.unavailable_reason ?? "No committed option-chain rows available."}
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            ) : null}
          </section>
        </>
      ) : null}
    </div>
  );
}
