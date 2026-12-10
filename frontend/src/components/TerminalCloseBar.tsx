"use client";

import React, { useEffect, useState } from "react";
import { fetchTerminalPanel, setTerminalActive } from "@/lib/api";

/** The Paper Trading Terminal's Close / Resume: Close sells every open trade in the main account and stops new
 *  ones from every strategy until Resume. */
export default function TerminalCloseBar() {
  const [s, setS] = useState<{ active: boolean; open: number } | null>(null);
  const [msg, setMsg] = useState("");
  const load = () => fetchTerminalPanel().then(setS).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  const run = (active: boolean) =>
    setTerminalActive(active)
      .then((r) => (setMsg(r.message), load()))
      .catch((e) => setMsg(e.message));
  const close = () => {
    if (!s) return;
    if (!window.confirm(`Close the Paper Trading Terminal?\n\n${s.open ? `Its ${s.open} open trade(s) will be sold now at the current price (real orders too if Live Trading is on), and n` : "N"}o new trades will be taken from any strategy until you press Resume.`)) return;
    run(false);
  };
  if (!s) return null;
  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {msg && <span className={`text-[11px] font-mono ${s.active ? "text-bullish" : "text-bearish"}`}>{msg}</span>}
      {!s.active && (
        <span className="flex-1 px-3 py-1.5 rounded border border-bearish/40 bg-bearish/10 text-[11px] font-mono text-bearish">
          Paper Trading Terminal is closed: no open trades and no new trades. Press Resume to trade it again.
        </span>
      )}
      {s.active ? (
        <button onClick={close} className="px-3 py-1 rounded border border-bearish/50 bg-bearish/10 text-bearish text-[11px] font-mono font-bold"
          title="Sell this terminal's open trade(s) now and take no new trades from any strategy until you resume">
          ✕ Close Paper Trading Terminal
        </button>
      ) : (
        <button onClick={() => run(true)} className="px-3 py-1 rounded border border-bullish/50 bg-bullish/10 text-bullish text-[11px] font-mono font-bold"
          title="Let the terminal trade again from the next signal">
          ▶ Resume Paper Trading Terminal
        </button>
      )}
    </div>
  );
}
