"use client";

import React, { useEffect, useRef, useState } from "react";
import { chartTheme, currentTheme, useTheme } from "@/lib/theme";
import { createChart, IChartApi, ISeriesApi, Time } from "lightweight-charts";
import { fetchChartCandles, LiveIndex } from "@/lib/api";

const IST_OFFSET_SECONDS = 19800; // chart draws UTC; shift so candles read in IST
const TF_SECONDS: Record<string, number> = { "1m": 60, "3m": 180, "5m": 300, "15m": 900 };

function marketOpenNow() {
  const ist = new Date(new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" }));
  const mins = ist.getHours() * 60 + ist.getMinutes();
  return ist.getDay() >= 1 && ist.getDay() <= 5 && mins >= 9 * 60 + 15 && mins <= 15 * 60 + 30;
}

type Bar = { time: number; open: number; high: number; low: number; close: number };

/**
 * One index chart: candles load once (and re-sync every 60 s); the last candle then moves with
 * every live tick passed in `live` (polled once a second by the parent), so there is no lag.
 */
export default function IndexLiveChart({ symbol, label, timeframe, live }: { symbol: string; label: string; timeframe: string; live?: LiveIndex }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const theme = useTheme();
  useEffect(() => {
    chartRef.current?.applyOptions(chartTheme(currentTheme()));   // light / dark switch
  }, [theme]);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const lastBarRef = useRef<Bar | null>(null);
  const [empty, setEmpty] = useState(false);

  useEffect(() => {
    if (!boxRef.current) return;
    const chart = createChart(boxRef.current, {
      width: boxRef.current.clientWidth,
      height: 300,
      ...chartTheme(currentTheme()),
      timeScale: { ...chartTheme(currentTheme()).timeScale, timeVisible: true, secondsVisible: false, rightOffset: 3 },
      crosshair: { mode: 1 },
    });
    const series = chart.addCandlestickSeries({
      upColor: "#089981", downColor: "#f23645", borderVisible: false, wickUpColor: "#089981", wickDownColor: "#f23645",
    });
    chartRef.current = chart;
    seriesRef.current = series;
    lastBarRef.current = null;

    let alive = true;
    let first = true;
    const load = () =>
      fetchChartCandles(symbol, timeframe, 300)
        .then((cs) => {
          if (!alive) return;
          const bars = cs.map((c) => ({ time: c.time, open: c.open, high: c.high, low: c.low, close: c.close }));
          setEmpty(bars.length === 0);
          if (!bars.length) return;
          // keep a live bar that is newer than the last completed candle from the server
          const lb = lastBarRef.current;
          const lastSrv = bars[bars.length - 1];
          if (lb && lb.time > lastSrv.time) bars.push(lb);
          else if (lb && lb.time === lastSrv.time) bars[bars.length - 1] = { ...lastSrv, high: Math.max(lastSrv.high, lb.high), low: Math.min(lastSrv.low, lb.low), close: lb.close };
          series.setData(bars.map((b) => ({ ...b, time: (b.time + IST_OFFSET_SECONDS) as Time })));
          lastBarRef.current = bars[bars.length - 1];
          if (first) {
            chart.timeScale().scrollToRealTime();
            first = false;
          }
        })
        .catch(() => {});
    load();
    const t = setInterval(load, 60000);
    const onResize = () => boxRef.current && chart.applyOptions({ width: boxRef.current.clientWidth });
    window.addEventListener("resize", onResize);
    return () => {
      alive = false;
      clearInterval(t);
      window.removeEventListener("resize", onResize);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, [symbol, timeframe]);

  // move the last candle with every live tick
  useEffect(() => {
    const series = seriesRef.current;
    const lb = lastBarRef.current;
    if (!series || !lb || !live || !live.ltp || live.freshness !== "LIVE" || !marketOpenNow()) return;
    const step = TF_SECONDS[timeframe] ?? 300;
    const t = live.time;
    if (t < lb.time) return;
    let bar: Bar;
    if (t < lb.time + step) {
      bar = { ...lb, high: Math.max(lb.high, live.ltp), low: Math.min(lb.low, live.ltp), close: live.ltp };
    } else {
      const start = lb.time + Math.floor((t - lb.time) / step) * step;
      bar = { time: start, open: live.ltp, high: live.ltp, low: live.ltp, close: live.ltp };
    }
    lastBarRef.current = bar;
    series.update({ ...bar, time: (bar.time + IST_OFFSET_SECONDS) as Time });
  }, [live, timeframe]);

  const up = (live?.change ?? 0) >= 0;
  const isLive = live?.freshness === "LIVE" && marketOpenNow();
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
      <div className="flex items-baseline justify-between gap-2 mb-2">
        <div className="flex items-baseline gap-2">
          <span className="font-bold text-white text-sm">{label}</span>
          {isLive ? (
            <span className="flex items-center gap-1 text-[10px] text-bullish font-bold">
              <span className="w-1.5 h-1.5 rounded-full bg-bullish animate-pulse" /> LIVE
            </span>
          ) : (
            <span className="text-[10px] text-mutedText font-bold">{live?.ltp ? "CLOSED" : ""}</span>
          )}
        </div>
        {live?.ltp ? (
          <div className="font-mono text-right">
            <span className="text-white font-bold text-base">{live.ltp.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
            <span className={`ml-2 text-xs font-bold ${up ? "text-bullish" : "text-bearish"}`}>
              {up ? "+" : ""}
              {live.change?.toFixed(2)} ({up ? "+" : ""}
              {live.change_pct?.toFixed(2)}%)
            </span>
          </div>
        ) : (
          <span className="text-xs text-mutedText font-mono">waiting for price…</span>
        )}
      </div>
      <div className="relative">
        <div ref={boxRef} className="w-full" />
        {empty && <div className="absolute inset-0 flex items-center justify-center text-xs text-mutedText">No candles yet (connect Upstox)</div>}
      </div>
    </div>
  );
}
