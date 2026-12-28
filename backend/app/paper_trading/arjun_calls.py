"""
Arjun Options (PAPER ONLY): the calls of the Telegram channel "Arjun - Options by Liquide", followed on real prices.

You add the channel's messages on the dashboard (paste them, or type a call). Only the messages are saved; every look
replays them on Upstox's public 1-minute option prices, so the result is right even if TradePilot was off meanwhile:
  buy          first price in the minute after the call (not the advertised price), 1 lot
  stop loss    at the stop, or worse if the price jumps past it
  target       at Target 1
  exit alert   first price in the minute after the alert
If one minute touches both the stop and the target, the stop is assumed. There is no order code here and no trading
engine: nothing in this file can reach a broker, even with Live Trading on.
"""

import asyncio
import gzip
import hashlib
import json
import logging
import re
import threading
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
import pytz

from app.paper_trading.engine import PaperTradingEngine

logger = logging.getLogger("tradepilot")
IST = pytz.timezone("Asia/Kolkata")
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "arjun_calls"
MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/{}.json.gz"
BSE_INDEXES = ("SENSEX", "BANKEX")            # the options followed on BSE; everything else is NSE
CANDLE_URL = "https://api.upstox.com/v3/historical-candle/"
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
INDEX = {"NIFTY50": "NIFTY", "NIFTYBANK": "BANKNIFTY"}
CONTRACT = r"([A-Z0-9&\-]+)\s+(\d{1,2})(?:ST|ND|RD|TH)?\s*(" + "|".join(MONTHS) + r")\s+(\d+(?:\.\d+)?)\s*(CE|PE)\b"
NUM = r"[^\d\n]{0,6}(\d[\d,]*(?:\.\d+)?)"
CLOSE = time(15, 30)
TODAY_SECONDS, RETRY_SECONDS, EMPTY_SECONDS, SNAPSHOT_SECONDS = 15, 30, 1800, 3
DATE_FORMATS = [f"{d} {t}" for d in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y",
                                     "%d/%m/%y", "%d-%m-%Y") for t in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M:%S %p")]


def parse_time(text: str) -> datetime:
    """'2026-12-24 12:45', '24 Dec 2026 at 10:22:33 AM', '24.12.2026 10:22' ... (day first), to the minute, IST."""
    t = re.sub(r"\s+", " ", text.replace(" at ", " ").replace(",", " ")).strip()
    for f in DATE_FORMATS:
        try:
            return IST.localize(datetime.strptime(t, f).replace(second=0))
        except ValueError:
            pass
    raise ValueError(f"could not read the time '{text.strip()}' (use e.g. 2026-12-24 12:45)")


def split_messages(text: str, at: Optional[datetime]) -> List[Tuple[datetime, str]]:
    """Messages with their times. A time line is '@ 2026-12-24 12:45' or Telegram's own 'Name, [24 Dec 2026 at 10:22]:'."""
    out: List[Tuple[datetime, List[str]]] = []
    for line in text.replace("\u202f", " ").replace("\u00a0", " ").splitlines():
        m = re.match(r"^\s*@\s*(\d.*)$", line) or re.match(r"^[^\[\n]*\[(\d[^\]]*\d{1,2}:\d{2}[^\]]*)\]:?\s*$", line)
        if m:
            out.append((parse_time(m[1]), []))
        elif out:
            out[-1][1].append(line)
        elif line.strip():
            out.append((at or datetime.now(IST).replace(second=0, microsecond=0), [line]))
    return [(w, "\n".join(ls).strip()) for w, ls in out if "".join(ls).strip()]


def _number(pattern: str, text: str) -> Optional[float]:
    m = re.search(pattern + NUM, text)
    return float(m[1].replace(",", "")) if m else None


