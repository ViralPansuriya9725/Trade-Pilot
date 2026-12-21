"use client";

import React, { useEffect, useState } from "react";
import { exitNiftyCross, fetchNiftyCross, NiftyCross, setNiftyCrossActive, setNiftyCrossSettings, setNiftyCrossTimeframe } from "@/lib/api";
import { day, daysLeft, hhmm, McxAccountCards, McxAccountTables } from "@/components/McxAccount";
import McxSettingsPanel from "@/components/McxSettingsPanel";
import NiftyCrossRules from "@/components/NiftyCrossRules";

const num = (v?: number | null) => (v === null || v === undefined ? "—" : v.toLocaleString("en-IN"));

const PHASE: Record<NiftyCross["phase"], string> = {
  CLOSED: "Market closed",
  WATCHING: "Watching for a cross",
  DONE: "No more entries today",
  ERROR: "Error",
};

function Box({ label, value, cls, note }: { label: string; value: React.ReactNode; cls: string; note: string }) {
  return (
    <div className="rounded border border-surfaceBorder p-3 font-mono">
      <div className="text-[11px] text-mutedText">{label}</div>
      <div className={`text-lg font-bold ${cls}`}>{value}</div>
      <div className="text-[10px] text-mutedText">{note}</div>
    </div>
  );
}

