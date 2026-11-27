"use client";

import React, { useEffect, useState } from "react";
import { fetchSkippedTrades, SkippedTrade } from "@/lib/api";

const LABEL: Record<string, string> = { PDH_BREAKOUT: "PDH breakout", PDL_BREAKDOWN: "PDL breakdown", HV_ORB: "High Volume" };
const FILTERS = ["ALL", "PDH_BREAKOUT", "PDL_BREAKDOWN", "HV_ORB"] as const;

/** Today's auto-trade signals that were not bought, with the reason (PDH, PDL and High Volume). */
export default function SkippedTradesBox() {
  const [rows, setRows] = useState<SkippedTrade[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("ALL");
  const [q, setQ] = useState("");
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    const load = () =>
      fetchSkippedTrades()
        .then((d) => (setRows(d.rows), setCounts(d.by_strategy), setLoaded(true)))
        .catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);

  const shown = rows.filter(
    (r) => (filter === "ALL" || r.strategy === filter) && (!q || r.symbol.toLowerCase().includes(q.toLowerCase()))
  );

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white">
          Skipped Trades <span className="text-mutedText font-normal">· signals today that were not bought, and why</span>
        </h3>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
          {FILTERS.map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`px-2 py-1 rounded border ${filter === f ? "border-bullish text-bullish" : "border-surfaceBorder text-mutedText hover:text-white"}`}
            >
              {f === "ALL" ? `All (${rows.length})` : `${LABEL[f]} (${counts[f] ?? 0})`}
            </button>
          ))}
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Stock…"
            className="w-24 bg-background border border-surfaceBorder rounded px-2 py-1 text-white"
          />
        </div>
      </div>
      <div className="max-h-80 overflow-auto">
        <table className="w-full text-left text-xs font-mono">
          <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
            <tr>
              <th className="py-1 px-2">Time</th>
              <th className="py-1 px-2">Strategy</th>
              <th className="py-1 px-2">Stock</th>
              <th className="py-1 px-2">Side</th>
              <th className="py-1 px-2">Reason skipped</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surfaceBorder/60">
            {shown.map((r) => (
              <tr key={`${r.strategy}|${r.symbol}|${r.side}|${r.reason}`}>
                <td className="py-1.5 px-2 text-mutedText whitespace-nowrap" title={r.count > 1 ? `First ${r.first}, seen ${r.count} times` : undefined}>
                  {r.last}
                  {r.count > 1 && <span className="ml-1 text-[10px]">×{r.count}</span>}
                </td>
                <td className="py-1.5 px-2 whitespace-nowrap">{LABEL[r.strategy] ?? r.strategy}</td>
                <td className="py-1.5 px-2 text-white font-bold">{r.symbol}</td>
                <td className={`py-1.5 px-2 font-bold ${r.side === "CALL" ? "text-bullish" : r.side === "PUT" ? "text-bearish" : "text-mutedText"}`}>
                  {r.side ?? "—"}
                </td>
                <td className="py-1.5 px-2 text-warning">{r.reason}</td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr>
                <td colSpan={5} className="py-4 text-center text-mutedText">
                  {!loaded ? "Loading…" : rows.length ? "Nothing matches this filter." : "No skipped trades today."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
