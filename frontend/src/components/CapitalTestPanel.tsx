"use client";

import React, { useEffect, useState } from "react";
import { CapitalTest, CapitalTestResult, CapitalTestStats, exitCapitalTest, fetchCapitalTest } from "@/lib/api";
import { day, inr, McxAccountCards, McxAccountTables, tone, when } from "@/components/McxAccount";

const STRAT: Record<string, string> = { PDH_BREAKOUT: "PDH call", PDL_BREAKDOWN: "PDL put" };
const STATUS: Record<string, string> = { running: "still running", complete: "complete", "not started": "not started" };
const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}%`;

type Row = {
  label: string;
  text: (s: CapitalTestStats) => string;
  value?: (s: CapitalTestStats) => number; // which is better: higher wins, unless `lower`
  lower?: boolean;
  color?: (s: CapitalTestStats) => string;
  hint?: string;
};

const ROWS: Row[] = [
  { label: "Total P&L (closed + open)", text: (s) => `${inr(s.total_pnl, true)} (${signed(s.total_pct)})`, value: (s) => s.total_pnl, color: (s) => tone(s.total_pnl) },
  { label: "Closed trades, after charges", text: (s) => `${inr(s.net_pnl, true)} (${signed(s.return_pct)})`, value: (s) => s.net_pnl, color: (s) => tone(s.net_pnl) },
  { label: "If fills were 0.5% worse", text: (s) => inr(s.net_worse_fills, true), value: (s) => s.net_worse_fills, color: (s) => tone(s.net_worse_fills),
    hint: "Closed trades with 0.5% taken off every buy and sell: real fills are usually worse than paper ones, more so for bigger orders" },
  { label: "Biggest drop (closed trades)", text: (s) => `${inr(s.max_drop)} (${s.max_drop_pct.toFixed(2)}%)`, value: (s) => s.max_drop_pct, lower: true,
    hint: "The largest fall from a peak of the account, counted when trades close" },
  { label: "Trades closed / open", text: (s) => `${s.trades} / ${s.open_count}` },
  { label: "Win rate", text: (s) => (s.trades ? `${s.win_rate_pct}% (${s.wins}W / ${s.losses}L)` : "—"), value: (s) => s.win_rate_pct },
  { label: "Average win / loss", text: (s) => (s.trades ? `${inr(s.avg_win, true)} / ${inr(s.avg_loss, true)}` : "—") },
  { label: "Earned for each ₹1 lost", text: (s) => (s.profit_factor != null ? `₹${s.profit_factor.toFixed(2)}` : "—"), value: (s) => s.profit_factor ?? 0 },
  { label: "Best / worst trade", text: (s) => (s.trades ? `${inr(s.best_trade, true)} / ${inr(s.worst_trade, true)}` : "—") },
  { label: "Best / worst day", text: (s) => (s.days ? `${inr(s.best_day, true)} / ${inr(s.worst_day, true)}` : "—") },
  { label: "Profitable days", text: (s) => (s.days ? `${s.green_days} of ${s.days}` : "—") },
  { label: "Signals bought", text: (s) => `${s.taken} of ${s.signals}` },
  { label: "Signals skipped", text: (s) => Object.entries(s.skipped).map(([k, n]) => `${n} ${k}`).join(" · ") || "none" },
  { label: "Charges paid", text: (s) => inr(s.charges) },
  { label: "Exited by hand", text: (s) => `${s.manual_exits}`, hint: "Trades you closed yourself: they make the comparison less fair" },
];

function Result({ r }: { r?: CapitalTestResult }) {
  if (!r) return <span className="text-mutedText">—</span>;
  if (r.skipped)
    return <span className="text-mutedText" title={r.why}>skipped: {r.skipped}</span>;
  return (
    <span className="whitespace-nowrap">
      <span className="text-white">{r.lots} lot{r.lots === 1 ? "" : "s"}</span> <span className="text-mutedText">{inr(r.invested ?? 0)}</span>{" "}
      {r.pnl != null && <span className={`font-bold ${tone(r.pnl)}`}>{inr(r.pnl, true)}</span>}
      {r.open && <span className="ml-1 px-1 rounded text-[9px] font-bold bg-warning/15 text-warning">OPEN</span>}
    </span>
  );
}

/** Capital Test: the terminal's signals in two ₹1.5 lakh paper accounts, compared after a week and a month. */
export default function CapitalTestPanel() {
  const [d, setD] = useState<CapitalTest | null>(null);
  const [failed, setFailed] = useState(false);
  const [period, setPeriod] = useState("all");
  const load = () => fetchCapitalTest().then((x) => { setD(x); setFailed(false); }).catch(() => setFailed(true));
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  const p = d?.periods.find((x) => x.key === period);
  const chip = "px-2 py-0.5 rounded border bg-surfaceHover border-surfaceBorder";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-bold text-white text-lg">
          Capital Test <span className="text-mutedText font-normal text-sm">· same signals, two ways of using ₹1.5 lakh</span>
        </h2>
        <span className="text-[11px] font-mono text-mutedText">
          <span className="px-1.5 py-0.5 mr-2 rounded bg-warning/15 text-warning font-bold">PAPER ONLY</span>
          {failed ? "NOT CONNECTED" : !d ? "Loading…" : !d.enabled ? "OFF" : d.paused ? "TRADING PAUSED" : d.market_open ? "WATCHING" : "MARKET CLOSED"}
        </span>
      </div>

      {d && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
          {d.versions.map((v) => (
            <span key={v.key} className={chip}>
              <b className="text-white">{v.name}</b>: up to {inr(v.amount)} a trade, {v.max_open} open at most, own {inr(d.capital)}
            </span>
          ))}
          <span className={chip}>Paper Trading Terminal signals: PDH calls and PDL puts</span>
          <span className={chip}>SL −{d.sl_pct}% · half booked at +10%, the rest trails · squared off {d.exit}</span>
          <span className={chip}>First trading day {day(d.start)}</span>
        </div>
      )}

      {/* Side by side */}
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
          <h3 className="font-bold text-white">
            Comparison{" "}
            {p && (
              <span className="text-mutedText font-normal text-sm">
                · {day(p.from)}{p.to !== p.from && ` – ${day(p.to)}`} · <span className={p.status === "complete" ? "text-bullish" : ""}>{STATUS[p.status]}</span>
              </span>
            )}
          </h3>
          <div className="flex flex-wrap gap-1">
            {(d?.periods ?? []).map((x) => (
              <button
                key={x.key}
                onClick={() => setPeriod(x.key)}
                className={`px-2.5 py-1 rounded text-xs border ${period === x.key ? "bg-surfaceHover text-white border-bullish font-semibold" : "border-surfaceBorder text-mutedText hover:text-white"}`}
              >
                {x.label}
              </button>
            ))}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase">
              <tr>
                <th className="py-1 px-2"></th>
                {(d?.versions ?? []).map((v) => <th key={v.key} className="py-1 px-2 text-right">{v.name}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {p && d && ROWS.map((r) => {
                const vals = d.versions.map((v) => r.value?.(p.versions[v.key]));
                const traded = d.versions.every((v) => p.versions[v.key].trades > 0);
                const best = r.value && traded ? (r.lower ? Math.min : Math.max)(...(vals as number[])) : null;
                return (
                  <tr key={r.label} title={r.hint}>
                    <td className="py-1.5 px-2 text-mutedText">{r.label}{r.hint && " ⓘ"}</td>
                    {d.versions.map((v, i) => (
                      <td key={v.key} className={`py-1.5 px-2 text-right ${r.color?.(p.versions[v.key]) ?? "text-white"}`}>
                        {best !== null && vals[i] === best && vals.some((x) => x !== best) && (
                          <span className="mr-1.5 px-1 rounded text-[9px] font-bold bg-bullish/15 text-bullish">BETTER</span>
                        )}
                        {r.text(p.versions[v.key])}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Each version on its own: account, open trades, trade record */}
      {(d?.versions ?? []).map((v) => (
        <section key={v.key} className="space-y-3 border-t border-surfaceBorder pt-4">
          <h3 className="font-bold text-white text-base">
            <span className="px-2 py-0.5 rounded bg-sky-500/15 text-sky-400 border border-sky-500/30">{v.name}</span>
          </h3>
          <McxAccountCards d={v} />
          <McxAccountTables
            d={v}
            label={v.name}
            version={v.name}
            chartAccount={v.key === "25k" ? "cap25k" : "cap75k"}
            exitFn={(id) => exitCapitalTest(v.key, id)}
            reload={load}
          />
        </section>
      ))}

      {/* What each version did with every signal */}
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">
          Every signal, both versions <span className="text-mutedText font-normal text-sm">· newest first</span>
        </h3>
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
              <tr>
                <th className="py-1 px-2">Time</th>
                <th className="py-1 px-2">Contract</th>
                <th className="py-1 px-2">Signal</th>
                <th className="py-1 px-2 text-right">Premium</th>
                <th className="py-1 px-2 text-right">1 lot costs</th>
                {(d?.versions ?? []).map((v) => <th key={v.key} className="py-1 px-2">{v.name}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.signals ?? []).map((s, i) => (
                <tr key={`${s.at}-${i}`}>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(s.at)}</td>
                  <td className="py-1.5 px-2 text-white whitespace-nowrap">{s.symbol}</td>
                  <td className={`py-1.5 px-2 whitespace-nowrap ${s.strategy === "PDH_BREAKOUT" ? "text-bullish" : "text-bearish"}`}>{STRAT[s.strategy] ?? s.strategy}</td>
                  <td className="py-1.5 px-2 text-right">{s.premium}</td>
                  <td className="py-1.5 px-2 text-right text-mutedText">{inr(s.premium * s.lot_size)}</td>
                  {(d?.versions ?? []).map((v) => <td key={v.key} className="py-1.5 px-2"><Result r={s.results[v.key]} /></td>)}
                </tr>
              ))}
              {d && d.signals.length === 0 && (
                <tr><td colSpan={7} className="py-4 text-center text-mutedText">No signals yet. The first can come on {day(d.start)}.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-[10px] text-mutedText">
        Both versions get every PDH call and PDL put that passes the terminal&apos;s filters, at the same moment, price, stop loss and exits. They keep
        trading when the terminal itself is closed or full, but PAUSE TRADING stops them too. CLOSE ALL does not touch them. Paper only: never sent to a broker.
      </p>
    </div>
  );
}
