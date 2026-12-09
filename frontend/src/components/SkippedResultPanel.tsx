"use client";

import React, { useEffect, useState } from "react";
import { fetchSkippedReplay, SkipReplay, SkippedReplay } from "@/lib/api";

const inr = (v: number) => `${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;
const amt = (v?: number) => (v === undefined || v === null ? "—" : `₹${Math.round(v).toLocaleString("en-IN")}`);
const tone = (v: number) => (v > 0 ? "text-bullish" : v < 0 ? "text-bearish" : "text-mutedText");
const STRAT: Record<string, string> = { PDH_BREAKOUT: "PDH call", PDL_BREAKDOWN: "PDL put", HV_ORB: "High Volume" };
const FILTERS = ["ALL", "PDH_BREAKOUT", "PDL_BREAKDOWN", "HV_ORB"] as const;
const STATUS: Record<string, string> = {
  REFUSED: "would not buy",
  NOT_TRADED: "option not traded",
  NO_DATA: "no data",
  ERROR: "error",
};

function Card({ label, value, cls, sub }: { label: string; value: string; cls?: string; sub?: string }) {
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-3 font-mono">
      <div className="text-[11px] text-mutedText uppercase">{label}</div>
      <div className={`text-xl font-bold ${cls ?? "text-white"}`}>{value}</div>
      {sub && <div className="text-[10px] text-mutedText">{sub}</div>}
    </div>
  );
}

function Result({ x }: { x: SkipReplay | null | undefined }) {
  if (!x) return <span className="text-mutedText">working out…</span>;
  if (x.net_pnl === undefined || x.net_pnl === null) return <span className="text-mutedText">{STATUS[x.status] ?? x.status}{x.note ? `: ${x.note}` : ""}</span>;
  return <span className={`font-bold ${tone(x.net_pnl)}`}>{inr(x.net_pnl)}</span>;
}

/** What today's skipped trades would have made, replayed on real 1-minute option prices. */
export default function SkippedResultPanel() {
  const [d, setD] = useState<SkippedReplay | null>(null);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("ALL");
  const [q, setQ] = useState("");
  const load = (refresh = false) => fetchSkippedReplay(refresh).then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(() => load(), 15000);
    return () => clearInterval(t);
  }, []);

  const t = d?.total;
  const rv = d?.reverse;
  const rows = (d?.rows ?? []).filter(
    (r) => (filter === "ALL" || r.strategy === filter) && (!q || r.symbol.toLowerCase().includes(q.toLowerCase()))
  );
  const pending = (d?.rows ?? []).filter((r) => !r.replay).length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-bold text-white text-lg">
          Skipped Trades Result <span className="text-mutedText font-normal text-sm">· what today&apos;s skipped signals would have made</span>
        </h2>
        <div className="flex items-center gap-2 text-[11px] font-mono text-mutedText">
          {d?.running || pending ? <span className="text-warning">Updating… {pending ? `${pending} left` : ""}</span> : null}
          {d?.updated && <span>Updated {new Date(d.updated).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</span>}
          <button onClick={() => load(true)} className="px-2 py-1 rounded border border-surfaceBorder hover:text-white">
            Refresh
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <Card label="If all were taken" value={t ? inr(t.net_pnl) : "…"} cls={t ? tone(t.net_pnl) : undefined}
              sub={t ? `net after charges · invested ${amt(t.invested)}${t.open ? ` · ${t.open} running` : ""}` : undefined} />
        <Card label="Trades it could buy" value={t ? `${t.priced}` : "…"} sub={t ? `of ${t.signals} skipped signals` : undefined} />
        <Card label="Win rate" value={t && t.priced ? `${((100 * t.wins) / t.priced).toFixed(0)}%` : "—"}
              sub={t ? `${t.wins} won / ${t.priced - t.wins} lost` : undefined} />
        <Card label="Filters today" value={t ? (t.net_pnl < 0 ? "Saved money" : t.net_pnl > 0 ? "Cost money" : "—") : "…"}
              cls={t ? (t.net_pnl < 0 ? "text-bullish" : t.net_pnl > 0 ? "text-bearish" : undefined) : undefined}
              sub={t ? `${t.not_priced} not priced (cheap, old or no option price)` : undefined} />
        <Card label="If reversed" value={rv ? inr(rv.net_pnl) : "…"} cls={rv ? tone(rv.net_pnl) : undefined}
              sub={rv ? `opposite option · invested ${amt(rv.invested)} · ${rv.priced} trades · ${rv.priced ? ((100 * rv.wins) / rv.priced).toFixed(0) : 0}% won${rv.open ? ` · ${rv.open} running` : ""}` : undefined} />
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-sm text-white mb-2">By reason</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
          {(d?.groups ?? []).map((g) => (
            <div key={g.group} className="border border-surfaceBorder rounded p-2 font-mono">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs">{g.group}</span>
                <span className={`text-sm font-bold ${tone(g.net_pnl)}`}>{inr(g.net_pnl)}</span>
              </div>
              <div className="text-[11px] text-mutedText">
                {g.trades} trades · {g.wins} won{g.open ? ` · ${g.open} running` : ""}
              </div>
              {!!g.rev_trades && (
                <div className="flex items-center justify-between gap-2 text-[11px] text-mutedText">
                  <span>reversed: {g.rev_trades} trades · {g.rev_wins} won</span>
                  <span className={`font-bold ${tone(g.rev_net_pnl ?? 0)}`}>{inr(g.rev_net_pnl ?? 0)}</span>
                </div>
              )}
            </div>
          ))}
          {d && d.groups.length === 0 && <div className="text-xs text-mutedText">Nothing priced yet.</div>}
        </div>
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
          <h3 className="font-bold text-sm text-white">Each skipped signal</h3>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
            {FILTERS.map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`px-2 py-1 rounded border ${filter === f ? "border-bullish text-bullish" : "border-surfaceBorder text-mutedText hover:text-white"}`}
              >
                {f === "ALL" ? "All" : STRAT[f]}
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
        <div className="max-h-[32rem] overflow-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
              <tr>
                <th className="py-1 px-2">Signal</th>
                <th className="py-1 px-2">Stock</th>
                <th className="py-1 px-2">Strategy</th>
                <th className="py-1 px-2">Skipped because</th>
                <th className="py-1 px-2">Option</th>
                <th className="py-1 px-2 text-right">Invested</th>
                <th className="py-1 px-2 text-right">Buy → sell</th>
                <th className="py-1 px-2">Exit</th>
                <th className="py-1 px-2 text-right">Result</th>
                <th className="py-1 px-2 border-l border-surfaceBorder">Reversed option</th>
                <th className="py-1 px-2 text-right">Invested</th>
                <th className="py-1 px-2 text-right">Buy → sell</th>
                <th className="py-1 px-2 text-right">Reversed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {rows.map((r) => {
                const x = r.replay;
                const y = x?.reverse;
                return (
                  <tr key={r.key}>
                    <td className="py-1.5 px-2 whitespace-nowrap">{r.first.slice(0, 5)}</td>
                    <td className="py-1.5 px-2 font-bold text-white">{r.symbol}</td>
                    <td className={`py-1.5 px-2 ${r.side === "CALL" ? "text-bullish" : "text-bearish"}`}>{STRAT[r.strategy] ?? r.strategy}</td>
                    <td className="py-1.5 px-2 text-mutedText">{r.reason}</td>
                    <td className="py-1.5 px-2 whitespace-nowrap">{x?.option ?? "—"}</td>
                    <td className="py-1.5 px-2 text-right whitespace-nowrap" title={x?.lots ? `${x.lots} lot(s) · ${x.quantity} qty` : undefined}>
                      {amt(x?.invested)}
                    </td>
                    <td className="py-1.5 px-2 text-right whitespace-nowrap">
                      {x?.entry !== undefined ? `${x.entry} → ${x.exit}` : "—"}
                      {x?.pnl_pct !== undefined && <span className={`ml-1 ${tone(x.pnl_pct)}`}>({x.pnl_pct > 0 ? "+" : ""}{x.pnl_pct}%)</span>}
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap">
                      {x?.exit_reason ? `${x.exit_reason === "OPEN" ? "running" : x.exit_reason} ${x.exit_time ?? ""}` : "—"}
                    </td>
                    <td className="py-1.5 px-2 text-right">
                      <Result x={x} />
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap border-l border-surfaceBorder">{y?.option ?? "—"}</td>
                    <td className="py-1.5 px-2 text-right whitespace-nowrap" title={y?.lots ? `${y.lots} lot(s) · ${y.quantity} qty` : undefined}>
                      {amt(y?.invested)}
                    </td>
                    <td className="py-1.5 px-2 text-right whitespace-nowrap">
                      {y?.entry !== undefined ? `${y.entry} → ${y.exit}` : "—"}
                      {y?.exit_reason && <span className="ml-1 text-mutedText">{y.exit_reason === "OPEN" ? "running" : y.exit_reason}</span>}
                    </td>
                    <td className="py-1.5 px-2 text-right">
                      {x ? <Result x={y} /> : <span className="text-mutedText">—</span>}
                    </td>
                  </tr>
                );
              })}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={13} className="py-4 text-center text-mutedText">No skipped signals today.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-[10px] text-mutedText">
        Each skipped PDH call, PDL put and High Volume signal is replayed on the real 1-minute prices of the ATM option it would have bought, with the live
        rules: bought at the next minute&apos;s open, ₹ per trade in whole lots, the same stop loss, target, trailing stop and 15:15 square-off, charges
        included. Options cheaper than the minimum, or not traded in the 3 minutes before, are left out as the bot would. High Volume is counted as fully
        sold at its target (the carried runner is left out). Reversed: the same skip replayed as the opposite ATM option (a skipped call buys the put,
        a put the call) with the same strategy&apos;s rules, to compare both directions; nothing is traded. A guide, not exact fills. Updates every 5 minutes.
      </p>
    </div>
  );
}
