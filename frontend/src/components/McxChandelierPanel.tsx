"use client";

import React, { useEffect, useState } from "react";
import { exitMcxChandelier, fetchMcxChandelier, McxChandelier, setMcxChandelierSettings } from "@/lib/api";
import { day, daysLeft, hhmm, McxAccountCards, McxAccountTables, MCX_NAMES as NAMES } from "@/components/McxAccount";
import McxSettingsPanel from "@/components/McxSettingsPanel";

/**
 * MCX Gold / Silver / Crude auto-trading on the Chandelier Exit signal, in its own paper account
 * (own capital, positions and trade record, separate from the main auto trades).
 */
export default function McxChandelierPanel() {
  const [d, setD] = useState<McxChandelier | null>(null);
  const load = () => fetchMcxChandelier().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="space-y-4">
      <McxAccountCards d={d} />

      {/* Trade size, capital, stop loss, target: like the Paper Trading Terminal's Trade Size panel */}
      {d && <McxSettingsPanel current={d.settings} onSaved={load} save={setMcxChandelierSettings} />}

      {/* Strategy + each commodity's current state */}
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">
            MCX Chandelier Exit{" "}
            <span className="text-mutedText font-normal text-sm">
              · auto-trade {d ? `${d.timeframe} · ATR ${d.atr_length} × ${d.atr_mult}${d.use_close ? " on close" : ""}` : ""}
            </span>
          </h3>
          <span className="text-[11px] font-mono text-mutedText">
            {d?.live?.real ? (
              <span className="px-2 py-0.5 mr-1.5 rounded bg-bearish text-onAccent font-black animate-pulse">LIVE · REAL MONEY</span>
            ) : (
              <span className="px-2 py-0.5 mr-1.5 rounded bg-surfaceHover border border-surfaceBorder" title="Pick it under Brokers → Live Trading → Real-money panels">
                PAPER{d?.live?.picked ? " (live when Live Trading is ON)" : ""}
              </span>
            )}
            {!d ? "Loading…" : !d.enabled ? "OFF" : d.market_open ? "MCX open" : "MCX closed"} · separate account, not in the main auto trades
          </span>
        </div>
        {d && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
            <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">Buy → ATM call</span>
            <span className="px-2 py-0.5 rounded bg-bearish/10 text-bearish border border-bearish/30">Sell → ATM put</span>
            <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Opposite signal exits</span>
            <span className="px-2 py-0.5 rounded bg-bearish/10 text-bearish border border-bearish/30">Stop loss −{d.settings.sl_pct}% premium</span>
            {d.settings.target_pct > 0 && (
              <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">Target +{d.settings.target_pct}%</span>
            )}
            <span className="px-2 py-0.5 rounded bg-warning/10 text-warning border border-warning/30">
              Expiry:{" "}
              {d.settings.expiry_mode === "NEAREST" ? "nearest" : d.settings.expiry_mode === "NEXT" ? "next" : `nearest ${d.settings.min_days}+ days away`}
            </span>
            <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">
              {d.settings.mode === "LOTS" ? `${d.settings.lots} lot${d.settings.lots > 1 ? "s" : ""}` : `₹${d.settings.amount.toLocaleString("en-IN")}`} per trade · squared off {d.eod_exit}
            </span>
          </div>
        )}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {(d?.symbols ?? []).map((c) => {
            const long = c.direction === "LONG";
            return (
              <div key={c.symbol} className="rounded border border-surfaceBorder p-3 text-xs font-mono">
                <div className="flex items-center justify-between mb-1">
                  <span className="font-bold text-white text-sm">{NAMES[c.symbol] ?? c.symbol}</span>
                  {c.direction && (
                    <span className={`px-2 py-0.5 rounded font-bold ${long ? "bg-bullish/15 text-bullish" : "bg-bearish/15 text-bearish"}`}>
                      {long ? "LONG" : "SHORT"}
                    </span>
                  )}
                </div>
                {c.error ? (
                  <div className="text-warning">{c.error}</div>
                ) : c.price ? (
                  <div className="text-mutedText space-y-0.5">
                    <div>
                      Future {c.future} · <span className="text-white">{c.price.toLocaleString("en-IN")}</span> at {hhmm(c.bar_close)}
                    </div>
                    <div>
                      {long ? "Long" : "Short"} stop{" "}
                      <span className={long ? "text-bullish" : "text-bearish"}>{c.stop?.toLocaleString("en-IN") ?? "—"}</span>
                    </div>
                  </div>
                ) : (
                  <div className="text-mutedText">Waiting for the first bar…</div>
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
                  {(c.option_expiries ?? []).filter((e) => e !== c.option_expiry).length > 0 && (
                    <span className="text-[10px]"> · others {(c.option_expiries ?? []).filter((e) => e !== c.option_expiry).slice(0, 2).map(day).join(", ")}</span>
                  )}
                </div>
                {c.signals.length > 0 ? (
                  <div className="mt-2 pt-2 border-t border-surfaceBorder space-y-0.5">
                    {c.signals.slice(0, 3).map((g, i) => (
                      <div key={i} className="text-[10px] text-mutedText">
                        {hhmm(g.at)} <span className={g.signal === "BUY" ? "text-bullish font-bold" : "text-bearish font-bold"}>{g.signal}</span> @{" "}
                        {g.price.toLocaleString("en-IN")} · {g.action}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="mt-2 pt-2 border-t border-surfaceBorder text-[10px] text-mutedText">No signal since TradePilot started</div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      <McxAccountTables d={d} label="MCX Chandelier" chartAccount="mcx" exitFn={exitMcxChandelier} reload={load} />

      <p className="text-[10px] text-mutedText">
        Chandelier Exit (everget, GPL-3.0) on the future each option follows; a bar counts about 50 seconds after it closes, once its final price is confirmed. Its own ₹10 lakh paper account and
        trade record (data/mcx_chandelier/), not counted in the main auto trades. Real orders only if Live Trading is ON with
        &quot;Automatic strategies&quot; ticked. Settings: MCX_CE_* in .env.
      </p>
    </div>
  );
}
