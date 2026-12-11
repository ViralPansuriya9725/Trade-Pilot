"use client";

import React, { useEffect, useRef, useState } from "react";
import { createChart, IChartApi, IPriceLine, ISeriesApi, LineStyle, SeriesMarker, Time } from "lightweight-charts";
import { chartTheme, currentTheme, useTheme } from "@/lib/theme";
import { fetchUsdIndexChart, UsdIndexChartData, UsdMarket } from "@/lib/api";

const IST_OFFSET_SECONDS = 19800; // the chart draws UTC; shift so candles read in IST like the rest of TradePilot
const TFS = ["5m", "15m", "30m", "1h"];
const toIST = (t: number) => (t + IST_OFFSET_SECONDS) as Time;

/** Live chart (Nasdaq, Bitcoin, Ether or gold): candles (the forming one moves), the two EMAs, cross markers and the open trade's
 *  levels. Refreshes every 15 s from Yahoo. */
export default function UsdIndexChart({ strategyTf, market = "nq", symbol = "NASDAQ", decimals = 3, live = false }:
  { strategyTf?: string; market?: UsdMarket; symbol?: string; decimals?: number; live?: boolean }) {
  // seconds between reads: crypto is real time on Yahoo; Nasdaq is live from ^NDX in US cash hours; gold runs ~10 min late
  const every = live || market === "nq" ? 3 : 15;
  const boxRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const fastRef = useRef<ISeriesApi<"Line"> | null>(null);
  const slowRef = useRef<ISeriesApi<"Line"> | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);
  const fittedRef = useRef(false);
  const theme = useTheme();
  const [tf, setTf] = useState<string | null>(null);
  const [d, setD] = useState<UsdIndexChartData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const shown = tf ?? strategyTf ?? "30m";

  useEffect(() => {
    chartRef.current?.applyOptions(chartTheme(currentTheme()));
  }, [theme]);

  // chart object (once per timeframe)
  useEffect(() => {
    if (!boxRef.current) return;
    const chart = createChart(boxRef.current, {
      width: boxRef.current.clientWidth,
      height: 380,
      ...chartTheme(currentTheme()),
      timeScale: { ...chartTheme(currentTheme()).timeScale, timeVisible: true, secondsVisible: false, rightOffset: 4 },
      crosshair: { mode: 1 },
    });
    candleRef.current = chart.addCandlestickSeries({
      upColor: "#089981", downColor: "#f23645", borderVisible: false, wickUpColor: "#089981", wickDownColor: "#f23645",
      priceFormat: { type: "price", precision: decimals, minMove: decimals >= 3 ? 0.005 : 0.01 },
    });
    fastRef.current = chart.addLineSeries({ color: "#2962ff", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    slowRef.current = chart.addLineSeries({ color: "#ff9800", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    chartRef.current = chart;
    fittedRef.current = false;
    linesRef.current = [];
    const onResize = () => boxRef.current && chart.applyOptions({ width: boxRef.current.clientWidth });
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      chart.remove();
      chartRef.current = candleRef.current = fastRef.current = slowRef.current = null;
    };
  }, [shown, market, decimals]);

  // data every 15 s
  useEffect(() => {
    let alive = true;
    setD(null);
    const load = () =>
      fetchUsdIndexChart(shown, market)
        .then((x) => alive && (setD(x), setErr(null)))
        .catch((e) => alive && setErr(e.message));
    load();
    const t = setInterval(load, every * 1000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [shown, market, every]);

  // draw (keeps your zoom between refreshes)
  useEffect(() => {
    const c = candleRef.current;
    if (!c || !d || !d.bars.length) return;
    c.setData(d.bars.map((b) => ({ time: toIST(b.time), open: b.open, high: b.high, low: b.low, close: b.close })));
    fastRef.current?.setData(d.fast.map((p) => ({ time: toIST(p.time), value: p.value })));
    slowRef.current?.setData(d.slow.map((p) => ({ time: toIST(p.time), value: p.value })));
    const marks: SeriesMarker<Time>[] = d.crosses.map((x) => ({
      time: toIST(x.time),
      position: x.side === "LONG" ? "belowBar" : "aboveBar",
      color: x.side === "LONG" ? "#089981" : "#f23645",
      shape: x.side === "LONG" ? "arrowUp" : "arrowDown",
      text: x.side === "LONG" ? "BUY" : "SELL",
    }));
    c.setMarkers(marks);
    linesRef.current.forEach((l) => c.removePriceLine(l));
    linesRef.current = [];
    for (const p of d.positions) {
      const add = (price: number | null, color: string, title: string, style: LineStyle) =>
        price != null &&
        linesRef.current.push(c.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title }));
      add(p.entry, "#2962ff", `${p.side === "LONG" ? "BUY" : "SELL"} ${p.contracts}x`, LineStyle.Solid);
      add(p.stop_loss, "#f23645", "Stop", LineStyle.Dashed);
      add(p.target, "#089981", "Target", LineStyle.Dashed);
    }
    if (!fittedRef.current) {
      chartRef.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, d.bars.length - 120), to: d.bars.length + 4 });
      fittedRef.current = true;
    }
  }, [d]);

  const last = d?.bars[d.bars.length - 1];
  const lastFast = d?.fast[d.fast.length - 1]?.value;
  const lastSlow = d?.slow[d.slow.length - 1]?.value;
  const ageMin = d ? Math.max(0, Math.round((Date.now() - Date.parse(d.data_time)) / 60000)) : null;

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <div className="flex flex-wrap items-baseline gap-3 font-mono text-xs">
          <span className="font-bold text-white text-sm">{symbol} chart</span>
          {d?.live ?? live ? (
            <span title={d?.live_source ? `Live from ${d.live_source}${d.basis != null ? ` (${d.basis >= 0 ? "+" : ""}${d.basis.toFixed(2)})` : ""}` : undefined}
              className="flex items-center gap-1 px-1.5 py-0.5 rounded bg-bullish/15 text-bullish text-[10px] font-bold">
              <span className="w-1.5 h-1.5 rounded-full bg-bullish animate-pulse" /> LIVE
            </span>
          ) : (
            <span className="px-1.5 py-0.5 rounded bg-surfaceHover text-mutedText text-[10px] font-bold"
              title={market === "nq" ? "Live only while the US cash market is open (09:30-16:00 New York, about 20:00-02:30 IST)" : "Yahoo has no real-time feed for this"}>
              ~10 MIN DELAYED
            </span>
          )}
          {last && <span className="text-white font-bold">{last.close.toFixed(decimals)}</span>}
          {lastFast != null && <span style={{ color: "#2962ff" }}>EMA {d?.fast_len} {lastFast.toFixed(decimals)}</span>}
          {lastSlow != null && <span style={{ color: "#ff9800" }}>{d?.slow_kind === "sma" ? "SMA" : "EMA"} {d?.slow_len} {lastSlow.toFixed(decimals)}</span>}
          {ageMin != null && (
            <span className="text-mutedText" title="Yahoo's prices can run up to about 10 minutes behind the exchange">
              data {ageMin} min old · updates every {every} s
            </span>
          )}
        </div>
        <div className="flex items-center gap-1 text-[11px] font-mono">
          {TFS.map((x) => (
            <button
              key={x}
              onClick={() => setTf(x)}
              className={`px-2 py-0.5 rounded border ${shown === x ? "border-bullish text-bullish" : "border-surfaceBorder text-mutedText hover:text-white"}`}
              title={x === strategyTf ? "The timeframe the strategy trades" : undefined}
            >
              {x}
              {x === strategyTf ? " •" : ""}
            </button>
          ))}
        </div>
      </div>
      {err && <div className="text-xs font-mono text-warning mb-2">{err}</div>}
      <div ref={boxRef} className="w-full" />
      <div className="mt-1 text-[10px] text-mutedText font-mono">
        Times in IST · arrows mark EMA crosses on closed candles (BUY / SELL) · lines show the open trade&apos;s entry, stop and target · • = the strategy&apos;s timeframe
      </div>
    </div>
  );
}
