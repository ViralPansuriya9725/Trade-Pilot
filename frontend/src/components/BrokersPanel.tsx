"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, ExternalLink, XCircle } from "lucide-react";
import LiveTradingPanel from "@/components/LiveTradingPanel";
import {
  BrokerInfo,
  BrokersStatus,
  brokerFormLogin,
  brokerLoginUrl,
  brokerLogout,
  fetchBrokers,
  removeBroker,
  renameBroker,
  saveBrokerApp,
  setPriceSource,
  testBrokerQuotes,
  UPSTOX_LOGIN_URL,
} from "@/lib/api";

const SOURCE_LABEL: Record<string, string> = {
  auto: "Auto (Upstox, else another connected broker)",
  upstox: "Upstox",
  zerodha: "Zerodha",
  fyers: "Fyers",
  dhan: "Dhan",
  angel: "Angel One",
  upstox2: "Upstox (2nd account)",
  zerodha2: "Zerodha (2nd account)",
};

const SETUP_HELP: Record<string, string> = {
  upstox2:
    "Log in to account.upstox.com with your 2nd Upstox client ID, go to Apps and create a new API app (each app belongs to one account). Set its Redirect URL to the one shown below, then paste that app's API key and secret here.",
  zerodha2:
    "For your 2nd Zerodha client ID: create a separate Kite Connect app at developers.kite.trade (each app logs in one account). Set its Redirect URL to the one shown below, then paste that app's API key and secret here.",
  zerodha: "Create an app at developers.kite.trade (Kite Connect, paid plan for live data). Set its Redirect URL to the one shown below.",
  fyers: "Create an app at myapi.fyers.in (free). Set its Redirect URL to the one shown below.",
  dhan: "In web.dhan.co → My Profile → DhanHQ Trading APIs, generate an access token. Enter your client ID here, then paste the token each time it expires.",
  angel: "Create a SmartAPI app at smartapi.angelone.in (free) and enable TOTP for your account. Each day you log in with your MPIN and the 6-digit TOTP code; neither is stored.",
};

