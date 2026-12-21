"use client";

import React, { useEffect, useState } from "react";
import { NiftyCross, NiftyCrossRuleValues, setNiftyCrossRules } from "@/lib/api";

const box = "bg-background border border-surfaceBorder rounded px-2.5 py-1.5 text-sm font-mono text-white";
const pick = (d: NiftyCrossRuleValues) => ({
  fast: String(d.fast), slow: String(d.slow), first_entry: d.first_entry, last_entry: d.last_entry, exit: d.exit,
});

/** EMA / SMA lengths, buying times and square-off of the NIFTY cross. */
export default function NiftyCrossRules({ d, onSaved }: { d: NiftyCross; onSaved: () => void }) {
  const [v, setV] = useState(pick(d));
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);

  // follow the saved values until you start editing
  useEffect(() => {
    if (!dirty) setV(pick(d));
  }, [d, dirty]);

  const edit = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => {
    setV({ ...v, [k]: e.target.value });
    setDirty(true);
    setMsg(null);
  };

  async function save(x: typeof v) {
    const lines = Number(x.fast) !== d.fast || Number(x.slow) !== d.slow;
    if (lines && d.positions.length &&
        !window.confirm(`A NIFTY trade is open. It will now be closed by a cross of the new lines (EMA ${x.fast} / SMA ${x.slow}), its stop loss or the square-off.\n\nSave?`)) return;
    setBusy(true);
    try {
      const r = await setNiftyCrossRules({ ...x, fast: Number(x.fast), slow: Number(x.slow) });
      setMsg({ text: r.message, ok: true });
      setDirty(false);
      onSaved();
    } catch (e: any) {
      setMsg({ text: e.message, ok: false });
    } finally {
      setBusy(false);
    }
  }

  const field = (k: keyof typeof v, label: string, type: "number" | "time", width: string) => (
    <label className="text-[11px] text-mutedText">
      <span className="block mb-1">{label}</span>
      <input type={type} value={v[k]} onChange={edit(k)} className={`${box} ${width}`} {...(type === "number" ? { min: 2, max: 200, step: 1 } : {})} />
    </label>
  );

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
        <h3 className="font-bold text-white text-sm">EMA Length, SMA Length &amp; Time Range</h3>
        <span className="text-[11px] font-mono text-mutedText">
          Now: EMA {d.fast} / SMA {d.slow} · buys {d.first_entry}–{d.last_entry} · squared off {d.exit}
        </span>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        {field("fast", "EMA length", "number", "w-24")}
        {field("slow", "SMA length", "number", "w-24")}
        {field("first_entry", "Buy from", "time", "w-32")}
        {field("last_entry", "Buy until", "time", "w-32")}
        {field("exit", "Square off at", "time", "w-32")}
        <button
          disabled={!dirty || busy}
          onClick={() => save(v)}
          className="px-4 py-1.5 rounded text-sm font-bold bg-bullish text-onAccent disabled:opacity-40"
        >
          {busy ? "Saving…" : "Save"}
        </button>
        {!d.is_backtested && (
          <button disabled={busy} onClick={() => save(pick(d.backtested))} className="px-3 py-1.5 rounded text-xs border border-surfaceBorder text-mutedText hover:text-white">
            Back to EMA {d.backtested.fast} / SMA {d.backtested.slow}, {d.backtested.first_entry}–{d.backtested.last_entry}
          </button>
        )}
      </div>
      {msg && <div className={`mt-2 text-xs font-mono ${msg.ok ? "text-bullish" : "text-bearish"}`}>{msg.text}</div>}
      {!d.is_backtested && (
        <div className="mt-2 text-[11px] text-warning">
          These settings have not been backtested. The timeframe results are for EMA {d.backtested.fast} / SMA {d.backtested.slow}, {d.backtested.first_entry}–{d.backtested.last_entry} only.
        </div>
      )}
      <p className="mt-2 text-[10px] text-mutedText">
        Used from the next candle and kept after a restart. A cross outside the buying times still closes an opposite trade, but buys nothing. A cross
        from before a change is never traded late.
      </p>
    </div>
  );
}
