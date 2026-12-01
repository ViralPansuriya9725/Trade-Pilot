"use client";

import React, { useEffect, useState } from "react";
import { exitNiftyBreak, fetchNiftyBreak, NiftyBreak, setNiftyBreakSettings } from "@/lib/api";
import { day, daysLeft, hhmm, inr, McxAccountCards, McxAccountTables, tone, when } from "@/components/McxAccount";
import McxSettingsPanel from "@/components/McxSettingsPanel";

const num = (v?: number | null) => (v === null || v === undefined ? "—" : v.toLocaleString("en-IN"));
const lakh = (v?: number | null) => (v === null || v === undefined ? "—" : `${(v / 100000).toFixed(1)}L`);
const yesNo = (v: boolean | null | undefined, yes: string, no: string) => (v === null || v === undefined ? "—" : v ? yes : no);

const PHASE: Record<NiftyBreak["phase"], string> = {
  CLOSED: "Market closed",
  FORMING: "Opening range forming",
  WATCHING: "Watching for a break",
  DONE: "No more entries today",
  NO_RANGE: "Opening range incomplete, no trade",
  ERROR: "Error",
};

function Level({ label, value, cls, note }: { label: string; value: number | null; cls: string; note: string }) {
  return (
    <div className="rounded border border-surfaceBorder p-3 font-mono">
      <div className="text-[11px] text-mutedText">{label}</div>
      <div className={`text-lg font-bold ${cls}`}>{num(value)}</div>
      <div className="text-[10px] text-mutedText">{note}</div>
    </div>
  );
}

/** NIFTY break of both the opening range and the previous day: paper only, with its own account. */
export default function NiftyBreakPanel() {
  const [d, setD] = useState<NiftyBreak | null>(null);
  const load = () => fetchNiftyBreak().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const chip = "px-2 py-0.5 rounded border";
  return (
    <div className="space-y-4">
      <McxAccountCards d={d} />
      {d && <McxSettingsPanel current={d.settings} onSaved={load} save={setNiftyBreakSettings} />}

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">
            NIFTY Break <span className="text-mutedText font-normal text-sm">· opening range + previous day, 15m closes</span>
          </h3>
          <span className="text-[11px] font-mono text-mutedText">
            <span className="px-2 py-0.5 mr-1.5 rounded bg-surfaceHover border border-surfaceBorder" title="This strategy never places real orders">
              PAPER ONLY
            </span>
            {!d ? "Loading…" : !d.enabled ? "OFF" : PHASE[d.phase]} · separate account
          </span>
        </div>
        {d && (
          <>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
              <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>Close above both highs → ATM call</span>
              <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Close below both lows → ATM put</span>
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>First break of each side, after {d.range_end}</span>
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>No buys after {d.last_entry}</span>
              <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>Stop loss −{d.settings.sl_pct}% premium</span>
              <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
                {d.settings.target_pct > 0 ? `Target +${d.settings.target_pct}%` : "No target"} · squared off {d.exit}
              </span>
              <span className={`${chip} bg-warning/10 text-warning border-warning/30`}>
                Expiry {d.option_expiry ? `${day(d.option_expiry)} (${daysLeft(d.option_expiry)}d)` : "—"}
              </span>
            </div>
            {d.error && <div className="text-xs font-mono text-warning mb-2">{d.error}</div>}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <Level label="Call above" value={d.upper} cls="text-bullish" note={`Opening range ${num(d.orh)} · previous day ${num(d.pdh)}`} />
              <Level label="Put below" value={d.lower} cls="text-bearish" note={`Opening range ${num(d.orl)} · previous day ${num(d.pdl)}`} />
              <Level label="NIFTY, last 15m close" value={d.price} cls="text-white" note={d.bar_close ? `at ${hhmm(d.bar_close)}` : "waiting for the first candle"} />
            </div>
            <div className="mt-3 text-[11px] font-mono text-mutedText space-y-0.5">
              {d.breaks.length === 0 && "No break today"}
              {d.breaks.map((b) => (
                <div key={b.at}>
                  {hhmm(b.at)}{" "}
                  <span className={b.side === "CE" ? "text-bullish font-bold" : "text-bearish font-bold"}>{b.side === "CE" ? "CALL" : "PUT"}</span> @{" "}
                  {num(b.price)} (level {num(b.level)}) · {b.action}
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      <McxAccountTables d={d} label="NIFTY Break" chartAccount="nifty" exitFn={exitNiftyBreak} reload={load} />

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-1">
          Open interest at each break <span className="text-mutedText font-normal text-sm">· logged only, never decides a trade</span>
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase">
              <tr>
                <th className="py-1 px-2">Break</th>
                <th className="py-1 px-2">Side</th>
                <th className="py-1 px-2 text-right">Strike at level</th>
                <th className="py-1 px-2 text-right">OI 30m ago → now</th>
                <th className="py-1 px-2">Writers</th>
                <th className="py-1 px-2">Premium</th>
                <th className="py-1 px-2 text-right">Call / put wall</th>
                <th className="py-1 px-2 text-right">PCR</th>
                <th className="py-1 px-2 text-right">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.oi_log ?? []).map((r) => (
                <tr key={r.at + r.side}>
                  <td className="py-1.5 px-2 whitespace-nowrap">{when(r.at)}</td>
                  <td className={`py-1.5 px-2 font-bold ${r.side === "CE" ? "text-bullish" : "text-bearish"}`}>{r.side === "CE" ? "CALL" : "PUT"}</td>
                  <td className="py-1.5 px-2 text-right">{num(r.level_strike)}</td>
                  <td className="py-1.5 px-2 text-right">
                    {lakh(r.oi_30m_ago)} → {lakh(r.oi_now)}
                  </td>
                  <td className="py-1.5 px-2">{r.oi_error ?? yesNo(r.oi_falling, "leaving", "adding / holding")}</td>
                  <td className="py-1.5 px-2">{yesNo(r.premium_rising, "rising", "not rising")}</td>
                  <td className="py-1.5 px-2 text-right">
                    {num(r.call_wall)} / {num(r.put_wall)}
                  </td>
                  <td className="py-1.5 px-2 text-right">{r.pcr ?? "—"}</td>
                  <td className={`py-1.5 px-2 text-right font-bold ${r.net_pnl !== null ? tone(r.net_pnl) : "text-mutedText"}`}>
                    {r.net_pnl !== null ? inr(r.net_pnl, true) : r.action.startsWith("bought") ? "open" : "not bought"}
                  </td>
                </tr>
              ))}
              {(d?.oi_log.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={9} className="py-4 text-center text-mutedText">Nothing logged yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-[10px] text-mutedText">
        Paper only: this strategy never places real orders, even with Live Trading ON. A candle counts about 50 seconds after it closes, once its final
        price is confirmed. Its own ₹10 lakh paper account and trade record (data/nifty_break/). Settings: NIFTY_BK_* in .env.
      </p>
    </div>
  );
}
