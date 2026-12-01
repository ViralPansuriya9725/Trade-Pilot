"use client";

import React, { useState } from "react";
import { McxCePosition } from "@/lib/api";

const box = "bg-background border border-surfaceBorder rounded px-2.5 py-1.5 text-sm font-mono text-white disabled:opacity-40";
const chip = "px-2 py-1 rounded text-[11px] font-mono border border-surfaceBorder text-mutedText hover:text-white disabled:opacity-40";
const round2 = (v: number) => String(Math.round(v * 100) / 100);

/** One open trade's own stop loss and target. Type the premium or the % from entry; each fills in the other. */
export default function PositionLevelsModal({
  pos,
  ltp,
  save,
  onSaved,
  onClose,
}: {
  pos: McxCePosition;
  ltp: number;
  save: (levels: { target?: number; stop_loss?: number; no_target?: boolean }) => Promise<{ message: string }>;
  onSaved: (message: string) => void;
  onClose: () => void;
}) {
  const toPct = (v: string) => (parseFloat(v) > 0 ? round2(((parseFloat(v) - pos.entry) / pos.entry) * 100) : "");
  const toPrice = (p: string) => (p.trim() !== "" && Number.isFinite(parseFloat(p)) ? round2(pos.entry * (1 + parseFloat(p) / 100)) : "");
  const slStart = round2(pos.stop_loss);
  const tgtStart = pos.target ? round2(pos.target) : "";

  const [sl, setSl] = useState(slStart);
  const [slPct, setSlPct] = useState(toPct(slStart));
  const [tgt, setTgt] = useState(tgtStart);
  const [tgtPct, setTgtPct] = useState(toPct(tgtStart));
  const [noTarget, setNoTarget] = useState(!pos.target);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const slPrice = (v: string) => { setSl(v); setSlPct(toPct(v)); };
  const slPercent = (v: string) => { setSlPct(v); setSl(toPrice(v)); };
  const tgtPrice = (v: string) => { setNoTarget(false); setTgt(v); setTgtPct(toPct(v)); };
  const tgtPercent = (v: string) => { setNoTarget(false); setTgtPct(v); setTgt(toPrice(v)); };

  // what the trade makes or loses if it exits there, before charges
  const result = (v: string) => {
    const n = parseFloat(v);
    if (!(n > 0)) return "";
    const r = (n - pos.entry) * pos.quantity;
    return `${r >= 0 ? "Locks in +" : "Loss −"}₹${Math.abs(r).toLocaleString("en-IN", { maximumFractionDigits: 0 })} before charges`;
  };

  async function onSave() {
    const s = parseFloat(sl);
    const t = parseFloat(tgt);
    if (!(s > 0)) return setErr("Enter a stop loss price above 0.");
    if (!noTarget && !(t > 0)) return setErr("Enter a target price, or tick No target.");
    // send only what changed, so an untouched level is never re-checked against a moving price
    const body: { target?: number; stop_loss?: number; no_target?: boolean } = {};
    if (sl !== slStart) body.stop_loss = s;
    if (noTarget && pos.target) body.no_target = true;
    if (!noTarget && tgt !== tgtStart) body.target = t;
    if (Object.keys(body).length === 0) return onClose();
    setBusy(true);
    try {
      onSaved((await save(body)).message);
    } catch (e: any) {
      setErr(e.message);
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4 w-full max-w-md space-y-4" onClick={(e) => e.stopPropagation()}>
        <div>
          <div className="font-bold text-white">Stop loss &amp; target · {pos.symbol}</div>
          <div className="text-[11px] text-mutedText font-mono">
            Entry ₹{pos.entry} · Now ₹{ltp} · {pos.lots} lot{pos.lots > 1 ? "s" : ""}
          </div>
        </div>

        <div className="space-y-1.5">
          <label className="text-[11px] text-mutedText font-mono block">Stop loss (premium ₹, or % from entry)</label>
          <div className="flex flex-wrap items-center gap-1.5 text-mutedText text-xs font-mono">
            ₹ <input aria-label="Stop loss price" type="number" step="0.05" value={sl} onChange={(e) => slPrice(e.target.value)} className={`w-28 ${box}`} />
            <input aria-label="Stop loss percent" type="number" step="1" value={slPct} onChange={(e) => slPercent(e.target.value)} className={`w-24 ${box}`} /> %
          </div>
          <div className="flex flex-wrap gap-1.5">
            {[-30, -20, -10, 0, 5, 10].map((v) => (
              <button key={v} onClick={() => slPercent(String(v))} disabled={pos.entry * (1 + v / 100) >= ltp} className={chip}>
                {v === 0 ? "Cost" : `${v > 0 ? "+" : "−"}${Math.abs(v)}%`}
              </button>
            ))}
          </div>
          <div className="text-[11px] text-mutedText font-mono">{result(sl)}</div>
        </div>

        <div className="space-y-1.5">
          <label className="text-[11px] text-mutedText font-mono block">Target (premium ₹, or % from entry)</label>
          <div className="flex flex-wrap items-center gap-1.5 text-mutedText text-xs font-mono">
            ₹ <input aria-label="Target price" type="number" step="0.05" value={tgt} disabled={noTarget} onChange={(e) => tgtPrice(e.target.value)} className={`w-28 ${box}`} />
            <input aria-label="Target percent" type="number" step="1" value={tgtPct} disabled={noTarget} onChange={(e) => tgtPercent(e.target.value)} className={`w-24 ${box}`} /> %
            <label className="flex items-center gap-1.5 ml-2 text-[11px]">
              <input type="checkbox" checked={noTarget} onChange={(e) => setNoTarget(e.target.checked)} /> No target
            </label>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {[10, 20, 30, 50, 100].map((v) => (
              <button key={v} onClick={() => tgtPercent(String(v))} disabled={pos.entry * (1 + v / 100) <= ltp} className={chip}>
                +{v}%
              </button>
            ))}
          </div>
          <div className="text-[11px] text-mutedText font-mono">{noTarget ? "" : result(tgt)}</div>
        </div>

        {err && <div className="text-xs font-mono text-bearish">{err}</div>}
        <div className="flex items-center justify-between gap-2">
          <span className="text-[10px] text-mutedText">This trade only. Other exits still apply.</span>
          <div className="flex gap-2">
            <button onClick={onClose} className="px-3 py-1.5 rounded text-xs font-semibold bg-surfaceHover border border-surfaceBorder text-mutedText hover:text-white">
              Cancel
            </button>
            <button onClick={onSave} disabled={busy} className="px-4 py-1.5 rounded text-xs font-bold bg-bullish text-black hover:bg-bullish/90 disabled:opacity-40">
              Save
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
