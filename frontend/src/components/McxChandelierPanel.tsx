"use client";

import React, { useEffect, useState } from "react";
import { CandlestickChart, LineChart } from "lucide-react";
import { exitMcxChandelier, fetchMcxChandelier, McxChandelier, setMcxChandelierSettings } from "@/lib/api";
import PositionChartModal from "@/components/PositionChartModal";
import McxSettingsPanel from "@/components/McxSettingsPanel";

const NAMES: Record<string, string> = {
  GOLD: "Gold", GOLDM: "Gold Mini", SILVER: "Silver", SILVERM: "Silver Mini", CRUDEOIL: "Crude Oil", CRUDEOILM: "Crude Oil Mini",
};

const inr = (v: number, sign = false) =>
  `${sign && v > 0 ? "+" : v < 0 ? "−" : ""}₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const tone = (v: number) => (v > 0 ? "text-bullish" : v < 0 ? "text-bearish" : "text-white");
const hhmm = (iso?: string) =>
  iso ? new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }) : "—";
const when = (iso?: string) =>
  iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "—";

const day = (iso?: string | null) =>
  iso ? new Date(iso + "T00:00:00+05:30").toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "2-digit" }) : "—";
const daysLeft = (iso?: string | null) => {
  if (!iso) return null;
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });     // YYYY-MM-DD in IST
  return Math.max(0, Math.round((Date.parse(iso) - Date.parse(today)) / 86400000));
};

function Card({ label, value, sub, cls }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="text-[11px] uppercase tracking-wide text-mutedText">{label}</div>
      <div className={`text-2xl font-bold font-mono mt-1 ${cls ?? "text-white"}`}>{value}</div>
      {sub && <div className="text-xs text-mutedText font-mono mt-1">{sub}</div>}
    </div>
  );
}

/**
 * MCX Gold / Silver / Crude auto-trading on the Chandelier Exit signal, in its own paper account
 * (own capital, positions and trade record, separate from the main auto trades).
 */
export default function McxChandelierPanel() {
  const [d, setD] = useState<McxChandelier | null>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [posChart, setPosChart] = useState<{ id: string; view: "option" | "stock" } | null>(null);

  const load = () => fetchMcxChandelier().then(setD).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const exit = async (id: string, symbol: string) => {
    if (!confirm(`Exit ${symbol} now (paper)?`)) return;
    setBusy(id);
    try {
      setMsg((await exitMcxChandelier(id)).message);
      load();
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusy(null);
    }
  };

  const a = d?.account;
  const s = a?.summary;

  return (
    <div className="space-y-4">
      {/* Account: its own ₹10 lakh, nothing shared with the main auto trades */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <Card label="Virtual capital" value={a ? inr(a.equity) : "…"} sub={a ? `Started with ${inr(a.capital)}` : undefined} />
        <Card label="Today's P&L" value={a ? inr(a.today_pnl, true) : "…"} cls={a ? tone(a.today_pnl) : undefined}
              sub={a ? `Closed today: ${a.today_trades}` : undefined} />
        <Card label="Open P&L" value={a ? inr(a.open_pnl, true) : "…"} cls={a ? tone(a.open_pnl) : undefined}
              sub={a ? `Invested ${inr(a.invested)} · Cash ${inr(a.cash)}` : undefined} />
        <Card label="Total P&L" value={a ? inr(a.total_pnl, true) : "…"} cls={a ? tone(a.total_pnl) : undefined}
              sub={a ? `${((a.total_pnl / a.capital) * 100).toFixed(2)}% on capital` : undefined} />
        <Card label="Win rate" value={s ? `${s.win_rate_pct}%` : "…"}
              sub={s ? `${s.trades} trades (${s.wins}W / ${s.losses}L)${s.profit_factor ? ` · PF ${s.profit_factor}` : ""}` : undefined} />
      </div>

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

      {/* Open positions of this account */}
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">
          Open positions <span className="text-mutedText font-normal text-sm">({d?.positions.length ?? 0})</span>
        </h3>
        {msg && <div className="mb-2 text-xs font-mono text-warning">{msg}</div>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase">
              <tr>
                <th className="py-1 px-2">Contract</th>
                <th className="py-1 px-2">Charts</th>
                <th className="py-1 px-2">Expiry</th>
                <th className="py-1 px-2">Opened</th>
                <th className="py-1 px-2 text-right">Lots</th>
                <th className="py-1 px-2 text-right">Entry</th>
                <th className="py-1 px-2 text-right">LTP</th>
                <th className="py-1 px-2 text-right">Stop</th>
                <th className="py-1 px-2 text-right">Invested</th>
                <th className="py-1 px-2 text-right">P&amp;L</th>
                <th className="py-1 px-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.positions ?? []).map((p) => (
                <tr key={p.id}>
                  <td className="py-1.5 px-2 text-white whitespace-nowrap">
                    {p.symbol}
                    {p.live && <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-bearish text-onAccent">LIVE {p.live}</span>}
                  </td>
                  <td className="py-1.5 px-2 whitespace-nowrap">
                    <button
                      onClick={() => setPosChart({ id: p.id, view: "option" })}
                      title="Option premium chart with buy / stop levels"
                      className="p-1 rounded border border-surfaceBorder text-mutedText hover:text-white mr-1"
                    >
                      <CandlestickChart className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => setPosChart({ id: p.id, view: "stock" })}
                      title="Futures chart with the buy point and approximate stop"
                      className="p-1 rounded border border-surfaceBorder text-mutedText hover:text-white"
                    >
                      <LineChart className="w-3.5 h-3.5" />
                    </button>
                  </td>
                  <td className="py-1.5 px-2 text-warning whitespace-nowrap">
                    {day(p.expiry)}
                    {p.expiry && <span className="text-mutedText text-[10px]"> ({daysLeft(p.expiry)}d)</span>}
                  </td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(p.opened_at)}</td>
                  <td className="py-1.5 px-2 text-right">{p.lots}</td>
                  <td className="py-1.5 px-2 text-right">{p.entry}</td>
                  <td className="py-1.5 px-2 text-right text-white">{p.ltp}</td>
                  <td className="py-1.5 px-2 text-right text-bearish">{p.stop_loss}</td>
                  <td className="py-1.5 px-2 text-right">{inr(p.invested)}</td>
                  <td className={`py-1.5 px-2 text-right font-bold ${tone(p.pnl)}`}>{inr(p.pnl, true)}</td>
                  <td className="py-1.5 px-2 text-right">
                    <button
                      disabled={busy === p.id}
                      onClick={() => exit(p.id, p.symbol)}
                      className="px-2 py-0.5 rounded text-[10px] font-bold bg-bearish/15 text-bearish border border-bearish/40 hover:bg-bearish hover:text-onAccent disabled:opacity-40"
                    >
                      Exit
                    </button>
                  </td>
                </tr>
              ))}
              {(d?.positions.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={11} className="py-4 text-center text-mutedText">No open MCX Chandelier trades.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* This account's own trade record */}
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-2">
          <h3 className="font-bold text-white">
            Trade record <span className="text-mutedText font-normal text-sm">· MCX Chandelier only</span>
          </h3>
          {s && s.trades > 0 && (
            <span className="text-[11px] font-mono text-mutedText">
              Net <span className={tone(s.net_pnl)}>{inr(s.net_pnl, true)}</span> · charges {inr(s.charges)} · best {inr(s.best_trade, true)} ·
              worst {inr(s.worst_trade, true)}
            </span>
          )}
        </div>
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
              <tr>
                <th className="py-1 px-2">Contract</th>
                <th className="py-1 px-2">Expiry</th>
                <th className="py-1 px-2">Opened</th>
                <th className="py-1 px-2">Closed</th>
                <th className="py-1 px-2 text-right">Lots</th>
                <th className="py-1 px-2 text-right">Entry</th>
                <th className="py-1 px-2 text-right">Exit</th>
                <th className="py-1 px-2">Reason</th>
                <th className="py-1 px-2 text-right">Charges</th>
                <th className="py-1 px-2 text-right">Net P&amp;L</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.history ?? []).map((t) => (
                <tr key={t.id}>
                  <td className="py-1.5 px-2 text-white whitespace-nowrap">{t.symbol}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{day(t.expiry)}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(t.opened_at)}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(t.closed_at)}</td>
                  <td className="py-1.5 px-2 text-right">{t.lots ?? t.quantity}</td>
                  <td className="py-1.5 px-2 text-right">{t.entry_price}</td>
                  <td className="py-1.5 px-2 text-right">{t.exit_price}</td>
                  <td className="py-1.5 px-2 text-mutedText">{(t.exit_reason ?? "").replace(/_/g, " ")}</td>
                  <td className="py-1.5 px-2 text-right text-mutedText">{inr(t.charges)}</td>
                  <td className={`py-1.5 px-2 text-right font-bold ${tone(t.net_pnl)}`}>
                    {inr(t.net_pnl, true)} <span className="font-normal text-[10px]">({t.pnl_pct}%)</span>
                  </td>
                </tr>
              ))}
              {(d?.history.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={10} className="py-4 text-center text-mutedText">No MCX Chandelier trades yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {posChart && (
        <PositionChartModal
          key={posChart.id + posChart.view}
          positionId={posChart.id}
          initialView={posChart.view}
          isOption
          account="mcx"
          onClose={() => setPosChart(null)}
        />
      )}

      <p className="text-[10px] text-mutedText">
        Chandelier Exit (everget, GPL-3.0) on the future each option follows; a bar counts about 50 seconds after it closes, once its final price is confirmed. Its own ₹10 lakh paper account and
        trade record (data/mcx_chandelier/), not counted in the main auto trades. Real orders only if Live Trading is ON with
        &quot;Automatic strategies&quot; ticked. Settings: MCX_CE_* in .env.
      </p>
    </div>
  );
}
