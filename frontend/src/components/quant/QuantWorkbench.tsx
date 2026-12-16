"use client";

import { useState } from "react";

import { Field, type DataContext } from "./QuantCommon";
import { QuantMonteCarloPanel } from "./QuantMonteCarloPanel";
import { QuantPricingPanel } from "./QuantPricingPanel";
import { QuantRiskPanel } from "./QuantRiskPanel";
import { QuantStatisticsPanel } from "./QuantStatisticsPanel";
import { QuantVolatilityPanel } from "./QuantVolatilityPanel";

/** Sprint 3B.5 analytics workbench: read-only views over the approved Slice 3B engines. */
export function QuantWorkbench() {
  const [ctx, setCtx] = useState<DataContext>({
    canonical_symbol: "",
    source_id: "",
    as_of_utc: "",
    timeframe: "1d",
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Quant Analytics</h1>
        <p className="text-sm text-slate-400">
          Research analytics only. Every value comes from the backend engines on request; nothing is
          pre-computed, cached or simulated in the browser. No orders, no execution.
        </p>
      </div>

      <section
        aria-label="Data context"
        className="space-y-2 rounded border border-cyan-900 bg-slate-900 p-4"
      >
        <h2 className="text-sm font-semibold uppercase tracking-wider text-cyan-300">
          Data context (volatility, statistics, VaR/ES, backtest)
        </h2>
        <p className="text-xs text-slate-400">
          Bars are read at or before the as-of time from an entitled source only. Missing data or
          entitlement is reported as unavailable, never filled in.
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <Field
            label="Instrument (canonical symbol)"
            value={ctx.canonical_symbol}
            onChange={(canonical_symbol) => setCtx({ ...ctx, canonical_symbol })}
          />
          <Field
            label="Data source id"
            value={ctx.source_id}
            onChange={(source_id) => setCtx({ ...ctx, source_id })}
          />
          <Field
            label="Data as of (UTC)"
            value={ctx.as_of_utc}
            placeholder="2025-05-16T10:00:00Z"
            onChange={(as_of_utc) => setCtx({ ...ctx, as_of_utc })}
          />
          <Field
            label="Timeframe"
            value={ctx.timeframe}
            onChange={(timeframe) => setCtx({ ...ctx, timeframe })}
          />
        </div>
      </section>

      <QuantPricingPanel />
      <QuantVolatilityPanel ctx={ctx} />
      <QuantStatisticsPanel ctx={ctx} />
      <QuantMonteCarloPanel />
      <QuantRiskPanel ctx={ctx} />
    </div>
  );
}
