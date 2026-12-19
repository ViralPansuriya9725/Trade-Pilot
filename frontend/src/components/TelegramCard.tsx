"use client";

import React, { useEffect, useState } from "react";
import { fetchTelegram, saveTelegramToken, sendTelegramTest, setTelegramAlert, setTelegramPanel, TelegramStatus, unpairTelegram } from "@/lib/api";

/** Telegram bot: pairing, which updates to send, a test message. Trades taken from Telegram are paper only. */
export default function TelegramCard() {
  const [d, setD] = useState<TelegramStatus | null>(null);
  const [note, setNote] = useState("");
  const [token, setToken] = useState("");
  const [saving, setSaving] = useState(false);
  const [showToken, setShowToken] = useState(false);

  const saveToken = async () => {
    setSaving(true);
    setNote("Checking the token with Telegram…");
    try {
      setD(await saveTelegramToken(token));
      setToken("");
      setShowToken(false);
      setNote("Token saved. The bot is on.");
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const load = () => fetchTelegram().then(setD).catch((e) => setNote(e.message));
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  const act = (p: Promise<unknown>, ok: string) => p.then(() => (setNote(ok), load())).catch((e) => setNote(e.message));
  const chip = "px-2 py-0.5 rounded border text-[11px] font-mono";

  return (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4 text-xs space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-bold text-sm text-white">Telegram bot</h3>
        <span className={`${chip} ${d?.paired ? "bg-bullish/10 text-bullish border-bullish/30" : "bg-warning/10 text-warning border-warning/30"}`}>
          {!d?.configured ? "not set up" : d.paired ? `paired${d.bot ? ` · @${d.bot}` : ""}` : "waiting to pair"}
        </span>
      </div>

      {d && !d.configured && (
        <ol className="list-decimal list-inside space-y-1 text-mutedText">
          <li>In Telegram, open <span className="text-white">@BotFather</span>, send <code>/newbot</code> and follow it.</li>
          <li>Paste the token it gives you below and press Save (never share it). It is kept in <code>.env</code> on this Mac.</li>
          <li>A pairing code then shows here: send it to your bot.</li>
        </ol>
      )}

      {d && (!d.configured || showToken || (d.error || "").startsWith("bot token not accepted")) && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (token.trim() && !saving) saveToken();
          }}
          className="flex flex-wrap items-center gap-2"
        >
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Bot token from @BotFather (123456789:AAH…)"
            className="flex-1 min-w-[260px] bg-background border border-surfaceBorder rounded px-2 py-1.5 font-mono text-white"
          />
          <button
            type="submit"
            disabled={!token.trim() || saving}
            className={`${chip} text-white border-surfaceBorder hover:bg-surfaceHover disabled:opacity-40`}
          >
            {saving ? "Checking…" : "Save token"}
          </button>
        </form>
      )}

      {d?.configured && !d.paired && (
        <div className="bg-background/60 border border-surfaceBorder rounded p-3">
          <div className="text-mutedText">Send this to {d.bot ? <span className="text-white">@{d.bot}</span> : "your bot"} from your own Telegram:</div>
          <div className="text-xl font-bold font-mono text-white mt-1">/pair {d.pair_code}</div>
          <div className="text-mutedText mt-1">Only that chat is answered afterwards. The code changes on each restart.</div>
        </div>
      )}

      {d?.configured && (
        <>
          {!!d.panels?.length && (
            <div>
              <div className="text-mutedText mb-1">
                Panels that message you (off: still trades, still in the 15:35 summary, no per-trade messages)
              </div>
              <div className="flex flex-wrap gap-1.5">
                {d.panels.map((p) => (
                  <button
                    key={p.key}
                    onClick={() => act(setTelegramPanel(p.key, !p.on), `${p.label}: ${p.on ? "off" : "on"}`)}
                    className={`${chip} ${p.on ? "bg-bullish/10 text-bullish border-bullish/30" : "text-mutedText border-surfaceBorder line-through"}`}
                  >
                    {p.on ? "✓" : "✕"} {p.label}
                  </button>
                ))}
              </div>
              <div className="text-mutedText mt-2 mb-1">Kinds of message</div>
            </div>
          )}
          <div className="flex flex-wrap gap-1.5">
            {d.alerts.map((a) => (
              <button
                key={a.key}
                onClick={() => act(setTelegramAlert(a.key, !a.on), `${a.label}: ${a.on ? "off" : "on"}`)}
                title={a.label}
                className={`${chip} ${a.on ? "bg-bullish/10 text-bullish border-bullish/30" : "text-mutedText border-surfaceBorder line-through"}`}
              >
                {a.on ? "✓" : "✕"} {a.label}
              </button>
            ))}
          </div>
          <div className="text-mutedText">
            Your own Telegram trades are always confirmed. In the chat: tap <span className="text-white">Paper trade</span> under a signal,
            or <code>/ce</code> / <code>/pe</code> (NIFTY ATM, 1 lot; <code>/ce 2</code>, <code>/pe goldm</code>, <code>/ce 25700 2</code>; asks to confirm), waiting orders <code>/ce 2 @150</code> (limit) and <code>/ce if nifty &gt; 25750</code> (trigger), <code>/positions</code>, <code>/exit 1</code>, <code>/sl 1 120</code>, <code>/pnl</code>, <code>/help</code>.
            Trades go into Manual Trading, labelled <span className="text-white">Telegram · …</span>, and are paper only (never sent to a broker).
          </div>
          {!!d.orders?.length && (
            <div>
              <div className="font-bold text-white mb-1">Waiting orders (paper)</div>
              {d.orders.map((o) => (
                <div key={o.no} className="font-mono text-mutedText">
                  #{o.no} {o.text} · until {new Date(o.expires).toLocaleString("en-IN", { weekday: "short", hour: "2-digit", minute: "2-digit" })}
                </div>
              ))}
            </div>
          )}
          {d.paired && (
            <div className="flex gap-2">
              <button onClick={() => act(sendTelegramTest(), "Test message sent")} className={`${chip} text-white border-surfaceBorder hover:bg-surfaceHover`}>
                Send test message
              </button>
              <button onClick={() => setShowToken((v) => !v)} className={`${chip} text-mutedText border-surfaceBorder hover:bg-surfaceHover`}>
                Change token
              </button>
              <button
                onClick={() => window.confirm("Unpair this Telegram chat? Updates and commands stop until you pair again.") && act(unpairTelegram(), "Unpaired")}
                className={`${chip} text-bearish border-bearish/40 hover:bg-bearish/10`}
              >
                Unpair
              </button>
            </div>
          )}
        </>
      )}

      {(note || d?.error) && <div className="text-mutedText">{note}{d?.error ? ` · last error: ${d.error}` : ""}</div>}
    </div>
  );
}
