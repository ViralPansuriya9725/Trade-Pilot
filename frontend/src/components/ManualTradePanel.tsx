"use client";

import React, { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { fetchOptionBoard, manualOptionBuy, OptionBoard, searchSymbols, SearchHit } from "@/lib/api";

type Pick = { strike: number; side: "CE" | "PE"; ltp: number };

function fmtExpiry(e: string) {
  return new Date(e + "T00:00:00+05:30").toLocaleDateString("en-IN", { day: "2-digit", month: "short", timeZone: "Asia/Kolkata" });
}

function chg(p: number | null) {
  if (p === null || p === undefined) return null;
  return <span className={p >= 0 ? "text-bullish" : "text-bearish"}>{`${p >= 0 ? "+" : ""}${p.toFixed(2)}%`}</span>;
}

const inr = (n: number) => `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** A contract to open pre-filled (from Most Active Options' Buy button). `nonce` re-applies the same one. */
export type TradePreset = { symbol: string; expiry: string; strike: number; side: "CE" | "PE"; nonce: number };

export default function ManualTradePanel({
  onBought,
  preset,
  onPresetUsed,
}: {
  onBought: (msg: string) => void;
  preset?: TradePreset | null;
  onPresetUsed?: () => void;
}) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const [symbol, setSymbol] = useState<string | null>(null);
  const [expiry, setExpiry] = useState<string | undefined>(undefined);
  const [board, setBoard] = useState<OptionBoard | null>(null);
  const [boardErr, setBoardErr] = useState("");
  const [pick, setPick] = useState<Pick | null>(null);
  const [lots, setLots] = useState(1);
  const [slPct, setSlPct] = useState<number | null>(null);
  const [tgtPct, setTgtPct] = useState<number | null>(null);
  const [trail, setTrail] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  const centredRef = useRef("");
  const pendingRef = useRef<TradePreset | null>(null);   // preset waiting for its board to load
  const centerPickRef = useRef(false);                    // scroll to the preset's strike once picked
  const [wide, setWide] = useState(false);                // show 20 strikes each side for a preset

  // open a contract chosen elsewhere (Most Active Options): stock, expiry, strike and side
  useEffect(() => {
    if (!preset) return;
    pendingRef.current = preset;
    setSymbol(preset.symbol);
    setQ(preset.symbol);
    setOpen(false);
    setExpiry(preset.expiry);
    setBoard(null);
    setBoardErr("");
    setPick(null);
    setMsg(null);
    setLots(1);
    setWide(true);
    centredRef.current = "";
    centerPickRef.current = true;
    onPresetUsed?.();      // applied once: coming back to this tab later starts fresh
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset]);

  // suggestions as you type
  useEffect(() => {
    const term = q.trim();
    if (!term) {
      setHits([]);
      return;
    }
    const t = setTimeout(() => searchSymbols(term).then((r) => (setHits(r), setHi(0))), 200);
    return () => clearTimeout(t);
  }, [q]);

  // close the suggestion list on outside click
  useEffect(() => {
    const onDoc = (e: MouseEvent) => boxRef.current && !boxRef.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  // option board for the chosen stock, refreshed every 5 s
  useEffect(() => {
    if (!symbol) return;
    let alive = true;
    const load = () =>
      fetchOptionBoard(symbol, expiry, wide ? 20 : undefined)
        .then((b) => {
          if (!alive) return;
          setBoard(b);
          const want = pendingRef.current;
          if (want && want.symbol === b.symbol) {
            pendingRef.current = null;
            const row = b.strikes.find((s) => s.strike === want.strike);
            const leg = row ? (want.side === "CE" ? row.ce : row.pe) : null;
            if (b.expiry !== want.expiry)
              setMsg({ ok: false, text: `Expiry ${want.expiry} isn't tradable now; showing ${b.expiry}. Pick the strike again.` });
            else if (row && leg && leg.ltp) setPick({ strike: row.strike, side: want.side, ltp: leg.ltp });
            else setMsg({ ok: false, text: `${want.strike} ${want.side} is outside the strikes shown; pick it from the list.` });
          }
          setBoardErr("");
          setSlPct((v) => (v === null ? b.defaults.sl_pct : v));
          setTgtPct((v) => (v === null ? b.defaults.target_pct : v));
          // keep the picked option's premium live
          setPick((p) => {
            if (!p) return p;
            const row = b.strikes.find((s) => s.strike === p.strike);
            const leg = row ? (p.side === "CE" ? row.ce : row.pe) : null;
            return leg && leg.ltp ? { ...p, ltp: leg.ltp } : p;
          });
        })
        .catch((e) => alive && (setBoardErr(e.message), setBoard(null)));
    load();
    const t = setInterval(load, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [symbol, expiry, wide]);

  // scroll the strike list so the at-the-money row is in the middle (once per stock + expiry),
  // or, for a contract opened from Most Active Options, the picked row
  useEffect(() => {
    if (!board || !tableRef.current) return;
    const middle = (row: HTMLElement) =>
      (tableRef.current!.scrollTop = row.offsetTop - tableRef.current!.clientHeight / 2 + row.clientHeight / 2);
    if (centerPickRef.current && pick) {
      const row = tableRef.current.querySelector<HTMLElement>("[data-picked='1']");
      if (row) middle(row);
      centerPickRef.current = false;
      centredRef.current = `${board.symbol}|${board.expiry}`;
      return;
    }
    const id = `${board.symbol}|${board.expiry}`;
    if (centredRef.current === id) return;
    const row = tableRef.current.querySelector<HTMLElement>("[data-atm='1']");
    if (row) {
      middle(row);
      centredRef.current = id;
    }
  }, [board, pick]);

  const choose = (h: SearchHit) => {
    setSymbol(h.symbol);
    setQ(h.symbol);
    setOpen(false);
    setExpiry(undefined);
    setBoard(null);
    setPick(null);
    setMsg(null);
    setLots(1);
    setWide(false);
    pendingRef.current = null;
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (!open || hits.length === 0) return;
    if (e.key === "ArrowDown") (e.preventDefault(), setHi((i) => Math.min(i + 1, hits.length - 1)));
    else if (e.key === "ArrowUp") (e.preventDefault(), setHi((i) => Math.max(i - 1, 0)));
    else if (e.key === "Enter") (e.preventDefault(), choose(hits[hi]));
    else if (e.key === "Escape") setOpen(false);
  };

  const pickAtm = (side: "CE" | "PE") => {
    if (!board || board.atm === null) return;
    const row = board.strikes.find((s) => s.strike === board.atm);
    const leg = row ? (side === "CE" ? row.ce : row.pe) : null;
    if (row && leg && leg.ltp) setPick({ strike: row.strike, side, ltp: leg.ltp });
  };

  const buy = async () => {
    if (!board || !pick || slPct === null || tgtPct === null) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await manualOptionBuy({
        symbol: board.symbol, expiry: board.expiry, strike: pick.strike, option_type: pick.side, lots,
        sl_pct: slPct, target_pct: tgtPct, trail,
      });
      const text = `Paper BUY ${r.symbol} · ${r.lots} lot${r.lots > 1 ? "s" : ""} (${r.quantity}) @ ${inr(r.fill_price)} · SL ${inr(r.stop_loss)}${r.target ? ` · target ${inr(r.target)}` : ""}`;
      setMsg({ ok: true, text });
      onBought(text);
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    } finally {
      setBusy(false);
    }
  };

  const lotSize = board?.lot_size ?? 1;
  const cost = pick ? pick.ltp * lotSize * lots : 0;
  const optName = board && pick ? `${board.symbol} ${fmtExpiry(board.expiry).toUpperCase()} ${pick.strike} ${pick.side}` : "";

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white">
          Manual Trade <span className="text-mutedText font-normal">· paper buy of a call or put at the live price</span>
        </h3>
        <span className="text-mutedText font-mono">NSE stocks & indices + MCX commodities · intraday only: SL, target, trailing stop, squared off 15:15 (MCX 22:50)</span>
      </div>

      {/* search with suggestions */}
      <div ref={boxRef} className="relative max-w-md">
        <Search className="w-4 h-4 text-mutedText absolute left-2.5 top-2" />
        <input
          value={q}
          onChange={(e) => (setQ(e.target.value.toUpperCase()), setOpen(true))}
          onFocus={() => setOpen(true)}
          onKeyDown={onKey}
          placeholder="Search stock, index or MCX (e.g. HDFC, NIFTY, GOLD, CRUDEOIL)"
          className="w-full bg-background border border-surfaceBorder rounded pl-8 pr-2 py-1.5 font-mono text-sm text-white focus:outline-none focus:border-bullish/60"
        />
        {open && hits.length > 0 && (
          <div className="absolute z-30 mt-1 w-full bg-surface border border-surfaceBorder rounded shadow-xl max-h-72 overflow-y-auto">
            {hits.map((h, i) => (
              <button
                key={h.symbol}
                onMouseEnter={() => setHi(i)}
                onClick={() => choose(h)}
                className={`w-full text-left px-3 py-2 flex items-center justify-between gap-2 ${i === hi ? "bg-surfaceHover" : ""}`}
              >
                <span>
                  <span className="font-bold text-white font-mono">{h.symbol}</span>
                  {h.kind === "INDEX" && <span className="ml-1.5 px-1 rounded bg-warning/15 text-warning text-[9px] font-bold">INDEX</span>}
                  {h.kind === "MCX" && <span className="ml-1.5 px-1 rounded bg-[#26c6da]/15 text-[#26c6da] text-[9px] font-bold">MCX</span>}
                  <span className="block text-[10px] text-mutedText truncate max-w-[220px]">{h.name}</span>
                </span>
                <span className="font-mono text-right">
                  {h.ltp !== null ? <span className="text-white">{inr(h.ltp)}</span> : <span className="text-mutedText">—</span>}
                  <span className="block text-[10px]">{chg(h.change_pct)}</span>
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {symbol && !board && !boardErr && <div className="mt-3 text-mutedText">Loading {symbol} options…</div>}
      {boardErr && <div className="mt-3 text-bearish">{boardErr}</div>}

      {board && (
        <div className="mt-3 grid lg:grid-cols-5 gap-4">
          {/* option board */}
          <div className="lg:col-span-3">
            <div className="flex flex-wrap items-center gap-2 mb-2">
              <span className="font-bold text-white text-sm font-mono">{board.symbol}</span>
              {board.exchange === "MCX" && <span className="px-1 rounded bg-[#26c6da]/15 text-[#26c6da] text-[9px] font-bold">MCX</span>}
              {board.spot !== null && (
                <span className="font-mono text-white" title={board.exchange === "MCX" ? "Price of the futures contract these options are on" : undefined}>
                  {inr(board.spot)}
                  {board.exchange === "MCX" && <span className="text-mutedText"> fut</span>}
                </span>
              )}
              <span className="text-mutedText">
                · lot {board.lot_size}
                {board.unit ? ` ${board.unit}` : ""}
              </span>
              {board.exchange === "MCX" && <span className="text-mutedText">· price per {board.unit || "unit"} · trades 09:00–23:30</span>}
              <span className="ml-auto flex gap-1">
                <button onClick={() => pickAtm("CE")} className="px-2 py-0.5 rounded bg-bullish/15 text-bullish border border-bullish/40 font-bold hover:bg-bullish hover:text-black">ATM CALL</button>
                <button onClick={() => pickAtm("PE")} className="px-2 py-0.5 rounded bg-bearish/15 text-bearish border border-bearish/40 font-bold hover:bg-bearish hover:text-onAccent">ATM PUT</button>
              </span>
            </div>
            <div className="flex flex-wrap gap-1 mb-2 font-mono">
              <span className="text-mutedText mr-1 self-center">Expiry:</span>
              {board.expiries.map((e) => (
                <button
                  key={e}
                  onClick={() => (setExpiry(e), setPick(null))}
                  className={`px-2 py-0.5 rounded border ${e === board.expiry ? "bg-bullish text-black font-bold border-bullish" : "bg-surfaceHover border-surfaceBorder text-mutedText hover:text-white"}`}
                >
                  {fmtExpiry(e)}
                </button>
              ))}
            </div>
            <div ref={tableRef} className="relative border border-surfaceBorder rounded overflow-y-auto max-h-[360px]">
              <table className="w-full font-mono text-center">
                <thead className="bg-surface sticky top-0 z-10 text-mutedText text-[10px] uppercase">
                  <tr>
                    <th className="py-1.5 text-bullish">Call OI</th>
                    <th className="py-1.5 text-bullish">Call LTP</th>
                    <th className="py-1.5 text-white">Strike</th>
                    <th className="py-1.5 text-bearish">Put LTP</th>
                    <th className="py-1.5 text-bearish">Put OI</th>
                  </tr>
                </thead>
                <tbody>
                  {board.strikes.map((s) => {
                    const atm = s.strike === board.atm;
                    const itmCall = board.spot !== null && s.strike < board.spot;
                    const cell = (side: "CE" | "PE") => {
                      const leg = side === "CE" ? s.ce : s.pe;
                      const sel = pick?.strike === s.strike && pick.side === side;
                      return (
                        <td className="py-1 px-1">
                          <button
                            disabled={!leg.ltp}
                            onClick={() => setPick({ strike: s.strike, side, ltp: leg.ltp })}
                            className={`w-full rounded px-1.5 py-1 transition ${
                              sel
                                ? side === "CE" ? "bg-bullish text-black font-bold" : "bg-bearish text-onAccent font-bold"
                                : "hover:bg-surfaceHover text-lightText disabled:opacity-30"
                            }`}
                          >
                            {leg.ltp ? leg.ltp.toFixed(2) : "—"}
                            {!sel && leg.change_pct !== null && <span className="block text-[9px]">{chg(leg.change_pct)}</span>}
                          </button>
                        </td>
                      );
                    };
                    return (
                      <tr key={s.strike} data-atm={atm ? "1" : "0"} data-picked={pick?.strike === s.strike ? "1" : "0"} className={`border-t border-surfaceBorder/60 ${atm ? "bg-warning/10" : ""}`}>
                        <td className={`py-1 text-[10px] text-mutedText ${itmCall ? "bg-bullish/5" : ""}`}>{s.ce.oi.toLocaleString("en-IN")}</td>
                        {cell("CE")}
                        <td className="py-1 font-bold text-white">
                          {s.strike}
                          {atm && <span className="block text-[9px] text-warning">ATM</span>}
                        </td>
                        {cell("PE")}
                        <td className={`py-1 text-[10px] text-mutedText ${!itmCall ? "bg-bearish/5" : ""}`}>{s.pe.oi.toLocaleString("en-IN")}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="text-[10px] text-mutedText mt-1">Click a call or put price to pick it. Prices refresh every 5 s.</p>
          </div>

          {/* order ticket */}
          <div className="lg:col-span-2">
            <div className={`border rounded-lg p-3 ${pick ? (pick.side === "CE" ? "border-bullish/50" : "border-bearish/50") : "border-surfaceBorder"}`}>
              {!pick ? (
                <div className="text-mutedText py-6 text-center">Pick a call or put from the list, or use ATM CALL / ATM PUT.</div>
              ) : (
                <div className="space-y-3">
                  <div>
                    <div className="font-bold text-white text-sm font-mono">{optName}</div>
                    <div className="font-mono text-mutedText">
                      Premium <span className="text-white font-bold">{inr(pick.ltp)}</span>
                      {board.unit ? ` per ${board.unit}` : ""} · lot {lotSize}
                      {board.unit ? ` ${board.unit}` : ""}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="w-20 text-mutedText">Lots</span>
                    <button onClick={() => setLots((l) => Math.max(1, l - 1))} className="w-7 h-7 rounded bg-surfaceHover border border-surfaceBorder text-white">−</button>
                    <input
                      type="number"
                      min={1}
                      value={lots}
                      onChange={(e) => setLots(Math.max(1, parseInt(e.target.value || "1", 10)))}
                      className="w-14 text-center bg-background border border-surfaceBorder rounded py-1 font-mono text-white"
                    />
                    <button onClick={() => setLots((l) => l + 1)} className="w-7 h-7 rounded bg-surfaceHover border border-surfaceBorder text-white">+</button>
                    <span className="font-mono text-mutedText">= {(lots * lotSize).toLocaleString("en-IN")} {board.unit || "qty"}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="w-20 text-mutedText">Stop loss</span>
                    <input type="number" min={1} max={99} value={slPct ?? ""} onChange={(e) => setSlPct(parseFloat(e.target.value) || 0)} className="w-16 text-center bg-background border border-surfaceBorder rounded py-1 font-mono text-white" />
                    <span className="font-mono text-bearish">% → {inr(+(pick.ltp * (1 - (slPct ?? 0) / 100)).toFixed(2))}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="w-20 text-mutedText">Target</span>
                    <input type="number" min={0} value={tgtPct ?? ""} onChange={(e) => setTgtPct(parseFloat(e.target.value) || 0)} className="w-16 text-center bg-background border border-surfaceBorder rounded py-1 font-mono text-white" />
                    <span className="font-mono text-bullish">{tgtPct ? `% → ${inr(+(pick.ltp * (1 + tgtPct / 100)).toFixed(2))}` : "% · 0 = no target"}</span>
                  </div>
                  <label className="flex items-center gap-2 text-mutedText cursor-pointer">
                    <input type="checkbox" checked={trail} onChange={(e) => setTrail(e.target.checked)} />
                    Trailing stop ({board.defaults.trail_pct}% below the highest premium)
                  </label>
                  <div className="flex items-center justify-between border-t border-surfaceBorder pt-3 font-mono">
                    <span className="text-mutedText">Cost</span>
                    <span className="text-white font-bold text-sm">{inr(Math.round(cost))}</span>
                  </div>
                  <button
                    disabled={busy || !slPct || slPct >= 100}
                    onClick={buy}
                    className={`w-full py-2 rounded font-bold text-sm disabled:opacity-40 ${pick.side === "CE" ? "bg-bullish text-black" : "bg-bearish text-onAccent"}`}
                  >
                    {busy ? "Buying…" : `PAPER BUY ${pick.side === "CE" ? "CALL" : "PUT"}`}
                  </button>
                </div>
              )}
              {msg && <div className={`mt-3 font-mono ${msg.ok ? "text-bullish" : "text-bearish"}`}>{msg.text}</div>}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
