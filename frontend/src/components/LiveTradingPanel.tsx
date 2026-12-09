"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { fetchLive, LiveAccount, LiveBroker, LiveState, setLive } from "@/lib/api";

const STATUS_CLS: Record<string, string> = {
  FILLED: "bg-bullish/15 text-bullish",
  PARTIAL: "bg-warning/15 text-warning",
  SENDING: "bg-surfaceHover text-lightText",
  BLOCKED: "bg-surfaceHover text-mutedText",
  NOT_FILLED: "bg-warning/15 text-warning",
  REJECTED: "bg-bearish/15 text-bearish",
  FAILED: "bg-bearish/15 text-bearish",
};

function when(iso: string) {
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** Dashboard panels that can send real orders, each picked on its own. */
const PANELS = [
  { key: "auto", label: "Paper Trading Terminal", desc: "Automatic strategies: PDH/PDL breakouts, High Volume (HV_ORB)" },
  { key: "mcx", label: "MCX Chandelier", desc: "Gold / Silver / Crude on the Chandelier Exit signal (its own account)" },
  { key: "niftyxo", label: "NIFTY EMA/SMA Cross", desc: "NIFTY ATM call / put on the EMA 9 / SMA 18 cross, squared off 15:15 (its own account)" },
  { key: "manual", label: "Manual Trading", desc: "Your own buys from the Manual Trading tab" },
] as const;

/** Real-money trading on one or more broker accounts: on/off switch, accounts, limits and the order log. */
export default function LiveTradingPanel() {
  const [d, setD] = useState<LiveState | null>(null);
  const [maxVal, setMaxVal] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => fetchLive().then((x) => (setD(x), setMaxVal((v) => v || String(x.settings.max_order_value)))).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  const apply = async (body: Parameters<typeof setLive>[0], ok?: string) => {
    setBusy(true);
    try {
      setD(await setLive(body));
      if (ok) setMsg(ok);
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };

  const on = !!d?.settings.enabled;
  const DEFAULT_NAMES: Record<LiveBroker, string> = {
    zerodha: "Zerodha",
    zerodha2: "Zerodha (2nd account)",
    upstox: "Upstox",
    upstox2: "Upstox (2nd account)",
  };
  const accounts: LiveAccount[] =
    d?.accounts ??
    (["zerodha", "upstox", "upstox2"] as LiveBroker[]).map((id) => ({
      id,
      name: d?.names?.[id] ?? DEFAULT_NAMES[id],
      connected: id === "upstox" ? !!d?.upstox_connected : id === "upstox2" ? !!d?.upstox2_connected : !!d?.zerodha_connected,
      user: id === "upstox" ? d?.upstox_user ?? null : id === "upstox2" ? d?.upstox2_user ?? null : d?.zerodha_user ?? null,
    }));
  const nameOf = (id?: string) => accounts.find((a) => a.id === id)?.name ?? (id ? DEFAULT_NAMES[id as LiveBroker] ?? id : "");
  const picked: LiveBroker[] = d?.settings.brokers ?? (d ? [d.settings.broker] : ["zerodha"]);
  const pickedAccts = accounts.filter((a) => picked.includes(a.id));
  const brokerName = pickedAccts.map((a) => a.name).join(" + ") || "your broker";
  const notLoggedIn = pickedAccts.filter((a) => !a.connected);
  const brokerOk = pickedAccts.length > 0 && notLoggedIn.length === 0;
  const short = (a: LiveAccount) =>
    a.name === DEFAULT_NAMES.upstox2 ? "Upstox 2" : a.name === DEFAULT_NAMES.zerodha2 ? "Zerodha 2" : a.name;
  const pickAccount = (id: LiveBroker) => {
    const next = picked.includes(id) ? picked.filter((b) => b !== id) : [...picked, id];
    if (next.length === 0) {
      setMsg("Keep at least one account picked.");
      return;
    }
    const names = accounts.filter((a) => next.includes(a.id)).map((a) => a.name).join(" + ");
    apply({ brokers: next }, `Live trading accounts: ${names}${next.length > 1 ? " (every trade goes to each)" : ""}`);
  };
  const toggle = () => {
    if (!d) return;
    if (!on) {
      const scope = PANELS.filter((p) => d.settings[p.key]).map((p) => p.label).join(", ");
      const each = pickedAccts.length > 1 ? `EACH of these ${pickedAccts.length} accounts: ${brokerName}` : `your ${brokerName} account`;
      if (
        !confirm(
          `Switch LIVE TRADING ON?\n\nFrom now on, ${scope ? `trades from: ${scope}` : "no trades (no panel is picked)"} will place REAL orders with REAL money on ${each}.${pickedAccts.length > 1 ? `\n\nThe same quantity is bought on every account, so ${pickedAccts.length}x the money is used.` : ""}\n\nMax per order (per account): ₹${d.settings.max_order_value.toLocaleString("en-IN")}. Exits (stop loss, target, Exit buttons) will SELL for real on every account that bought.`
        )
      )
        return;
      apply({ enabled: true }, `LIVE TRADING is ON: new buys go to ${brokerName} with real money.`);
    } else {
      apply({ enabled: false }, `Live trading OFF: new trades are paper only. Exits of positions already bought for real still sell on the account they were bought on.`);
    }
  };

  return (
    <div className={`rounded-lg p-4 text-xs border-2 ${on ? "border-bearish bg-bearish/5" : "border-surfaceBorder bg-surface"}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-bold text-sm text-white flex items-center gap-2">
            {on && <span className="px-2 py-0.5 rounded bg-bearish text-onAccent text-[11px] font-black animate-pulse">LIVE</span>}
            Live Trading · {brokerName} <span className="text-mutedText font-normal">· real orders with real money</span>
          </h3>
          <p className="text-mutedText font-mono mt-0.5">
            {on ? `ON: TradePilot's buys and exits are copied to ${brokerName} as real orders.` : "OFF: everything is paper only."}{" "}
            {pickedAccts.map((a, i) => (
              <span key={a.id}>
                {i > 0 && " · "}
                {a.name} {a.connected ? `logged in${a.user ? ` as ${a.user}` : ""}` : "not logged in (log in on the Brokers tab first)"}
              </span>
            ))}
            .
          </p>
        </div>
        <button
          disabled={busy || !d || (!on && !brokerOk)}
          onClick={toggle}
          className={`px-4 py-2 rounded font-black text-sm disabled:opacity-40 ${on ? "bg-surfaceHover text-white border border-surfaceBorder" : "bg-bearish text-onAccent"}`}
        >
          {on ? "SWITCH LIVE OFF" : "SWITCH LIVE ON"}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-4 font-mono">
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-mutedText mr-1" title="Pick one or more. Every trade is bought on each picked account with the same quantity.">
            Accounts <span className="text-[10px]">(pick one or more)</span>
          </span>
          {accounts.map((a) => {
            const sel = picked.includes(a.id);
            return (
              <button
                key={a.id}
                disabled={busy || on}
                title={on ? "Switch live off to change the accounts" : sel ? "Click to stop sending trades here" : "Click to also send every trade here"}
                onClick={() => pickAccount(a.id)}
                className={`px-2.5 py-1 rounded border disabled:cursor-not-allowed flex items-center gap-1 ${
                  sel ? "bg-bearish/15 text-bearish border-bearish/50 font-bold" : "border-surfaceBorder text-mutedText hover:text-white disabled:opacity-40"
                }`}
              >
                <span className="text-[10px]">{sel ? "☑" : "☐"}</span>
                {short(a)}
                <span className={`text-[9px] ${a.connected ? "text-bullish" : "text-mutedText"}`} title={a.connected ? "logged in" : "not logged in"}>●</span>
              </button>
            );
          })}
        </div>
        <label className="flex items-center gap-2">
          <span className="text-mutedText">Max ₹ per order{picked.length > 1 ? " (each account)" : ""}</span>
          <input
            type="number"
            min={1000}
            step={1000}
            value={maxVal}
            onChange={(e) => setMaxVal(e.target.value)}
            className="w-28 bg-background border border-surfaceBorder rounded px-2 py-1 text-white"
          />
          <button
            disabled={busy || !maxVal || Number(maxVal) === d?.settings.max_order_value}
            onClick={() => apply({ max_order_value: Number(maxVal) }, `Max per order set to ₹${Number(maxVal).toLocaleString("en-IN")}`)}
            className="px-2 py-1 rounded border border-surfaceBorder text-mutedText hover:text-white disabled:opacity-40"
          >
            Save
          </button>
        </label>
      </div>

      {/* Which panels send real orders when Live Trading is ON */}
      <div className="mt-3">
        <div className="text-mutedText font-mono mb-1.5">
          Real-money panels <span className="text-[10px]">· pick which panels place real orders when Live Trading is ON; the rest stay paper</span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
          {PANELS.map((p) => {
            const sel = !!d?.settings[p.key];
            return (
              <button
                key={p.key}
                disabled={busy || !d}
                onClick={() => {
                  if (!sel && on && !confirm(`Live Trading is ON. Send ${p.label} trades to ${brokerName} with REAL money from now on?`)) return;
                  apply({ [p.key]: !sel }, `${p.label}: ${!sel ? "REAL orders" : "paper only"}${on ? "" : " (when Live Trading is ON)"}`);
                }}
                className={`text-left rounded border p-2.5 transition disabled:opacity-40 ${
                  sel ? (on ? "border-bearish bg-bearish/10" : "border-warning bg-warning/10") : "border-surfaceBorder bg-surfaceHover hover:border-mutedText"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-white text-xs">{p.label}</span>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-black ${
                      sel ? (on ? "bg-bearish text-onAccent" : "bg-warning/20 text-warning") : "bg-surfaceBorder text-mutedText"
                    }`}
                  >
                    {sel ? (on ? "LIVE" : "LIVE WHEN ON") : "PAPER"}
                  </span>
                </div>
                <div className="text-[10px] text-mutedText mt-0.5">{p.desc}</div>
              </button>
            );
          })}
        </div>
      </div>

      <div className="mt-3 flex items-start gap-2 text-[11px] text-warning">
        <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
        <span>
          Orders are LIMIT orders 2% beyond the live price.{" "}
          {d?.carry_forward
            ? "Product NRML / D, so they can be carried overnight."
            : `Intraday only (MIS on Zerodha, I on Upstox): TradePilot sells everything at ${d?.eod_exit ?? "15:15"} (MCX ${d?.mcx_eod_exit ?? "22:50"}).`}{" "}
          {!d?.carry_forward && d?.carry_runners && "Exception: High Volume trades of 2+ lots are bought as NRML / D so their runner can be carried to the next session; the broker won't square those off, only TradePilot will, so it must be running at 15:15. "}
          A buy over the max per order stays paper only.
          Sells are never blocked and always go to the broker the position was bought on. {picked.length > 1 && "With several accounts picked, each one buys the same quantity and sells only what it holds; if one account fails the others still trade. "}
          Under SEBI&apos;s API rules a broker may only accept orders from a static IP you have registered in each account&apos;s
          Kite Connect / Upstox developer app; if orders are rejected for that, register this Mac&apos;s IP there. Check every live order in the
          broker app as well.
        </span>
      </div>
      {msg && <div className="mt-2 font-mono text-warning">{msg}</div>}

      <div className="mt-3 border-t border-surfaceBorder pt-3">
        <div className="font-bold text-white mb-2">Live orders</div>
        <div className="max-h-64 overflow-y-auto">
          <table className="w-full text-left font-mono">
            <thead className="text-mutedText text-[10px] uppercase">
              <tr>
                <th className="py-1 px-2">Time</th>
                <th className="py-1 px-2">Account</th>
                <th className="py-1 px-2">Side</th>
                <th className="py-1 px-2">Contract</th>
                <th className="py-1 px-2">Qty</th>
                <th className="py-1 px-2">Price</th>
                <th className="py-1 px-2">Status</th>
                <th className="py-1 px-2">Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.orders ?? []).filter((o) => o.event === "BUY" || o.event === "SELL" || o.event.startsWith("LIVE_")).map((o, i) =>
                o.event.startsWith("LIVE_") ? (
                  <tr key={i} className="text-mutedText">
                    <td className="py-1 px-2 whitespace-nowrap">{when(o.at)}</td>
                    <td colSpan={7} className="py-1 px-2">
                      Live trading switched {o.event === "LIVE_ON" ? "ON" : "OFF"}
                      {o.event === "LIVE_ON" && o.brokers?.length ? ` · ${o.brokers.map(nameOf).join(" + ")}` : ""}
                    </td>
                  </tr>
                ) : (
                  <tr key={i}>
                    <td className="py-1 px-2 whitespace-nowrap text-mutedText">{when(o.at)}</td>
                    <td className="py-1 px-2 whitespace-nowrap text-lightText">{nameOf(o.broker) || "—"}</td>
                    <td className={`py-1 px-2 font-bold ${o.event === "BUY" ? "text-bullish" : "text-bearish"}`}>{o.event}</td>
                    <td className="py-1 px-2 text-white whitespace-nowrap">{o.tradingsymbol || o.symbol}</td>
                    <td className="py-1 px-2">{o.qty}</td>
                    <td className="py-1 px-2">{o.avg_price ? `₹${o.avg_price}` : o.limit_price ? `limit ₹${o.limit_price}` : "—"}</td>
                    <td className="py-1 px-2">
                      <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${STATUS_CLS[o.status || ""] || "bg-surfaceHover text-mutedText"}`}>{o.status}</span>
                    </td>
                    <td className="py-1 px-2 text-mutedText">
                      {o.reason ? `${o.reason.replace(/_/g, " ")} · ` : ""}
                      {o.note}
                    </td>
                  </tr>
                )
              )}
              {(d?.orders ?? []).length === 0 && (
                <tr>
                  <td colSpan={8} className="py-4 text-center text-mutedText">No live orders yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
