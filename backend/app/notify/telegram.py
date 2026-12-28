"""
Telegram bot: TradePilot's important updates out, paper trades in.

Out (to the one paired chat): trades bought, exits (stop loss, trailing stop, target, cross, end of day, by
hand) with P&L, stop-loss moves (break-even, trailing started, changed by hand), strategy signals (with what
the panel did) and system warnings (Upstox not logged in, the Mac was asleep). Each kind can be switched off.

In (only from the paired chat):
  tap "Paper trade" under a signal      buys that side's ATM option, 1 or 2 lots
  /buy NIFTY 25650 CE 2                 your own trade: symbol, strike (or ATM), CE/PE, lots
      optional: sl 30  tgt 50  exp 2026-12-29
  an Arjun channel message, or /arjun   goes into the Arjun Options tab (see arjun_bot.py)
  /positions  /exit 2 [half]  /exitall  /sl 2 120  /target 2 200 (or off)  /pnl  /status  /alerts  /help
Every trade taken here goes into the Manual Trading account, labelled "Telegram · <signal>" or
"Telegram · my trade", and is PAPER ONLY: it is never sent to a broker, even with Live Trading on.

Setup: put TELEGRAM_BOT_TOKEN (from @BotFather) in .env, restart TradePilot, then send the bot
/pair <code> with the code shown on the dashboard's Telegram card. Only that chat is answered afterwards.
"""

import asyncio
import html
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pytz

from app.notify.arjun_bot import ArjunBot, is_forward, looks_like_call, sent_at
from app.paper_trading import events

logger = logging.getLogger("tradepilot")
# httpx logs each request URL at INFO, and Telegram URLs carry the bot token: keep those out of the log
logging.getLogger("httpx").setLevel(logging.WARNING)
IST = pytz.timezone("Asia/Kolkata")
API = "https://api.telegram.org/bot{token}/{method}"
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "telegram"
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"          # the project's .env (git-ignored)
TOKEN_RE = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


def write_env_token(token: str, env_file: Path = ENV_FILE) -> None:
    """Put TELEGRAM_BOT_TOKEN=<token> in .env: replace the line if there is one, else add it. Other lines kept."""
    lines = env_file.read_text().splitlines() if env_file.exists() else []
    lines = [ln for ln in lines if not re.match(r"\s*(export\s+)?TELEGRAM_BOT_TOKEN\s*=", ln)]
    lines.append(f"TELEGRAM_BOT_TOKEN={token}")
    tmp = env_file.with_name(env_file.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.chmod(0o600)
    tmp.replace(env_file)
ALERTS = {"trades": "trades bought", "exits": "exits with P&L", "stops": "stop-loss / target changed by hand",
          "auto_stops": "automatic stop moves (break-even, trailing start)", "signals": "strategy signals",
          "summary": "end-of-day summary (15:35)", "system": "warnings (no login, Mac asleep)"}
ALERT_DEFAULTS = {k: k != "auto_stops" for k in ALERTS}
# Which panels message you. Off: still traded, still in the 15:35 summary, just no per-trade messages.
PANELS = {  # key: (name as alerts show it, on by default, words /alerts accepts)
    "nifty_cross": ("NIFTY EMA/SMA Cross", True, ("nifty", "niftycross", "nifty_cross", "niftyxo")),
    "mcx_cross": ("MCX EMA Cross", True, ("mcx", "mcxcross", "mcx_cross", "mcxxo")),
    "usd": ("USD Index", True, ("usd", "usdindex", "usd_index")),
    "manual": ("Manual Trading", True, ("manual",)),
    "terminal": ("Paper Trading Terminal", False, ("terminal", "paper", "pdh")),
    "cap_test": ("Capital Test", False, ("capital", "captest", "cap_test", "test")),
    "reverse": ("Reverse Skips", False, ("reverse", "skips", "reverseskips", "skip")),
    "hv": ("High Volume BTST", False, ("hv", "btst", "highvolume")),
    "chandelier": ("MCX Chandelier", False, ("chandelier", "mcxce")),
    "range": ("MCX Range Break", False, ("range", "mcxrange", "rangebreak")),
    "nifty_break": ("NIFTY Break", False, ("break", "niftybreak", "nifty_break")),
}
SUMMARY_AT = "15:35"


def panel_of(name: str) -> Optional[str]:
    """The panel key for an account or strategy name (e.g. 'USD Index · Gold' -> usd)."""
    for key, (title, _, _) in PANELS.items():
        if name == title or name.startswith(title + " ·"):
            return key
    return None


def closed_on(ts) -> Optional[Any]:
    """The IST date of a closed_at time (None if missing or unreadable)."""
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else pytz.utc.localize(d)).astimezone(IST).date()


MAX_CHARS = 4000              # Telegram refuses messages over 4096 characters


def chunks(text: str, limit: int = MAX_CHARS) -> List[str]:
    """Split a long message at line breaks (each line keeps its own tags), so every part fits Telegram's limit."""
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:                   # one enormous line: cut it (rare)
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + 1 + len(line) > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def panel_key(word: str) -> Optional[str]:
    w = word.lower().replace("-", "").replace(" ", "")
    return next((k for k, (_, _, words) in PANELS.items() if w == k or w in words), None)
SIGNAL_TTL = 15 * 60          # a signal's Paper trade button works this long
MENU = [{"command": c, "description": d} for c, d in (
    ("ce", "Buy NIFTY ATM call, 1 lot (/ce 2, /ce goldm, /ce 25700 2)"),
    ("pe", "Buy NIFTY ATM put, 1 lot (/pe 2, /pe goldm, /pe 25600 2)"),
    ("arjun", "Arjun Options calls: list, or add one"),
    ("orders", "Waiting limit / trigger orders (/ce 2 @150, /ce if nifty > 25750)"),
    ("cancel", "Cancel a waiting order: /cancel 1 (or all)"),
    ("positions", "Your trades, numbered"), ("exit", "Exit a trade: /exit 1 (or /exit 1 half)"),
    ("sl", "Move a stop loss: /sl 1 120"), ("target", "Set a target: /target 1 200 (or off)"),
    ("pnl", "Today's P&L by panel"), ("open", "Open trades in every panel"),
    ("summary", "Today's summary per panel"), ("status", "Upstox login, market, alerts"), ("alerts", "Which kinds and panels message you: /alerts reverse on"), ("help", "All commands"))]
