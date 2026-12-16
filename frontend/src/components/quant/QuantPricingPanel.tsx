"use client";

import { useState } from "react";

import { fetchQuantImpliedVolatility, fetchQuantPriceAndGreeks } from "@/lib/api";
import type {
  ImpliedVolatilityResponse,
  PriceAndGreeksResponse,
  PriceSource,
  PricingModel,
} from "@/lib/quantTypes";

import {
  Field,
  fmt,
  KeyValues,
  PanelFrame,
  pct,
  RateProvenanceCard,
  RequestStateView,
  ResultStatus,
  RunButton,
  SelectField,
  toUtcIso,
  ts,
  useQuantRequest,
} from "./QuantCommon";
import { EMPTY_RATE_INPUT, RateInputs, rateInputReady, rateParams } from "./QuantRateInputs";

const MODELS: readonly PricingModel[] = ["BLACK76", "BSM"];
const CONTRACTS = ["CE", "PE"] as const;
type OptionSide = (typeof CONTRACTS)[number];
const PRICE_SOURCES: readonly PriceSource[] = ["BBO_MID", "LTP_EXPLICIT", "EXPLICIT_PRICE"];

export function QuantPricingPanel() {
  const [model, setModel] = useState<PricingModel>("BLACK76");
  const [side, setSide] = useState<OptionSide>("CE");
  const [underlying, setUnderlying] = useState("");
  const [strike, setStrike] = useState("");
  const [pricingTs, setPricingTs] = useState("");
  const [expiryTs, setExpiryTs] = useState("");
  const [vol, setVol] = useState("");
  const [dividend, setDividend] = useState("");
  const [rate, setRate] = useState(EMPTY_RATE_INPUT);
  const [quoteTs, setQuoteTs] = useState("");
  const [priceSource, setPriceSource] = useState<PriceSource>("BBO_MID");
  const [bid, setBid] = useState("");
  const [ask, setAsk] = useState("");
  const [ltp, setLtp] = useState("");
  const [marketPrice, setMarketPrice] = useState("");
  const price = useQuantRequest<PriceAndGreeksResponse>();
  const iv = useQuantRequest<ImpliedVolatilityResponse>();

  const common = {
    model,
    contract_type: side,
    underlying: underlying.trim(),
    strike: strike.trim(),
    pricing_ts_utc: toUtcIso(pricingTs),
    expiry_ts_utc: toUtcIso(expiryTs),
    dividend_yield: model === "BSM" ? dividend.trim() : "",
    ...rateParams(rate),
  };
  const commonReady =
    Boolean(underlying.trim() && strike.trim() && pricingTs.trim() && expiryTs.trim()) &&
    rateInputReady(rate) &&
    (model !== "BSM" || Boolean(dividend.trim()));

  return (
    <PanelFrame
      title="Option Pricing, Greeks & Implied Volatility"
      subtitle="European Black-76 (futures) / BSM (spot) via the approved Slice 3B.1 engine. Greeks follow the documented conventions; IV uses the bracketed solver. Model values, not market quotes."
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <SelectField label="Model" value={model} options={MODELS} onChange={setModel} />
        <SelectField label="Option type" value={side} options={CONTRACTS} onChange={setSide} />
        <Field
          label="Underlying (F or S)"
          type="number"
          value={underlying}
          onChange={setUnderlying}
        />
        <Field label="Strike" type="number" value={strike} onChange={setStrike} />
        <Field
          label="Pricing time (UTC)"
          value={pricingTs}
          placeholder="2025-05-16T09:00:00Z"
          onChange={setPricingTs}
        />
        <Field
          label="Expiry time (UTC)"
          value={expiryTs}
          placeholder="2025-06-26T10:00:00Z"
          onChange={setExpiryTs}
        />
        {model === "BSM" ? (
          <Field
            label="Dividend yield (continuous)"
            type="number"
            value={dividend}
            onChange={setDividend}
          />
        ) : null}
      </div>
      <RateInputs value={rate} onChange={setRate} />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded border border-slate-800 p-3">
          <h3 className="text-sm font-semibold text-slate-200">Price & Greeks</h3>
          <Field
            label="Volatility (decimal, e.g. 0.15)"
            type="number"
            value={vol}
            onChange={setVol}
          />
          <RunButton
            label="Price option"
            disabled={!commonReady || !vol.trim() || price.state.phase === "loading"}
            onClick={() =>
              price.run(() => fetchQuantPriceAndGreeks({ ...common, volatility: vol.trim() }))
            }
          />
          <RequestStateView state={price.state} name="Option price">
            {(d) => (
              <>
                <ResultStatus
                  label="Valuation"
                  status={d.valuation.status}
                  reason={d.valuation.reason}
                  warnings={d.valuation.warnings}
                />
                <KeyValues
                  rows={[
                    ["Theoretical price (INR)", fmt(d.valuation.theoretical_price)],
                    ["Intrinsic value", fmt(d.valuation.intrinsic_value)],
                    ["Time to expiry (y, ACT/365F)", fmt(d.valuation.time_to_expiry_years, 6)],
                    ["Contract days", String(d.contract_days)],
                    ["Delta", fmt(d.valuation.greeks.delta)],
                    ["Gamma", fmt(d.valuation.greeks.gamma, 8)],
                    ["Theta / day", fmt(d.valuation.greeks.theta_daily)],
                    ["Vega / 1 vol pt", fmt(d.valuation.greeks.vega_1pct)],
                    ["Rho / 100 bp", fmt(d.valuation.greeks.rho_1pct)],
                    ["Calculation version", d.valuation.calculation_version],
                  ]}
                />
                <details className="text-xs text-slate-400">
                  <summary>Greek conventions</summary>
                  <KeyValues rows={Object.entries(d.greek_conventions)} />
                </details>
                {d.valuation.rate_provenance ? (
                  <RateProvenanceCard rate={d.valuation.rate_provenance} />
                ) : null}
              </>
            )}
          </RequestStateView>
        </div>

        <div className="space-y-3 rounded border border-slate-800 p-3">
          <h3 className="text-sm font-semibold text-slate-200">Implied volatility</h3>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Quote time (UTC)" value={quoteTs} onChange={setQuoteTs} />
            <SelectField
              label="Price source"
              value={priceSource}
              options={PRICE_SOURCES}
              onChange={setPriceSource}
            />
            {priceSource === "BBO_MID" ? (
              <>
                <Field label="Bid" type="number" value={bid} onChange={setBid} />
                <Field label="Ask" type="number" value={ask} onChange={setAsk} />
              </>
            ) : null}
            {priceSource === "LTP_EXPLICIT" ? (
              <Field label="LTP" type="number" value={ltp} onChange={setLtp} />
            ) : null}
            {priceSource === "EXPLICIT_PRICE" ? (
              <Field
                label="Market price"
                type="number"
                value={marketPrice}
                onChange={setMarketPrice}
              />
            ) : null}
          </div>
          <RunButton
            label="Solve implied volatility"
            disabled={!commonReady || !quoteTs.trim() || iv.state.phase === "loading"}
            onClick={() =>
              iv.run(() =>
                fetchQuantImpliedVolatility({
                  ...common,
                  quote_ts_utc: toUtcIso(quoteTs),
                  price_source: priceSource,
                  bid: priceSource === "BBO_MID" ? bid.trim() : "",
                  ask: priceSource === "BBO_MID" ? ask.trim() : "",
                  ltp: priceSource === "LTP_EXPLICIT" ? ltp.trim() : "",
                  market_price: priceSource === "EXPLICIT_PRICE" ? marketPrice.trim() : "",
                })
              )
            }
          />
          <RequestStateView state={iv.state} name="Implied volatility">
            {(d) => (
              <>
                <ResultStatus
                  label="IV"
                  status={d.result.status}
                  reason={d.result.reason}
                  warnings={d.result.warnings}
                />
                {d.quote_is_stale ? (
                  <p className="text-xs text-amber-300">
                    Quote is stale ({fmt(d.quote_age_seconds, 0)} s old at pricing time).
                  </p>
                ) : null}
                <KeyValues
                  rows={[
                    ["Implied volatility", pct(d.result.implied_vol)],
                    ["Market price used", fmt(d.result.market_price)],
                    ["Price source", d.result.price_source ?? "—"],
                    ["Quote time", ts(d.quote_ts_utc)],
                    [
                      "Solver iterations",
                      d.result.iterations === null ? "—" : String(d.result.iterations),
                    ],
                    ["Price residual", fmt(d.result.price_residual, 8)],
                  ]}
                />
                {d.result.rate_provenance ? (
                  <RateProvenanceCard rate={d.result.rate_provenance} />
                ) : null}
              </>
            )}
          </RequestStateView>
        </div>
      </div>
    </PanelFrame>
  );
}