def read_message(when: datetime, text: str) -> Optional[dict]:
    """One channel message as a call, a stop-loss update or an exit alert. None: anything else (watchlist, news)."""
    t = re.sub(r"NIFTY 50\b", "NIFTY50", text.upper())
    t = re.sub(r"NIFTY BANK\b", "NIFTYBANK", t)
    if len(re.findall(r"\bBUY\s+" + CONTRACT + r"|UPDATE ON\s+" + CONTRACT + r"|EXIT ALERT:?\s*" + CONTRACT, t)) > 1:
        raise ValueError("several messages under one time: put a line like '@ 2026-12-24 12:45' above each one")
    buy = re.search(r"\bBUY\s+" + CONTRACT, t)
    upd = re.search(r"UPDATE ON\s+" + CONTRACT, t)
    out = re.search(r"EXIT ALERT:?\s*" + CONTRACT, t)
    m = buy or upd or out
    if not m:
        return None
    e: Dict[str, Any] = {"when": when, "key": (INDEX.get(m[1], m[1]), int(m[2]), m[3], float(m[4]), m[5])}
    name = label(e["key"])
    if buy:
        rest = t[buy.end():]
        e.update(kind="buy", price=_number(r"\s+(?:AT|ABOVE)\b", rest), above=bool(re.match(r"\s+ABOVE\b", rest)),
                 up_to="UP TO THIS PRICE" in t, target=_number(r"TARGET(?: 1)?\s*:", t),
                 stop=_number(r"STOP\s?LOSS\s*:", t))
        open_ended = not e["target"] and "NO TARGET" in t
        if not (e["price"] and e["stop"] and (e["target"] or open_ended)):
            raise ValueError(f"{name}: price, target or stop loss missing (add the full message)")
        if not e["stop"] < e["price"] < (e["target"] or float("inf")):
            raise ValueError(f"{name}: the stop loss must be below the price and the target above it")
    elif upd:
        e.update(kind="stop", stop=_number(r"STOP\s?LOSS TO\b", t))
        if not e["stop"]:
            return None
    else:
        e["kind"] = "exit"
    return e


def label(key: tuple) -> str:
    sym, d, mon, strike, side = key
    return f"{sym} {d} {mon} {strike:g} {side}"


def charges(buy: float, sell: float, qty: int) -> float:
    return sum(PaperTradingEngine.calculate_charges(None, s, p, qty, is_option=True)["total_charges"]
               for s, p in (("BUY", buy), ("SELL", sell)))


