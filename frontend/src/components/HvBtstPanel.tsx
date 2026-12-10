"use client";

import React, { useEffect, useState } from "react";
import { CandlestickChart, LineChart } from "lucide-react";
import { exitHvBtst, fetchHvBtst, HvBtst, HvBtstRow, HvBtstSettings, setHvBtstActive, setHvBtstSettings } from "@/lib/api";
import PositionChartModal from "@/components/PositionChartModal";
import HighVolumeStocks from "@/components/HighVolumeStocks";

const inr = (v: number, sign = false) =>
  `${sign && v > 0 ? "+" : v < 0 ? "−" : ""}₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const tone = (v: number) => (v > 0 ? "text-bullish" : v < 0 ? "text-bearish" : "text-white");
const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "—";
const day = (iso?: string | null) =>
  iso ? new Date(iso + "T00:00:00+05:30").toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short" }) : "—";

const STAGE: Record<HvBtstRow["stage"], [string, string, string]> = {
  CARRIED: ["CARRIED", "bg-warning/15 text-warning", "Held overnight; sold by its stop loss or by 15:15 today"],
  RUNNER: ["RUNNER", "bg-bullish/15 text-bullish", "Part already booked; the rest is trailing"],
  FULL: ["WAITING FOR TARGET", "bg-surfaceHover text-white", "Part is booked when the target is hit"],
  NO_SPLIT: ["FULL EXIT", "bg-surfaceHover text-mutedText", "1 lot, or bought without this plan: sells everything at the target, same day"],
};

type NumKey = "sl_pct" | "target_pct" | "book_pct" | "runner_sl_pct" | "trail_pct" | "min_days";
const NUMBERS: [NumKey, string, string][] = [
  ["sl_pct", "Stop loss", "% below buy price"],
  ["target_pct", "Target", "% above buy price"],
  ["book_pct", "Book at target", "% of lots"],
  ["runner_sl_pct", "SL after target", "% above buy price"],
  ["trail_pct", "Then trail", "% below highest"],
  ["min_days", "No carry if expiry within", "days"],
];

function Card({ label, value, sub, cls }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="text-[11px] uppercase tracking-wide text-mutedText">{label}</div>
      <div className={`text-2xl font-bold font-mono mt-1 ${cls ?? "text-white"}`}>{value}</div>
      {sub && <div className="text-xs text-mutedText font-mono mt-1">{sub}</div>}
    </div>
  );
}

function Switch({ on, label, onClick }: { on: boolean; label: string; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={on}
      className={`px-3 py-1.5 rounded text-xs font-bold border ${on ? "bg-bullish/15 text-bullish border-bullish/40" : "bg-surfaceHover text-mutedText border-surfaceBorder"}`}
    >
      {label}: {on ? "ON" : "OFF"}
    </button>
  );
}

/** Part booking, trailing and BTST carry of the High Volume trades, with their own P&L and record. */
export default function HvBtstPanel() {
  const [d, setD] = useState<HvBtst | null>(null);
  const [edit, setEdit] = useState<Partial<Record<NumKey, string>>>({});
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [chart, setChart] = useState<{ id: string; view: "option" | "stock" } | null>(null);

  const load = () => fetchHvBtst().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const run = async (fn: () => Promise<{ message: string }>) => {
    setBusy(true);
    try {
      setMsg((await fn()).message);
      await load();
      return true;
    } catch (e: any) {
      setMsg(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    const body: Partial<HvBtstSettings> = {};
    for (const [k, label] of NUMBERS) {
      if (edit[k] === undefined) continue;
      const v = Number(edit[k]);
      if (edit[k] === "" || !Number.isFinite(v)) return setMsg(`${label}: enter a number.`);
      body[k] = k === "min_days" ? Math.round(v) : v;
    }
    if (await run(() => setHvBtstSettings(body))) setEdit({});
  };

  const s = d?.settings;
  const sum = d?.summary;
  const dirty = Object.keys(edit).length > 0;
  const carried = d?.positions.filter((p) => p.stage === "CARRIED").length ?? 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-bold text-white text-lg">
          High Volume BTST <span className="text-mutedText font-normal text-sm">· its own paper account, kept apart from the Paper Trading Terminal</span>
        </h2>
        {d?.account && (
          <span className="text-[11px] font-mono text-mutedText">
            Capital {inr(d.account.capital)} · Cash {inr(d.account.cash)} · Equity {inr(d.account.equity)}
          </span>
        )}
      </div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <Card label="Today's P&L" value={d ? inr(d.today.today_pnl, true) : "…"} cls={d ? tone(d.today.today_pnl) : undefined}
              sub={d ? `Closed today: ${d.today.today_closed_count}` : undefined} />
        <Card label="Open P&L" value={d ? inr(d.open_pnl, true) : "…"} cls={d ? tone(d.open_pnl) : undefined}
              sub={d ? `Invested ${inr(d.invested)}` : undefined} />
        <Card label="Booked on open trades" value={d ? inr(d.booked_open, true) : "…"} cls={d ? tone(d.booked_open) : undefined}
              sub={d ? `${d.positions.length} open · ${carried} carried` : undefined} />
        <Card label="Total net P&L" value={sum ? inr(sum.net_pnl, true) : "…"} cls={sum ? tone(sum.net_pnl) : undefined}
              sub={sum ? `${sum.trades} closed trades` : undefined} />
        <Card label="Win rate" value={sum ? `${sum.win_rate_pct}%` : "…"}
              sub={sum ? `${sum.wins}W / ${sum.losses}L${sum.profit_factor ? ` · PF ${sum.profit_factor}` : ""}` : undefined} />
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
          <h3 className="font-bold text-sm text-white">
            High Volume BTST <span className="text-mutedText font-normal">· book part at target, trail the rest, carry runners only</span>
          </h3>
          {s && (
            <div className="flex gap-2">
              {d &&
                (d.active ? (
                  <button
                    disabled={busy}
                    onClick={() => {
                      const n = d.positions.length;
                      const live = d.positions.some((p) => p.live);
                      if (!confirm(`Close High Volume BTST?\n\n${n ? `Its ${n} open trade(s) will be sold now at the current price${live ? " (real orders too)" : ""}, and n` : "N"}o new High Volume trades will be bought until you press Resume.`)) return;
                      run(() => setHvBtstActive(false));
                    }}
                    className="px-3 py-1 rounded border border-bearish/50 bg-bearish/10 text-bearish text-[11px] font-mono font-bold"
                    title="Sell this panel's open trade(s) now and buy no new High Volume trades until you resume"
                  >
                    ✕ Close High Volume
                  </button>
                ) : (
                  <button
                    disabled={busy}
                    onClick={() => run(() => setHvBtstActive(true))}
                    className="px-3 py-1 rounded border border-bullish/50 bg-bullish/10 text-bullish text-[11px] font-mono font-bold"
                    title="Let High Volume BTST buy again from the next signal"
                  >
                    ▶ Resume High Volume
                  </button>
                ))}
              <Switch on={s.runner} label="Part booking" onClick={() => run(() => setHvBtstSettings({ runner: !s.runner }))} />
              <Switch
                on={s.carry}
                label="BTST carry"
                onClick={() => {
                  if (s.carry && !confirm("Turn BTST carry off? Open runners will then be squared off at 15:15.")) return;
                  run(() => setHvBtstSettings({ carry: !s.carry }));
                }}
              />
            </div>
          )}
        </div>
        {s && (
          <>
            <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
              {NUMBERS.map(([k, label, unit]) => (
                <label key={k} className="space-y-1 text-[11px] text-mutedText font-mono">
                  <span className="block">{label}</span>
                  <input
                    type="number"
                    value={edit[k] ?? String(s[k])}
                    onChange={(e) => setEdit((v) => ({ ...v, [k]: e.target.value }))}
                    className="w-24 bg-background border border-surfaceBorder rounded px-2.5 py-1.5 text-sm font-mono text-white"
                  />
                  <span className="block text-[10px]">{unit}</span>
                </label>
              ))}
              <div className="flex gap-2 pb-4">
                <button onClick={save} disabled={!dirty || busy} className="px-4 py-1.5 rounded text-xs font-bold bg-bullish text-black hover:bg-bullish/90 disabled:opacity-40">
                  Save
                </button>
                {dirty && (
                  <button onClick={() => { setEdit({}); setMsg(""); }} className="text-xs text-mutedText hover:text-white">Cancel</button>
                )}
              </div>
            </div>
            {msg && <div className="text-xs text-warning font-mono mt-1">{msg}</div>}
            <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
              <span className="text-mutedText">Example, bought at ₹100:</span>
              <span className="px-2 py-0.5 rounded bg-bearish/10 text-bearish border border-bearish/30">SL {(100 - s.sl_pct).toFixed(0)}</span>
              {s.runner ? (
                <>
                  <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">
                    at {100 + s.target_pct}: sell {s.book_pct}%, SL to {100 + s.runner_sl_pct}
                  </span>
                  {[1.6, 1.8, 2, 2.5].map((x) => Math.round(100 * x)).filter((x) => x > 100 + s.target_pct).map((x) => (
                    <span key={x} className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">
                      at {x}: SL {Math.max(100 + s.runner_sl_pct, x * (1 - s.trail_pct / 100)).toFixed(1)}
                    </span>
                  ))}
                </>
              ) : (
                <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">at {100 + s.target_pct}: sell everything</span>
              )}
            </div>
            <div className="mt-2 text-[11px] text-mutedText font-mono">
              Changes apply to new trades. {s.runner && s.carry
                ? `At ${d.eod_exit} only runners are kept; they close by ${d.eod_exit} next session. Expiry within ${s.min_days} days is not carried.`
                : `Nothing is carried: everything squares off at ${d.eod_exit}.`} A 1-lot trade can&apos;t be split and sells fully at the target.
              The stop loss works only while TradePilot is running. Its own paper account (separate cash and record); same trade size as the terminal.
            </div>
          </>
        )}
      </div>

      <HighVolumeStocks />

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-sm text-white mb-2">Open High Volume trades ({d?.positions.length ?? 0})</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase">
              <tr>
                {["Contract", "Charts", "Stage", "Tonight", "Opened", "Expiry", "Lots", "Entry → Now", "Stop loss", "Target", "Booked", "Open P&L", ""].map((h, i) => (
                  <th key={i} className="py-1 px-2">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.positions ?? []).map((p) => {
                const [label, cls, tip] = STAGE[p.stage];
                return (
                  <tr key={p.id}>
                    <td className="py-1.5 px-2 text-white whitespace-nowrap">
                      {p.symbol}
                      {p.live && <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-bearish text-onAccent">LIVE {p.live}</span>}
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap">
                      <button onClick={() => setChart({ id: p.id, view: "option" })} title="Option premium chart" className="p-1 rounded border border-surfaceBorder text-mutedText hover:text-white mr-1">
                        <CandlestickChart className="w-3.5 h-3.5" />
                      </button>
                      <button onClick={() => setChart({ id: p.id, view: "stock" })} title="Stock chart" className="p-1 rounded border border-surfaceBorder text-mutedText hover:text-white">
                        <LineChart className="w-3.5 h-3.5" />
                      </button>
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap" title={tip}>
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${cls}`}>{label}</span>
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap text-mutedText">
                      {p.carry_tonight ? <span className="text-warning font-bold">Carry</span>
                        : p.stage === "CARRIED" ? `Closes ${d?.eod_exit}`
                        : p.stage === "FULL" && p.carry_ok ? "Carry if target hit" : `Closes ${d?.eod_exit}`}
                    </td>
                    <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(p.opened_at)}</td>
                    <td className="py-1.5 px-2 text-warning whitespace-nowrap">
                      {day(p.expiry)}{p.days_to_expiry !== null && <span className="text-mutedText text-[10px]"> ({p.days_to_expiry}d)</span>}
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap">
                      {p.lots}{p.book_lots > 0 && <span className="text-mutedText text-[10px]"> (book {p.book_lots})</span>}
                    </td>
                    <td className="py-1.5 px-2 whitespace-nowrap">
                      {p.entry} → <span className="text-white">{p.ltp}</span> <span className={tone(p.change_pct)}>({p.change_pct}%)</span>
                    </td>
                    <td className="py-1.5 px-2 text-bearish whitespace-nowrap">
                      {p.stop_loss}
                      {p.peak !== null && p.trail_pct !== null && <span className="text-mutedText text-[10px]"> · peak {p.peak}</span>}
                    </td>
                    <td className="py-1.5 px-2 text-bullish">{p.target ?? <span className="text-mutedText">None</span>}</td>
                    <td className={`py-1.5 px-2 ${tone(p.booked)}`}>{p.booked ? inr(p.booked, true) : "—"}</td>
                    <td className={`py-1.5 px-2 font-bold ${tone(p.open_pnl)}`}>{inr(p.open_pnl, true)}</td>
                    <td className="py-1.5 px-2 text-right">
                      <button
                        disabled={busy}
                        onClick={() => confirm(`Exit ${p.symbol} now${p.live ? " (real order too)" : " (paper)"}?`) && run(() => exitHvBtst(p.id, "all"))}
                        className="px-2 py-0.5 rounded text-[10px] font-bold bg-bearish/15 text-bearish border border-bearish/40 hover:bg-bearish hover:text-onAccent disabled:opacity-40"
                      >
                        Exit
                      </button>
                    </td>
                  </tr>
                );
              })}
              {d && d.positions.length === 0 && (
                <tr><td colSpan={13} className="py-4 text-center text-mutedText">No open High Volume trades.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-sm text-white mb-2">Trade record <span className="text-mutedText font-normal">· High Volume only</span></h3>
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
              <tr>
                {["Contract", "Opened", "Closed", "Lots", "Entry", "Exits", "Charges", "Net P&L"].map((h) => <th key={h} className="py-1 px-2">{h}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.history ?? []).map((t) => (
                <tr key={t.id}>
                  <td className="py-1.5 px-2 text-white whitespace-nowrap">{t.symbol}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(t.opened_at)}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(t.closed_at)}</td>
                  <td className="py-1.5 px-2">{t.lots ?? t.quantity}</td>
                  <td className="py-1.5 px-2">{t.entry_price}</td>
                  <td className="py-1.5 px-2 text-mutedText">
                    {(t.exits ?? []).map((x) => `${x.quantity} @ ${x.price} ${x.reason.replace(/_/g, " ")}`).join(" · ") || (t.exit_reason ?? "")}
                  </td>
                  <td className="py-1.5 px-2 text-mutedText">{inr(t.charges)}</td>
                  <td className={`py-1.5 px-2 font-bold ${tone(t.net_pnl)}`}>{inr(t.net_pnl, true)} <span className="font-normal text-[10px]">({t.pnl_pct}%)</span></td>
                </tr>
              ))}
              {d && d.history.length === 0 && (
                <tr><td colSpan={8} className="py-4 text-center text-mutedText">No closed High Volume trades yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {chart && (
        <PositionChartModal key={chart.id + chart.view} positionId={chart.id} initialView={chart.view} isOption account="hvbtst" onClose={() => setChart(null)} />
      )}
    </div>
  );
}
