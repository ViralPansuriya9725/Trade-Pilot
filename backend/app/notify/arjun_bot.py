"""
Arjun Options calls through the Telegram bot (PAPER ONLY): the same list as the dashboard tab.

  forward or paste a channel message      the call, stop-loss update or exit alert is added
  /arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5 [12:45]     a call typed by hand (time = when it was posted)
  /arjun      open calls, numbered, and today's finished ones
  /arjun sl 1 5      /arjun exit 1      /arjun remove 1

A forwarded message keeps the time the channel posted it, anything else the time you sent it, so a late bot or a
Mac that was off changes nothing: the paper trade is replayed from that minute (see arjun_calls.py).
"""

import asyncio
import html
import re
from datetime import datetime
from typing import List, Optional

from app.paper_trading.arjun_calls import CONTRACT, IST, MONTHS, ArjunCalls, arjun_calls, label, read_message, \
    split_messages

CALL_RE = re.compile(r"\b(?:BUY|UPDATE ON|EXIT ALERT:?)\s*[A-Z0-9&\- ]+?\s\d{1,2}(?:ST|ND|RD|TH)?\s*(?:" + "|".join(MONTHS)
                     + r")\s+\d+(?:\.\d+)?\s*(?:CE|PE)\b")
PRICE = r"\s*[:=]?\s*₹?\s*(\d+(?:\.\d+)?)(?![\d:])"
USAGE = ("write it like: /arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5 "
         "(add the time it was posted if that was earlier, e.g. 12:45)")


def is_forward(msg: dict) -> bool:
    return bool(msg.get("forward_origin") or msg.get("forward_date"))


def sent_at(msg: dict) -> datetime:
    """When the channel posted it (forwarded), else when you sent it."""
    ts = (msg.get("forward_origin") or {}).get("date") or msg.get("forward_date") or msg.get("date")
    now = datetime.fromtimestamp(ts, IST) if ts else datetime.now(IST)
    return now.replace(second=0, microsecond=0)


def looks_like_call(text: str) -> bool:
    return not text.startswith("/") and bool(CALL_RE.search(text.upper()))


def typed_call(args: List[str], at: datetime):
    """'/arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5 12:45' as (time, the channel's own wording)."""
    t = re.sub(r"\bNIFTY 50 (?=\d)", "NIFTY50 ", " ".join(args).upper())
    m = re.match(r"(?:BUY\s+)?(" + CONTRACT + r")(.*)$", t)
    if not m:
        raise ValueError(USAGE)
    rest = m[7]
    price = re.match(r"\s*(?:AT|@)?" + PRICE, rest)
    sl = re.search(r"\b(?:SL|STOP\s?LOSS|STOP)" + PRICE, rest)
    tgt = re.search(r"\b(?:TGT|TARGET(?: 1(?=\s*[:=]))?)" + PRICE, rest)
    if not (price and sl and tgt):
        raise ValueError("price, sl or tgt missing: " + USAGE)
    hm = re.search(r"\b(\d{1,2}):(\d{2})\b", rest)
    if hm:
        if int(hm[1]) > 23 or int(hm[2]) > 59:
            raise ValueError(f"{hm[0]} is not a time")
        at = at.replace(hour=int(hm[1]), minute=int(hm[2]))
    return at, f"BUY {m[1]} at {price[1]}\nTarget 1: {tgt[1]}\nStoploss: {sl[1]}"