CONFIRM_TTL = 2 * 60          # a /ce or /pe Buy button works this long
MAX_QUICK_LOTS = 20           # /ce 2 is lots, /ce 25700 is a strike
ORDER_POLL = 5                # seconds between price checks of waiting orders
REASONS = {
    "STOP_LOSS": "stop loss hit", "TRAIL_STOP": "trailing stop hit", "TRAIL": "trailing stop hit",
    "TARGET": "target hit", "TARGET_1": "target 1 hit", "TARGET_2": "target 2 hit", "TARGET_3": "target 3 hit",
    "TARGET_PARTIAL": "part booked at the target", "HALF_BOOKED": "half booked at +10%",
    "CROSS": "opposite cross", "EOD_CLOSE": "end-of-day square-off", "EOD": "end-of-day square-off",
    "EXPIRY_CLOSE": "expiry-day exit", "EXPIRY": "expiry-day exit", "MANUAL_EXIT": "exited by hand",
    "MANUAL_PARTIAL": "half exited by hand", "MANUAL_CLOSE_ALL": "all closed by hand", "PANEL_CLOSED": "panel closed",
}
HELP = (
    "<b>[TradePilot]</b> 📖 <b>All commands</b> (paper trades only, never sent to a broker)\n\n"
    "<b>Copy a signal</b>\n"
    "Tap <b>📄 Paper trade</b> under a NIFTY / MCX signal: buys that side's ATM option, 1 or 2 lots\n\n"
    "<b>Quick buy</b> (shows the option, you tap ✅ Buy)\n"
    "/ce · NIFTY ATM call, 1 lot\n"
    "/pe · NIFTY ATM put, 1 lot\n"
    "/ce 2 · 2 lots\n"
    "/pe goldm · GOLDM ATM put (any NSE F&amp;O or MCX symbol)\n"
    "/ce 25700 2 · strike 25700, 2 lots (small number = lots, big = strike)\n"
    "/ce 2 sl 25 tgt 40 · your own stop loss / target %\n"
    "/call, /put · same as /ce, /pe\n"
    "/buy NIFTY 25650 CE 2 · long form (exp 2026-12-29 for an expiry)\n\n"
    "<b>Waiting orders</b> (day orders, cancelled at the close)\n"
    "/ce 2 @150 · limit: buys when the premium is ₹150 or lower\n"
    "/ce if nifty &gt; 25750 · trigger: ATM call when NIFTY goes above 25750\n"
    "/pe if nifty &lt; 25600 · trigger: ATM put when NIFTY goes below 25600\n"
    "/pe if &lt; 25600 @120 · trigger, then a ₹120 limit\n"
    "/ce goldm if &gt; 135000 · MCX: trigger on the future\n"
    "/orders · your waiting orders, numbered\n"
    "/cancel 1 · cancel order 1 (/cancel all)\n\n"
    "<b>Arjun Options calls</b> (or forward / paste the channel's message here)\n"
    "/arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5 · add a call (end with 12:45 if it was posted then)\n"
    "/arjun · open calls, numbered, and today's results\n"
    "/arjun sl 1 5 · move call 1's stop loss to 5\n"
    "/arjun exit 1 · the channel said exit (/arjun remove 1 for a typing mistake)\n\n"
    "<b>Your trades</b> (Manual Trading)\n"
    "/positions · open trades, numbered, with P&amp;L\n"
    "/exit 1 · exit trade 1 (/exit 1 half for half)\n"
    "/exitall · exit all your manual trades\n"
    "/sl 1 120 · move trade 1's stop loss to 120\n"
    "/target 1 200 · set trade 1's target (/target 1 off for none)\n\n"
    "<b>Check</b>\n"
    "/open · open trades in every panel\n"
    "/pnl · today's P&amp;L by panel\n"
    "/summary · the day summary now (sent by itself at 15:35)\n"
    "/status · Upstox login, market open, alerts\n\n"
    "<b>Alerts</b>\n"
    "/alerts · which panels and kinds message you\n"
    "/alerts reverse on · a panel on/off (nifty, mcx, usd, manual, terminal, reverse, hv, chandelier, range, break)\n"
    "/alerts signals off · a kind on/off (trades, exits, stops, auto_stops, signals, summary, system)\n\n"
    "/help · this list   /unpair · stop this chat"
)


def esc(v: Any) -> str:
    return html.escape(str(v), quote=False)


def money(v: Optional[float], usd: bool = False, sign: bool = False) -> str:
    if v is None:
        return "—"
    cur = "$" if usd else "₹"
    s = f"{abs(v):,.0f}" if sign and abs(v) >= 1000 else f"{abs(v):,.2f}"     # prices to the paisa, big P&L whole
    if sign:
        return f"{'+' if v >= 0 else '−'}{cur}{s}"
    return f"{'−' if v < 0 else ''}{cur}{s}"


def side_word(pos: dict) -> str:
    return "BUY" if pos.get("side") in ("LONG", "BUY") else "SELL"


def system_name(kind: str, d: dict) -> str:
    """Which TradePilot system an alert is from: the panel / strategy, e.g. NIFTY EMA/SMA Cross, MCX EMA Cross."""
    if kind == "system":
        return "TradePilot"
    if kind == "signal":
        return str(d.get("strategy") or "Signal")
    name = str(d.get("account") or "Paper account")
    strat = (d.get("pos") or {}).get("strategy")
    if name == "Paper Trading Terminal" and strat and strat != "MANUAL":
        name += f" · {strat}"                      # PDH/PDL breakout, HV_ORB … share one account
    return name


def fmt_event(kind: str, d: dict) -> Optional[str]:
    """The message for one event (None: nothing worth sending). The first line always names the system."""
    head = f"<b>[{esc(system_name(kind, d))}]</b>\n"
    if kind == "system":
        return f"{head}⚠️ {esc(d['text'])}"
    if kind == "signal":
        side = d.get("side")
        word = {"CE": "BUY CALL", "PE": "BUY PUT"}.get(side, side)
        at = d.get("at")
        at = at.astimezone(IST).strftime("%H:%M") if hasattr(at, "astimezone") else ""
        lines = [f"📶 <b>{esc(word)} signal</b>",
                 f"{esc(d.get('symbol'))} {d.get('price', 0):,.2f} at {at} · {esc(d.get('detail') or '')}".rstrip(" ·"),
                 f"Panel: {esc(d.get('action') or '—')}"]
        return head + "\n".join(lines)
    pos = d.get("pos") or {}
    usd = bool(pos.get("usd"))
    sym = esc(pos.get("symbol"))
    label = f"\n🏷 {esc(pos['label'])}" if pos.get("label") else ""
    if kind == "open":
        tgt = pos.get("target_1", pos.get("target"))
        tgt = None if tgt is None or tgt >= 1e11 else tgt
        qty = pos.get("contracts") or pos.get("quantity")
        return (f"{head}🟢 <b>{side_word(pos)}</b> {sym}\n"
                f"Qty {qty} @ {money(pos.get('entry_price'), usd)} · SL {money(pos.get('stop_loss'), usd)}"
                f" · Target {money(tgt, usd)}{label}")
    if kind == "exit":
        why = REASONS.get(d.get("reason"), str(d.get("reason") or "").replace("_", " ").lower())
        what = "🟡 <b>PART EXIT</b>" if d.get("partial") else ("✅" if (d.get("pnl") or 0) >= 0 else "🔴") + " <b>EXIT</b>"
        return (f"{head}{what} {sym} ({esc(why)})\n"
                f"Qty {d.get('qty')} @ {money(d.get('price'), usd)} · P&amp;L <b>{money(d.get('pnl'), usd, sign=True)}</b>{label}")
    if kind == "stop":
        return f"{head}🛡 SL {sym} → <b>{money(d.get('stop'), usd)}</b> ({esc(d.get('why'))}){label}"
    if kind == "target":
        return (f"{head}🎯 Target {sym} → <b>{money(d.get('target'), usd) if d.get('target') else 'none'}</b>"
                f" (changed by hand){label}")
    return None