function until(iso: string | null) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** Broker name with a pencil to give it your own name (empty = back to the default). */
function EditableName({ id, name, defaultName, onDone, notify }: { id: string; name: string; defaultName?: string; onDone: () => void; notify: (m: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState(name);
  const save = async (v: string) => {
    try {
      const r = await renameBroker(id, v);
      notify(`Renamed to ${r.name}`);
      setEditing(false);
      onDone();
    } catch (e: any) {
      notify(e.message);
    }
  };
  if (!editing)
    return (
      <span className="inline-flex items-center gap-1.5">
        {name}
        <button
          onClick={() => (setVal(name), setEditing(true))}
          title="Give this broker your own name"
          className="px-1.5 py-0.5 rounded border border-surfaceBorder text-mutedText hover:text-white hover:border-bullish/50 text-[10px] font-normal"
        >
          ✎ Rename
        </button>
        {defaultName && name !== defaultName && <span className="text-[10px] text-mutedText font-normal">({defaultName})</span>}
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1">
      <input
        autoFocus
        value={val}
        maxLength={40}
        onChange={(e) => setVal(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") save(val);
          if (e.key === "Escape") setEditing(false);
        }}
        className="bg-background border border-surfaceBorder rounded px-2 py-0.5 text-xs text-white w-44"
      />
      <button onClick={() => save(val)} className="px-1.5 py-0.5 rounded bg-bullish/15 text-bullish border border-bullish/40 text-[10px] font-bold">
        Save
      </button>
      {defaultName && (
        <button onClick={() => save("")} className="px-1.5 py-0.5 rounded border border-surfaceBorder text-mutedText text-[10px]" title={`Back to ${defaultName}`}>
          Reset
        </button>
      )}
      <button onClick={() => setEditing(false)} className="text-mutedText text-[10px]">
        Cancel
      </button>
    </span>
  );
}

function BrokerCard({ b, onChange, notify }: { b: BrokerInfo; onChange: () => void; notify: (m: string) => void }) {
  const [fields, setFields] = useState<Record<string, string>>({});
  const [token, setToken] = useState("");
  const [mpin, setMpin] = useState("");
  const [totp, setTotp] = useState("");
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState<{ symbol: string; ltp: number; change_pct: number }[] | null>(null);
  const [showSetup, setShowSetup] = useState(!b.configured);

  const act = async (fn: () => Promise<any>, ok?: (r: any) => string) => {
    setBusy(true);
    try {
      const r = await fn();
      if (ok) notify(ok(r));
      onChange();
    } catch (e: any) {
      notify(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`bg-surface border rounded-lg p-4 text-xs ${b.connected ? "border-bullish/50" : "border-surfaceBorder"}`}>
      <div className="flex items-center justify-between gap-2">
        <h4 className="font-bold text-sm text-white flex items-center gap-2">
          {b.connected ? <CheckCircle2 className="w-4 h-4 text-bullish" /> : <XCircle className="w-4 h-4 text-mutedText" />}
          <EditableName id={b.id} name={b.name} defaultName={b.default_name} onDone={onChange} notify={notify} />
        </h4>
        <span className={`font-mono text-[11px] ${b.connected ? "text-bullish" : "text-mutedText"}`}>
          {b.connected ? `Connected${b.user_name ? ` · ${b.user_name}` : ""} · until ${until(b.expires_at)}` : b.configured ? "Not logged in" : "Not set up"}
        </span>
      </div>
      {b.last_error && <div className="mt-1 text-bearish font-mono text-[11px]">Last error: {b.last_error}</div>}

      {/* one-time app setup */}
      <div className="mt-3">
        <button onClick={() => setShowSetup(!showSetup)} className="text-mutedText hover:text-white underline-offset-2 hover:underline">
          {showSetup ? "Hide API setup" : b.configured ? "Change API details" : "Set up API details"}
        </button>
        {showSetup && (
          <div className="mt-2 space-y-2 border-l-2 border-surfaceBorder pl-3">
            <p className="text-mutedText">
              {SETUP_HELP[b.id]}{" "}
              <a href={b.docs_url} target="_blank" rel="noopener noreferrer" className="text-bullish hover:underline inline-flex items-center gap-0.5">
                Open <ExternalLink className="w-3 h-3" />
              </a>
            </p>
            {b.redirect_uri && (
              <div className="font-mono text-[11px]">
                Redirect URL: <span className="text-white select-all bg-background px-1.5 py-0.5 rounded">{b.redirect_uri}</span>
              </div>
            )}
            {b.app_fields.map((f) => (
              <label key={f.key} className="flex items-center gap-2">
                <span className="w-40 text-mutedText">{f.label}</span>
                <input
                  type={f.secret ? "password" : "text"}
                  autoComplete="off"
                  value={fields[f.key] ?? ""}
                  placeholder={f.has_value ? "saved · type to replace" : ""}
                  onChange={(e) => setFields({ ...fields, [f.key]: e.target.value })}
                  className="flex-1 bg-background border border-surfaceBorder rounded px-2 py-1 font-mono text-lightText focus:outline-none focus:border-bullish/50"
                />
              </label>
            ))}
            <div className="flex gap-2">
              <button
                disabled={busy || Object.values(fields).every((v) => !v.trim())}
                onClick={() =>
                  act(
                    () => saveBrokerApp(b.id, fields),
                    () => {
                      setFields({});
                      setShowSetup(false);
                      return `${b.name}: API details saved`;
                    }
                  )
                }
                className="px-3 py-1 rounded bg-bullish/15 text-bullish border border-bullish/40 hover:bg-bullish hover:text-black disabled:opacity-40"
              >
                Save
              </button>
              {b.configured && (
                <button
                  disabled={busy}
                  onClick={() => confirm(`Remove ${b.name}'s API details and login?`) && act(() => removeBroker(b.id), () => `${b.name} removed`)}
                  className="px-3 py-1 rounded border border-surfaceBorder text-mutedText hover:text-bearish"
                >
                  Remove
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {/* daily login */}
      {b.configured && !b.connected && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {b.login_kind === "oauth" && (
            <a href={brokerLoginUrl(b.id)} className="px-3 py-1.5 rounded bg-bullish text-black font-bold hover:opacity-90">
              Log in with {(b.default_name || b.name).split(" ")[0]}
            </a>
          )}
          {b.login_kind === "token" && (
            <>
              <input
                type="password"
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste access token from web.dhan.co"
                className="flex-1 min-w-[240px] bg-background border border-surfaceBorder rounded px-2 py-1 font-mono text-lightText"
              />
              <button
                disabled={busy || !token.trim()}
                onClick={() => act(() => brokerFormLogin(b.id, { access_token: token }), (r) => (setToken(""), r.message))}
                className="px-3 py-1.5 rounded bg-bullish text-black font-bold disabled:opacity-40"
              >
                Connect
              </button>
            </>
          )}
          {b.login_kind === "credentials" && (
            <>
              <input type="password" inputMode="numeric" autoComplete="off" value={mpin} onChange={(e) => setMpin(e.target.value)} placeholder="MPIN" className="w-24 bg-background border border-surfaceBorder rounded px-2 py-1 font-mono text-lightText" />
              <input type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={totp} onChange={(e) => setTotp(e.target.value)} placeholder="TOTP (6 digits)" className="w-32 bg-background border border-surfaceBorder rounded px-2 py-1 font-mono text-lightText" />
              <button
                disabled={busy || !mpin || totp.length < 6}
                onClick={() =>
                  act(
                    () => brokerFormLogin(b.id, { mpin, totp }),
                    (r) => {
                      setMpin("");
                      setTotp("");
                      return r.message;
                    }
                  )
                }
                className="px-3 py-1.5 rounded bg-bullish text-black font-bold disabled:opacity-40"
              >
                Log in
              </button>
              <span className="text-mutedText">MPIN and TOTP go straight to Angel One and are not saved.</span>
            </>
          )}
        </div>
      )}

      {b.connected && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            disabled={busy}
            onClick={() => act(() => testBrokerQuotes(b.id), (r) => (setTest(r.quotes), `${b.name}: live prices OK`))}
            className="px-3 py-1 rounded border border-surfaceBorder bg-surfaceHover text-lightText hover:text-white"
          >
            Test live prices
          </button>
          <button disabled={busy} onClick={() => act(() => brokerLogout(b.id), () => `${b.name} logged out`)} className="px-3 py-1 rounded border border-surfaceBorder text-mutedText hover:text-bearish">
            Log out
          </button>
          {test && (
            <div className="w-full flex flex-wrap gap-2 font-mono mt-1">
              {test.map((q) => (
                <span key={q.symbol} className="px-2 py-0.5 rounded bg-background border border-surfaceBorder">
                  {q.symbol} ₹{q.ltp.toLocaleString("en-IN")}{" "}
                  <span className={q.change_pct >= 0 ? "text-bullish" : "text-bearish"}>
                    {q.change_pct >= 0 ? "+" : ""}
                    {q.change_pct.toFixed(2)}%
                  </span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function BrokersPanel() {
  const [data, setData] = useState<BrokersStatus | null>(null);
  const [msg, setMsg] = useState("");

  const load = () => fetchBrokers().then(setData).catch((e) => setMsg(e.message));
  useEffect(() => {
    load();
    // back from a broker's login page: ?broker=zerodha&result=connected
    const p = new URLSearchParams(window.location.search);
    if (p.get("broker")) {
      setMsg(p.get("result") === "connected" ? `${p.get("broker")} connected${p.get("user") ? ` as ${p.get("user")}` : ""}` : `Login failed: ${p.get("reason") || "unknown error"}`);
      window.history.replaceState({}, "", window.location.pathname);
    }
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);

  const notify = (m: string) => {
    setMsg(m);
    setTimeout(() => setMsg(""), 8000);
  };

  return (
    <div className="space-y-4">
      <LiveTradingPanel />
      <div className="bg-surface border border-surfaceBorder rounded-lg p-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-bold text-sm text-white">Brokers</h3>
            <p className="text-mutedText font-mono mt-0.5">
              Connect your broker accounts for live prices. Real orders go only through Live Trading above (Zerodha, Upstox or Upstox 2nd account), and only while it is ON.
            </p>
          </div>
          <label className="flex items-center gap-2 font-mono">
            <span className="text-mutedText">Live prices from</span>
            <select
              value={data?.price_source ?? "auto"}
              onChange={(e) => setPriceSource(e.target.value).then(load).catch((err) => notify(err.message))}
              className="bg-background border border-surfaceBorder rounded px-2 py-1 text-white"
            >
              {(data?.sources ?? ["auto"]).map((s) => (
                <option key={s} value={s}>
                  {s === "auto" ? SOURCE_LABEL.auto : s === "upstox" ? data?.upstox.name ?? "Upstox" : data?.brokers.find((b) => b.id === s)?.name ?? SOURCE_LABEL[s] ?? s}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="mt-2 font-mono text-mutedText">
          Using now:{" "}
          <span className="text-bullish font-bold">
            {data?.active_source === "upstox" || !data?.active_source
              ? data?.upstox.name ?? "Upstox"
              : data?.brokers.find((b) => b.id === data.active_source)?.name ?? data.active_source}
          </span>
          {" · "}charts, option chains and option prices always come from Upstox.
        </div>
        {msg && <div className="mt-2 text-warning font-mono">{msg}</div>}
      </div>

      {data && (
        <div className={`bg-surface border rounded-lg p-4 text-xs ${data.upstox.connected ? "border-bullish/50" : "border-surfaceBorder"}`}>
          <div className="flex items-center justify-between gap-2">
            <h4 className="font-bold text-sm text-white flex items-center gap-2">
              {data.upstox.connected ? <CheckCircle2 className="w-4 h-4 text-bullish" /> : <XCircle className="w-4 h-4 text-mutedText" />}
              <EditableName id="upstox" name={data.upstox.name} defaultName={data.upstox.default_name} onDone={load} notify={notify} />
              <span className="text-mutedText font-normal">· main data (prices, charts, options)</span>
            </h4>
            <span className={`font-mono text-[11px] ${data.upstox.connected ? "text-bullish" : "text-mutedText"}`}>
              {data.upstox.connected
                ? `Connected${data.upstox.user_name ? ` · ${data.upstox.user_name}` : ""} · live feed ${data.upstox.feed_connected ? "on" : "off"} · until ${until(data.upstox.expires_at)}`
                : "Not logged in"}
            </span>
          </div>
          {!data.upstox.connected && (
            <a href={UPSTOX_LOGIN_URL} className="inline-block mt-3 px-3 py-1.5 rounded bg-bullish text-black font-bold">
              Connect Upstox
            </a>
          )}
        </div>
      )}

      <div className="grid md:grid-cols-2 gap-4">
        {(data?.brokers ?? []).map((b) => (
          <BrokerCard key={b.id} b={b} onChange={load} notify={notify} />
        ))}
      </div>
    </div>
  );
}