class ArjunBot:
    def __init__(self, calls: ArjunCalls = arjun_calls):
        self.calls = calls
        self.shown: List[str] = []          # call ids of the last list sent: "1" means that call, even if others closed since

    async def add(self, text: str, at: datetime) -> str:
        r = await asyncio.to_thread(self.calls.add, text, at)
        out = []
        if r["added"]:
            out.append(f"✅ Added {r['added']} message{'s' if r['added'] > 1 else ''}:")
            clean = not (r["problems"] or r["already_there"])          # else it is unclear which ones went in
            for when, body in split_messages(text, at) if clean else []:
                e = read_message(when, body)
                if e:
                    out.append(self.line(e))
        if r["already_there"]:
            out.append(f"{r['already_there']} already in the list.")
        out += [f"❌ Not added: {html.escape(p)}" for p in r["problems"]]
        if not out:
            return "<b>[Arjun Options]</b>\nNothing added: not a call, stop-loss update or exit alert."
        return "<b>[Arjun Options]</b> · paper only\n" + "\n".join(out) + ("\n\n/arjun shows the result" if r["added"] else "")

    @staticmethod
    def line(e: dict) -> str:
        name, t = html.escape(label(e["key"])), f"{e['when']:%d %b %H:%M}"
        if e["kind"] == "buy":
            tgt = f" · target {e['target']:g}" if e["target"] else ""
            return f"🛒 <b>{name}</b> at {e['price']:g} · SL {e['stop']:g}{tgt}\n   posted {t}, 1 lot at the next minute's price"
        return f"🛡 <b>{name}</b> · stop loss to {e['stop']:g} ({t})" if e["kind"] == "stop" else f"🚪 <b>{name}</b> · exit ({t})"

    async def show(self, provider) -> str:
        d = await self.calls.snapshot(provider)
        self.shown = [r["id"] for r in d["open"]]
        out = ["<b>[Arjun Options]</b> · paper only"]
        for n, r in enumerate(d["open"], 1):
            name = html.escape(r["contract"])
            if r["status"] == "OPEN":
                out.append(f"{n}. <b>{name}</b> · {r['qty']} @ {r['buy_price']:g} → {r['price']:g} · <b>{rupees(r['net'])}</b>"
                           f" · SL {r['stop_loss']:g}" + (f" · target {r['target']:g}" if r["target"] else ""))
            else:
                out.append(f"{n}. <b>{name}</b> · {html.escape(r['reason'] or 'waiting for the next price')}")
        if not d["open"]:
            out.append("No open calls.")
        today = d["as_of"][:10]
        for r in d["closed"]:
            if (r.get("sold_at") or r["called_at"])[:10] == today:
                res = f"<b>{rupees(r['net'])}</b>" if r["status"] == "CLOSED" else "not bought"
                out.append(f"• {html.escape(r['contract'])} · {html.escape(r['reason'])} · {res}")
        s = d["summary"]
        out.append(f"\nAll finished: {s['closed_count']} trades, {s['wins']} won, <b>{rupees(s['closed_net'])}</b> after charges")
        if d["open"]:
            out.append("/arjun sl 1 5 · /arjun exit 1 · /arjun remove 1")
        return "\n".join(out)

    async def pick(self, arg: Optional[str], provider) -> dict:
        d = await self.calls.snapshot(provider)
        ids = self.shown or [r["id"] for r in d["open"]]
        if not arg or not arg.isdigit() or not 1 <= int(arg) <= len(ids):
            raise ValueError("no such call: send /arjun for the numbers")
        row = next((r for r in d["open"] if r["id"] == ids[int(arg) - 1]), None)
        if not row:
            raise ValueError("that call has finished already: send /arjun for the new list")
        return row

    async def command(self, args: List[str], at: datetime, provider) -> str:
        if not args or args[0].lower() == "list":
            return await self.show(provider)
        word, rest = args[0].lower(), args[1:]
        if word in ("sl", "stop"):
            if len(rest) != 2 or not re.fullmatch(r"\d+(\.\d+)?", rest[1]) or not float(rest[1]):
                raise ValueError("usage: /arjun sl 1 5 (call 1, new stop loss 5)")
            r = await self.pick(rest[0], provider)
            return await self.add(f"Update on {r['contract']}\nupdate the Stop Loss to {rest[1]}", at)
        if word == "exit" and len(rest) <= 1:
            r = await self.pick(rest[0] if rest else None, provider)
            return await self.add(f"Exit Alert: {r['contract']}", at)
        if word in ("remove", "delete"):
            r = await self.pick(rest[0] if rest else None, provider)
            return f"🗑 Removed {html.escape(await asyncio.to_thread(self.calls.remove, r['id']))} and its updates."
        when, text = typed_call(args, at)
        return await self.add(text, when)


def rupees(v: float) -> str:
    return f"{'+' if v > 0 else '−' if v < 0 else ''}₹{abs(v):,.0f}"
