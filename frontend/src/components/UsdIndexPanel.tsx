"use client";

import React, { useEffect, useState } from "react";
import { exitUsdIndex, fetchUsdIndex, setUsdIndexSettings, setUsdMarketActive, UsdIndex, UsdMarket } from "@/lib/api";
import { hhmm, when } from "@/components/McxAccount";
import UsdIndexChart from "@/components/UsdIndexChart";

const usd = (v: number | null | undefined, sign = false) =>
  v === null || v === undefined
    ? "—"
    : `${sign && v > 0 ? "+" : v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const MARKETS: { key: UsdMarket; label: string }[] = [
  { key: "nq", label: "Nasdaq" },
  { key: "btc", label: "Bitcoin" },
  { key: "eth", label: "Ether · ETH" },
  { key: "xau", label: "Gold · XAUUSD" },
];
const MARKET_KEY = "tp.usdMarket";
const pct = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`;
/** BUY (long) or SELL (short), as a coloured badge. */
function Act({ side }: { side: "LONG" | "SHORT" }) {
  const buy = side === "LONG";
  return (
    <span className={`px-1.5 py-px rounded font-bold text-[10px] ${buy ? "bg-bullish/15 text-bullish" : "bg-bearish/15 text-bearish"}`}
      title={buy ? "Buy: a long trade, gains when the price rises" : "Sell: a short trade, gains when the price falls"}>
      {buy ? "BUY" : "SELL"}
    </span>
  );
}
const tone = (v: number | null | undefined) => (!v ? "text-white" : v > 0 ? "text-bullish" : "text-bearish");

function Card({ label, value, cls = "text-white", sub }: { label: string; value: string; cls?: string; sub?: string }) {
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
      <div className="text-[10px] uppercase tracking-wide text-mutedText">{label}</div>
      <div className={`text-lg font-bold font-mono ${cls}`}>{value}</div>
      {sub && <div className="text-[10px] text-mutedText font-mono">{sub}</div>}
    </div>
  );
}

/** Contracts, stop loss, target and capital for the USD account. */
function SettingsBox({ d, market, onSaved, notify }: { d: UsdIndex; market: UsdMarket; onSaved: () => void; notify: (m: string) => void }) {
  const [f, setF] = useState({
    contracts: String(d.settings.contracts),
    sl_points: String(d.settings.sl_points),
    target_points: String(d.settings.target_points),
    trail_start_points: String(d.settings.trail_start_points ?? 0),
    trail_points: String(d.settings.trail_points ?? 0),
    capital: String(d.settings.capital),
  });
  const box = "w-24 bg-background border border-surfaceBorder rounded px-1.5 py-0.5 text-white";
  const field = (k: keyof typeof f, label: string, title: string) => (
    <label className="flex items-center gap-1.5" title={title}>
      {label}
      <input value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} inputMode="decimal" className={box} />
    </label>
  );
  const save = () =>
    setUsdIndexSettings({
      contracts: Number(f.contracts),
      sl_points: Number(f.sl_points),
      target_points: Number(f.target_points),
      trail_start_points: Number(f.trail_start_points),
      trail_points: Number(f.trail_points),
      capital: Number(f.capital),
    }, market)
      .then((r) => (notify(r.message), onSaved()))
      .catch((e) => notify(e.message));
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-3 flex flex-wrap items-center gap-3 text-[11px] font-mono text-mutedText">
      <span className="font-bold text-white text-xs">Settings</span>
      {field("contracts", "Contracts", `${d.contract}; $${d.margin.toLocaleString("en-US")} set aside per contract while open`)}
      {field("sl_points", "Stop loss (pts)", `Price points from entry, up to ${d.max_points.toLocaleString("en-US")}; 0 = none`)}
      {field("target_points", "Target (pts)", `Price points from entry, up to ${d.max_points.toLocaleString("en-US")}; 0 = none`)}
      {field("trail_start_points", "Trail after (pts)", "Trailing starts once the trade is this many points in profit")}
      {field("trail_points", "Trail by (pts)", "Then the stop follows this many points behind the best price, only tightening; 0 = no trailing")}
      {field("capital", "Capital $", "Starting capital; changing it moves the balance by the difference")}
      <button onClick={save} className="px-2 py-0.5 rounded bg-bullish/15 text-bullish border border-bullish/40 font-bold">
        Save
      </button>
    </div>
  );
}