class Prices:
    """Option contracts and 1-minute candles from Upstox's public pages (no login). Finished days stay on disk."""

    def __init__(self, folder: Optional[Path]):
        self.folder = folder
        self.master: List[dict] = []
        self.master_at = 0.0
        self.mem: Dict[tuple, tuple] = {}           # (id, day) -> (rows or the error, keep until)

    @staticmethod
    def get(url: str) -> bytes:
        r = httpx.get(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}, timeout=40)
        r.raise_for_status()
        return r.content

    def _file(self, name: str) -> Optional[Path]:
        return self.folder / name if self.folder else None

    def contract(self, key: tuple, when: datetime) -> Optional[dict]:
        """Upstox id, lot size and expiry. Saved, because a contract leaves the public list after its expiry."""
        sym, d, mon, strike, side = key
        name, f = f"{when.year}|{label(key)}", self._file("contracts.json")
        saved = json.loads(f.read_text()) if f and f.exists() else {}
        if name in saved:
            return saved[name]
        for x in self.options():
            if x["instrument_type"] != side or x["strike_price"] != strike or x["underlying_symbol"] != sym:
                continue
            exp = datetime.fromtimestamp(x["expiry"] / 1000, IST).date()
            if (exp.day, exp.month) == (d, MONTHS.index(mon) + 1) and 0 <= (exp - when.date()).days < 200:
                saved[name] = {"id": x["instrument_key"], "lot": int(x["lot_size"]), "expiry": exp.isoformat()}
                if f:
                    write(f, saved)
                return saved[name]
        return None

    def options(self) -> List[dict]:
        if not self.master or clock.time() - self.master_at > 6 * 3600:
            nse, bse = (json.loads(gzip.decompress(self.get(MASTER_URL.format(e)))) for e in ("NSE", "BSE"))
            self.master = [x for x in nse + bse if x.get("instrument_type") in ("CE", "PE") and (
                x.get("segment") == "NSE_FO" or x.get("segment") == "BSE_FO" and x["underlying_symbol"] in BSE_INDEXES)]
            self.master_at = clock.time()
        return self.master

    def expiries(self, sym: str, strike: float, side: str, when: datetime) -> List[Tuple[date, str]]:
        """(expiry, Upstox id) of the contracts still ahead on the call's day, nearest first."""
        rows = [(datetime.fromtimestamp(x["expiry"] / 1000, IST).date(), x["instrument_key"]) for x in self.options()
                if x["underlying_symbol"] == sym and x["strike_price"] == strike and x["instrument_type"] == side]
        return sorted(r for r in rows if 0 <= (r[0] - when.date()).days <= 65)

    def price_near(self, cid: str, when: datetime, now: datetime) -> Optional[float]:
        """The option's last price up to 15 minutes before the call, else its first within 15 minutes after."""
        rows = [r for r in self.candles(cid, when.date(), now) if abs(r[0] - when) <= timedelta(minutes=15)]
        before = [r[4] for r in rows if r[0] <= when]
        return before[-1] if before else rows[0][1] if rows else None

    def candles(self, cid: str, day: date, now: datetime) -> List[list]:
        """[time, open, high, low, close] of one day, oldest first."""
        hit = self.mem.get((cid, day))
        if hit and clock.time() < hit[1]:
            if isinstance(hit[0], Exception):
                raise hit[0]
            return hit[0]
        f, today = self._file(f"{cid.replace('|', '_')}_{day}.json"), day == now.date()
        try:
            if f and f.exists():
                raw = json.loads(f.read_text())
            else:
                k = quote(cid, safe="")
                url = f"{CANDLE_URL}intraday/{k}/minutes/1" if today else f"{CANDLE_URL}{k}/minutes/1/{day}/{day}"
                raw = sorted(c[:5] for c in json.loads(self.get(url))["data"]["candles"] if c[0][:10] == day.isoformat())
                if f and raw and not today:
                    write(f, raw)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            self.mem[(cid, day)] = (exc, clock.time() + RETRY_SECONDS)
            raise
        rows = [[datetime.fromisoformat(c[0])] + c[1:] for c in raw]
        keep = TODAY_SECONDS if today else EMPTY_SECONDS if not rows else 86400
        self.mem[(cid, day)] = (rows, clock.time() + keep)
        return rows


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(path)


