"use client";

import React, { useEffect, useState } from "react";
import { fetchManualOverview, ManualOverviewData } from "@/lib/api";

function signed(v: number | undefined | null) {
  const n = v ?? 0;
  return `${n >= 0 ? "+" : "−"}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

const tone = (v: number | undefined | null) => ((v ?? 0) >= 0 ? "text-bullish" : "text-bearish");
const inr = (v: number | undefined | null) => `₹${(v ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

/** P&L of your manual trades only. TradePilot's automatic trades are never counted here. */
export default function ManualOverview({ refreshKey }: { refreshKey: number }) {
  const [d, setD] = useState<ManualOverviewData | null>(null);

  useEffect(() => {
    const load = () => fetchManualOverview().then(setD).catch(() => {});
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [refreshKey]);

  const s = d?.summary;
  const cards = [
    {
      label: "Virtual capital (manual)",
      value: inr(d?.equity ?? d?.capital ?? 1000000),
      cls: "text-white",
      sub: `Started with ${inr(d?.capital ?? 1000000)} · free cash ${inr(d?.free_cash)}`,
      hl: true,
    },
    {
      label: "Today's P&L",
      value: signed(d?.today.today_pnl),
      cls: tone(d?.today.today_pnl),
      sub: `Booked ${signed(d?.today.today_booked)} · Open ${signed(d?.today.today_open_mtm)}`,
    },
    {
      label: "Total P&L (manual)",
      value: signed(d?.total_pnl),
      cls: tone(d?.total_pnl),
      sub: `Booked ${signed(d?.booked_total)} · Open ${signed(d?.open_pnl)}`,
    },
    {
      label: "Open trades",
      value: `${d?.open_count ?? 0}`,
      cls: "text-white",
      sub: `Open P&L ${signed(d?.open_pnl)}`,
    },
    {
      label: "Invested now",
      value: inr(d?.invested_now),
      cls: "text-white",
      sub: `Worth now ${inr(d?.worth_now)} · ${d?.capital ? (((d.invested_now ?? 0) / d.capital) * 100).toFixed(1) : "0.0"}% of capital`,
    },
    {
      label: "Win rate",
      value: `${(s?.win_rate_pct ?? 0).toFixed(1)}%`,
      cls: "text-white",
      sub: `${s?.wins ?? 0} won / ${s?.losses ?? 0} lost · ${s?.trades ?? 0} closed`,
    },
    {
      label: "Best / worst trade",
      value: `${signed(s?.best_trade)}`,
      cls: "text-bullish",
      sub: `Worst ${signed(s?.worst_trade)} · charges ${inr(s?.charges)}`,
    },
  ];

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <h3 className="font-bold text-sm text-white">
          Manual Trading Overview{" "}
          <span className="text-mutedText font-normal">· separate ₹10 lakh paper account, never mixed with TradePilot&apos;s automatic trades</span>
        </h3>
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 xl:grid-cols-7 gap-3">
        {cards.map((c) => (
          <div key={c.label} className={`bg-surface border rounded-lg p-3.5 ${c.hl ? "border-warning/50" : "border-surfaceBorder"}`}>
            <div className="text-xs text-mutedText font-mono uppercase">{c.label}</div>
            <div className={`text-xl font-bold mt-1 tabular-nums ${c.cls}`}>{c.value}</div>
            <div className="text-[11px] text-mutedText font-mono mt-1">{c.sub}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