CATEGORY = {"open": "trades", "exit": "exits", "stop": "stops", "target": "stops", "signal": "signals", "system": "system"}


def parse_buy(words: List[str]) -> dict:
    """/buy NIFTY 25650 CE 2 sl 30 tgt 50 exp 2026-12-29  ->  {symbol, strike|None, kind, lots, sl, tgt, expiry}"""
    if not words:
        raise ValueError("usage: /buy NIFTY 25650 CE 2 (or ATM instead of the strike)")
    out: Dict[str, Any] = {"symbol": words[0].upper(), "strike": None, "kind": None, "lots": 1,
                           "sl": None, "tgt": None, "expiry": None}
    rest, i, nums = words[1:], 0, []
    while i < len(rest):
        w = rest[i].lower()
        if w in ("sl", "stop") and i + 1 < len(rest):
            out["sl"] = float(rest[i + 1].rstrip("%")); i += 2; continue
        if w in ("tgt", "target") and i + 1 < len(rest):
            out["tgt"] = float(rest[i + 1].rstrip("%")); i += 2; continue
        if w in ("exp", "expiry") and i + 1 < len(rest):
            out["expiry"] = rest[i + 1]; i += 2; continue
        if w in ("ce", "call", "calls"):
            out["kind"] = "CE"
        elif w in ("pe", "put", "puts"):
            out["kind"] = "PE"
        elif w == "atm":
            out["strike"] = "ATM"
        elif w in ("lot", "lots"):
            pass
        elif re.fullmatch(r"\d+(\.\d+)?(lots?)?", w):
            nums.append((float(re.sub(r"lots?$", "", w)), out["kind"] is None, w.endswith(("lot", "lots"))))
        else:
            raise ValueError(f"don't understand '{rest[i]}'")
        i += 1
    if out["kind"] is None:
        raise ValueError("say CE or PE (call or put)")
    for v, before_kind, is_lots in nums:
        if is_lots or not before_kind or out["strike"] is not None:
            out["lots"] = int(v)
        else:
            out["strike"] = v
    if out["strike"] in (None, "ATM"):
        out["strike"] = None
    if out["lots"] < 1:
        raise ValueError("at least 1 lot")
    if out["sl"] is not None and not 0 < out["sl"] < 100:
        raise ValueError("sl is a % of the premium, between 0 and 100")
    return out


def parse_quick(kind: str, words: List[str]) -> dict:
    """/ce [symbol] [strike] [lots] [sl X] [tgt X] [exp D], any order. No symbol: NIFTY. Number <= 20: lots, else strike."""
    out: Dict[str, Any] = {"symbol": "NIFTY", "strike": None, "kind": kind, "lots": 1, "sl": None, "tgt": None,
                           "expiry": None, "limit": None, "trigger": None}
    text = " ".join(words)
    m = re.search(r"\bif\s+(?:([a-z][a-z0-9]*)\s*)?(>=|<=|>|<|above|below|crosses above|crosses below)\s*(\d+(?:\.\d+)?)",
                  text, re.I)
    if m:
        op = {"above": ">", "crosses above": ">", ">=": ">", "below": "<", "crosses below": "<", "<=": "<"}.get(
            m.group(2).lower(), m.group(2))
        out["trigger"] = {"symbol": m.group(1).upper() if m.group(1) else None, "op": op, "level": float(m.group(3))}
        text = text[:m.start()] + " " + text[m.end():]
    elif re.search(r"\bif\b", text, re.I):
        raise ValueError("trigger: say e.g. /ce if nifty > 25750 (or below: /pe if nifty < 25600)")
    text = re.sub(r"@\s*", " @", text)
    words = text.split()
    i, lots_set = 0, False
    while i < len(words):
        w = words[i].lower()
        if w.startswith("@") or w in ("limit", "lmt", "at"):
            v = w[1:] if w.startswith("@") and len(w) > 1 else (words[i + 1] if i + 1 < len(words) else "")
            try:
                out["limit"] = float(v.lstrip("₹"))
            except ValueError:
                raise ValueError("limit: say e.g. /ce 2 @150")
            if out["limit"] <= 0:
                raise ValueError("the limit must be above 0")
            i += 1 if w.startswith("@") and len(w) > 1 else 2
            continue
        if w in ("sl", "stop", "tgt", "target", "exp", "expiry"):
            if i + 1 >= len(words):
                raise ValueError(f"{w} needs a value, e.g. {w} 25")
            v = words[i + 1]
            if w in ("exp", "expiry"):
                out["expiry"] = v
            else:
                try:
                    out["sl" if w in ("sl", "stop") else "tgt"] = float(v.rstrip("%"))
                except ValueError:
                    raise ValueError(f"{w} must be a number, e.g. {w} 25")
            i += 2
            continue
        if w in ("atm", "lot", "lots"):
            pass
        elif re.fullmatch(r"\d+(\.\d+)?", w):
            v = float(w)
            if v <= MAX_QUICK_LOTS and v == int(v):
                if lots_set:
                    raise ValueError("two lot counts: say e.g. /ce 2 or /ce 25700 2")
                out["lots"], lots_set = int(v), True
            elif out["strike"] is None:
                out["strike"] = v
            else:
                raise ValueError("two strikes: say e.g. /ce 25700 2")
        elif re.fullmatch(r"[a-z][a-z0-9]*", w):
            out["symbol"] = w.upper()
        else:
            raise ValueError(f"don't understand '{words[i]}'")
        i += 1
    if out["lots"] < 1:
        raise ValueError("at least 1 lot")
    if out["sl"] is not None and not 0 < out["sl"] < 100:
        raise ValueError("sl is a % of the premium, between 0 and 100")
    t = out["trigger"]
    if t:
        if t["symbol"] is None or t["symbol"] in ("NIFTY50", "NIFTY 50"):
            t["symbol"] = out["symbol"] if t["symbol"] is None else "NIFTY"
        if t["symbol"] != out["symbol"]:
            raise ValueError(f"the trigger is on {t['symbol']} but the option is {out['symbol']}: "
                             f"they must match (e.g. /ce {t['symbol'].lower()} if > ...)")
        if out["strike"] is not None:
            raise ValueError("a trigger buys the ATM strike when it fires: leave the strike out")
    return out


def session_end(symbol: str, now: datetime) -> datetime:
    """When a day order lapses: the close of today's session, or of the next weekday's if today's is over."""
    from app.paper_trading.mcx import is_mcx
    if is_mcx(symbol):
        hm = (23, 55) if 4 <= now.month <= 10 else (23, 30)
    else:
        hm = (15, 30)
    end = now.astimezone(IST).replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    while end <= now or end.weekday() >= 5:
        end += timedelta(days=1)
    return end


