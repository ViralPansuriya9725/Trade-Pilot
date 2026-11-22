"use client";

import React, { useEffect, useRef } from "react";
import { createChart, IChartApi, ISeriesApi, CandlestickData, LineData, Time } from "lightweight-charts";
import { CandleResponse } from "@/types";

export interface TradeMark {
  time: number;        // epoch seconds (UTC)
  kind: "BUY" | "EXIT";
  text: string;        // e.g. "BUY CE", "EXIT +₹1,200"
  win?: boolean;
}

interface ChartProps {
  candles: CandleResponse[];
  symbol: string;
  timeframe: string;
  trades?: TradeMark[];
}

// Lightweight Charts renders UTC; shift by +5:30 so candles show NSE (IST) clock times.
const IST_OFFSET_SECONDS = 19800;
const toIST = (t: number): Time => (t + IST_OFFSET_SECONDS) as Time;

export default function TradingViewChart({ candles, symbol, timeframe, trades = [] }: ChartProps) {
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!chartContainerRef.current || candles.length === 0) return;

    // Clean up previous instance
    if (chartRef.current) {
      chartRef.current.remove();
      chartRef.current = null;
    }

    const chart = createChart(chartContainerRef.current, {
      width: chartContainerRef.current.clientWidth,
      height: 520,
      layout: {
        background: { color: "#131722" },
        textColor: "#d1d4dc",
      },
      grid: {
        vertLines: { color: "#1e222d" },
        horzLines: { color: "#1e222d" },
      },
      timeScale: {
        borderColor: "#2a2e39",
        timeVisible: true,
        secondsVisible: false,
      },
      rightPriceScale: {
        borderColor: "#2a2e39",
        autoScale: true,
      },
      crosshair: {
        mode: 1,
      },
    });
    chartRef.current = chart;

    // 1. Candlestick Series
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#089981",
      downColor: "#f23645",
      borderUpColor: "#089981",
      borderDownColor: "#f23645",
      wickUpColor: "#089981",
      wickDownColor: "#f23645",
    });

    const formattedCandles: CandlestickData<Time>[] = candles.map((c) => ({
      time: toIST(c.time),
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));
    candleSeries.setData(formattedCandles);

    // 2. Volume Histogram Series
    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "", // Overlay on separate subscale
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: {
        top: 0.8,
        bottom: 0,
      },
    });
    volumeSeries.setData(
      candles.map((c) => ({
        time: toIST(c.time),
        value: c.volume,
        color: c.close >= c.open ? "rgba(8, 153, 129, 0.3)" : "rgba(242, 54, 69, 0.3)",
      }))
    );

    // 3. SwiftTrend Avg Line Series
    const avgLineSeries = chart.addLineSeries({
      color: "#f59e0b",
      lineWidth: 2,
      title: "AvgLine",
    });
    const avgLineData: LineData<Time>[] = candles
      .filter((c) => c.avg_line !== null && c.avg_line !== undefined)
      .map((c) => ({
        time: toIST(c.time),
        value: c.avg_line as number,
      }));
    if (avgLineData.length > 0) {
      avgLineSeries.setData(avgLineData);
    }

    // 4. SwiftTrend Margin Line Series
    const marginLineSeries = chart.addLineSeries({
      color: "#787b86",
      lineWidth: 1,
      lineStyle: 2, // Dashed
      title: "MarginLine",
    });
    const marginLineData: LineData<Time>[] = candles
      .filter((c) => c.margin_line !== null && c.margin_line !== undefined)
      .map((c) => ({
        time: toIST(c.time),
        value: c.margin_line as number,
      }));
    if (marginLineData.length > 0) {
      marginLineSeries.setData(marginLineData);
    }

    // 5. Markers for Canonical BUY / SELL signals
    const markers: any[] = [];
    candles.forEach((c) => {
      if (c.signal === "BUY") {
        markers.push({
          time: toIST(c.time),
          position: "belowBar",
          color: "#089981",
          shape: "arrowUp",
          text: "BUY",
        });
      } else if (c.signal === "SELL") {
        markers.push({
          time: toIST(c.time),
          position: "aboveBar",
          color: "#f23645",
          shape: "arrowDown",
          text: "SELL",
        });
      }
    });
    // 6. Your paper trades on this stock: marker on the candle where each buy / exit happened
    const firstBar = candles.length ? candles[0].time : 0;
    trades.forEach((t) => {
      if (t.time < firstBar) return;
      let bar = candles[0];
      for (const c of candles) {
        if (c.time <= t.time) bar = c;
        else break;
      }
      markers.push(
        t.kind === "BUY"
          ? { time: toIST(bar.time), position: "belowBar", color: "#f59e0b", shape: "arrowUp", text: t.text }
          : { time: toIST(bar.time), position: "aboveBar", color: t.win ? "#089981" : "#f23645", shape: "circle", text: t.text }
      );
    });
    if (markers.length > 0) {
      markers.sort((a, b) => (a.time as number) - (b.time as number));
      candleSeries.setMarkers(markers);
    }

    // Resize Handler
    const handleResize = () => {
      if (chartContainerRef.current && chartRef.current) {
        chartRef.current.applyOptions({
          width: chartContainerRef.current.clientWidth,
        });
      }
    };
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      if (chartRef.current) {
        chartRef.current.remove();
        chartRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [candles, symbol, timeframe, JSON.stringify(trades)]);

  return (
    <div className="w-full bg-surface border border-surfaceBorder rounded-lg p-3">
      <div className="flex items-center justify-between pb-3 border-b border-surfaceBorder mb-2">
        <div className="flex items-center space-x-3">
          <span className="font-bold text-lg text-lightText tracking-wide">{symbol}</span>
          <span className="text-xs bg-surfaceBorder px-2 py-0.5 rounded text-mutedText uppercase font-mono">
            {timeframe}
          </span>
          <span className="text-xs text-bullish font-semibold flex items-center">
            <span className="inline-block w-2 h-2 rounded-full bg-bullish mr-1.5 animate-pulse"></span>
            SwiftTrend Pine Script v6 Active
          </span>
        </div>
        <div className="flex items-center space-x-4 text-xs font-mono">
          <span className="text-mutedText">
            AvgLine: <span className="text-warning">●</span>
          </span>
          <span className="text-mutedText">
            MarginLine: <span className="text-mutedText">┄</span>
          </span>
        </div>
      </div>
      <div ref={chartContainerRef} className="w-full" style={{ height: "520px" }} />
    </div>
  );
}