/** NIFTY EMA / SMA crossover: paper only, with its own account. */
export default function NiftyCrossPanel() {
  const [d, setD] = useState<NiftyCross | null>(null);
  const [tfMsg, setTfMsg] = useState("");
  const load = () => fetchNiftyCross().then(setD).catch(() => {});
  const pickTimeframe = (tf: string) =>
    setNiftyCrossTimeframe(tf)
      .then((r) => (setTfMsg(r.message), load()))
      .catch((e) => setTfMsg(e.message));
  const closePanel = () => {
    if (!d) return;
    const n = d.positions.length;
    if (!window.confirm(`Close NIFTY EMA/SMA Cross?\n\n${n ? `Its ${n} open trade(s) will be sold now at the current price, and n` : "N"}o new trades will be taken until you press Resume.`)) return;
    setNiftyCrossActive(false).then((r) => (setTfMsg(r.message), load())).catch((e) => setTfMsg(e.message));
  };
  const resumePanel = () => setNiftyCrossActive(true).then((r) => (setTfMsg(r.message), load())).catch((e) => setTfMsg(e.message));
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const chip = "px-2 py-0.5 rounded border";
  const fastName = d ? `EMA ${d.fast}` : "EMA";
  const slowName = d ? `SMA ${d.slow}` : "SMA";
  return (
    <div className="space-y-4">
      <McxAccountCards d={d} />
      {d && <McxSettingsPanel current={d.settings} onSaved={load} save={setNiftyCrossSettings} />}
      {d && <NiftyCrossRules d={d} onSaved={load} />}

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">
            NIFTY {fastName} / {slowName} Cross <span className="text-mutedText font-normal text-sm">· {d?.timeframe ?? "15m"} closes</span>
          </h3>
          {d?.timeframes && (
            <label className="flex items-center gap-1.5 text-[11px] font-mono text-mutedText">
              Timeframe
              <select
                value={d.timeframe}
                onChange={(e) => pickTimeframe(e.target.value)}
                className="bg-background border border-surfaceBorder rounded px-2 py-1 text-white"
                title="Candle size for the EMA / SMA. Backtest Oct 2025 – Oct 2026 shown with each."
              >
                {d.timeframes.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.value}{d.is_backtested && ` · backtest ${t.backtest}`}
                  </option>
                ))}
              </select>
              {tfMsg && <span className="text-bullish">{tfMsg}</span>}
            </label>
          )}
          <span className="text-[11px] font-mono text-mutedText">
            <span className="px-2 py-0.5 mr-1.5 rounded bg-surfaceHover border border-surfaceBorder" title="This strategy never places real orders">
              PAPER ONLY
            </span>
            {!d ? "Loading…" : !d.enabled ? "OFF" : !d.active ? "CLOSED FROM PANEL" : PHASE[d.phase]} · separate account
          </span>
          {d &&
            (d.active ? (
              <button onClick={closePanel} className="px-3 py-1 rounded border border-bearish/50 bg-bearish/10 text-bearish text-[11px] font-mono font-bold"
                title="Sell this panel's open trade(s) now and take no new NIFTY cross trades until you resume">
                ✕ Close NIFTY cross
              </button>
            ) : (
              <button onClick={resumePanel} className="px-3 py-1 rounded border border-bullish/50 bg-bullish/10 text-bullish text-[11px] font-mono font-bold"
                title="Let NIFTY cross trade again from the next confirmed cross">
                ▶ Resume NIFTY cross
              </button>
            ))}
        </div>
        {d && !d.active && (
          <div className="mb-2 px-3 py-2 rounded border border-bearish/40 bg-bearish/10 text-[11px] font-mono text-bearish">
            NIFTY EMA/SMA Cross is closed: no open trades and no new trades. Press Resume to trade it again.
          </div>
        )}
        {d && (
          <>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
              <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>
                {fastName} crosses above {slowName} → close put, buy ATM call
              </span>
              <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>
                {fastName} crosses below {slowName} → close call, buy ATM put
              </span>
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
                Buys {d.first_entry}–{d.last_entry}
              </span>
              <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Stop loss −{d.settings.sl_pct}% premium</span>
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
                {d.settings.target_pct > 0 ? `Target +${d.settings.target_pct}%` : "No target"} · squared off {d.exit}
              </span>
              <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>+10%: book 50%, rest at cost</span>
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
                Slippage &amp; statutory costs applied realistically
              </span>
              <span className={`${chip} bg-warning/10 text-warning border-warning/30`}>
                Expiry {d.option_expiry ? `${day(d.option_expiry)} (${daysLeft(d.option_expiry)}d)` : "—"}
              </span>
            </div>
            {d.error && <div className="text-xs font-mono text-warning mb-2">{d.error}</div>}
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
              <Box label={fastName} value={num(d.ema)} cls="text-white" note="fast line" />
              <Box label={slowName} value={num(d.sma)} cls="text-white" note="slow line" />
              <Box
                label="Trend"
                value={d.trend === "UP" ? "EMA above" : d.trend === "DOWN" ? "EMA below" : "—"}
                cls={d.trend === "UP" ? "text-bullish" : d.trend === "DOWN" ? "text-bearish" : "text-mutedText"}
                note={d.trend === "UP" ? "calls side" : d.trend === "DOWN" ? "puts side" : "waiting"}
              />
              <Box
                label={`NIFTY, last ${d.timeframe} close`}
                value={num(d.price)}
                cls="text-white"
                note={d.bar_close ? `at ${hhmm(d.bar_close)}` : "waiting for the first candle"}
              />
            </div>
            <div className="mt-3 text-[11px] font-mono text-mutedText space-y-0.5">
              {d.crosses.length === 0 && "No cross today"}
              {d.crosses.map((x) => (
                <div key={x.at}>
                  {hhmm(x.at)}{" "}
                  <span className={x.side === "CE" ? "text-bullish font-bold" : "text-bearish font-bold"}>{x.side === "CE" ? "CROSS UP" : "CROSS DOWN"}</span> @{" "}
                  {num(x.price)} ({fastName} {num(x.ema)} / {slowName} {num(x.sma)}) · {x.action}
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      <McxAccountTables d={d} label="NIFTY EMA/SMA Cross" chartAccount="niftyxo" exitFn={exitNiftyCross} reload={load} />

      <p className="text-[10px] text-mutedText">
        Paper only: this strategy never places real orders, even with Live Trading ON. A candle counts about 50 seconds after it closes, once its final
        price is confirmed. Its own ₹10 lakh paper account and trade record (data/nifty_cross/). The timeframe list shows the Oct 2025 – Oct 2026
        backtest of EMA 9 / SMA 50, buying 10:00–15:00, stop loss 30%, half sold at +10% (modelled premiums, per lot, after charges).
      </p>
    </div>
  );
}
