"use client";

import React, { useEffect, useRef, useState } from "react";
import { Flame, RefreshCw } from "lucide-react";
import { ActiveOption, fetchMostActive, MostActive } from "@/lib/api";

const SORTS = [
  { id: "volume", label: "Volume (lots)" },
  { id: "turnover", label: "Turnover ₹" },
  { id: "oi", label: "Open interest" },
] as const;

const MONEY_CLS: Record<string, string> = {
  ITM: "bg-primary/15 text-primary",
  ATM: "bg-warning/15 text-warning",
  OTM: "bg-surfaceHover text-mutedText",
};

function inr(n: number) {
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(2)} L`;
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
}

/** Flashes green/red for a moment when the value goes up/down (live ticks). */
function Flash({ value, children, className = "" }: { value: number; children: React.ReactNode; className?: string }) {
  const prev = useRef(value);
  const [dir, setDir] = useState<"" | "up" | "down">("");
  useEffect(() => {
    if (value !== prev.current) {
      setDir(value > prev.current ? "up" : "down");
      prev.current = value;
      const t = setTimeout(() => setDir(""), 700);
      return () => clearTimeout(t);
    }
  }, [value]);
  const bg = dir === "up" ? "bg-bullish/25" : dir === "down" ? "bg-bearish/25" : "";
  return <span className={`px-1 rounded transition-colors duration-300 ${bg} ${className}`}>{children}</span>;
}

type BuyFn = (r: ActiveOption) => void;

function Side({ title, rows, call, loading, onBuy }: { title: string; rows: ActiveOption[]; call: boolean; loading: boolean; onBuy?: BuyFn }) {
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg overflow-hidden">
      <div className={`px-3 py-2 font-bold text-sm border-b border-surfaceBorder ${call ? "text-bullish" : "text-bearish"}`}>{title}</div>
      <div className="overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-mutedText text-[10px] uppercase">
            <tr>
              <th className="py-1.5 px-2">#</th>
              <th className="py-1.5 px-2">Stock</th>
              <th className="py-1.5 px-2 text-right">Strike</th>
              <th className="py-1.5 px-2 text-right">Premium</th>
              <th className="py-1.5 px-2 text-right">Lots traded</th>
              <th className="py-1.5 px-2 text-right">Turnover</th>
              <th className="py-1.5 px-2 text-right">OI lots</th>
              <th className="py-1.5 px-2" title="Pending buy qty vs sell qty in the order book">Buyers / sellers</th>
              {onBuy && <th className="py-1.5 px-2" />}
            </tr>
          </thead>
          <tbody className="divide-y divide-surfaceBorder/60">
            {rows.map((r, i) => (
              <tr key={r.key} className="hover:bg-surfaceHover/40">
                <td className="py-1.5 px-2 text-mutedText">{i + 1}</td>
                <td className="py-1.5 px-2">
                  <div className="text-white font-bold flex items-center gap-1">
                    {r.underlying}
                    {r.live && <span className="w-1.5 h-1.5 rounded-full bg-bullish animate-pulse" title="Streaming live" />}
                  </div>
                  <div className="text-[10px] text-mutedText">{r.spot ? `spot ₹${r.spot}` : ""}</div>
                </td>
                <td className="py-1.5 px-2 text-right whitespace-nowrap">
                  <span className="text-white font-bold">{r.strike}</span> <span className={call ? "text-bullish" : "text-bearish"}>{r.type}</span>
                  {r.moneyness && <span className={`ml-1 px-1 py-0.5 rounded text-[9px] font-bold ${MONEY_CLS[r.moneyness]}`}>{r.moneyness}</span>}
                </td>
                <td className="py-1.5 px-2 text-right whitespace-nowrap">
                  <Flash value={r.ltp}>₹{r.ltp}</Flash>
                  {r.change_pct != null && (
                    <div className={`text-[10px] ${r.change_pct >= 0 ? "text-bullish" : "text-bearish"}`}>
                      {r.change_pct >= 0 ? "+" : ""}
                      {r.change_pct}%
                    </div>
                  )}
                </td>
                <td className="py-1.5 px-2 text-right text-white">
                  <Flash value={r.lots}>{r.lots.toLocaleString("en-IN")}</Flash>
                </td>
                <td className="py-1.5 px-2 text-right">
                  <Flash value={r.turnover}>{inr(r.turnover)}</Flash>
                </td>
                <td className="py-1.5 px-2 text-right">
                  <Flash value={r.oi_lots}>{r.oi_lots.toLocaleString("en-IN")}</Flash>
                </td>
                <td className="py-1.5 px-2 min-w-[110px]">
                  {r.buy_pct == null ? (
                    <span className="text-mutedText">—</span>
                  ) : (
                    <div>
                      <div className="flex h-1.5 rounded overflow-hidden bg-bearish/60">
                        <div className="bg-bullish" style={{ width: `${r.buy_pct}%` }} />
                      </div>
                      <div className="flex justify-between text-[10px] mt-0.5">
                        <span className="text-bullish">{r.buy_pct}%</span>
                        <span className="text-bearish">{(100 - r.buy_pct).toFixed(1)}%</span>
                      </div>
                    </div>
                  )}
                </td>
                {onBuy && (
                  <td className="py-1.5 px-2">
                    <button
                      onClick={() => onBuy(r)}
                      title={`Open ${r.underlying} ${r.strike} ${r.type} in Manual Trading (paper)`}
                      className={`px-2.5 py-1 rounded font-bold border ${
                        call
                          ? "bg-bullish/15 text-bullish border-bullish/40 hover:bg-bullish hover:text-black"
                          : "bg-bearish/15 text-bearish border-bearish/40 hover:bg-bearish hover:text-onAccent"
                      }`}
                    >
                      Buy
                    </button>
                  </td>
                )}
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={onBuy ? 9 : 8} className="py-6 text-center text-mutedText">{loading ? "Scanning every stock option… (about 15 seconds)" : "No traded contracts yet."}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Stock calls and puts traded the most today (nearest expiry), with strikes. */
export default function MostActiveOptions({
  onBuy,
}: {
  onBuy?: (c: { symbol: string; expiry: string; strike: number; side: "CE" | "PE" }) => void;
}) {
  const [sort, setSort] = useState<string>("volume");
  const [d, setD] = useState<MostActive | null>(null);
  const [busy, setBusy] = useState(false);

  const inFlight = useRef(false);
  const load = (refresh = false) => {
    if (inFlight.current && !refresh) return;    // skip a tick while the last request is still running
    inFlight.current = true;
    if (refresh) setBusy(true);
    fetchMostActive(sort, 20, refresh)
      .then(setD)
      .catch(() => {})
      .finally(() => {
        inFlight.current = false;
        setBusy(false);
      });
  };
  useEffect(() => {
    load();
    const t = setInterval(() => load(), 2000);   // live: leaders stream on the Upstox feed
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sort]);

  const buy: BuyFn | undefined =
    onBuy && d?.expiry ? (r) => onBuy({ symbol: r.underlying, expiry: d.expiry as string, strike: r.strike, side: r.type }) : undefined;

  const when = d?.scanned_at
    ? new Date(d.scanned_at).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit" })
    : "—";

  return (
    <div className="space-y-3">
      <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div>
          <h3 className="font-bold text-sm text-white flex items-center gap-2">
            <Flame className="w-4 h-4 text-warning" /> Most Active Stock Options
            {d?.feed_connected && (d?.streaming ?? 0) > 0 ? (
              <span className="flex items-center gap-1 px-1.5 py-0.5 rounded bg-bullish/15 text-bullish text-[10px] font-black">
                <span className="w-1.5 h-1.5 rounded-full bg-bullish animate-pulse" /> LIVE
              </span>
            ) : (
              <span className="px-1.5 py-0.5 rounded bg-surfaceHover text-mutedText text-[10px] font-bold">FEED OFF</span>
            )}
          </h3>
          <p className="text-mutedText font-mono mt-0.5">
            Expiry {d?.expiry ?? "—"} · {d?.contracts_traded?.toLocaleString("en-IN") ?? 0} contracts traded · {d?.streaming ?? 0} leaders
            streaming live · full rescan {when}
            {d?.pcr_volume != null && (
              <>
                {" "}· put/call volume ratio <span className="text-white font-bold">{d.pcr_volume}</span>
              </>
            )}
          </p>
        </div>
        <div className="flex items-center gap-1 font-mono">
          <span className="text-mutedText mr-1">Rank by</span>
          {SORTS.map((s) => (
            <button
              key={s.id}
              onClick={() => setSort(s.id)}
              className={`px-2.5 py-1 rounded border ${
                sort === s.id ? "bg-primary/15 text-primary border-primary/50 font-bold" : "border-surfaceBorder text-mutedText hover:text-white"
              }`}
            >
              {s.label}
            </button>
          ))}
          <button
            onClick={() => load(true)}
            disabled={busy}
            title="Scan again now"
            className="ml-2 p-1.5 rounded border border-surfaceBorder text-mutedText hover:text-white disabled:opacity-40"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>
      {d?.error && <div className="text-warning font-mono text-xs">Scan problem: {d.error}</div>}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
        <Side title="Calls (CE) traded the most" rows={d?.calls ?? []} call loading={!d} onBuy={buy} />
        <Side title="Puts (PE) traded the most" rows={d?.puts ?? []} call={false} loading={!d} onBuy={buy} />
      </div>
      <p className="text-[11px] text-mutedText font-mono">
        All F&amp;O stocks, nearest expiry. Every minute all contracts are rescanned to find the leaders; the leaders stream live on the Upstox feed
        and the tables update every 2 seconds (cells flash green/red as they change). Buy opens the contract in Manual Trading with
        stock, expiry and strike filled in: you choose lots, SL and target there (paper unless Live Trading is on). Lots traded = contracts traded today. Buyers / sellers = pending buy vs sell
        quantity in the order book right now: more green means more buyers waiting.
      </p>
    </div>
  );
}
