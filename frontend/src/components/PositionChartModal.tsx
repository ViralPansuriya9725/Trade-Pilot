"use client";

import React, { useEffect, useRef, useState } from "react";
import { chartTheme, currentTheme, useTheme } from "@/lib/theme";
import { createChart, IChartApi, IPriceLine, ISeriesApi, LineStyle, Time } from "lightweight-charts";
import { XCircle } from "lucide-react";
import { fetchPositionChart, PositionChart, PositionChartLevel } from "@/lib/api";

const IST_OFFSET_SECONDS = 19800; // chart draws UTC; shift so candles read in IST
const toIST = (t: number): Time => (t + IST_OFFSET_SECONDS) as Time;
const TIMEFRAMES = ["1m", "3m", "5m", "15m", "1h"];

const LEVEL_STYLE: Record<PositionChartLevel["kind"], { color: string; text: string; bg: string }> = {
  entry: { color: "#2962ff", text: "text-[#5b8cff]", bg: "bg-[#2962ff]/15 border-[#2962ff]/40" },
  sl: { color: "#f23645", text: "text-bearish", bg: "bg-bearish/10 border-bearish/40" },
  target: { color: "#089981", text: "text-bullish", bg: "bg-bullish/10 border-bullish/40" },
  ltp: { color: "#f59e0b", text: "text-warning", bg: "bg-warning/10 border-warning/40" },
};

function pctText(p: number | null) {
  if (p === null || p === undefined) return "";
  return `${p > 0 ? "+" : p < 0 ? "−" : ""}${Math.abs(p).toFixed(2)}%`;
}

