"use client";

import React, { useEffect, useState } from "react";
import { McxCeSettings } from "@/lib/api";

const chip = (on: boolean) =>
  `px-2 py-1 rounded text-[11px] font-mono border ${on ? "border-bullish text-bullish" : "border-surfaceBorder text-mutedText hover:text-white"}`;
const box = "bg-background border border-surfaceBorder rounded px-2.5 py-1.5 text-sm font-mono text-white";
const lakh = (v: number) => (v >= 100000 ? `₹${v / 100000}L` : `₹${v / 1000}k`);

/**
 * Trade size, capital, stop loss and target for the MCX Chandelier account. Same layout as the
 * Paper Trading Terminal's Trade Size panel; applies to new trades only.
 */
export default function McxSettingsPanel({
  current,
  save,
  onSaved,
}: {
  current: McxCeSettings;
  save: (b: Partial<McxCeSettings>) => Promise<McxCeSettings & { message: string }>;
  onSaved: () => void;
}) {
  const [dirty, setDirty] = useState(false);
  const [mode, setMode] = useState(current.mode);
  const [lots, setLots] = useState(String(current.lots));
  const [amount, setAmount] = useState(String(current.amount));
  const [capital, setCapital] = useState(String(current.capital));
  const [sl, setSl] = useState(String(current.sl_pct));
  const [tgt, setTgt] = useState(String(current.target_pct));
  const [expMode, setExpMode] = useState(current.expiry_mode);
  const [minDays, setMinDays] = useState(String(current.min_days));
  const [msg, setMsg] = useState("");

  // follow the saved values until you start editing
  useEffect(() => {
    if (dirty) return;
    setMode(current.mode);
    setLots(String(current.lots));
    setAmount(String(Math.round(current.amount)));
    setCapital(String(Math.round(current.capital)));
    setSl(String(current.sl_pct));
    setTgt(String(current.target_pct));
    setExpMode(current.expiry_mode);
    setMinDays(String(current.min_days));
  }, [current, dirty]);

  const edit = <T,>(setter: (v: T) => void) => (v: T) => {
    setter(v);
    setDirty(true);
  };

  async function onSave() {
    const body: Partial<McxCeSettings> = {
      mode,
      lots: parseInt(lots, 10),
      amount: parseFloat(amount),
      capital: parseFloat(capital),
      sl_pct: parseFloat(sl),
      target_pct: parseFloat(tgt || "0"),
      expiry_mode: expMode,
      min_days: parseInt(minDays || "0", 10),
    };
    if (body.capital !== current.capital &&
        !confirm(`Change this account's capital from ₹${current.capital.toLocaleString("en-IN")} to ₹${body.capital!.toLocaleString("en-IN")}?\n\nCash moves by the difference; P&L so far is kept.`))
      return;
    try {
      const res = await save(body);
      setMsg(res.message);
      setDirty(false);
      onSaved();
      setTimeout(() => setMsg(""), 6000);
    } catch (e: any) {
      setMsg(e.message);
    }
  }

  const nowText = `${current.mode === "LOTS" ? `${current.lots} lot${current.lots > 1 ? "s" : ""}` : `₹${current.amount.toLocaleString("en-IN")}`} per trade · capital ₹${current.capital.toLocaleString("en-IN")} · SL ${current.sl_pct}%${current.target_pct ? ` · target ${current.target_pct}%` : " · no target"} · expiry ${current.expiry_mode === "AUTO" ? `${current.min_days}+ days` : current.expiry_mode.toLowerCase()}`;

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white">Trade Size, Capital, Stop Loss &amp; Expiry</h3>
        <span className="text-xs text-mutedText font-mono">Now: {nowText} · applies to new trades only</span>
      </div>

      <div className="flex flex-wrap items-end gap-x-6 gap-y-4">
        {/* lot size */}
        <div className="space-y-1.5">
          <div className="flex rounded border border-surfaceBorder overflow-hidden text-xs font-semibold w-fit">
            {(["LOTS", "AMOUNT"] as const).map((m) => (
              <button
                key={m}
                onClick={() => edit(setMode)(m)}
                className={`px-3 py-1.5 transition ${mode === m ? "bg-bullish text-black" : "bg-surfaceHover text-mutedText hover:text-white"}`}
              >
                {m === "LOTS" ? "Fixed lots" : "Fixed amount (₹)"}
              </button>
            ))}
          </div>
          {mode === "LOTS" ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <button onClick={() => edit(setLots)(String(Math.max(1, (parseInt(lots, 10) || 1) - 1)))}
                className="w-7 h-7 rounded border border-surfaceBorder text-white hover:bg-surfaceHover">−</button>
              <input type="number" min={1} max={100} value={lots} onChange={(e) => edit(setLots)(e.target.value)} className={`w-16 text-center ${box}`} />
              <button onClick={() => edit(setLots)(String(Math.min(100, (parseInt(lots, 10) || 0) + 1)))}
                className="w-7 h-7 rounded border border-surfaceBorder text-white hover:bg-surfaceHover">+</button>
              {[1, 2, 3, 5].map((n) => (
                <button key={n} onClick={() => edit(setLots)(String(n))} className={chip(Number(lots) === n)}>
                  {n} lot{n > 1 ? "s" : ""}
                </button>
              ))}
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-1.5">
              <input type="number" min={1000} step={1000} value={amount} onChange={(e) => edit(setAmount)(e.target.value)} className={`w-32 ${box}`} />
              {[25000, 50000, 100000, 200000].map((v) => (
                <button key={v} onClick={() => edit(setAmount)(String(v))} className={chip(Number(amount) === v)}>{lakh(v)}</button>
              ))}
            </div>
          )}
          <div className="text-[11px] text-mutedText font-mono">
            {mode === "LOTS" ? "Lots per trade, whatever the premium" : "Buys as many whole lots as fit (skipped if 1 lot costs more)"}
          </div>
        </div>

        {/* capital */}
        <div className="space-y-1.5">
          <label className="text-[11px] text-mutedText font-mono block">Virtual capital (₹)</label>
          <div className="flex flex-wrap items-center gap-1.5">
            <input type="number" min={10000} step={100000} value={capital} onChange={(e) => edit(setCapital)(e.target.value)} className={`w-36 ${box}`} />
            {[500000, 1000000, 2500000, 5000000].map((v) => (
              <button key={v} onClick={() => edit(setCapital)(String(v))} className={chip(Number(capital) === v)}>{lakh(v)}</button>
            ))}
          </div>
        </div>

        {/* stop loss */}
        <div className="space-y-1.5">
          <label className="text-[11px] text-mutedText font-mono block">Stop loss (% of premium)</label>
          <div className="flex flex-wrap items-center gap-1.5">
            <input type="number" min={1} max={99} value={sl} onChange={(e) => edit(setSl)(e.target.value)} className={`w-20 ${box}`} />
            {[20, 25, 30, 40].map((v) => (
              <button key={v} onClick={() => edit(setSl)(String(v))} className={chip(Number(sl) === v)}>{v}%</button>
            ))}
          </div>
        </div>

        {/* target */}
        <div className="space-y-1.5">
          <label className="text-[11px] text-mutedText font-mono block">Target (% of premium, 0 = none)</label>
          <div className="flex flex-wrap items-center gap-1.5">
            <input type="number" min={0} max={1000} value={tgt} onChange={(e) => edit(setTgt)(e.target.value)} className={`w-20 ${box}`} />
            {[0, 30, 50, 100].map((v) => (
              <button key={v} onClick={() => edit(setTgt)(String(v))} className={chip(Number(tgt) === v)}>{v === 0 ? "None" : `${v}%`}</button>
            ))}
          </div>
        </div>

        {/* option expiry */}
        <div className="space-y-1.5">
          <label className="text-[11px] text-mutedText font-mono block">Option expiry</label>
          <div className="flex flex-wrap items-center gap-1.5">
            <div className="flex rounded border border-surfaceBorder overflow-hidden text-xs font-semibold">
              {(["AUTO", "NEAREST", "NEXT"] as const).map((m) => (
                <button
                  key={m}
                  onClick={() => edit(setExpMode)(m)}
                  title={m === "AUTO" ? "Nearest expiry at least N days away (skips one about to expire)" : m === "NEAREST" ? "Always the nearest expiry, even on expiry day" : "The expiry after the nearest"}
                  className={`px-2.5 py-1.5 transition ${expMode === m ? "bg-bullish text-black" : "bg-surfaceHover text-mutedText hover:text-white"}`}
                >
                  {m === "AUTO" ? "Auto" : m === "NEAREST" ? "Nearest" : "Next"}
                </button>
              ))}
            </div>
            {expMode === "AUTO" && (
              <>
                <span className="text-[11px] text-mutedText font-mono">skip if &lt;</span>
                <input type="number" min={0} max={30} value={minDays} onChange={(e) => edit(setMinDays)(e.target.value)} className={`w-14 ${box}`} />
                <span className="text-[11px] text-mutedText font-mono">days</span>
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={onSave}
            disabled={!dirty}
            className="px-4 py-1.5 rounded text-xs font-bold bg-bullish text-black hover:bg-bullish/90 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Save
          </button>
          {dirty && (
            <button onClick={() => { setDirty(false); setMsg(""); }} className="text-xs text-mutedText hover:text-white">
              Cancel
            </button>
          )}
        </div>
      </div>
      {msg && <div className="text-xs text-white font-mono mt-2">{msg}</div>}
    </div>
  );
}
