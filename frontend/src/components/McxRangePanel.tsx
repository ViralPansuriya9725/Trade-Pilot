"use client";

import React, { useEffect, useState } from "react";
import { exitMcxRange, fetchMcxRange, McxRange, McxRangeSymbol, setMcxRangeSettings } from "@/lib/api";
import { day, daysLeft, hhmm, McxAccountCards, McxAccountTables, MCX_NAMES } from "@/components/McxAccount";
import McxSettingsPanel from "@/components/McxSettingsPanel";

const num = (v: number | null) => (v === null ? "—" : v.toLocaleString("en-IN"));

function phaseChip(c: McxRangeSymbol, d: McxRange): { text: string; cls: string } {
  const grey = "bg-surfaceHover text-mutedText";
  switch (c.phase) {
    case "WAITING": return { text: `Range starts ${d.range_start}`, cls: grey };
    case "FORMING": return { text: `Range forming until ${d.range_end}`, cls: "bg-warning/15 text-warning" };
    case "WATCHING": return { text: "Watching for a break", cls: "bg-bullish/15 text-bullish" };
    case "SIGNAL": return { text: "Signal, not bought", cls: "bg-warning/15 text-warning" };
    case "TRADED": return { text: "Traded today", cls: "bg-bullish/15 text-bullish" };
    case "NO_RANGE": return { text: "Range incomplete, no trade", cls: grey };
    case "ERROR": return { text: "Error", cls: "bg-bearish/15 text-bearish" };
    default: return { text: "Done for today", cls: grey };
  }
}

/** MCX evening range break: paper only, with its own account, positions and trade record. */
export default function McxRangePanel() {
  const [d, setD] = useState<McxRange | null>(null);
  const load = () => fetchMcxRange().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const chip = "px-2 py-0.5 rounded border";
  return (
    <div className="space-y-4">
      <McxAccountCards d={d} />
      {d && <McxSettingsPanel current={d.settings} onSaved={load} save={setMcxRangeSettings} />}

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">
            MCX Range Break{" "}
            <span className="text-mutedText font-normal text-sm">
              {d ? `· ${d.range_start}–${d.range_end} range, 15m closes, EMA ${d.ema}` : ""}
            </span>
          </h3>
          <span className="text-[11px] font-mono text-mutedText">
            <span className="px-2 py-0.5 mr-1.5 rounded bg-surfaceHover border border-surfaceBorder" title="This strategy never places real orders">
              PAPER ONLY
            </span>
            {!d ? "Loading…" : !d.enabled ? "OFF" : d.market_open ? "MCX open" : "MCX closed"} · separate account
          </span>
        </div>
        {d && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
            <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>Close above range + above EMA {d.ema} → ATM call</span>
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Close below range + below EMA {d.ema} → ATM put</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>First break of each side · one trade per commodity per day</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>No buys after {d.last_entry}</span>
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Stop loss −{d.settings.sl_pct}% premium</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
              {d.settings.target_pct > 0 ? `Target +${d.settings.target_pct}%` : "No target"} ·{" "}
              {d.carry_symbols?.length
                ? `${d.carry_symbols.join(", ")} carried overnight until the stop loss or expiry day (an opposite signal buys alongside) · others squared off ${d.exit}`
                : `squared off ${d.exit}`}
            </span>
          </div>
        )}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {d?.symbols.map((c) => {
            const p = phaseChip(c, d);
            const above = c.price !== null && c.ema !== null && c.price > c.ema;
            return (
              <div key={c.symbol} className="rounded border border-surfaceBorder p-3 text-xs font-mono">
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="font-bold text-white text-sm">{MCX_NAMES[c.symbol] ?? c.symbol}</span>
                  <span className={`px-2 py-0.5 rounded font-bold text-[10px] ${p.cls}`}>{p.text}</span>
                </div>
                {c.error && <div className="text-warning">{c.error}</div>}
                {c.price !== null && (
                  <div className="text-mutedText space-y-0.5">
                    <div>
                      Future {c.future} · <span className="text-white">{num(c.price)}</span> at {hhmm(c.bar_close ?? undefined)}
                    </div>
                    <div>
                      Range <span className="text-bullish">{num(c.high)}</span> / <span className="text-bearish">{num(c.low)}</span>
                    </div>
                    <div>
                      EMA {d.ema} <span className="text-white">{num(c.ema)}</span> ·{" "}
                      <span className={above ? "text-bullish" : "text-bearish"}>{above ? "above: calls only" : "below: puts only"}</span>
                    </div>
                  </div>
                )}
                <div className="mt-1 text-mutedText">
                  Option expiry{" "}
                  {c.option_expiry ? (
                    <span className="text-warning font-bold">
                      {day(c.option_expiry)} ({daysLeft(c.option_expiry)}d)
                    </span>
                  ) : (
                    <span className="text-bearish">none for this setting</span>
                  )}
                </div>
                <div className="mt-2 pt-2 border-t border-surfaceBorder text-[10px] text-mutedText space-y-0.5">
                  {c.breaks.length === 0 && "No break today"}
                  {c.breaks.map((b) => (
                    <div key={b.at}>
                      {hhmm(b.at)}{" "}
                      <span className={b.side === "CE" ? "text-bullish font-bold" : "text-bearish font-bold"}>{b.side === "CE" ? "CALL" : "PUT"}</span> @{" "}
                      {num(b.price)} · {b.action}
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <McxAccountTables d={d} label="MCX Range Break" chartAccount="mcxrb" exitFn={exitMcxRange} reload={load} />

      <p className="text-[10px] text-mutedText">
        Paper only: this strategy never places real orders, even with Live Trading ON. It reads the future each option follows; a candle counts about
        50 seconds after it closes, once its final price is confirmed. Its own ₹10 lakh paper account and trade record (data/mcx_range/). Settings:
        MCX_RB_* in .env.
      </p>
    </div>
  );
}
