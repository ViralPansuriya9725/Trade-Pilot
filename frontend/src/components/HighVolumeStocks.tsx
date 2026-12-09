"use client";

import React, { useEffect, useState } from "react";
import { fetchHighVolume, HighVolume } from "@/lib/api";

/** High-volume F&O stocks right now: calls side (stock up), puts side (stock down). Display only.
 *  Shown on the High Volume BTST tab (moved from the Paper Trading Terminal). */
export default function HighVolumeStocks() {
  const [highVolume, setHighVolume] = useState<HighVolume | null>(null);
  useEffect(() => {
    const load = () => fetchHighVolume().then(setHighVolume).catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white">
          High Volume Stocks <span className="text-mutedText font-normal">· volume ≥ {highVolume?.min_rvol ?? 1.5}× normal for the time of day</span>
        </h3>
        <span className="text-[11px] text-mutedText font-mono">
          {highVolume ? `${highVolume.stocks_tracked} F&O stocks tracked · updated ${highVolume.updated}` : "Loading…"}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
        <span className="text-mutedText">Auto-trade:</span>
        {highVolume?.auto_trade?.enabled ? (
          <>
            <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Volume ≥ {highVolume.auto_trade.min_rvol}×</span>
            <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Breaks 09:15–09:30 high (call) / low (put)</span>
            {highVolume.auto_trade.require_nifty && (
              <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">
                {highVolume.auto_trade.nifty_calls === false ? "Puts: NIFTY below open"
                  : highVolume.auto_trade.nifty_puts === false ? "Calls: NIFTY above open"
                  : "NIFTY same way"}
              </span>
            )}
            <span className="px-2 py-0.5 rounded bg-bearish/10 text-bearish border border-bearish/30">Stop loss −{highVolume.auto_trade.sl_pct}%</span>
            <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">Target +{highVolume.auto_trade.target_pct}%</span>
            {highVolume.auto_trade.runner && (
              <span className="px-2 py-0.5 rounded bg-warning/10 text-warning border border-warning/30">
                Book {highVolume.auto_trade.runner.book_pct}%, trail the rest{highVolume.auto_trade.runner.carry ? " (BTST)" : ""}
              </span>
            )}
            <span className="text-mutedText">· 1 trade per stock per day</span>
          </>
        ) : (
          <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Off</span>
        )}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {([
          ["CALLS · stock up on the day", "text-bullish", highVolume?.calls ?? []],
          ["PUTS · stock down on the day", "text-bearish", highVolume?.puts ?? []],
        ] as const).map(([title, tone, rows]) => (
          <div key={title} className="min-w-0">
            <div className={`text-xs font-bold mb-2 ${tone}`}>{title} ({rows.length}) <span className="text-mutedText font-normal">· highest volume first</span></div>
            <div className="max-h-64 overflow-y-auto">
              <table className="w-full text-left text-xs font-mono">
                <thead className="text-mutedText">
                  <tr>
                    <th className="py-1 px-2" title="When the stock first turned high-volume today">Time</th>
                    <th className="py-1 px-2">Stock</th>
                    <th className="py-1 px-2 text-right">Price</th>
                    <th className="py-1 px-2 text-right">Change</th>
                    <th className="py-1 px-2 text-right">Volume</th>
                    <th className="py-1 px-2" title="Above previous-day high / below previous-day low, and when it broke out">Level · breakout time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surfaceBorder">
                  {rows.map((r) => (
                    <tr key={r.symbol}>
                      <td className="py-1.5 px-2 text-mutedText tabular-nums">{r.since}</td>
                      <td className="py-1.5 px-2 font-bold text-white whitespace-nowrap">
                        {r.symbol}
                        {r.traded && (
                          <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-bullish/15 text-bullish" title="Bought today: 3x volume + opening-range break">BOUGHT</span>
                        )}
                      </td>
                      <td className="py-1.5 px-2 text-right tabular-nums">{r.ltp.toFixed(2)}</td>
                      <td className={`py-1.5 px-2 text-right tabular-nums ${r.change_pct >= 0 ? "text-bullish" : "text-bearish"}`}>
                        {r.change_pct >= 0 ? "+" : ""}{r.change_pct.toFixed(2)}%
                      </td>
                      <td className="py-1.5 px-2 text-right tabular-nums text-warning font-bold">{r.rvol.toFixed(2)}×</td>
                      <td className="py-1.5 px-2">
                        <span className={`px-1.5 rounded text-[10px] ${
                          r.level === "Above PDH" ? "bg-bullish/10 text-bullish" : r.level === "Below PDL" ? "bg-bearish/10 text-bearish" : "text-mutedText"
                        }`}>{r.level === "Levels loading" ? "Levels loading…" : r.level}</span>
                        {r.breakout && (
                          <span
                            className="ml-1.5 text-white tabular-nums"
                            title={r.breakout.exact ? "Breakout time, seen live" : "Breakout in the 5-min bar starting at this time (before TradePilot was watching)"}
                          >
                            {r.breakout.exact ? "" : "~"}{r.breakout.time}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                  {rows.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-3 px-2 text-mutedText">No stock above the volume threshold right now.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
