"use client";

import React, { useEffect, useState } from "react";
import {
  exitMcxCross,
  fetchMcxCross,
  McxCross,
  McxCrossSymbol,
  setMcxCrossActive,
  setMcxCrossRange,
  setMcxCrossSettings,
  setMcxCrossTimeframe,
} from "@/lib/api";
import { day, daysLeft, hhmm, McxAccountCards, McxAccountTables, MCX_NAMES } from "@/components/McxAccount";
import McxSettingsPanel from "@/components/McxSettingsPanel";

const num = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toLocaleString("en-IN"));

/** Low / high price range for one commodity (blank = no limit). */
function RangeEditor({ c, onSaved, notify }: { c: McxCrossSymbol; onSaved: () => void; notify: (m: string) => void }) {
  const [low, setLow] = useState(c.range.low?.toString() ?? "");
  const [high, setHigh] = useState(c.range.high?.toString() ?? "");
  const [editing, setEditing] = useState(false);
  const save = (lo: string, hi: string) =>
    setMcxCrossRange(c.symbol, lo.trim() ? Number(lo) : null, hi.trim() ? Number(hi) : null)
      .then((r) => (notify(r.message), setEditing(false), onSaved()))
      .catch((e) => notify(e.message));
  const set = c.range.low !== null || c.range.high !== null;

  if (!editing)
    return (
      <div className="flex items-center justify-between gap-2">
        <span>
          Price range{" "}
          {set ? (
            <span className="text-white">
              {c.range.low !== null ? num(c.range.low) : "any"} – {c.range.high !== null ? num(c.range.high) : "any"}
            </span>
          ) : (
            <span>none (every cross)</span>
          )}
          {set && c.in_range !== null && (
            <span className={c.in_range ? "text-bullish" : "text-warning"}> · {c.in_range ? "inside: will buy" : "outside: no buys"}</span>
          )}
        </span>
        <button
          onClick={() => (setLow(c.range.low?.toString() ?? ""), setHigh(c.range.high?.toString() ?? ""), setEditing(true))}
          className="px-1.5 py-0.5 rounded border border-surfaceBorder hover:text-white hover:border-bullish/50 text-[10px]"
        >
          {set ? "Change" : "Set range"}
        </button>
      </div>
    );
  const box = "w-24 bg-background border border-surfaceBorder rounded px-1.5 py-0.5 text-white";
  return (
    <div className="flex flex-wrap items-center gap-1">
      <input value={low} onChange={(e) => setLow(e.target.value)} placeholder="low" inputMode="decimal" className={box} />
      –
      <input value={high} onChange={(e) => setHigh(e.target.value)} placeholder="high" inputMode="decimal" className={box} />
      <button onClick={() => save(low, high)} className="px-1.5 py-0.5 rounded bg-bullish/15 text-bullish border border-bullish/40 text-[10px] font-bold">
        Save
      </button>
      {set && (
        <button onClick={() => save("", "")} className="px-1.5 py-0.5 rounded border border-surfaceBorder text-[10px]" title="Trade every cross">
          Clear
        </button>
      )}
      <button onClick={() => setEditing(false)} className="text-[10px]">
        Cancel
      </button>
    </div>
  );
}