export default function PositionChartModal({
  positionId,
  initialView,
  isOption,
  onClose,
  account = "main",
}: {
  positionId: string;
  initialView: "option" | "stock";
  isOption: boolean;
  onClose: () => void;
  account?: "main" | "mcx" | "mcxrb" | "nifty" | "niftyxo" | "mcxxo" | "skiprev" | "hvbtst" | "manual" | "cap25k" | "cap75k";    // which paper account the position is in (MCX Chandelier has its own)
}) {
  const underlyingName = account === "nifty" ? "Index" : account !== "main" && account !== "manual" ? "Future" : "Equity";
  const [view, setView] = useState<"option" | "stock">(isOption ? initialView : "stock");
  const [timeframe, setTimeframe] = useState("5m");
  const [data, setData] = useState<PositionChart | null>(null);
  const [error, setError] = useState("");
  const boxRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const theme = useTheme();
  useEffect(() => {
    chartRef.current?.applyOptions(chartTheme(currentTheme()));   // light / dark switch
  }, [theme]);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);
  const fittedRef = useRef(false);

  // load now and every 10 s
  useEffect(() => {
    let alive = true;
    setData(null);
    setError("");
    fittedRef.current = false;
    const load = () =>
      fetchPositionChart(positionId, view, timeframe, account)
        .then((d) => alive && (setData(d), setError("")))
        .catch((e) => alive && setError(e.message));
    load();
    const t = setInterval(load, 10000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [positionId, view, timeframe]);

  // close on Escape
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // one chart per view/timeframe
  useEffect(() => {
    if (!boxRef.current) return;
    const chart = createChart(boxRef.current, {
      width: boxRef.current.clientWidth,
      height: 460,
      ...chartTheme(currentTheme()),
      timeScale: { ...chartTheme(currentTheme()).timeScale, timeVisible: true, secondsVisible: false },
      crosshair: { mode: 1 },
    });
    const series = chart.addCandlestickSeries({
      upColor: "#089981",
      downColor: "#f23645",
      borderVisible: false,
      wickUpColor: "#089981",
      wickDownColor: "#f23645",
    });
    chartRef.current = chart;
    seriesRef.current = series;
    linesRef.current = [];
    const onResize = () => boxRef.current && chart.applyOptions({ width: boxRef.current.clientWidth });
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, [view, timeframe]);

  // data + levels (keeps your zoom between refreshes)
  useEffect(() => {
    const series = seriesRef.current;
    if (!series || !data) return;
    series.setData(data.candles.map((c) => ({ time: toIST(c.time), open: c.open, high: c.high, low: c.low, close: c.close })));
    linesRef.current.forEach((l) => series.removePriceLine(l));
    linesRef.current = data.levels
      .filter((l) => l.kind !== "ltp")
      .map((l) =>
        series.createPriceLine({
          price: l.price,
          color: LEVEL_STYLE[l.kind].color,
          lineWidth: l.kind === "entry" ? 2 : 1,
          lineStyle: l.approx ? LineStyle.Dotted : l.kind === "entry" ? LineStyle.Solid : LineStyle.Dashed,
          axisLabelVisible: true,
          title: `${l.label} ${l.price.toFixed(2)}${l.kind === "entry" ? "" : ` (${pctText(l.pct)})`}`,
        })
      );
    if (data.entry_time && data.candles.length) {
      let bar = data.candles[0];
      for (const c of data.candles) {
        if (c.time <= data.entry_time) bar = c;
        else break;
      }
      if (data.entry_time >= data.candles[0].time)
        series.setMarkers([{ time: toIST(bar.time), position: "belowBar", color: "#2962ff", shape: "arrowUp", text: "BUY" }]);
    }
    if (!fittedRef.current && data.candles.length) {
      chartRef.current?.timeScale().fitContent();
      fittedRef.current = true;
    }
  }, [data]);

  return (
    <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4" onClick={onClose}>
      <div
        className="bg-surface border border-surfaceBorder rounded-lg w-full max-w-5xl p-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <h3 className="font-bold text-white text-sm">{data?.title ?? "Loading…"}</h3>
            <p className="text-[11px] text-mutedText font-mono">
              {view === "option" ? "Option premium chart" : `${underlyingName} chart · position ${data?.symbol ?? ""}`} · updates every 10 s
            </p>
          </div>
          <div className="flex items-center gap-1.5 text-xs font-mono">
            <button
              onClick={() => setView("stock")}
              className={`px-2.5 py-1 rounded border ${view === "stock" ? "bg-bullish text-black font-bold border-bullish" : "bg-surfaceHover border-surfaceBorder text-mutedText hover:text-white"}`}
            >
              {underlyingName} chart
            </button>
            <button
              onClick={() => isOption && setView("option")}
              disabled={!isOption}
              title={isOption ? "" : "This position is a stock, not an option"}
              className={`px-2.5 py-1 rounded border disabled:opacity-40 ${view === "option" ? "bg-bullish text-black font-bold border-bullish" : "bg-surfaceHover border-surfaceBorder text-mutedText hover:text-white"}`}
            >
              Option chart
            </button>
            <span className="w-3" />
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf}
                onClick={() => setTimeframe(tf)}
                className={`px-2 py-1 rounded ${timeframe === tf ? "bg-surfaceHover text-white font-bold" : "text-mutedText hover:text-white"}`}
              >
                {tf}
              </button>
            ))}
            <button onClick={onClose} className="ml-2 text-mutedText hover:text-white" title="Close (Esc)">
              <XCircle className="w-5 h-5" />
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 mb-3 text-xs font-mono">
          {(data?.levels ?? []).map((l) => (
            <div key={l.kind + l.label} className={`px-2.5 py-1.5 rounded border ${LEVEL_STYLE[l.kind].bg}`}>
              <span className="text-mutedText">{l.label}</span>{" "}
              <span className={`font-bold ${LEVEL_STYLE[l.kind].text}`}>₹{l.price.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
              {l.kind !== "entry" && <span className={`ml-1 font-bold ${LEVEL_STYLE[l.kind].text}`}>{pctText(l.pct)}</span>}
            </div>
          ))}
          {data && data.levels.length === 0 && <span className="text-mutedText">Buy price not available for this position.</span>}
        </div>

        <div className="relative">
          <div ref={boxRef} className="w-full" />
          {(error || (data && data.candles.length === 0)) && (
            <div className="absolute inset-0 flex items-center justify-center text-xs text-mutedText">
              {error || "No candles yet (connect Upstox, or the market hasn't opened)."}
            </div>
          )}
        </div>
        <p className="text-[10px] text-mutedText mt-2">
          Blue = buy price · red dashed = stop loss · green dashed = target · % is from the buy price.
          {data?.note ? ` Dotted lines: ${data.note}` : ""}
        </p>
      </div>
    </div>
  );
}