def order_text(o: dict) -> str:
    """One line for a waiting order."""
    strike = f"{o['strike']:g}" if o.get("strike") else "ATM"
    what = f"{o['symbol']} {strike} {o['kind']} × {o['lots']} lot{'s' if o['lots'] > 1 else ''}"
    cond = []
    if o.get("trigger") and not o.get("triggered"):
        t = o["trigger"]
        cond.append(f"when {t['symbol']} {'&gt;' if t['op'] == '>' else '&lt;'} {t['level']:,.2f}")
    if o.get("limit"):
        cond.append(f"premium ≤ ₹{o['limit']:,.2f}")
    return f"{esc(what)} · {' then '.join(cond)}"


class TelegramBot:
    def __init__(self, data_dir: Optional[Path] = DATA_DIR):
        self.dir = data_dir
        self.state: Dict[str, Any] = {"chat_id": None, "offset": 0, "alerts": dict(ALERT_DEFAULTS),
                                      "panels": {k: v[1] for k, v in PANELS.items()},
                                      "sent": {}}                 # once-a-day messages: the day each was sent
        self.load()
        self.pair_code = f"{secrets.randbelow(10 ** 6):06d}"
        self.token = ""
        self.settings = None
        self.provider_getter = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.queue: Optional[asyncio.Queue] = None
        self.tasks: List[asyncio.Task] = []
        self.signals: Dict[str, dict] = {}
        self.pending: Dict[str, dict] = {}            # /ce, /pe waiting for the Buy tap
        self.orders: List[dict] = []                  # confirmed limit / trigger orders waiting to fill
        self._order_no = 0
        self.load_orders()
        self.bot_name: Optional[str] = None
        self.last_error: Optional[str] = None
        self.sent = 0
        self._logged_in: Optional[bool] = None
        self.arjun = ArjunBot()

    # ---- saved state (data/telegram/state.json, never committed)
    def load(self) -> None:
        if self.dir is None:
            return
        try:
            data = json.loads((self.dir / "state.json").read_text())
            self.state.update({k: data[k] for k in ("chat_id", "offset") if k in data})
            self.state["alerts"].update({k: bool(v) for k, v in (data.get("alerts") or {}).items() if k in ALERTS})
            self.state["panels"].update({k: bool(v) for k, v in (data.get("panels") or {}).items() if k in PANELS})
            self.state["sent"] = {k: str(v) for k, v in (data.get("sent") or {}).items()}
            if not data.get("quiet_v1"):            # first run with panel switches: start from the quiet defaults
                self.state["alerts"]["auto_stops"] = False
            self.state["quiet_v1"] = True
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        if self.dir is None:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "state.json.tmp"
            tmp.write_text(json.dumps(self.state))
            tmp.replace(self.dir / "state.json")
        except OSError:
            logger.exception("Telegram: could not save its state")

    def load_orders(self) -> None:
        if self.dir is None:
            return
        try:
            data = json.loads((self.dir / "orders.json").read_text())
            self.orders = [o for o in data.get("orders", []) if datetime.fromisoformat(o["expires"]) > datetime.now(IST)]
            self._order_no = int(data.get("no", 0))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save_orders(self) -> None:
        if self.dir is None:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "orders.json.tmp"
            tmp.write_text(json.dumps({"no": self._order_no, "orders": self.orders}))
            tmp.replace(self.dir / "orders.json")
        except OSError:
            logger.exception("Telegram: could not save waiting orders")

    @property
    def paired(self) -> bool:
        return self.state.get("chat_id") is not None

    def status(self) -> dict:
        return {"configured": bool(self.token), "running": bool(self.tasks), "paired": self.paired,
                "pair_code": None if self.paired else self.pair_code, "bot": self.bot_name,
                "alerts": [{"key": k, "label": v, "on": self.state["alerts"].get(k, ALERT_DEFAULTS[k])} for k, v in ALERTS.items()],
                "panels": [{"key": k, "label": v[0], "on": self.state["panels"].get(k, v[1])} for k, v in PANELS.items()],
                "sent": self.sent, "error": self.last_error,
                "orders": [{"no": o["no"], "text": html.unescape(order_text(o)), "expires": o["expires"]} for o in self.orders]}

    def set_alert(self, key: str, on: bool) -> None:
        if key not in ALERTS:
            raise ValueError(f"alert must be one of {', '.join(ALERTS)}")
        self.state["alerts"][key] = bool(on)
        self.save()

    def set_panel(self, key: str, on: bool) -> None:
        k = panel_key(key)
        if not k:
            raise ValueError(f"panel must be one of {', '.join(PANELS)}")
        self.state["panels"][k] = bool(on)
        self.save()

    def unpair(self) -> None:
        self.state["chat_id"] = None
        self.pair_code = f"{secrets.randbelow(10 ** 6):06d}"
        self.save()

    # ---- life
    async def set_token(self, token: str, env_file: Optional[Path] = None) -> None:
        """Token typed on the dashboard: check it with Telegram, save it in .env, (re)start the bot. Never logged."""
        token = (token or "").strip()
        if not TOKEN_RE.fullmatch(token):
            raise ValueError("That doesn't look like a bot token (it is like 123456789:AAH…, from @BotFather)")
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.post(API.format(token=token, method="getMe"))
                ok = r.json().get("ok")
        except Exception:
            raise ValueError("Could not reach Telegram to check the token: is the internet on?")
        if not ok:
            raise ValueError("Telegram did not accept this token: copy it again from @BotFather")
        write_env_token(token, env_file or ENV_FILE)
        if self.settings is not None:
            try:
                self.settings.TELEGRAM_BOT_TOKEN = token
            except Exception:
                pass
        self.stop()
        self.last_error = None
        self.start(self.settings, self.provider_getter, token=token)

    def start(self, settings, provider_getter, token: Optional[str] = None) -> None:
        self.settings, self.provider_getter = settings, provider_getter
        self.token = (token or getattr(settings, "TELEGRAM_BOT_TOKEN", "") or "").strip()
        if not self.token or not getattr(settings, "TELEGRAM_ENABLED", True):
            logger.info("Telegram bot: off (no TELEGRAM_BOT_TOKEN in .env)")
            return
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=500)
        events.subscribe(self.on_event)
        self.tasks = [asyncio.create_task(t()) for t in (self._sender, self._poller, self._watch, self._orders_loop)]
        logger.info("Telegram bot: on (%s)", "paired" if self.paired else f"not paired: send /pair {self.pair_code}")

    def stop(self) -> None:
        events.unsubscribe(self.on_event)
        for t in self.tasks:
            t.cancel()
        self.tasks = []

    # ---- out
    def send(self, text: str, buttons: Optional[list] = None, chat_id: Optional[int] = None) -> None:
        chat = chat_id or self.state.get("chat_id")
        if not chat or self.queue is None or self.loop is None:
            return
        parts = chunks(text)
        items = []
        for n, part in enumerate(parts, 1):
            item = {"chat_id": chat, "text": part, "parse_mode": "HTML", "disable_web_page_preview": True}
            if buttons and n == len(parts):
                item["reply_markup"] = {"inline_keyboard": buttons}
            items.append(item)

        def put():
            for item in items:
                try:
                    self.queue.put_nowait(item)
                except asyncio.QueueFull:
                    logger.warning("Telegram: message queue full, dropped one")
        try:
            if asyncio.get_running_loop() is self.loop:
                put()
                return
        except RuntimeError:
            pass
        self.loop.call_soon_threadsafe(put)

    def on_event(self, kind: str, d: dict) -> None:
        if not self.paired:
            return
        pos = d.get("pos") or {}
        mine = pos.get("source") == "telegram"        # your own Telegram trades: always confirmed
        if not mine and not self.wanted(kind, d):
            return
        text = fmt_event(kind, d)
        if not text:
            return
        buttons = None
        if kind == "signal" and d.get("underlying") and d.get("side") in ("CE", "PE"):
            sid = secrets.token_hex(4)
            self.signals = {k: v for k, v in self.signals.items() if time.monotonic() - v["t"] < SIGNAL_TTL}
            self.signals[sid] = {"t": time.monotonic(), "underlying": d["underlying"], "side": d["side"],
                                 "strategy": d["strategy"]}
            kind_word = "call" if d["side"] == "CE" else "put"
            buttons = [[{"text": f"📄 Paper trade ATM {kind_word}, 1 lot", "callback_data": f"sig:{sid}:1"},
                        {"text": "2 lots", "callback_data": f"sig:{sid}:2"}]]
        self.send(text, buttons)

    def wanted(self, kind: str, d: dict) -> bool:
        """Is this event worth a message, given the alert kinds and panels switched on?"""
        if kind == "system":
            return self.state["alerts"].get("system", True)
        cat = CATEGORY.get(kind, "system")
        if kind == "stop" and d.get("why") != "changed by hand":
            cat = "auto_stops"
        if not self.state["alerts"].get(cat, ALERT_DEFAULTS.get(cat, True)):
            return False
        panel = panel_of(str(d.get("strategy") if kind == "signal" else d.get("account") or ""))
        return panel is None or self.state["panels"].get(panel, PANELS[panel][1])

    async def _call(self, client: httpx.AsyncClient, method: str, **payload) -> dict:
        r = await client.post(API.format(token=self.token, method=method), json=payload)
        data = r.json()
        if not data.get("ok"):
            retry = (data.get("parameters") or {}).get("retry_after")
            raise RuntimeError(f"{method}: {data.get('description', r.status_code)}" + (f" (retry {retry}s)" if retry else ""))
        return data.get("result")

    async def _sender(self) -> None:
        async with httpx.AsyncClient(timeout=20) as client:
            while True:
                item = await self.queue.get()
                for attempt in range(3):
                    try:
                        await self._call(client, "sendMessage", **item)
                        self.sent += 1
                        self.last_error = None
                        break
                    except Exception as exc:
                        self.last_error = str(exc)[:200]
                        m = re.search(r"retry (\d+)s", str(exc))
                        await asyncio.sleep(int(m.group(1)) if m else 2 * (attempt + 1))
                await asyncio.sleep(0.05)

    async def _poller(self) -> None:
        async with httpx.AsyncClient(timeout=40) as client:
            try:
                me = await self._call(client, "getMe")
                self.bot_name = me.get("username")
                await self._call(client, "setMyCommands", commands=MENU)      # the "/" menu in Telegram
            except Exception as exc:
                self.last_error = f"bot token not accepted: {str(exc)[:150]}"
                logger.warning("Telegram: %s", self.last_error)
            while True:
                try:
                    updates = await self._call(client, "getUpdates", offset=self.state["offset"], timeout=25,
                                               allowed_updates=["message", "callback_query"])
                except Exception as exc:
                    self.last_error = str(exc)[:200]
                    await asyncio.sleep(5)
                    continue
                for u in updates or []:
                    self.state["offset"] = u["update_id"] + 1
                    try:
                        await self.handle(u, client)
                    except Exception:
                        logger.exception("Telegram: could not handle a message")
                if updates:
                    self.save()

    async def _watch(self) -> None:
        """Warn when Upstox is not logged in near the open, and say when it is."""
        while True:
            try:
                token = self.settings.get_upstox_token() if hasattr(self.settings, "get_upstox_token") else True
                self.tick(datetime.now(IST), bool(token))
            except Exception:
                logger.exception("Telegram: login watch failed")
            await asyncio.sleep(60)

    def once_today(self, what: str, day: str) -> bool:
        """True the first time today (and remembers it in state.json, so a restart doesn't send it again)."""
        if self.state["sent"].get(what) == day:
            return False
        self.state["sent"][what] = day
        self.save()
        return True

    def tick(self, now: datetime, token: bool) -> None:
        """Once a minute: login warning near the open, 'logged in' when it comes back, the 15:35 summary."""
        day = now.date().isoformat()
        if now.weekday() < 5 and "09:00" <= now.strftime("%H:%M") <= "15:15":
            if not token and self.once_today("login_warning", day):
                events.emit("system", text="Upstox is not logged in: no prices, so no panel can trade. "
                                           "Log in on the dashboard (CONNECT UPSTOX).")
            if token and self._logged_in is False:
                events.emit("system", text="Upstox logged in: prices are live, the panels trade again.")
        self._logged_in = token
        if (now.weekday() < 5 and now.strftime("%H:%M") >= SUMMARY_AT and self.paired
                and self.state["alerts"].get("summary", True) and self.once_today("summary", day)):
            self.send(self.summary(now))

    # ---- in
    async def handle(self, u: dict, client: Optional[httpx.AsyncClient] = None) -> None:
        cq = u.get("callback_query")
        if cq:
            chat = ((cq.get("message") or {}).get("chat") or {}).get("id")
            if client is not None:
                try:
                    await self._call(client, "answerCallbackQuery", callback_query_id=cq["id"])
                except Exception:
                    pass
            if chat != self.state.get("chat_id"):
                return
            await self.on_button(cq.get("data") or "", chat)
            return
        msg = u.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        text = (msg.get("text") or msg.get("caption") or "").strip()
        forward = is_forward(msg)
        if not chat or not (text or forward):
            return
        words = text.split() or [""]
        cmd = words[0].lower().split("@")[0].lstrip("/")
        if cmd == "pair" and not forward:
            if self.paired and chat != self.state["chat_id"]:
                return                                   # already someone else's: say nothing
            if len(words) > 1 and secrets.compare_digest(words[1], self.pair_code):
                self.state["chat_id"] = chat
                self.save()
                self.send("✅ Paired. TradePilot updates come here now.\n\n" + HELP, chat_id=chat)
            else:
                self.send("Wrong code. Use the code on the TradePilot dashboard's Telegram card: /pair 123456", chat_id=chat)
            return
        if chat != self.state.get("chat_id"):
            if not self.paired:
                self.send("This is a private TradePilot bot. Send /pair &lt;code&gt; with the code on the dashboard's "
                          "Telegram card.", chat_id=chat)
            return
        try:
            if forward and not text:
                reply = "❌ That message has no text to read. Type the call: /arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5"
            elif forward or looks_like_call(text):       # never run a forwarded message as a command
                reply = await self.arjun.add(text, sent_at(msg))
            elif cmd == "arjun":
                reply = await self.arjun.command(words[1:], sent_at(msg),
                                                 self.provider_getter() if self.provider_getter else None)
            else:
                reply = await self.command(cmd, words[1:])
        except ValueError as exc:
            reply = f"❌ {esc(exc)}"
        if reply:
            self.send(reply)

    async def on_button(self, data: str, chat: int) -> None:
        parts = data.split(":")
        if len(parts) == 2 and parts[0] in ("ok", "no"):
            order = self.pending.pop(parts[1], None)
            if parts[0] == "no":
                self.send("✖ Cancelled: nothing bought." if order else "Nothing to cancel.")
                return
            if not order or time.monotonic() - order["t"] > CONFIRM_TTL:
                self.send("⌛ That buy was not confirmed within 2 minutes: nothing bought. Send /ce or /pe again.")
                return
            if order.get("limit") or order.get("trigger"):
                self.place_order(order)
                return
            try:
                await self.buy(order["symbol"], order["strike"], order["kind"], order["lots"], "Telegram · my trade",
                               order["sl"], order["tgt"], order["expiry"])
            except ValueError as exc:
                self.send(f"❌ Paper trade not taken: {esc(exc)}")
            return
        if len(parts) != 3 or parts[0] != "sig":
            return
        sig = self.signals.get(parts[1])
        if not sig or time.monotonic() - sig["t"] > SIGNAL_TTL:
            self.send("⌛ That signal is older than 15 minutes: no trade. Use /buy for your own trade.")
            return
        self.signals.pop(parts[1], None)                 # one trade per tap
        try:
            await self.buy(sig["underlying"], None, sig["side"], int(parts[2]), label=f"Telegram · {sig['strategy']} signal")
        except ValueError as exc:
            self.send(f"❌ Paper trade not taken: {esc(exc)}")

    # ---- the commands
    def _manual(self):
        from app.api.v1.paper_trading import manual_engine
        return manual_engine

    def mine(self) -> List[dict]:
        e = self._manual()
        return sorted((p for p in e.positions.values() if p["status"] == "OPEN"), key=lambda p: str(p["opened_at"]))

    def pick(self, arg: str) -> dict:
        rows = self.mine()
        if not arg.isdigit() or not 1 <= int(arg) <= len(rows):
            raise ValueError(f"no trade {esc(arg)}: see /positions" if rows else "no open manual trades")
        return rows[int(arg) - 1]

    async def resolve(self, symbol: str, strike: Optional[float], kind: str, expiry: Optional[str] = None) -> dict:
        """The option a buy means: expiry (not today's unless asked), strike (ATM if none), its premium now, lot size."""
        from app.paper_trading import manual
        provider = self.provider_getter()
        board = await manual.option_board(provider, symbol, expiry, around=15)
        exp = board.get("expiry")
        today = datetime.now(IST).date().isoformat()
        if not expiry and exp == today and len(board.get("expiries") or []) > 1:
            exp = board["expiries"][1]                   # not an expiring-today option unless you ask
            board = await manual.option_board(provider, symbol, exp, around=15)
        strike = strike or board.get("atm")
        if not strike or not exp:
            raise ValueError(f"no option chain for {esc(symbol)} (is Upstox logged in? is the symbol right?)")
        row = next((x for x in board.get("strikes") or [] if abs(float(x["strike"]) - float(strike)) < 1e-6), None)
        ltp = ((row or {}).get(kind.lower()) or {}).get("ltp") or None
        return {"expiry": exp, "strike": float(strike), "ltp": ltp, "lot_size": board.get("lot_size") or 1,
                "spot": board.get("spot")}

    async def buy(self, symbol: str, strike: Optional[float], kind: str, lots: int, label: str,
                  sl: Optional[float] = None, tgt: Optional[float] = None, expiry: Optional[str] = None,
                  max_premium: Optional[float] = None) -> None:
        from app.paper_trading import manual
        s, provider = self.settings, self.provider_getter()
        r = await self.resolve(symbol, strike, kind, expiry)
        exp, strike = r["expiry"], r["strike"]
        tgt_pct = s.OPTION_TARGET_PCT if tgt is None else tgt
        await manual.buy_option(provider, self._manual(), symbol, exp, strike, kind, lots,
                                s.OPTION_SL_PCT if sl is None else sl, tgt_pct if tgt_pct and tgt_pct > 0 else None,
                                True, s, extra={"label": label, "source": "telegram", "paper_only": True},
                                max_premium=max_premium)
        # the "bought" message comes from the trade itself (open event)

    async def command(self, cmd: str, args: List[str]) -> Optional[str]:
        e = self._manual()
        if cmd in ("start", "help", "h"):
            return HELP
        if cmd in ("ce", "pe", "call", "put"):
            kind = "CE" if cmd in ("ce", "call") else "PE"
            q = parse_quick(kind, args)
            r = await self.resolve(q["symbol"], q["strike"], kind, q["expiry"])
            t = q["trigger"]
            if t and r.get("spot"):
                if (t["op"] == ">" and r["spot"] >= t["level"]) or (t["op"] == "<" and r["spot"] <= t["level"]):
                    raise ValueError(f"{t['symbol']} is already {'above' if t['op'] == '>' else 'below'} "
                                     f"{t['level']:,.2f} (now {r['spot']:,.2f}): use /{cmd} to buy now")
            q.update(strike=None if t else r["strike"], expiry=r["expiry"], t=time.monotonic())
            oid = secrets.token_hex(4)
            self.pending = {k: v for k, v in self.pending.items() if time.monotonic() - v["t"] < CONFIRM_TTL}
            self.pending[oid] = q
            qty = q["lots"] * r["lot_size"]
            s = self.settings
            sl = s.OPTION_SL_PCT if q["sl"] is None else q["sl"]
            tgt = s.OPTION_TARGET_PCT if q["tgt"] is None else q["tgt"]
            strike_txt = f"{r['strike']:g}"
            price = (f" @ ~{money(r['ltp'])} ≈ <b>{money(r['ltp'] * qty)}</b>" if r["ltp"] else " (no live price yet)")
            when = []
            if t:
                strike_txt = f"ATM (now {r['strike']:g})"
                when.append(f"⏳ waits until <b>{esc(t['symbol'])} {'&gt;' if t['op'] == '>' else '&lt;'} {t['level']:,.2f}</b>"
                            + (f" (now {r['spot']:,.2f})" if r.get("spot") else "") + ", then buys the ATM strike of that moment")
            if q["limit"]:
                lim = f"⏳ buys only at a premium of <b>₹{q['limit']:,.2f} or lower</b>"
                if r["ltp"] and not t:
                    lim += f" (now ₹{r['ltp']:,.2f}{': fills at once' if r['ltp'] <= q['limit'] else ''})"
                when.append(lim)
                if r["ltp"]:
                    price = f" · at most ≈ <b>{money(q['limit'] * qty)}</b>"
            if when:
                when.append("Day order: cancelled at the close if not filled.")
            text = (f"<b>[Manual Trading]</b>\n🛒 Buy <b>{esc(q['symbol'])} {strike_txt} {kind}</b> · expiry {esc(r['expiry'])}\n"
                    f"{q['lots']} lot{'s' if q['lots'] > 1 else ''} × {r['lot_size']} = {qty} qty{price}\n"
                    + "".join(f"{w}\n" for w in when) +
                    f"SL {sl:g}% · Target {f'{tgt:g}%' if tgt and tgt > 0 else 'none'} · trailing stop on · paper only\n"
                    + ("Tap ✅ Place order within 2 minutes." if when else
                       "Tap ✅ Buy within 2 minutes (bought at the live price then)."))
            self.send(text, [[{"text": "✅ Place order" if when else "✅ Buy", "callback_data": f"ok:{oid}"},
                              {"text": "✖ Cancel", "callback_data": f"no:{oid}"}]])
            return None
        if cmd == "summary":
            return self.summary(datetime.now(IST))
        if cmd == "orders":
            if not self.orders:
                return "No waiting orders. /ce 2 @150 places a limit, /ce if nifty &gt; 25750 a trigger."
            return "<b>Waiting orders</b>\n" + "\n".join(f"{n}. {order_text(o)}" for n, o in enumerate(self.orders, 1)) \
                + "\n\n/cancel 1 · /cancel all"
        if cmd == "cancel":
            if not args:
                raise ValueError("usage: /cancel 1 (see /orders) or /cancel all")
            if args[0].lower() == "all":
                n, self.orders = len(self.orders), []
                self.save_orders()
                return f"✖ Cancelled {n} waiting order{'s' if n != 1 else ''}." if n else "No waiting orders."
            if not args[0].isdigit() or not 1 <= int(args[0]) <= len(self.orders):
                raise ValueError(f"no order {esc(args[0])}: see /orders" if self.orders else "no waiting orders")
            o = self.orders.pop(int(args[0]) - 1)
            self.save_orders()
            return f"✖ Cancelled: {order_text(o)}"
        if cmd == "buy":
            b = parse_buy(args)
            await self.buy(b["symbol"], b["strike"], b["kind"], b["lots"], "Telegram · my trade", b["sl"], b["tgt"], b["expiry"])
            return None
        if cmd in ("positions", "pos", "p"):
            rows = self.mine()
            if not rows:
                return "No open manual trades. /open shows every panel."
            out = ["<b>Your trades</b> (Manual Trading account)"]
            for n, p in enumerate(rows, 1):
                pct = (p["current_price"] / p["entry_price"] - 1) * 100 if p["entry_price"] else 0
                tgt = p.get("target_1")
                out.append(f"{n}. {esc(p['symbol'])} · {p['quantity']} @ {p['entry_price']:.2f} → {p['current_price']:.2f}"
                           f" · <b>{money(p['unrealized_pnl'], sign=True)}</b> ({pct:+.1f}%)"
                           f" · SL {p['stop_loss']:.2f}" + (f" · Tgt {tgt:.2f}" if tgt and tgt < 1e11 else "")
                           + (f"\n   🏷 {esc(p['label'])}" if p.get("label") else ""))
            return "\n".join(out)
        if cmd == "exit":
            if not args:
                raise ValueError("usage: /exit 2 (or /exit 2 half)")
            p = self.pick(args[0])
            ok, msg = e.manual_exit(p["id"], "HALF" if len(args) > 1 and args[1].lower() == "half" else "ALL")
            return None if ok else f"❌ {esc(msg)}"
        if cmd == "exitall":
            n = e.close_positions_where(lambda p: True, "MANUAL_EXIT")
            return None if n else "No open manual trades."
        if cmd in ("sl", "stop", "target", "tgt"):
            if len(args) < 2:
                raise ValueError(f"usage: /{cmd} 2 120")
            p = self.pick(args[0])
            if cmd in ("sl", "stop"):
                ok, msg = e.set_exit_levels(p["id"], stop_loss=float(args[1]))
            elif args[1].lower() in ("off", "none", "0"):
                ok, msg = e.set_exit_levels(p["id"], no_target=True)
            else:
                ok, msg = e.set_exit_levels(p["id"], target=float(args[1]))
            return None if ok else f"❌ {esc(msg)}"
        if cmd == "open":
            out = []
            for name, eng in self.engines():
                rows = [p for p in eng.positions.values() if p["status"] == "OPEN"]
                for p in rows:
                    out.append(f"{esc(name)}: {esc(p['symbol'])} · <b>{money(p['unrealized_pnl'], sign=True)}</b>")
            for name, m in self.usd():
                for p in m.positions:
                    pnl = m._pnl(p, m.price) if m.price else 0.0
                    out.append(f"{esc(name)}: {side_word(p)} {esc(p['symbol'])} · <b>{money(pnl, usd=True, sign=True)}</b>")
            return "<b>Open trades</b>\n" + "\n".join(out) if out else "No open trades in any panel."
        if cmd == "pnl":
            out, total = ["<b>Today's P&amp;L</b>"], 0.0
            for name, eng in self.engines():
                t = eng.today_pnl()
                if t["today_pnl"] or t["today_closed_count"] or any(p["status"] == "OPEN" for p in eng.positions.values()):
                    total += t["today_pnl"]
                    out.append(f"{esc(name)}: <b>{money(t['today_pnl'], sign=True)}</b> "
                               f"({t['today_closed_count']} closed, {t['today_wins']} won)")
            out.append(f"Total (₹ panels): <b>{money(total, sign=True)}</b>")
            return "\n".join(out)
        if cmd == "status":
            logged = bool(self.settings.get_upstox_token()) if hasattr(self.settings, "get_upstox_token") else None
            from app.paper_trading.manual import market_open
            on = [k for k, v in self.state["alerts"].items() if v]
            return (f"Upstox: {'logged in ✅' if logged else 'NOT logged in ❌'}\n"
                    f"NSE market: {'open' if market_open(datetime.now(IST)) else 'closed'}\n"
                    f"Your open manual trades: {len(self.mine())}\n"
                    f"Alerts on: {', '.join(on) or 'none'}")
        if cmd == "alerts":
            if len(args) >= 2:
                on = args[-1].lower() in ("on", "yes", "1")
                what = " ".join(args[:-1]).lower()
                if what in ALERTS:
                    self.set_alert(what, on)
                elif panel_key(what):
                    self.set_panel(what, on)
                else:
                    raise ValueError(f"no alert or panel '{esc(what)}': see /alerts")
            kinds = "\n".join(f"{'✅' if self.state['alerts'].get(k, ALERT_DEFAULTS[k]) else '⛔'} {k} · {esc(v)}"
                              for k, v in ALERTS.items())
            panels = "\n".join(f"{'✅' if self.state['panels'].get(k, v[1]) else '⛔'} {v[2][0]} · {v[0]}"
                               for k, v in PANELS.items())
            return (f"<b>Alert kinds</b>\n{kinds}\n\n<b>Panels</b> (off: no per-trade messages, still in the "
                    f"{SUMMARY_AT} summary)\n{panels}\n\n/alerts reverse on · /alerts signals off · /summary")
        if cmd == "unpair":
            self.send("Unpaired: no more updates here. Pair again with the code on the dashboard.")
            self.unpair()
            return None
        return f"Don't know /{esc(cmd)}. /help lists the commands."

    # ---- waiting orders (limit on the premium, trigger on the underlying)
    def place_order(self, q: dict, now: Optional[datetime] = None) -> dict:
        now = now or datetime.now(IST)
        self._order_no += 1
        o = {k: q[k] for k in ("symbol", "kind", "lots", "sl", "tgt", "expiry", "limit", "trigger", "strike")}
        o.update(no=self._order_no, triggered=False, placed=now.isoformat(),
                 expires=session_end(q["symbol"], now).isoformat())
        self.orders.append(o)
        self.save_orders()
        self.send(f"<b>[Manual Trading]</b>\n⏳ Order placed: {order_text(o)}\n"
                  f"Good until {datetime.fromisoformat(o['expires']).strftime('%a %H:%M')} · /orders · /cancel")
        return o

    async def check_orders(self, now: Optional[datetime] = None) -> None:
        """One pass over the waiting orders: lapse, trigger, fill."""
        from app.paper_trading import manual, mcx
        now = now or datetime.now(IST)
        changed = False
        for o in list(self.orders):
            if datetime.fromisoformat(o["expires"]) <= now:
                self.orders.remove(o)
                changed = True
                self.send(f"<b>[Manual Trading]</b>\n⌛ Order not filled by the close, cancelled: {order_text(o)}")
        boards: Dict[tuple, dict] = {}
        for o in list(self.orders):
            if not (mcx.market_open(now) if mcx.is_mcx(o["symbol"]) else manual.market_open(now)):
                continue
            key = (o["symbol"], o["expiry"])
            try:
                if key not in boards:
                    boards[key] = await manual.option_board(self.provider_getter(), o["symbol"], o["expiry"], around=15)
            except Exception as exc:
                logger.warning("Telegram order %s: no prices (%s)", o["no"], exc)
                continue
            b = boards[key]
            t = o.get("trigger")
            if t and not o["triggered"]:
                spot = b.get("spot")
                if not spot or not ((t["op"] == ">" and spot > t["level"]) or (t["op"] == "<" and spot < t["level"])):
                    continue
                o.update(triggered=True, strike=b.get("atm"), trigger_spot=spot)
                changed = True
                if o.get("limit"):
                    self.send(f"<b>[Manual Trading]</b>\n🔔 {esc(t['symbol'])} at {spot:,.2f}: trigger hit. "
                              f"Now waiting for the premium: {order_text(o)}")
            if o.get("limit"):
                row = next((x for x in b.get("strikes") or [] if abs(float(x["strike"]) - float(o["strike"])) < 1e-6), None)
                ltp = ((row or {}).get(o["kind"].lower()) or {}).get("ltp")
                if not ltp or ltp > o["limit"]:
                    continue
            try:
                await self.buy(o["symbol"], o["strike"], o["kind"], o["lots"], "Telegram · my order",
                               o["sl"], o["tgt"], o["expiry"], max_premium=o.get("limit"))
            except mcx.AboveLimit:
                continue                                   # moved back above the limit: keep waiting
            except ValueError as exc:
                self.orders.remove(o)
                changed = True
                self.send(f"<b>[Manual Trading]</b>\n❌ Order {o['no']} could not fill, cancelled: {esc(exc)}")
                continue
            self.orders.remove(o)
            changed = True
            self.send(f"<b>[Manual Trading]</b>\n✅ Order filled: {order_text(o)}")
        if changed:
            self.save_orders()

    async def _orders_loop(self) -> None:
        while True:
            if self.orders:
                try:
                    await self.check_orders()
                except Exception:
                    logger.exception("Telegram: waiting-order check failed")
            await asyncio.sleep(ORDER_POLL)

    def summary(self, now: datetime) -> str:
        """Today's result per panel, one message: muted panels included, so nothing is hidden."""
        day = now.astimezone(IST).date()
        out, total, n_all, w_all, opens = [f"<b>[TradePilot]</b>\n📊 <b>Day summary {day.strftime('%a %d %b')}</b>"], 0.0, 0, 0, 0
        for name, eng in self.engines():
            t = eng.today_pnl(today=day)
            n_open = sum(1 for p in eng.positions.values() if p["status"] == "OPEN")
            if not (t["today_pnl"] or t["today_closed_count"] or n_open):
                continue
            total += t["today_pnl"]
            n_all += t["today_closed_count"]
            w_all += t["today_wins"]
            opens += n_open
            out.append(f"{esc(name)}: <b>{money(t['today_pnl'], sign=True)}</b> · {t['today_closed_count']} closed, "
                       f"{t['today_wins']} won" + (f", {n_open} open" if n_open else ""))
        usd_total = 0.0
        for name, m in self.usd():
            closed = [h for h in m.history if closed_on(h.get("closed_at")) == day]
            pnl = sum(h.get("pnl") or 0 for h in closed) + sum(m._pnl(p, m.price) for p in m.positions if m.price)
            if not closed and not m.positions:
                continue
            usd_total += pnl
            out.append(f"{esc(name)}: <b>{money(pnl, usd=True, sign=True)}</b> · {len(closed)} closed, "
                       f"{sum(1 for h in closed if (h.get('pnl') or 0) > 0)} won" + (f", {len(m.positions)} open" if m.positions else ""))
        if len(out) == 1:
            out.append("No trades today.")
        else:
            out.append(f"\n<b>Total ₹ {money(total, sign=True)}</b> · {n_all} closed, {w_all} won, {opens} open"
                       + (f" · USD {money(usd_total, usd=True, sign=True)}" if usd_total else ""))
            out.append("P&amp;L includes open trades at the current price. MCX and USD keep trading after this.")
        return "\n".join(out)

    @staticmethod
    def engines():
        from app.api.v1 import paper_trading as api
        return [(e.name, e) for e in (api.paper_engine, api.nifty_xo_engine, api.nifty_bk_engine, api.mcx_xo_engine,
                                      api.mcx_ce_engine, api.mcx_rb_engine, api.hv_engine, api.skip_rev_engine,
                                      api.manual_engine, *(v.engine for v in api.cap_test.versions))]

    @staticmethod
    def usd():
        from app.strategies.usd_index import MARKETS
        return [(f"USD Index · {m.inst.name}", m) for m in MARKETS.values()]


telegram_bot = TelegramBot()