/** MCX EMA 9 / SMA 50 cross inside a price range: paper only, with its own account. */
export default function McxCrossPanel() {
  const [d, setD] = useState<McxCross | null>(null);
  const [msg, setMsg] = useState("");
  const load = () => fetchMcxCross().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  const notify = (m: string) => {
    setMsg(m);
    setTimeout(() => setMsg(""), 6000);
  };
  const closePanel = () => {
    if (!d) return;
    const n = d.positions.length;
    if (!window.confirm(`Close MCX EMA Cross?\n\n${n ? `Its ${n} open trade(s) will be sold now at the current price, and n` : "N"}o new trades will be taken on any commodity until you press Resume.`)) return;
    setMcxCrossActive(false).then((r) => (notify(r.message), load())).catch((e) => notify(e.message));
  };
  const resumePanel = () => setMcxCrossActive(true).then((r) => (notify(r.message), load())).catch((e) => notify(e.message));

  const chip = "px-2 py-0.5 rounded border";
  const fastName = d ? `EMA ${d.fast}` : "EMA";
  const slowName = d ? `${d.slow_kind === "sma" ? "SMA" : "EMA"} ${d.slow}` : "EMA";
  return (
    <div className="space-y-4">
      <McxAccountCards d={d} />
      {d && <McxSettingsPanel current={d.settings} onSaved={load} save={setMcxCrossSettings} />}

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">
            MCX {fastName} / {slowName} Cross <span className="text-mutedText font-normal text-sm">· {d?.timeframe ?? "1h"} closes, in your price range</span>
          </h3>
          {d && (
            <label className="flex items-center gap-1.5 text-[11px] font-mono text-mutedText">
              Timeframe
              <select
                value={d.timeframe}
                onChange={(e) => setMcxCrossTimeframe(e.target.value).then((r) => (notify(r.message), load())).catch((er) => notify(er.message))}
                className="bg-background border border-surfaceBorder rounded px-2 py-1 text-white"
                title="Candle size for both lines. Backtest (gold + silver + crude, held overnight) shown with each."
              >
                {d.timeframes.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.value} · backtest {t.backtest}
                  </option>
                ))}
              </select>
            </label>
          )}
          <span className="text-[11px] font-mono text-mutedText">
            <span className="px-2 py-0.5 mr-1.5 rounded bg-surfaceHover border border-surfaceBorder" title="This strategy never places real orders">
              PAPER ONLY
            </span>
            {!d ? "Loading…" : !d.enabled ? "OFF" : !d.active ? "CLOSED FROM PANEL" : d.market_open ? "MCX open" : "MCX closed"} · separate account
          </span>
          {d &&
            (d.active ? (
              <button onClick={closePanel} className="px-3 py-1 rounded border border-bearish/50 bg-bearish/10 text-bearish text-[11px] font-mono font-bold"
                title="Sell this panel's open trade(s) now and take no new MCX cross trades until you resume">
                ✕ Close MCX cross
              </button>
            ) : (
              <button onClick={resumePanel} className="px-3 py-1 rounded border border-bullish/50 bg-bullish/10 text-bullish text-[11px] font-mono font-bold"
                title="Let MCX cross trade again from the next confirmed cross">
                ▶ Resume MCX cross
              </button>
            ))}
        </div>
        {d && !d.active && (
          <div className="mb-2 px-3 py-2 rounded border border-bearish/40 bg-bearish/10 text-[11px] font-mono text-bearish">
            MCX EMA Cross is closed: no open trades and no new trades on any commodity. Press Resume to trade it again.
          </div>
        )}
        {msg && <div className="mb-2 text-[11px] font-mono text-bullish">{msg}</div>}
        {d && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
            <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>
              {fastName} crosses above {slowName} → close put, buy ATM call
            </span>
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>
              {fastName} crosses below {slowName} → close call, buy ATM put
            </span>
            <span className={`${chip} bg-warning/10 text-warning border-warning/30`}>Buys only inside each commodity&apos;s price range</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
              Buys {d.first_entry}–{d.last_entry}
            </span>
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Stop loss −{d.settings.sl_pct}% premium</span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
              {d.settings.target_pct > 0 ? `Target +${d.settings.target_pct}%` : "No target"} ·{" "}
              {d.carry ? "held overnight until the opposite cross, stop loss or expiry day" : `squared off ${d.exit}`}
            </span>
          </div>
        )}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {d?.symbols.map((c) => {
            const up = c.trend === "UP";
            return (
              <div key={c.symbol} className="rounded border border-surfaceBorder p-3 text-xs font-mono">
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="font-bold text-white text-sm">{MCX_NAMES[c.symbol] ?? c.symbol}</span>
                  {c.trend && (
                    <span className={`px-2 py-0.5 rounded font-bold text-[10px] ${up ? "bg-bullish/15 text-bullish" : "bg-bearish/15 text-bearish"}`}>
                      {up ? `${fastName} above: calls side` : `${fastName} below: puts side`}
                    </span>
                  )}
                </div>
                {c.error && <div className="text-warning">{c.error}</div>}
                <div className="text-mutedText space-y-0.5">
                  {c.price !== null && (
                    <>
                      <div>
                        Future {c.future} · <span className="text-white">{num(c.price)}</span> at {hhmm(c.bar_close ?? undefined)}
                      </div>
                      <div>
                        {fastName} <span className="text-white">{num(c.fast)}</span> · {slowName} <span className="text-white">{num(c.slow)}</span>
                      </div>
                    </>
                  )}
                  <RangeEditor key={`${c.range.low}-${c.range.high}`} c={c} onSaved={load} notify={notify} />
                  <div>
                    Option expiry{" "}
                    {c.option_expiry ? (
                      <span className="text-warning font-bold">
                        {day(c.option_expiry)} ({daysLeft(c.option_expiry)}d)
                      </span>
                    ) : (
                      <span className="text-bearish">none for this setting</span>
                    )}
                  </div>
                </div>
                <div className="mt-2 pt-2 border-t border-surfaceBorder text-[10px] text-mutedText space-y-0.5">
                  {c.crosses.length === 0 && "No cross today"}
                  {c.crosses.map((x) => (
                    <div key={x.at}>
                      {hhmm(x.at)}{" "}
                      <span className={x.side === "CE" ? "text-bullish font-bold" : "text-bearish font-bold"}>{x.side === "CE" ? "UP" : "DOWN"}</span> @{" "}
                      {num(x.price)} · {x.action}
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <McxAccountTables d={d} label="MCX EMA Cross" chartAccount="mcxxo" exitFn={exitMcxCross} reload={load} />

      <p className="text-[10px] text-mutedText">
        Paper only: this strategy never places real orders, even with Live Trading ON. It reads the future each option follows; a candle counts about 50
        seconds after it closes, once its final price is confirmed. The price range is checked on the cross candle&apos;s close (blank = no limit); an
        opposite cross closes a trade held even outside the range. If a cross is missed (Mac asleep or TradePilot off), the trade on the wrong side is
        closed at the next candle close, without a late buy. Its own ₹10 lakh paper account and trade record (data/mcx_cross/). Backtest Apr – Dec
        2026, gold + silver held overnight: 1h +₹5.2L, 30m +₹3.9L, 15m +₹3.3L; squared off each night every timeframe lost; crude oil lost every way (traded by your choice). Most
        of the profit came from a few big trends: a guide, not a promise.
      </p>
    </div>
  );
}
