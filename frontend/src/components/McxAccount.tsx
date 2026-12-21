"use client";

import React, { useState } from "react";
import { CandlestickChart, LineChart, Pencil } from "lucide-react";
import { McxAccountData, McxCePosition, setStrategyLevels } from "@/lib/api";
import PositionChartModal from "@/components/PositionChartModal";
import PositionLevelsModal from "@/components/PositionLevelsModal";

export const MCX_NAMES: Record<string, string> = {
  GOLD: "Gold", GOLDM: "Gold Mini", SILVER: "Silver", SILVERM: "Silver Mini", CRUDEOIL: "Crude Oil", CRUDEOILM: "Crude Oil Mini",
};

export const inr = (v: number, sign = false) =>
  `${sign && v > 0 ? "+" : v < 0 ? "−" : ""}₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
export const tone = (v: number) => (v > 0 ? "text-bullish" : v < 0 ? "text-bearish" : "text-white");
/** Signed percentage of `base`, e.g. +12.50%; a dash when there is nothing to divide by. */
export const pct = (v: number, base: number) =>
  base > 0 ? `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs((v / base) * 100).toFixed(2)}%` : "—";
export const hhmm = (iso?: string) =>
  iso ? new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }) : "—";
export const when = (iso?: string) =>
  iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "—";

export const day = (iso?: string | null) =>
  iso ? new Date(iso + "T00:00:00+05:30").toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "2-digit" }) : "—";
export const daysLeft = (iso?: string | null) => {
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

/** Capital and P&L cards of one MCX strategy's own paper account. */
export function McxAccountCards({ d }: { d: McxAccountData | null }) {
  const a = d?.account;
  const s = a?.summary;
  return (
    <>
      {/* Account: its own ₹10 lakh, nothing shared with the main auto trades */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <Card label="Virtual capital" value={a ? inr(a.equity) : "…"} sub={a ? `Started with ${inr(a.capital)}` : undefined} />
        <Card label="Today's P&L" value={a ? inr(a.today_pnl, true) : "…"} cls={a ? tone(a.today_pnl) : undefined}
              sub={a ? `${pct(a.today_pnl, a.capital)} on capital · closed ${a.today_trades}` : undefined} />
        <Card label="Open P&L" value={a ? inr(a.open_pnl, true) : "…"} cls={a ? tone(a.open_pnl) : undefined}
              sub={a ? `${a.invested > 0 ? `${pct(a.open_pnl, a.invested)} on invested · ` : ""}Invested ${inr(a.invested)} · Cash ${inr(a.cash)}` : undefined} />
        <Card label="Total P&L" value={a ? inr(a.total_pnl, true) : "…"} cls={a ? tone(a.total_pnl) : undefined}
              sub={a ? `${pct(a.total_pnl, a.capital)} on capital` : undefined} />
        <Card label="Win rate" value={s ? `${s.win_rate_pct}%` : "…"}
              sub={s ? `${s.trades} trades (${s.wins}W / ${s.losses}L)${s.profit_factor ? ` · PF ${s.profit_factor}` : ""}` : undefined} />
      </div>
    </>
  );
}

const LEVELS_PATH = { mcx: "mcx-chandelier", mcxrb: "mcx-range", nifty: "nifty-break", niftyxo: "nifty-cross", mcxxo: "mcx-cross", skiprev: "skip-reverse",
  cap25k: "capital-test/25k", cap75k: "capital-test/75k" } as const;

/** Open positions (with Exit and charts) and the trade record of one MCX strategy's own paper account. */
export function McxAccountTables({
  d,
  label,
  version,
  chartAccount,
  exitFn,
  reload,
}: {
  d: McxAccountData | null;
  label: string;
  chartAccount: "mcx" | "mcxrb" | "nifty" | "niftyxo" | "mcxxo" | "skiprev" | "cap25k" | "cap75k";
  version?: string; // shown on every row, for accounts compared side by side
  exitFn: (id: string) => Promise<{ message: string }>;
  reload: () => void;
}) {
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [posChart, setPosChart] = useState<{ id: string; view: "option" | "stock" } | null>(null);
  const [editing, setEditing] = useState<McxCePosition | null>(null);
  const s = d?.account.summary;

  const exit = async (id: string, symbol: string) => {
    if (!confirm(`Exit ${symbol} now (paper)?`)) return;
    setBusy(id);
    try {
      setMsg((await exitFn(id)).message);
      reload();
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      {/* Open positions of this account */}
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">
          Open positions <span className="text-mutedText font-normal text-sm">{version && `· ${version} `}({d?.positions.length ?? 0})</span>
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
                <th className="py-1 px-2 text-right">Target</th>
                <th className="py-1 px-2 text-right">Invested</th>
                <th className="py-1 px-2 text-right">P&amp;L</th>
                <th className="py-1 px-2 text-right" title="Profit or loss as a % of the amount invested, before charges">P&amp;L %</th>
                <th className="py-1 px-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.positions ?? []).map((p) => (
                <tr key={p.id}>
                  <td className="py-1.5 px-2 text-white whitespace-nowrap">
                    {version && <span className="mr-1.5 px-1 rounded text-[9px] font-bold bg-sky-500/15 text-sky-400">{version}</span>}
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
                  <td className="py-1.5 px-2 text-right text-bearish whitespace-nowrap">
                    {p.stop_loss > 0 ? p.stop_loss : "none"} <span className="text-[10px]">{p.stop_loss > 0 && `(${pct(p.stop_loss - p.entry, p.entry)})`}</span>
                    {p.half_booked && (
                      <span
                        className="ml-1 px-1 rounded text-[9px] font-bold bg-bullish/15 text-bullish"
                        title="Half the lots were booked at +10%; the stop on the rest is at the entry price"
                      >
                        ½ BOOKED · BE
                      </span>
                    )}
                  </td>
                  <td className="py-1.5 px-2 text-right whitespace-nowrap">
                    {p.target ? (
                      <span className="text-bullish">
                        {p.target} <span className="text-[10px]">({pct(p.target - p.entry, p.entry)})</span>
                      </span>
                    ) : (
                      <span className="text-mutedText">none</span>
                    )}
                  </td>
                  <td className="py-1.5 px-2 text-right">{inr(p.invested)}</td>
                  <td className={`py-1.5 px-2 text-right whitespace-nowrap font-bold ${tone(p.pnl)}`}>{inr(p.pnl, true)}</td>
                  <td className={`py-1.5 px-2 text-right whitespace-nowrap font-bold ${tone(p.pnl)}`}>{pct(p.pnl, p.invested)}</td>
                  <td className="py-1.5 px-2 text-right whitespace-nowrap">
                    <button
                      onClick={() => setEditing(p)}
                      title="Set your own stop loss and target for this trade"
                      className="px-2 py-0.5 mr-1 rounded text-[10px] font-bold border border-surfaceBorder text-mutedText hover:text-white"
                    >
                      <Pencil className="inline w-3 h-3 mr-1" />
                      SL / Target
                    </button>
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
                  <td colSpan={13} className="py-4 text-center text-mutedText">No open {label} trades.</td>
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
            Trade record <span className="text-mutedText font-normal text-sm">· {label} only</span>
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
                <th className="py-1 px-2 text-right" title="Net profit or loss, after charges, as a % of the amount invested">Net %</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.history ?? []).map((t) => (
                <tr key={t.id}>
                  <td className="py-1.5 px-2 text-white whitespace-nowrap">
                    {version && <span className="mr-1.5 px-1 rounded text-[9px] font-bold bg-sky-500/15 text-sky-400">{version}</span>}
                    {t.symbol}
                  </td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{day(t.expiry)}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(t.opened_at)}</td>
                  <td className="py-1.5 px-2 text-mutedText whitespace-nowrap">{when(t.closed_at)}</td>
                  <td className="py-1.5 px-2 text-right">{t.lots ?? t.quantity}</td>
                  <td className="py-1.5 px-2 text-right">{t.entry_price}</td>
                  <td className="py-1.5 px-2 text-right">{t.exit_price}</td>
                  <td className="py-1.5 px-2 text-mutedText">{(t.exit_reason ?? "").replace(/_/g, " ")}</td>
                  <td className="py-1.5 px-2 text-right text-mutedText">{inr(t.charges)}</td>
                  <td className={`py-1.5 px-2 text-right whitespace-nowrap font-bold ${tone(t.net_pnl)}`}>
                    {inr(t.net_pnl, true)}
                  </td>
                  <td className={`py-1.5 px-2 text-right whitespace-nowrap font-bold ${tone(t.net_pnl)}`}>{pct(t.pnl_pct, 100)}</td>
                </tr>
              ))}
              {(d?.history.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={11} className="py-4 text-center text-mutedText">No {label} trades yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {editing && (
        <PositionLevelsModal
          key={editing.id}
          pos={editing}
          ltp={d?.positions.find((p) => p.id === editing.id)?.ltp ?? editing.ltp}
          save={(levels) => setStrategyLevels(LEVELS_PATH[chartAccount], editing.id, levels)}
          onClose={() => setEditing(null)}
          onSaved={(m) => {
            setEditing(null);
            setMsg(m);
            setTimeout(() => setMsg(""), 6000);
            reload();
          }}
        />
      )}

      {posChart && (
        <PositionChartModal
          key={posChart.id + posChart.view}
          positionId={posChart.id}
          initialView={posChart.view}
          isOption
          account={chartAccount}
          onClose={() => setPosChart(null)}
        />
      )}
    </>
  );
}
