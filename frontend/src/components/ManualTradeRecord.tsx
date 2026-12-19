"use client";

import React, { useEffect, useState } from "react";
import { ClosedTrade, fetchPaperPositions, fetchTradeHistory, SourceSummary } from "@/lib/api";
import { PaperPosition } from "@/types";

const PERIODS = [
  { d: 1, label: "Today" },
  { d: 7, label: "7 days" },
  { d: 30, label: "30 days" },
  { d: 0, label: "All" },
];

function signed(v: number | undefined | null) {
  const n = v ?? 0;
  return `${n >= 0 ? "+" : "−"}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

const cls = (v: number | undefined | null) => ((v ?? 0) >= 0 ? "text-bullish" : "text-bearish");

function when(iso: string | null | undefined) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** Separate record of the trades you placed from the Manual Trade panel (their own paper account):
 *  open ones and finished ones. */
export default function ManualTradeRecord({
  refreshKey,
  onExit,
  onChart,
}: {
  refreshKey: number;
  onExit: (pos: PaperPosition, portion: "all" | "half") => void;
  onChart: (pos: PaperPosition) => void;
}) {
  const [days, setDays] = useState(0);
  const [trades, setTrades] = useState<ClosedTrade[]>([]);
  const [summary, setSummary] = useState<SourceSummary | null>(null);
  const [positions, setPositions] = useState<PaperPosition[]>([]);

  useEffect(() => {
    const load = () => {
      fetchTradeHistory(days, "manual", "manual")
        .then((h) => {
          setTrades(h.trades);
          setSummary(h.by_source?.manual ?? null);
        })
        .catch(() => {});
      fetchPaperPositions("manual").then(setPositions).catch(() => {});
    };
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [days, refreshKey]);

  const open = positions.filter((p) => p.status === "OPEN" && p.strategy === "MANUAL");
  const openPnl = open.reduce((a, p) => a + p.unrealized_pnl, 0);

  return (
    <div className="bg-surface border border-warning/40 rounded-lg p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white">
          Manual Trade Record <span className="text-mutedText font-normal">· only the trades you placed yourself</span>
        </h3>
        <div className="flex items-center gap-1 font-mono">
          {PERIODS.map((p) => (
            <button
              key={p.d}
              onClick={() => setDays(p.d)}
              className={`px-2 py-0.5 rounded border ${days === p.d ? "bg-warning/15 text-warning border-warning/50" : "text-mutedText border-surfaceBorder hover:text-white"}`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-3 font-mono">
        {[
          { l: "Booked P&L", v: signed(summary?.net_pnl), c: cls(summary?.net_pnl) },
          { l: "Open P&L", v: signed(openPnl), c: cls(openPnl) },
          { l: "Closed trades", v: `${summary?.trades ?? 0}`, c: "text-white" },
          { l: "Won / lost", v: `${summary?.wins ?? 0} / ${summary?.losses ?? 0}`, c: "text-white" },
          { l: "Win rate", v: `${(summary?.win_rate_pct ?? 0).toFixed(1)}%`, c: "text-white" },
        ].map((x) => (
          <div key={x.l} className="bg-background/60 border border-surfaceBorder rounded p-2.5">
            <div className="text-[10px] text-mutedText uppercase">{x.l}</div>
            <div className={`text-base font-bold tabular-nums mt-0.5 ${x.c}`}>{x.v}</div>
          </div>
        ))}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left font-mono">
          <thead className="bg-surfaceHover/80 text-mutedText uppercase text-[10px]">
            <tr>
              <th className="py-2 px-2">Status</th>
              <th className="py-2 px-2">Bought</th>
              <th className="py-2 px-2">Option</th>
              <th className="py-2 px-2">Qty</th>
              <th className="py-2 px-2">Buy ₹</th>
              <th className="py-2 px-2">Sell / now ₹</th>
              <th className="py-2 px-2">Invested ₹</th>
              <th className="py-2 px-2">P&amp;L</th>
              <th className="py-2 px-2">Exit</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surfaceBorder">
            {open.map((p) => (
              <tr key={`o-${p.id}`} className="bg-warning/5">
                <td className="py-2 px-2">
                  <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-bullish/15 text-bullish">OPEN</span>
                </td>
                <td className="py-2 px-2 text-mutedText whitespace-nowrap">{when(p.opened_at)}</td>
                <td className="py-2 px-2 font-bold text-white whitespace-nowrap">
                  {p.symbol}
                  {p.label && <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-sky-500/15 text-sky-400 border border-sky-500/30">{p.label}</span>}
                  {p.live_status && (
                    <span className={`ml-1.5 px-1 rounded text-[9px] font-bold ${p.live_status === "FILLED" || p.live_status === "PARTIAL" ? "bg-bearish text-onAccent" : "bg-surfaceHover text-mutedText"}`}>
                      {p.live_status === "FILLED" || p.live_status === "PARTIAL" ? `LIVE ${p.live_filled}` : `LIVE ${p.live_status}`}
                    </span>
                  )}
                </td>
                <td className="py-2 px-2">{p.quantity}</td>
                <td className="py-2 px-2">{p.entry_price.toFixed(2)}</td>
                <td className="py-2 px-2 text-white">{p.current_price.toFixed(2)}</td>
                <td className="py-2 px-2">{(p.invested_amount ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                <td className={`py-2 px-2 font-bold ${cls(p.unrealized_pnl)}`}>
                  {signed(p.unrealized_pnl)} ({p.pnl_pct.toFixed(1)}%)
                </td>
                <td className="py-2 px-2 whitespace-nowrap">
                  <button onClick={() => onChart(p)} className="px-1.5 py-0.5 rounded text-[10px] font-bold border border-surfaceBorder bg-surfaceHover text-lightText hover:text-white mr-1">
                    Chart
                  </button>
                  <button onClick={() => onExit(p, "all")} className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-bearish/15 text-bearish border border-bearish/40 hover:bg-bearish hover:text-onAccent mr-1">
                    Exit
                  </button>
                  {p.lots && p.lots > 1 ? (
                    <button onClick={() => onExit(p, "half")} className="px-1.5 py-0.5 rounded text-[10px] font-bold border border-surfaceBorder text-mutedText hover:text-white">
                      Exit 50%
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
            {trades.map((t) => (
              <tr key={`c-${t.id}`}>
                <td className="py-2 px-2">
                  <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-surfaceHover text-mutedText">CLOSED</span>
                </td>
                <td className="py-2 px-2 text-mutedText whitespace-nowrap">{when(t.opened_at)}</td>
                <td className="py-2 px-2 font-bold text-white whitespace-nowrap">
                  {t.symbol}
                  {t.label && <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-sky-500/15 text-sky-400 border border-sky-500/30">{t.label}</span>}
                </td>
                <td className="py-2 px-2">{t.quantity}</td>
                <td className="py-2 px-2">{t.entry_price.toFixed(2)}</td>
                <td className="py-2 px-2">{t.exit_price.toFixed(2)}</td>
                <td className="py-2 px-2">{t.invested.toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                <td className={`py-2 px-2 font-bold ${cls(t.net_pnl)}`}>
                  {signed(t.net_pnl)} ({t.pnl_pct.toFixed(1)}%)
                </td>
                <td className="py-2 px-2 text-mutedText whitespace-nowrap">
                  {(t.exit_reason || "").replace(/_/g, " ")} · {when(t.closed_at)}
                </td>
              </tr>
            ))}
            {open.length === 0 && trades.length === 0 && (
              <tr>
                <td colSpan={9} className="py-6 text-center text-mutedText">
                  No manual trades yet. Trades you place with the Manual Trade panel above are recorded here, separately from TradePilot&apos;s own trades.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
