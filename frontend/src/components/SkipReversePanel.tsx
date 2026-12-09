"use client";

import React, { useEffect, useState } from "react";
import { exitSkipReverse, fetchSkipReverse, SkipReverse } from "@/lib/api";
import { hhmm, McxAccountCards, McxAccountTables } from "@/components/McxAccount";

const STRAT: Record<string, string> = { PDH_BREAKOUT: "PDH call", PDL_BREAKDOWN: "PDL put", HV_ORB: "High Volume" };

/** Reverse Skips: each signal the main account skips buys the opposite option here, in its own paper account. */
export default function SkipReversePanel() {
  const [d, setD] = useState<SkipReverse | null>(null);
  const load = () => fetchSkipReverse().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  const chip = "px-2 py-0.5 rounded border";
  const pdh = d?.rules["PDH / PDL"];
  const hv = d?.rules["High Volume"];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-bold text-white text-lg">
          Reverse Skips <span className="text-mutedText font-normal text-sm">· a skipped signal buys the opposite option</span>
        </h2>
        <span className="text-[11px] font-mono text-mutedText">
          <span className="px-1.5 py-0.5 mr-2 rounded bg-warning/15 text-warning font-bold">PAPER ONLY</span>
          {!d ? "Loading…" : !d.enabled ? "OFF" : d.market_open ? "WATCHING" : "MARKET CLOSED"} · separate account
        </span>
      </div>

      <McxAccountCards d={d} />

      {d && (
        <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Skipped PDH call → buy ATM put</span>
            <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>Skipped PDL put → buy ATM call</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>Skipped High Volume → the opposite option</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
              Buys {d.entry_start}–{d.entry_cutoff} · ₹{Math.round(d.amount).toLocaleString("en-IN")} a trade · squared off {d.exit}
            </span>
            {pdh && (
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
                PDH/PDL: SL −{pdh.sl}% · target +{pdh.tgt}% · trail {d.trail.sl}% once +{d.trail.start}%
              </span>
            )}
            {hv && (
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
                High Volume: SL −{hv.sl}% · target +{hv.tgt}%
              </span>
            )}
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>One trade per stock and direction a day</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>Slippage &amp; statutory costs applied realistically</span>
          </div>
        </div>
      )}

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-sm text-white mb-2">
          Today&apos;s skips <span className="text-mutedText font-normal">· {d ? `${d.bought_today} bought of ${d.actions.length}` : "…"}</span>
        </h3>
        <div className="max-h-[22rem] overflow-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
              <tr>
                <th className="py-1 px-2">Time</th>
                <th className="py-1 px-2">Stock</th>
                <th className="py-1 px-2">Skipped</th>
                <th className="py-1 px-2">Because</th>
                <th className="py-1 px-2">Reverse option</th>
                <th className="py-1 px-2">What happened</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.actions ?? []).map((a, i) => (
                <tr key={`${a.at}-${a.symbol}-${i}`}>
                  <td className="py-1.5 px-2 whitespace-nowrap">{hhmm(a.at)}</td>
                  <td className="py-1.5 px-2 font-bold text-white">{a.symbol}</td>
                  <td className={`py-1.5 px-2 whitespace-nowrap ${a.skipped === "CE" ? "text-bullish" : "text-bearish"}`}>{STRAT[a.strategy] ?? a.strategy}</td>
                  <td className="py-1.5 px-2 text-mutedText">{a.reason}</td>
                  <td className={`py-1.5 px-2 whitespace-nowrap ${a.side === "CE" ? "text-bullish" : "text-bearish"}`}>{a.option ?? a.side}</td>
                  <td className={`py-1.5 px-2 ${a.action.startsWith("bought") ? "text-white" : "text-mutedText"}`}>{a.action}</td>
                </tr>
              ))}
              {d && d.actions.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-4 text-center text-mutedText">No skips yet today.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <McxAccountTables d={d} label="Reverse Skips" chartAccount="skiprev" exitFn={exitSkipReverse} reload={load} />

      <p className="text-[10px] text-mutedText">
        When the Paper Trading Terminal skips a PDH call, PDL put or High Volume signal (low volume, NIFTY rule, faded opening break, one per candle…),
        this account buys the opposite ATM option of the nearest expiry after today, at once, with that strategy&apos;s stop loss and target. A stock
        already held by the main account is no missed trade and is not reversed. Paper only: never sent to a broker. Compare with the Reversed column of
        Skipped Trades Result.
      </p>
    </div>
  );
}