/** USD EMA cross on Nasdaq, Bitcoin, Ether and gold: paper only, each market its own US-dollar account. */
export default function UsdIndexPanel() {
  const [market, setMarket] = useState<UsdMarket>("nq");
  const [d, setD] = useState<UsdIndex | null>(null);
  const [msg, setMsg] = useState("");
  const load = () => fetchUsdIndex(market).then((x) => x.instrument === market && setD(x)).catch(() => {});
  useEffect(() => {
    const saved = localStorage.getItem(MARKET_KEY) as UsdMarket | null;
    if (saved && MARKETS.some((m) => m.key === saved)) setMarket(saved);
  }, []);
  useEffect(() => {
    setD(null);
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [market]);
  const pick = (m: UsdMarket) => {
    setMarket(m);
    localStorage.setItem(MARKET_KEY, m);
  };
  const dec = d?.decimals ?? 3;
  const pts = (v: number | null | undefined) =>
    v === null || v === undefined ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  const notify = (m: string) => {
    setMsg(m);
    setTimeout(() => setMsg(""), 6000);
  };
  const closeMarket = () => {
    if (!d) return;
    const n = d.positions.length;
    if (!window.confirm(`Close ${d.symbol}?\n\n${n ? `Its ${n} open trade(s) will be closed at the current price, and n` : "N"}o new ${d.symbol} trades will be taken until you press Resume.`)) return;
    setUsdMarketActive(market, false).then((r) => (notify(r.message), load())).catch((e) => notify(e.message));
  };
  const resumeMarket = () => setUsdMarketActive(market, true).then((r) => (notify(r.message), load())).catch((e) => notify(e.message));
  const exit = (id: string) => exitUsdIndex(id, market).then((r) => (notify(r.message), load())).catch((e) => notify(e.message));

  const a = d?.account;
  const chip = "px-2 py-0.5 rounded border";
  const fastName = d ? `EMA ${d.fast_len}` : "EMA";
  const slowName = d ? `${d.slow_kind === "sma" ? "SMA" : "EMA"} ${d.slow_len}` : "EMA";
  const up = d?.trend === "UP";
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono">
        {MARKETS.map((m) => (
          <button
            key={m.key}
            onClick={() => pick(m.key)}
            className={`px-3 py-1 rounded border font-bold ${market === m.key ? "border-bullish text-bullish bg-bullish/10" : "border-surfaceBorder text-mutedText hover:text-white"}`}
          >
            {m.label}
          </button>
        ))}
        <span className="text-[10px] text-mutedText ml-1">each market has its own $ account and settings</span>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
        <Card label="Equity" value={usd(a?.equity)} sub={a ? `capital ${usd(a.capital)}` : undefined} />
        <Card label="Today" value={usd(a?.today, true)} cls={tone(a?.today)} />
        <Card label="Open P&L" value={usd(a?.unrealized, true)} cls={tone(a?.unrealized)} />
        <Card label="Booked P&L" value={usd(a?.realized, true)} cls={tone(a?.realized)}
          sub={a ? `${a.trades} trade(s)${a.win_rate !== null ? ` · ${a.win_rate}% won` : ""}` : undefined} />
        <Card label="Invested" value={usd(a?.invested)} sub={a ? `controls ${usd(a.exposure)}` : undefined} />
        <Card label="Free cash" value={usd(a?.free_cash)} />
      </div>

      {d && <SettingsBox key={market + JSON.stringify(d.settings)} d={d} market={market} onSaved={load} notify={notify} />}

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">
            {d?.name ?? MARKETS.find((m) => m.key === market)?.label} {fastName} / {slowName} Cross{" "}
            <span className="text-mutedText font-normal text-sm">· {d?.timeframe ?? "30m"} closes, buy or sell</span>
          </h3>
          {d && (
            <label className="flex items-center gap-1.5 text-[11px] font-mono text-mutedText">
              Timeframe
              <select
                value={d.timeframe}
                onChange={(e) => setUsdIndexSettings({ timeframe: e.target.value }, market).then((r) => (notify(r.message), load())).catch((er) => notify(er.message))}
                className="bg-background border border-surfaceBorder rounded px-2 py-1 text-white"
                title="Candle size for both lines. Backtest on Yahoo data, 1 contract, shown with each."
              >
                {d.timeframes.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.value} · backtest {t.backtest}
                  </option>
                ))}
              </select>
            </label>
          )}
          <span className="text-[11px] font-mono text-mutedText">
            <span className="px-2 py-0.5 mr-1.5 rounded bg-surfaceHover border border-surfaceBorder" title="This strategy never places real orders">
              PAPER ONLY
            </span>
            {!d ? "Loading…" : !d.enabled ? "OFF" : `${d.symbol} ${d.market_open ? "open" : "closed"}`} · separate $ account
          </span>
          {d &&
            (d.active ? (
              <button onClick={closeMarket} className="px-3 py-1 rounded border border-bearish/50 bg-bearish/10 text-bearish text-[11px] font-mono font-bold"
                title={`Close ${d.symbol}'s open trade(s) now and take no new ${d.symbol} trades until you resume`}>
                ✕ Close {d.symbol}
              </button>
            ) : (
              <button onClick={resumeMarket} className="px-3 py-1 rounded border border-bullish/50 bg-bullish/10 text-bullish text-[11px] font-mono font-bold"
                title={`Let ${d.symbol} trade again: it joins the current trend at the next confirmed candle`}>
                ▶ Resume {d.symbol}
              </button>
            ))}
        </div>
        {d && !d.active && (
          <div className="mb-2 px-3 py-2 rounded border border-bearish/40 bg-bearish/10 text-[11px] font-mono text-bearish">
            {d.symbol} is closed: no open trades and no new trades. Press Resume to trade it again.
          </div>
        )}
        {msg && <div className="mb-2 text-[11px] font-mono text-bullish">{msg}</div>}
        {d && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
            <span className={`${chip} bg-bullish/10 text-bullish border-bullish/30`}>
              {fastName} crosses above {slowName} → close any SELL, BUY
            </span>
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>
              {fastName} crosses below {slowName} → close any BUY, SELL
            </span>
            <span className={`${chip} bg-bearish/10 text-bearish border-bearish/30`}>
              {d.settings.sl_points ? `Stop loss ${d.settings.sl_points} pts (${usd(d.settings.sl_points * d.point_value)}/contract)` : "No stop loss"}
            </span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
              {d.settings.trail_points
                ? `Trailing ${d.settings.trail_points} pts after +${d.settings.trail_start_points}`
                : "No trailing stop"}
            </span>
            <span className={`${chip} bg-surfaceHover border-surfaceBorder`}>
              {d.settings.target_points ? `Target ${d.settings.target_points} pts` : "No target"} · {d.settings.contracts} contract(s) ×{" "}
              {usd(d.point_value).replace(".00", "")}/pt
            </span>
          </div>
        )}
        {d && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs font-mono">
            <div className="rounded border border-surfaceBorder p-3">
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="font-bold text-white text-sm">{d.symbol}</span>
                {d.trend && (
                  <span className={`px-2 py-0.5 rounded font-bold text-[10px] ${up ? "bg-bullish/15 text-bullish" : "bg-bearish/15 text-bearish"}`}>
                    {up ? `${fastName} above: BUY side` : `${fastName} below: SELL side`}
                  </span>
                )}
              </div>
              {d.error && <div className="text-warning">{d.error}</div>}
              <div className="text-mutedText space-y-0.5">
                <div>
                  Price <span className="text-white">{pts(d.price)}</span> at {hhmm(d.data_time ?? undefined)} IST
                </div>
                <div>
                  {fastName} <span className="text-white">{pts(d.fast)}</span> · {slowName} <span className="text-white">{pts(d.slow)}</span> · last candle{" "}
                  {hhmm(d.bar_close ?? undefined)}
                </div>
                <div className="text-[10px]">{d.source}</div>
              </div>
            </div>
            <div className="rounded border border-surfaceBorder p-3 text-[10px] text-mutedText space-y-0.5">
              <div className="font-bold text-white text-xs mb-1">Crosses and entries, last 24 hours</div>
              {d.last_join && (
                <div>
                  {when(d.last_join.at)} {d.last_join.side && <Act side={d.last_join.side} />} · {d.last_join.action}
                </div>
              )}
              {d.sat_out && <div className="text-warning">Sitting out the {d.sat_out === "LONG" ? "BUY" : "SELL"} side after an exit, until the trend turns</div>}
              {d.crosses.length === 0 && "No cross"}
              {d.crosses.map((x) => (
                <div key={x.at}>
                  {when(x.at)} <Act side={x.side} /> @{" "}
                  {pts(x.price)} · {x.action}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      <UsdIndexChart key={market} market={market} strategyTf={d?.timeframe} symbol={d?.symbol ?? "…"} decimals={dec}
        live={d?.live ?? (market === "btc" || market === "eth")} />

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">Open position</h3>
        {!d?.positions.length ? (
          <div className="text-xs text-mutedText">None</div>
        ) : (
          <table className="w-full text-xs font-mono">
            <thead className="text-mutedText text-left">
              <tr>
                <th>Buy / Sell</th><th>Contracts</th><th title="Margin set aside for this trade">Invested</th><th title="What the contracts control at today's price">Value</th>
                <th>Entry</th><th>Now</th><th>Stop</th><th>Target</th><th>Opened</th><th>P&L</th><th>Return</th><th />
              </tr>
            </thead>
            <tbody>
              {d.positions.map((p) => (
                <tr key={p.id} className="border-t border-surfaceBorder">
                  <td><Act side={p.side} /></td>
                  <td>{p.contracts}</td>
                  <td>{usd(p.invested)}</td>
                  <td>{usd(p.value)}</td>
                  <td>{pts(p.entry_price)}</td>
                  <td>{pts(p.current_price)}</td>
                  <td title={p.peak != null ? `best price ${pts(p.peak)}` : undefined}>
                    {pts(p.stop_loss)}
                    {p.trailing && <span className="ml-1 px-1 rounded bg-bullish/15 text-bullish text-[9px] font-bold">TRAILING</span>}
                  </td>
                  <td>{pts(p.target)}</td>
                  <td>{when(p.opened_at)}</td>
                  <td className={tone(p.pnl)}>{usd(p.pnl, true)}</td>
                  <td className={tone(p.pnl)}>{p.pnl != null && p.invested ? pct((100 * p.pnl) / p.invested) : "—"}</td>
                  <td>
                    <button onClick={() => exit(p.id)} className="px-2 py-0.5 rounded border border-bearish/40 text-bearish text-[10px] font-bold">
                      Exit
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">Trade history</h3>
        {!d?.history.length ? (
          <div className="text-xs text-mutedText">No trades yet</div>
        ) : (
          <table className="w-full text-xs font-mono">
            <thead className="text-mutedText text-left">
              <tr>
                <th>Buy / Sell</th><th>Contracts</th><th title="Margin set aside for this trade">Invested</th><th>Entry</th><th>Exit</th><th>Opened</th>
                <th>Closed</th><th>Reason</th><th>P&L</th><th>Return</th>
              </tr>
            </thead>
            <tbody>
              {d.history.map((t) => (
                <tr key={t.id + t.closed_at} className="border-t border-surfaceBorder">
                  <td><Act side={t.side} /></td>
                  <td>{t.contracts}</td>
                  <td>{usd(t.invested)}</td>
                  <td>{pts(t.entry_price)}</td>
                  <td>{pts(t.exit_price)}</td>
                  <td>{when(t.opened_at)}</td>
                  <td>{when(t.closed_at)}</td>
                  <td>{t.exit_reason}</td>
                  <td className={tone(t.pnl)}>{usd(t.pnl, true)}</td>
                  <td className={tone(t.pnl)}>{t.return_pct != null ? pct(t.return_pct) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {d && (
        <p className="text-[10px] text-mutedText">
          Paper only: never places real orders, even with Live Trading ON, and never touches the rupee accounts. Prices: {d.source}; Upstox has
          none of these. A candle counts once Yahoo shows it complete and two reads agree. Each contract is {d.contract}, ${d.fee.toFixed(2)} a side,
          ${d.margin.toLocaleString("en-US")} set aside while open. Trading hours: {d.hours}. With nothing held it joins the current trend at the next
          candle (BUY while {fastName} is above {slowName}, SELL while below), so a missed cross is not waited out; after a stop loss, target or
          Exit it sits out that side until the trend turns. Backtest (Yahoo data, 1 contract, always in the market):{" "}
          {d.timeframes.map((t) => `${t.value} ${t.backtest}`).join(", ")}. A guide, not a promise. Own record in data/usd_index/
          {d.instrument}/.
        </p>
      )}
    </div>
  );
}
