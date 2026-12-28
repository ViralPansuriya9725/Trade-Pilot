"use client";

import React, { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { addArjunMessages, ArjunData, ArjunTrade, CallSource, fetchArjun, removeArjunCall } from "@/lib/api";
import { hhmm, inr, tone, when } from "@/components/McxAccount";

const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`;
const EMPTY = { contract: "", price: "", target: "", stop: "" };
const GROUPS: Record<CallSource, { title: string; app: string; group: string; contract: string; example: string; above: boolean }> = {
  arjun: { title: "Arjun Options", app: "Telegram", group: "channel", contract: "CGPOWER 29 DEC 770 PE", above: false, example: `@ 2026-12-24 12:45
BUY CGPOWER 29 DEC 770 PE at ₹6.5
Target 1: ₹10.5
Stoploss: ₹2.5` },
  bib: { title: "Best in Business", app: "WhatsApp", group: "group", contract: "Sensex 82200 CE", above: true, example: `Sensex 82200 ce 110 sl 70

Other lines it reads:
BANKNIFTY 58000 CE above 320 SL 280 TGT 400
SL NIFTY 25400 PE 150
EXIT NIFTY 25400 PE` },
};
const input = "bg-background border border-surfaceBorder rounded px-2 py-1.5 text-xs font-mono text-white placeholder:text-mutedText/60 focus:outline-none focus:border-bullish";
const button = "px-3 py-1.5 rounded text-xs font-semibold border transition disabled:opacity-40";
const small = "px-2 py-0.5 rounded text-[10px] font-bold border transition disabled:opacity-40";

function Tile({ label, value, sub, cls }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="text-[11px] uppercase tracking-wide text-mutedText">{label}</div>
      <div className={`text-2xl font-bold font-mono mt-1 ${cls ?? "text-white"}`}>{value}</div>
      {sub && <div className="text-xs text-mutedText font-mono mt-1">{sub}</div>}
    </div>
  );
}

/** The calls of a Telegram channel or WhatsApp group, followed as 1-lot paper trades on real option prices. */
export default function ArjunPanel({ source }: { source: CallSource }) {
  const g = GROUPS[source];
  const [d, setD] = useState<ArjunData | null>(null);
  const [failed, setFailed] = useState(false);
  const [mode, setMode] = useState<"type" | "paste">("type");
  const [f, setF] = useState(EMPTY);
  const [above, setAbove] = useState(false);
  const [text, setText] = useState("");
  const [at, setAt] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; lines: string[] } | null>(null);
  const [slFor, setSlFor] = useState<{ id: string; value: string } | null>(null);

  const load = () => fetchArjun(source).then((x) => { setD(x); setFailed(false); }).catch(() => setFailed(true));
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  async function send(message: string, time?: string) {
    setBusy(true);
    try {
      const r = await addArjunMessages(source, message, time?.replace("T", " "));
      const lines = [
        r.added ? `Added ${r.added} message${r.added === 1 ? "" : "s"}.` : "Nothing new was added.",
        ...(r.already_there ? [`${r.already_there} already in the list.`] : []),
        ...(r.ignored ? [`${r.ignored} ignored (not a call, stop-loss update or exit alert).`] : []),
        ...r.problems.map((p) => `Not added: ${p}`),
      ];
      setNote({ ok: r.problems.length === 0 && r.added > 0, lines });
      await load();
      return r.problems.length === 0 && r.added > 0;
    } catch (e: any) {
      setNote({ ok: false, lines: [e.message] });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function addTyped(e: React.FormEvent) {
    e.preventDefault();
    if (await send(`BUY ${f.contract} ${above ? "above" : "at"} ${f.price}\n${f.target ? `Target 1: ${f.target}` : "No target"}\nStoploss: ${f.stop}`, at)) { setF(EMPTY); setAt(""); }
  }
  async function addPasted(e: React.FormEvent) {
    e.preventDefault();
    if (await send(text, at)) { setText(""); setAt(""); }
  }
  async function moveStop(t: ArjunTrade) {
    if (slFor && await send(`Update on ${t.contract}\nupdate the Stop Loss to ${slFor.value}`)) setSlFor(null);
  }
  async function exitAlert(t: ArjunTrade) {
    if (confirm(`Did the ${g.group} send an exit alert for ${t.contract}? The paper trade sells at the next minute's price.`)) await send(`Exit Alert: ${t.contract}`);
  }
  async function remove(t: ArjunTrade) {
    if (!confirm(`Remove ${t.contract} (${when(t.called_at)}) and its updates from this list?`)) return;
    try {
      setNote({ ok: true, lines: [(await removeArjunCall(source, t.id)).message] });
    } catch (e: any) {
      setNote({ ok: false, lines: [e.message] });
    }
    load();
  }

  const s = d?.summary;
  const th = "py-1.5 px-2 font-normal";
  const bin = (t: ArjunTrade) => (
    <button onClick={() => remove(t)} title="Remove this call" aria-label={`Remove ${t.contract}`} className="text-mutedText hover:text-bearish p-1">
      <Trash2 className="w-3.5 h-3.5" />
    </button>
  );
  const net = (t: ArjunTrade) =>
    t.net == null ? <span className="text-mutedText">—</span> : (
      <span className={`font-bold ${tone(t.net)}`} title={`Charges ${inr(t.charges ?? 0)} taken off`}>
        {inr(Math.round(t.net), true)} <span className="font-normal">({signed(t.net_pct ?? 0)})</span>
      </span>
    );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-bold text-white text-lg">
          {g.title} <span className="text-mutedText font-normal text-sm">· {g.app} calls on real prices, 1 lot each</span>
        </h2>
        <span className="text-[11px] font-mono text-mutedText">
          <span className="px-1.5 py-0.5 mr-2 rounded bg-warning/15 text-warning font-bold">PAPER ONLY</span>
          {failed ? <span className="text-bearish">NOT CONNECTED · prices below may be old</span> : d ? `Updated ${hhmm(d.as_of)}` : "Loading…"}
        </span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Tile label="Open P&L" value={s ? inr(Math.round(s.open_net), true) : "…"} cls={s && tone(s.open_net)}
              sub={s ? `${s.open_count} open · ${inr(Math.round(s.invested))} invested` : undefined} />
        <Tile label="Closed today" value={s ? inr(Math.round(s.today_net), true) : "…"} cls={s && tone(s.today_net)} sub="after charges" />
        <Tile label="All closed trades" value={s ? inr(Math.round(s.closed_net), true) : "…"} cls={s && tone(s.closed_net)}
              sub={s ? `${s.closed_count} trades, after charges` : undefined} />
        <Tile label="Win rate" value={s ? (s.win_rate == null ? "—" : `${s.win_rate}%`) : "…"}
              sub={s ? `${s.wins} of ${s.closed_count} made money` : undefined} />
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">Live trades</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono whitespace-nowrap">
            <thead className="text-mutedText text-[10px] uppercase">
              <tr>
                <th className={th}>Contract</th><th className={th}>Called</th>
                <th className={`${th} text-right`}>Call price</th><th className={`${th} text-right`}>Bought</th>
                <th className={`${th} text-right`}>Now</th><th className={`${th} text-right`}>Stop loss</th>
                <th className={`${th} text-right`}>Target</th><th className={`${th} text-right`}>P&L after charges</th>
                <th className={th}>{g.group} update</th><th className={th}></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.open ?? []).map((t) => (
                <tr key={t.id}>
                  <td className="py-2 px-2 text-white font-semibold">
                    {t.contract}
                    {t.qty && <span className="ml-1.5 text-mutedText font-normal">×{t.qty}</span>}
                    {t.reason && <div className="text-[10px] font-normal text-warning">{t.reason}</div>}
                  </td>
                  <td className="py-2 px-2 text-mutedText">{when(t.called_at)}</td>
                  <td className="py-2 px-2 text-right text-mutedText">{t.call_price}</td>
                  <td className="py-2 px-2 text-right">{t.buy_price ?? <span className="text-warning">{t.status === "WAITING" ? "waiting" : "—"}</span>}</td>
                  <td className="py-2 px-2 text-right text-white font-semibold" title={t.price_source === "live" ? "Live price" : t.price_at ? `Last 1-minute price, ${when(t.price_at)}` : ""}>
                    {t.price ?? "—"}
                    {t.price_source === "minute" && <div className="text-[10px] font-normal text-mutedText">{when(t.price_at)}</div>}
                  </td>
                  <td className="py-2 px-2 text-right text-bearish">
                    {t.stop_loss}
                    {t.exit_line != null && (
                      <div className="text-[10px] text-warning" title="Sells when a 5-minute candle closes below this average of the option's price. It moves with the price.">
                        auto exit &lt; {t.exit_line.toFixed(1)}
                      </div>
                    )}
                  </td>
                  <td className="py-2 px-2 text-right text-bullish">{t.target ?? <span className="text-mutedText">none</span>}</td>
                  <td className="py-2 px-2 text-right">{net(t)}</td>
                  <td className="py-2 px-2">
                    {slFor?.id === t.id ? (
                      <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); moveStop(t); }}>
                        <input autoFocus required inputMode="decimal" aria-label="New stop loss" placeholder="New SL" value={slFor.value}
                               onChange={(e) => setSlFor({ id: t.id, value: e.target.value })}
                               onKeyDown={(e) => e.key === "Escape" && setSlFor(null)} className={`${input} w-20 py-0.5`} />
                        <button disabled={busy} className={`${small} border-bullish/40 text-bullish hover:bg-bullish/10`}>SAVE</button>
                      </form>
                    ) : (
                      <div className="flex gap-1">
                        <button disabled={busy} onClick={() => setSlFor({ id: t.id, value: "" })} className={`${small} border-surfaceBorder text-lightText hover:bg-surfaceHover`}>MOVE SL</button>
                        <button disabled={busy} onClick={() => exitAlert(t)} className={`${small} border-bearish/40 text-bearish hover:bg-bearish/10`}>EXIT ALERT</button>
                      </div>
                    )}
                  </td>
                  <td className="py-2 px-1">{bin(t)}</td>
                </tr>
              ))}
              {d && d.open.length === 0 && (
                <tr><td colSpan={10} className="py-6 text-center text-mutedText">No live trades. Add the {g.group}&apos;s next call below.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h3 className="font-bold text-white">Add a call from {g.app}</h3>
          <div className="flex gap-1">
            {([["type", "Type it"], ["paste", "Paste messages"]] as const).map(([k, l]) => (
              <button key={k} onClick={() => setMode(k)}
                      className={`px-2.5 py-1 rounded text-xs border ${mode === k ? "bg-surfaceHover text-white border-bullish font-semibold" : "border-surfaceBorder text-mutedText hover:text-white"}`}>
                {l}
              </button>
            ))}
          </div>
        </div>
        <form onSubmit={mode === "type" ? addTyped : addPasted} className="flex flex-wrap items-end gap-2">
          {mode === "type" ? (
            <>
              {([["contract", "Contract", g.contract, "w-56"], ["price", "Call price", "6.5", "w-24"],
                 ["target", g.above ? "Target (optional)" : "Target 1", "10.5", "w-28"], ["stop", "Stop loss", "2.5", "w-24"]] as const).map(([k, l, ph, w]) => (
                <label key={k} className="text-[11px] text-mutedText">
                  {l}
                  <input required={k !== "target" || !g.above} value={f[k]} placeholder={ph} inputMode={k === "contract" ? "text" : "decimal"}
                         onChange={(e) => setF({ ...f, [k]: e.target.value })} className={`${input} ${w} block mt-1`} />
                </label>
              ))}
              {g.above && (
                <label className="text-[11px] text-mutedText">
                  Buy
                  <select value={above ? "above" : "at"} onChange={(e) => setAbove(e.target.value === "above")} className={`${input} block mt-1`}>
                    <option value="at">at once</option>
                    <option value="above">only above call price</option>
                  </select>
                </label>
              )}
            </>
          ) : (
            <label className="text-[11px] text-mutedText w-full">
              Calls, stop-loss updates and exit alerts. For several at once, put a time line above each one.
              <textarea required rows={6} value={text} placeholder={g.example} onChange={(e) => setText(e.target.value)} className={`${input} w-full block mt-1`} />
            </label>
          )}
          <label className="text-[11px] text-mutedText">
            Message time (empty = now)
            <input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} className={`${input} block mt-1`} />
          </label>
          <button disabled={busy} className={`${button} bg-bullish/10 text-bullish border-bullish/40 hover:bg-bullish hover:text-onAccent`}>
            {busy ? "Adding…" : "Add"}
          </button>
        </form>
        {source === "arjun" && (
          <p className="mt-3 text-xs text-mutedText">
            From your phone: send the message to your TradePilot bot, or type{" "}
            <span className="font-mono text-lightText">/arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5</span>
          </p>
        )}
        {note && (
          <div role="status" className={`mt-3 text-xs font-mono ${note.ok ? "text-bullish" : "text-warning"}`}>
            {note.lines.map((l, i) => <div key={i}>{l}</div>)}
          </div>
        )}
      </div>

      <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
        <h3 className="font-bold text-white mb-2">Finished trades <span className="text-mutedText font-normal text-sm">· newest first</span></h3>
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-left text-xs font-mono whitespace-nowrap">
            <thead className="text-mutedText text-[10px] uppercase sticky top-0 bg-surface">
              <tr>
                <th className={th}>Contract</th><th className={th}>Called</th><th className={`${th} text-right`}>Call price</th>
                <th className={`${th} text-right`}>Bought</th><th className={`${th} text-right`}>Sold</th><th className={th}>Sold at</th>
                <th className={th}>Why</th><th className={`${th} text-right`}>P&L after charges</th><th className={th}></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surfaceBorder/60">
              {(d?.closed ?? []).map((t) => (
                <tr key={t.id} className={t.status === "SKIPPED" ? "text-mutedText" : ""}>
                  <td className="py-1.5 px-2 text-white">{t.contract}{t.qty && <span className="ml-1.5 text-mutedText">×{t.qty}</span>}</td>
                  <td className="py-1.5 px-2 text-mutedText">{when(t.called_at)}</td>
                  <td className="py-1.5 px-2 text-right text-mutedText">{t.call_price}</td>
                  <td className="py-1.5 px-2 text-right">{t.buy_price ?? "—"}</td>
                  <td className="py-1.5 px-2 text-right">{t.price ?? "—"}</td>
                  <td className="py-1.5 px-2 text-mutedText">{when(t.sold_at)}</td>
                  <td className="py-1.5 px-2">{t.status === "SKIPPED" ? `Skipped: ${t.reason}` : t.reason}</td>
                  <td className="py-1.5 px-2 text-right">{net(t)}</td>
                  <td className="py-1.5 px-1">{bin(t)}</td>
                </tr>
              ))}
              {d && d.closed.length === 0 && (
                <tr><td colSpan={9} className="py-4 text-center text-mutedText">No finished trades yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <p className="text-[10px] text-mutedText">
        Buys 1 lot at the first price in the minute after the call, not at the advertised price.{" "}
        {d?.auto_exit
          ? "Holds while the option stays strong and sells when a 5-minute candle closes below its 9-candle average, at the stop loss, or one minute after an exit alert. Targets are shown but do not sell."
          : "Sells at the stop loss, at Target 1, or one minute after an exit alert."}{g.above && " An “above” call buys only if the price trades there the same day. Without an expiry, the nearest one is used."} Prices are Upstox&apos;s; without an Upstox login they are the last 1-minute prices. Never sent to a broker, even with Live Trading on.
      </p>
    </div>
  );
}