class ExitLine:
    """Hold while strong: sell once a 5-minute candle closes below the 9-candle average (EMA) of the option's own price.

    Chosen on 81 real calls of Nov-Dec 2026 (1 lot, after charges): about break-even, against -47,000 with the
    channel's own exits and -35,000 holding to 15:15 with a 15% stop. Three trades made most of it: not proof of profit."""

    LENGTH, WARM_UP = 9, 15

    def __init__(self):
        self.ema: Optional[float] = None
        self.count = 0
        self.candle: Optional[list] = None           # [5-minute slot, last price, held during it]

    def feed(self, ts: datetime, close: float, held: bool) -> bool:
        """Add one minute. True: the 5-minute candle that just ended was held and closed below the average."""
        if ts.time() >= CLOSE:
            return False
        slot, broke = (ts.date(), ts.hour, ts.minute // 5), False
        if self.candle and self.candle[0] != slot:
            last = self.candle[1]
            self.count += 1
            self.ema = last if self.ema is None else self.ema + (last - self.ema) * 2 / (self.LENGTH + 1)
            broke = self.candle[2] and self.count >= self.WARM_UP and last < self.ema
            self.candle = None
        self.candle = [slot, close, held or bool(self.candle and self.candle[2])]
        return broke

    @property
    def level(self) -> Optional[float]:
        return round(self.ema, 2) if self.ema is not None and self.count >= self.WARM_UP else None


def day_before(prices, cid: str, day: date, now: datetime) -> List[list]:
    """The previous trading day's candles, so the average is ready from the open."""
    for back in range(1, 6):
        d = day - timedelta(days=back)
        rows = prices.candles(cid, d, now) if d.weekday() < 5 else []
        if rows:
            return rows
    return []


def replay(call: dict, updates: List[dict], c: Optional[dict], prices, now: datetime, auto_exit: bool = False) -> dict:
    """What 1 lot bought on this call did. status: WAITING, OPEN, CLOSED or SKIPPED. auto_exit: the exit line decides
    when to sell instead of the target; the stop loss and exit alerts still count."""
    t: Dict[str, Any] = {"contract": label(call["key"]), "called_at": call["when"].isoformat(), "call_price": call["price"],
                         "stop_loss": call["stop"], "target": call["target"], "status": "WAITING", "reason": ""}
    if not c:
        return dict(t, status="SKIPPED", reason="contract not found")
    t.update(qty=c["lot"], expiry=c["expiry"], instrument_key=c["id"])
    expiry = date.fromisoformat(c["expiry"])
    over = now >= IST.localize(datetime.combine(expiry, CLOSE))
    target = t["target"] or float("inf")                             # some groups give no target
    todo, last, day, first = list(updates), None, call["when"].date(), None
    start = call["when"] + timedelta(minutes=1)
    line = ExitLine() if auto_exit else None
    if line and day <= now.date():
        for r in day_before(prices, c["id"], day, now):
            line.feed(r[0], r[4], False)
    while day <= min(expiry, now.date()):
        for ts, o, h, l, cl in (prices.candles(c["id"], day, now) if day.weekday() < 5 else []):
            if ts < start:
                if line:
                    line.feed(ts, cl, False)
                continue
            minute_close, had = cl, "buy_price" in t
            first = first or ts.date()
            leave = False
            while todo and todo[0]["when"] < ts:                    # an update acts from the next minute
                u = todo.pop(0)
                if u["kind"] == "stop":
                    t["stop_loss"] = u["stop"]
                else:
                    leave = True
            if "buy_price" not in t:
                if leave:
                    return dict(t, status="SKIPPED", reason="exit alert came before a price")
                px = o
                if call.get("above"):                               # buys only once the price trades there, that day
                    if ts.date() > first:
                        return dict(t, status="SKIPPED", reason=f"never traded at {call['price']:g} that day")
                    if h < call["price"]:
                        if line:
                            line.feed(ts, cl, False)
                        continue
                    px = max(o, call["price"])
                    if o <= t["stop_loss"]:                         # that low came before the purchase
                        l = cl
                    o = px
                if call.get("up_to"):                               # a buy range: never dearer than its top, that day
                    if ts.date() > first:
                        return dict(t, status="SKIPPED", reason=f"never came down to {call['price']:g} that day")
                    if l > call["price"]:
                        if line:
                            line.feed(ts, cl, False)
                        continue
                    if o > call["price"]:
                        h = cl                                      # that high came before the purchase
                    o = px = min(o, call["price"])
                if not 0.5 <= px / call["price"] <= 2:              # not the option the call meant
                    return dict(t, status="SKIPPED", reason=f"real price {px:g} is far from the call's {call['price']:g}: "
                                                            f"check the time, strike and expiry")
                if px <= t["stop_loss"] or px >= target:
                    return dict(t, status="SKIPPED", reason=f"price {px:g} was already past the stop or target")
                t.update(buy_price=px, bought_at=ts.isoformat(), status="OPEN")
            weak = line.feed(ts, minute_close, True) if line else False
            px = why = None
            if leave:
                px, why = o, "Exit alert"
            elif weak and had:
                px, why = o, "Turned weak"
            elif l <= t["stop_loss"]:
                px, why = min(o, t["stop_loss"]), "Stop loss"
            elif h >= target and not line:
                px, why = max(o, target), "Target"
            if px is not None:
                return priced(dict(t, status="CLOSED", reason=why, sold_at=ts.isoformat()), px)
            last = (ts, cl)
            if line:
                t["exit_line"] = line.level
        day += timedelta(days=1)
    for u in todo:                                                  # sent after the last price so far
        if u["kind"] == "stop":
            t["stop_loss"] = u["stop"]
        elif "buy_price" in t:
            t["reason"] = "Exit alert received: sells at the next price"
    if first and "buy_price" not in t:                              # an "above" or range call that has not triggered
        down = "came down to" if call.get("up_to") else "traded at"
        if over or now.date() > first:
            return dict(t, status="SKIPPED", reason=f"never {down} {call['price']:g} that day")
        return dict(t, reason=f"Buys when the price {'comes down to' if call.get('up_to') else 'reaches'} {call['price']:g}")
    if not last:
        return dict(t, status="SKIPPED", reason="no price before expiry") if over else t
    if over:
        return priced(dict(t, status="CLOSED", reason="Expired", sold_at=last[0].isoformat()), last[1])
    return priced(dict(t, price_at=last[0].isoformat(), price_source="minute"), last[1])


def priced(t: dict, price: float) -> dict:
    buy, qty = t["buy_price"], t["qty"]
    pnl, cost = (price - buy) * qty, charges(buy, price, qty)
    return dict(t, price=price, invested=round(buy * qty, 2), pnl=round(pnl, 2), charges=round(cost, 2),
                net=round(pnl - cost, 2), net_pct=round((pnl - cost) / (buy * qty) * 100, 2))


class ArjunCalls:
    name = "Arjun Options"
    auto_exit = False           # True: the exit line sells (see ExitLine), not the target

    def __init__(self, folder: Optional[Path] = DATA_DIR):
        self.prices = Prices(folder)
        self.path = folder / "messages.json" if folder else None
        self.messages: List[dict] = []
        self._lock = threading.Lock()               # messages are changed and read from worker threads
        self._busy: Optional[asyncio.Lock] = None
        self._snap: Tuple[float, Optional[dict]] = (0.0, None)
        if self.path and self.path.exists():
            self.messages = json.loads(self.path.read_text())

    def _save(self) -> None:
        self._snap = (0.0, None)
        if self.path:
            write(self.path, self.messages)

    def events(self) -> List[dict]:
        out = []
        for m in self.messages:
            e = read_message(datetime.fromisoformat(m["at"]), m["text"])
            out.append(dict(e, id=m["id"]))
        return sorted(out, key=lambda e: e["when"])

    def prepare(self, when: datetime, body: str, calls: List[dict]) -> Tuple[datetime, str]:
        """For groups that write differently: turn one message into this channel's wording. `calls`: the ones before it."""
        return when, body

    def add(self, text: str, at: Optional[datetime] = None, now: Optional[datetime] = None) -> dict:
        """Save the messages in `text`. Nothing is dropped quietly: what could not be used comes back in `problems`."""
        now = now or datetime.now(IST)
        with self._lock:
            added, same, ignored, problems, new = 0, 0, 0, [], []
            for when, body in split_messages(text, at):
                try:
                    when, body = self.prepare(when, body, self.events() + [e for e, _ in new])
                    if when > now + timedelta(minutes=1):
                        raise ValueError(f"{when:%d %b %H:%M} is in the future")
                    e = read_message(when, body)
                    if e is None:
                        ignored += 1
                        continue
                    if e["kind"] == "buy" and not self.prices.contract(e["key"], when):
                        raise ValueError(f"{label(e['key'])}: no such option at Upstox (check strike and expiry, "
                                         f"or it has already expired)")
                    new.append((e, body))
                except httpx.HTTPError:
                    raise ValueError("Upstox's contract list could not be loaded, so nothing was added. Try again.")
                except ValueError as exc:
                    problems.append(str(exc))
            have = {m["id"] for m in self.messages}
            calls = [e for e in self.events() if e["kind"] == "buy"]
            for e, body in sorted(new, key=lambda x: (x[0]["when"], x[0]["kind"] != "buy")):
                mark = f"{e['when'].isoformat()}|{e['kind']}|{label(e['key'])}|{e.get('stop')}"
                mid = hashlib.sha1(mark.encode()).hexdigest()[:12]
                if mid in have:
                    same += 1
                    continue
                if e["kind"] == "buy":
                    calls.append(e)
                elif not any(c["key"] == e["key"] and c["when"] <= e["when"] for c in calls):
                    problems.append(f"{label(e['key'])}: there is no earlier call for this update")
                    continue
                have.add(mid)
                self.messages.append({"id": mid, "at": e["when"].isoformat(), "text": body})
                added += 1
            if added:
                self._save()
        return {"added": added, "already_there": same, "ignored": ignored, "problems": problems}

    def groups(self) -> List[Tuple[dict, List[dict]]]:
        """Each call with the updates that belong to it (up to the next call for the same contract)."""
        ev = self.events()
        buys, out = [e for e in ev if e["kind"] == "buy"], []
        for i, b in enumerate(buys):
            again = next((x["when"] for x in buys[i + 1:] if x["key"] == b["key"]), None)
            out.append((b, [e for e in ev if e["kind"] != "buy" and e["key"] == b["key"] and e["when"] >= b["when"]
                            and (again is None or e["when"] < again)]))
        return out

    def remove(self, call_id: str) -> str:
        with self._lock:
            for b, ups in self.groups():
                if b["id"] == call_id:
                    gone = {b["id"], *(u["id"] for u in ups)}
                    self.messages = [m for m in self.messages if m["id"] not in gone]
                    self._save()
                    return label(b["key"])
        raise ValueError("that call is not in the list any more")

    def rows(self, now: datetime) -> List[dict]:
        out = []
        with self._lock:
            groups = self.groups()
        for b, ups in groups:
            try:
                r = replay(b, ups, self.prices.contract(b["key"], b["when"]), self.prices, now, self.auto_exit)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                logger.warning("%s: no prices for %s: %s", self.name, label(b["key"]), type(exc).__name__)
                r = {"contract": label(b["key"]), "called_at": b["when"].isoformat(), "call_price": b["price"],
                     "stop_loss": b["stop"], "target": b["target"], "status": "NO_PRICE",
                     "reason": "Upstox prices unavailable, trying again"}
            out.append(dict(r, id=b["id"]))
        return sorted(out, key=lambda r: r["called_at"], reverse=True)

    async def snapshot(self, provider=None, now: Optional[datetime] = None) -> dict:
        from app.paper_trading.manual import market_open
        self._busy = self._busy or asyncio.Lock()
        async with self._busy:
            if now is None and self._snap[1] and clock.time() - self._snap[0] < SNAPSHOT_SECONDS:
                return self._snap[1]
            stamp, now = clock.time(), now or datetime.now(IST)
            before = self.messages
            count = len(before)
            rows = await asyncio.to_thread(self.rows, now)
            auth = getattr(provider, "auth", None)
            if auth and auth.get_token() and market_open(now):      # logged in: the premium of this second
                rows = list(await asyncio.gather(*(self._live(provider, r, now) if r["status"] == "OPEN" else _same(r)
                                                   for r in rows)))
            today = now.date().isoformat()
            closed = [r for r in rows if r["status"] == "CLOSED"]
            opened = [r for r in rows if r["status"] == "OPEN"]
            wins = sum(r["net"] > 0 for r in closed)
            data = {
                "as_of": now.isoformat(), "auto_exit": self.auto_exit, "open": [r for r in rows if r["status"] in ("OPEN", "WAITING", "NO_PRICE")],
                "closed": [r for r in rows if r["status"] in ("CLOSED", "SKIPPED")],
                "summary": {"open_count": len(opened), "open_net": round(sum(r["net"] for r in opened), 2),
                            "invested": round(sum(r["invested"] for r in opened), 2),
                            "today_net": round(sum(r["net"] for r in closed if r["sold_at"][:10] == today), 2),
                            "closed_count": len(closed), "closed_net": round(sum(r["net"] for r in closed), 2),
                            "wins": wins, "win_rate": round(wins / len(closed) * 100, 1) if closed else None},
            }
            if before is self.messages and count == len(self.messages):     # not if a call was added meanwhile
                self._snap = (stamp, data)
            return data

    @staticmethod
    async def _live(provider, r: dict, now: datetime) -> dict:
        ltp = await provider.get_ltp_by_key(r["instrument_key"])
        return priced(dict(r, price_at=now.isoformat(), price_source="live"), ltp) if ltp else r


async def _same(r: dict) -> dict:
    return r


arjun_calls = ArjunCalls()
