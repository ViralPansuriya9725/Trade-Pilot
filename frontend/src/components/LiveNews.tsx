"use client";

import React, { useMemo, useState } from "react";
import { ExternalLink, Radio } from "lucide-react";
import type { NewsItem, NewsResponse } from "@/lib/api";

type Filter = "all" | "block" | "exchange" | "news" | "mine" | "important";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "block", label: "Block deals" },
  { id: "exchange", label: "NSE filings" },
  { id: "news", label: "Market news" },
  { id: "important", label: "Important only" },
  { id: "mine", label: "My stocks" },
];

function hhmm(iso: string) {
  const d = new Date(iso);
  return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
}

function dayLabel(iso: string) {
  return new Date(iso).toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", timeZone: "Asia/Kolkata" });
}

export function isMine(n: NewsItem) {
  return n.held.length > 0 || n.high_volume.length > 0;
}

/** Items worth a pop-up: block deals, price-moving NSE filings, or any news on a stock you hold / on the high-volume list. */
export function isAlertWorthy(n: NewsItem) {
  return !!n.block_deal || (n.kind === "EXCHANGE" && n.important && n.symbols.length > 0) || isMine(n);
}

export default function LiveNews({
  news,
  lastSeen,
  onOpenChart,
}: {
  news: NewsResponse | null;
  lastSeen: string | null;
  onOpenChart: (symbol: string) => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const [hideRoutine, setHideRoutine] = useState(true);
  const [fnoOnly, setFnoOnly] = useState(false);
  const [query, setQuery] = useState("");

  const items = useMemo(() => {
    let rows = news?.items ?? [];
    if (hideRoutine) rows = rows.filter((n) => !n.routine);
    if (fnoOnly) rows = rows.filter((n) => n.symbols.length > 0);
    if (filter === "block") rows = rows.filter((n) => n.block_deal);
    if (filter === "exchange") rows = rows.filter((n) => n.kind === "EXCHANGE");
    if (filter === "news") rows = rows.filter((n) => n.kind === "NEWS");
    if (filter === "important") rows = rows.filter((n) => n.important || isMine(n));
    if (filter === "mine") rows = rows.filter(isMine);
    const q = query.trim().toLowerCase();
    if (q) rows = rows.filter((n) => n.title.toLowerCase().includes(q) || n.symbols.some((s) => s.toLowerCase().includes(q)));
    return rows;
  }, [news, filter, hideRoutine, fnoOnly, query]);

  const sources = Object.values(news?.sources ?? {});
  const down = sources.filter((s) => !s.ok);
  const recentCutoff = Date.now() - 10 * 60 * 1000;
  const todayStart = new Date(new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }) + "T00:00:00+05:30").getTime();

  let lastDay = "";
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white flex items-center gap-2">
          <Radio className="w-4 h-4 text-bearish animate-pulse" />
          Live News <span className="text-mutedText font-normal">· NSE filings, block deals + market headlines, updates every 15 s</span>
        </h3>
        <span className="text-[11px] text-mutedText font-mono">
          {news ? `${news.items.length} items · ${sources.length - down.length}/${sources.length} sources live` : "Loading…"}
          {down.length > 0 && <span className="text-warning"> · not reachable: {down.map((s) => s.source).join(", ")}</span>}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            onClick={() => setFilter(f.id)}
            className={`px-2 py-0.5 rounded border transition ${
              filter === f.id ? "bg-bullish/15 text-bullish border-bullish/40" : "bg-surfaceHover border-surfaceBorder text-mutedText hover:text-white"
            }`}
          >
            {f.label}
          </button>
        ))}
        <label className="flex items-center gap-1 ml-2 text-mutedText cursor-pointer">
          <input type="checkbox" checked={hideRoutine} onChange={(e) => setHideRoutine(e.target.checked)} /> Hide routine filings
        </label>
        <label className="flex items-center gap-1 ml-2 text-mutedText cursor-pointer">
          <input type="checkbox" checked={fnoOnly} onChange={(e) => setFnoOnly(e.target.checked)} /> F&amp;O stocks only
        </label>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search stock or word…"
          className="ml-auto bg-background border border-surfaceBorder rounded px-2 py-0.5 text-lightText w-48 focus:outline-none focus:border-bullish/50"
        />
      </div>

      <div className="max-h-[70vh] overflow-y-auto divide-y divide-surfaceBorder/60">
        {items.length === 0 && <div className="py-6 text-center text-xs text-mutedText">{news ? "No news matches these filters." : "Loading news…"}</div>}
        {items.map((n) => {
          const day = dayLabel(n.published);
          const showDay = day !== lastDay;
          lastDay = day;
          const publishedMs = new Date(n.published).getTime();
          const fresh = publishedMs > todayStart && ((!!lastSeen && n.seen > lastSeen) || publishedMs > recentCutoff);
          return (
            <React.Fragment key={n.id}>
              {showDay && <div className="pt-3 pb-1 text-[10px] uppercase tracking-wider text-mutedText font-semibold">{day}</div>}
              <div
                className={`py-2 px-2 flex gap-3 text-xs ${fresh ? "bg-warning/5" : ""} ${n.block_deal ? "bg-bearish/5" : ""} ${
                  n.block_deal ? "border-l-2 border-bearish" : n.important ? "border-l-2 border-warning" : "border-l-2 border-transparent"
                }`}
              >
                <span className="font-mono text-mutedText w-11 shrink-0 pt-0.5" title={n.time_known === false ? "NSE's file gives the date only" : undefined}>
                  {n.time_known === false ? "—" : hhmm(n.published)}
                </span>
                <span
                  className={`shrink-0 h-fit px-1.5 py-0.5 rounded text-[10px] font-bold ${
                    n.kind === "BLOCK"
                      ? "bg-bearish/20 text-bearish"
                      : n.kind === "EXCHANGE"
                      ? "bg-bullish/15 text-bullish"
                      : "bg-surfaceHover text-mutedText"
                  }`}
                >
                  {n.kind === "BLOCK" ? "BLOCK DEAL" : n.kind === "EXCHANGE" ? "NSE" : n.source}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {fresh && <span className="px-1 rounded bg-warning text-black text-[9px] font-black">NEW</span>}
                    {n.block_deal && n.kind !== "BLOCK" && <span className="px-1 rounded bg-bearish text-white text-[9px] font-black">BLOCK DEAL</span>}
                    {n.deal && (
                      <span className={`px-1 rounded text-[9px] font-black ${n.deal.side === "BUY" ? "bg-bullish text-black" : "bg-bearish text-white"}`}>
                        {n.deal.side} ₹{n.deal.value_cr.toLocaleString("en-IN")} Cr
                      </span>
                    )}
                    {n.symbols.map((s) => (
                      <button
                        key={s}
                        onClick={() => onOpenChart(s)}
                        title="Open chart"
                        className={`px-1.5 rounded text-[10px] font-bold font-mono border ${
                          n.held.includes(s)
                            ? "bg-bullish text-black border-bullish"
                            : n.high_volume.includes(s)
                            ? "bg-warning/20 text-warning border-warning/40"
                            : "bg-surfaceHover text-lightText border-surfaceBorder hover:border-bullish/50"
                        }`}
                      >
                        {s}
                        {n.held.includes(s) ? " · HELD" : n.high_volume.includes(s) ? " · HIGH VOL" : ""}
                      </button>
                    ))}
                    <a href={n.link} target="_blank" rel="noopener noreferrer" className={`hover:underline ${n.important ? "text-white font-semibold" : "text-lightText"}`}>
                      {n.title}
                    </a>
                    <a href={n.link} target="_blank" rel="noopener noreferrer" className="text-mutedText hover:text-white" title="Open source">
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  </div>
                  {n.subject && n.subject.toLowerCase() !== n.title.toLowerCase() && (
                    <div className="text-[10px] text-mutedText mt-0.5">{n.subject}</div>
                  )}
                  {n.summary && <div className="text-[11px] text-mutedText mt-0.5 line-clamp-2">{n.summary}</div>}
                </div>
              </div>
            </React.Fragment>
          );
        })}
      </div>
      <p className="text-[10px] text-mutedText mt-3">
        News is for information only; it does not place trades. Red edge = block deal (also sent as a Mac notification) · yellow edge = price-moving filing (orders, results, acquisitions, dividends…).
        NSE&apos;s block-deal file gives the date only, so today&apos;s deals show the time TradePilot first saw them.
        Green stock tag = you hold it · yellow = on the high-volume list.
      </p>
    </div>
  );
}
