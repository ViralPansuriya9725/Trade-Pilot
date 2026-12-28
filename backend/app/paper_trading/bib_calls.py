"""
Best in Business (PAPER ONLY): the calls of a WhatsApp group, followed like the Arjun Options ones (see arjun_calls.py).

Only the reading differs. WhatsApp calls are short and often name no expiry:
  BUY NIFTY 25400 PE at 150, SL 130, target 180, time 10:15
  Sensex 82200 ce 110 sl 70                            no BUY and no target needed
  BANKNIFTY 58000 CE above 320 SL 280 TGT 400/450      bought only if the price trades at 320 that day
  SL NIFTY 25400 PE 150          moves the stop loss
  EXIT NIFTY 25400 PE
  Bse 4200 ce 155-60 sl 138                            a buy range (155 to 160): bought at 160 or less, that day
No expiry named: the nearest one whose real price fits the call (late in a month groups often mean the next month). The exit is found from the option's own prices (ExitLine in
arjun_calls.py): held while strong, sold when it turns weak, at the stop loss, or on an exit message. A target is shown only. A message that could mean two things
is reported and not saved. Nothing here can reach a broker.
"""

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple


from app.paper_trading.arjun_calls import INDEX, IST, MONTHS, ArjunCalls, _number

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "bib_calls"
SHORT = (r"\b([A-Z][A-Z0-9&\-]*)\s+(?:(\d{1,2})(?:ST|ND|RD|TH)?\s*(" + "|".join(MONTHS) + r")[A-Z]*\s+)?"
         r"(\d+(?:\.\d+)?)\s*(CE|PE|CALL|PUT)\b")
WEEKLY = ("NIFTY", "SENSEX")                  # a new contract every week
STOP = r"\b(?:SL|STOP\s?LOSS)\b(?:\s+TO\b)?"
TARGET = r"\b(?:TARGETS?|TGTS?|TG)\b(?:\s*1(?=\s*[:=\-]|\s+\d))?"
PRICE = re.compile(r"((?:\s*(?:\bAT\b|\bABOVE\b|\bABV\b|\bCMP\b|\bNEAR\b|@))*)\s*[:\-]?\s*(?:RS\.?|₹)?\s*"
                   r"(\d[\d,]*(?:\.\d+)?)")
TIME = r"\bTIME\s*[:\-]?\s*(\d{1,2})[:.](\d{2})\s*(AM|PM)?"
CLOCK = r"\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?[Mm]\.?)?"
DAY = r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})"
# "[10:15 AM, 24/12/2026] Name: text" (WhatsApp Web), "24/12/26, 10:15 - Name: text" and "[24/12/26, 10:15] Name: text"
HEADERS = [(re.compile(rf"^\[({CLOCK}),\s*{DAY}\]\s*[^:]+:\s*(.*)$"), (2, 3, 4, 1)),
           (re.compile(rf"^\[?{DAY},?\s+({CLOCK})\]?\s*(?:-\s*)?[^:]+:\s*(.*)$"), (1, 2, 3, 4))]


def header_time(a: str, b: str, year: str, hm: str, now: datetime) -> str:
    """WhatsApp writes the date the phone's or browser's way: 24/12 or 12/24. Only a date that fits both is refused."""
    y = int(year) + (2000 if len(year) == 2 else 0)
    hm = re.sub(r"\s+|\.", "", hm).upper()
    fmt = ("%I" if hm[-1] == "M" else "%H") + ":%M" + (":%S" if hm.count(":") == 2 else "") + ("%p" if hm[-1] == "M" else "")
    fits = set()
    for d, m in ((int(a), int(b)), (int(b), int(a))):
        try:
            t = IST.localize(datetime.combine(datetime(y, m, d), datetime.strptime(hm, fmt).time()))
        except ValueError:
            continue
        if timedelta(minutes=-1) <= now - t < timedelta(days=60):
            fits.add(t)
    if len(fits) != 1:
        why = "could be two different dates" if fits else "is not in the last 60 days"
        raise ValueError(f"The date {a}/{b}/{year} {why}. Put a line like '@ 2026-12-24 10:15' above the message instead.")
    return fits.pop().strftime("@ %Y-%m-%d %H:%M")


def range_top(low: str, rest: str) -> Optional[float]:
    """'155-60' -> 160, '155-160' -> 160, '98/102' -> 102. None: not a range."""
    m = re.match(r"\s*(?:-|–|TO\b|/)\s*(\d+(?:\.\d+)?)", rest)
    if not m:
        return None
    a, whole, end = float(low.replace(",", "")), low.replace(",", "").split(".")[0], m[1]
    if float(end) < a and "." not in end and len(end) < len(whole):
        end = whole[:-len(end)] + end                                # the short way: only the last digits
    if not a < float(end) <= a * 1.25:
        raise ValueError(f"could not read the price range '{low}{m[0]}': type the one price to use")
    return float(end)


class BibCalls(ArjunCalls):
    name = "Best in Business"
    auto_exit = True

    def __init__(self, folder: Optional[Path] = DATA_DIR):
        super().__init__(folder)

    def add(self, text: str, at: Optional[datetime] = None, now: Optional[datetime] = None) -> dict:
        self._now = now = now or datetime.now(IST)
        lines = []
        for line in re.sub(r"[\u200e\u200f\u202a-\u202e]", "", text).replace("\u202f", " ").replace("\u00a0", " ").splitlines():
            for pattern, (a, b, y, hm) in HEADERS:
                m = pattern.match(line.strip())
                if m:
                    lines += [header_time(m[a], m[b], m[y], m[hm], now), m[5]]
                    break
            else:
                lines.append(line)
        return super().add("\n".join(lines), at, now)

    def fitting_expiry(self, ahead: List[Tuple[date, str]], price: float, when: datetime) -> Optional[date]:
        """The nearest of the first three expiries trading within a third of the call's price (None: none does, or no prices)."""
        for exp, cid in ahead[:3]:
            real = self.prices.price_near(cid, when, self._now)
            if real and 0.67 <= real / price <= 1.5:
                return exp
        return None

    def prepare(self, when: datetime, body: str, calls: List[dict]) -> Tuple[datetime, str]:
        t = re.sub(r"[*_~]", "", body.upper())                       # WhatsApp's bold and italic marks
        t = re.sub(r"\bNIFTY 50\b", "NIFTY", re.sub(r"\b(?:NIFTY BANK|BANK NIFTY)\b", "BANKNIFTY", t))
        clock = re.search(TIME, t)
        if clock:
            h = int(clock[1]) % 12 + (12 if clock[3] == "PM" else 0) if clock[3] else int(clock[1])
            if h > 23 or int(clock[2]) > 59:
                raise ValueError(f"could not read the time '{clock[0]}'")
            when = IST.localize(datetime(when.year, when.month, when.day, h, int(clock[2])))
            t = t.replace(clock[0], " ")
        found = {m.groups(): m for m in re.finditer(SHORT, t)}
        leaves = re.match(r"^\W*(?:EXIT|(?:BOOK|CLOSE)\b)", t)
        stop, target = _number(STOP, t), _number(TARGET, t)
        if not found:
            if stop or leaves:
                raise ValueError("this update names no contract: use the Move SL or Exit button on the trade instead")
            return when, body
        if len(found) > 1:
            raise ValueError("several contracts in one message: add them one at a time")
        m = next(iter(found.values()))
        sym, d, mon, strike, side = m.groups()
        sym, side = INDEX.get(sym, sym), side[0] + "E"
        if re.search(r"\bSELL\b|\bSHORT\b", t):
            raise ValueError("this is a sell call: the tab follows bought options only")
        price = PRICE.match(t[m.end():])
        same = [c for c in calls if c["kind"] == "buy" and c["when"] <= when and c["key"][0] == sym
                and c["key"][3:] == (float(strike), side) and (not d or c["key"][1:3] == (int(d), mon))]
        buy = bool(re.search(r"\bBUY\b", t))
        if buy or (price and stop and not leaves):
            if not (price and stop):
                raise ValueError(f"{sym} {strike} {side}: price or stop loss missing (use Type it to add both)")
            pasted_again = any((c["when"], c["stop"]) == (when, stop) for c in same)
            if not buy and not pasted_again and (any(c["when"].date() == when.date() for c in same)
                                                 or re.search(r"\b(?:HIT|RUNNING|DONE|MADE|BOOKED)\b", t)):
                raise ValueError(f"{sym} {strike} {side}: not clear if this is a new call or an update. Put BUY in front "
                                 f"for a new call, or use the Move SL or Exit button")
            low, word = float(price[2].replace(",", "")), "ABOVE" if re.search("ABOVE|ABV", price[1]) else "AT"
            top = range_top(price[2], t[m.end() + price.end(2):])
            if top and word == "ABOVE":
                raise ValueError(f"{sym} {strike} {side}: both 'above' and a price range, so type the one price to use")
            if not d:
                ahead = self.prices.expiries(sym, float(strike), side, when)
                if not ahead:
                    raise ValueError(f"{sym} {strike} {side}: no such option at Upstox (check the name and strike)")
                exp = ahead[0][0]
                if sym in WEEKLY and when.date() < self._now.date() and (exp - when.date()).days >= 7:
                    raise ValueError(f"{sym} {strike} {side}: the contract nearest to that day has probably expired, and Upstox no "
                                     f"longer has its prices. If you meant a later one, write its expiry (e.g. {exp.day} {MONTHS[exp.month - 1]})")
                exp = self.fitting_expiry(ahead, top or low, when) or exp
                d, mon = exp.day, MONTHS[exp.month - 1]
            return when, (f"BUY {sym} {d} {mon} {strike} {side} {word} {top or low:g}\n"
                          + (f"Up to this price (range {low:g} to {top:g})\n" if top else "")
                          + (f"Target 1: {target:g}" if target else "No target") + f"\nStoploss: {stop:g}")
        if not stop and re.search(STOP, t):                          # "SL NIFTY 25400 PE to 145"
            after = re.match(r"\s*(?:TO\b|AT\b)?\s*[:\-]?\s*₹?\s*(\d+(?:\.\d+)?)", t[m.end():])
            stop = float(after[1]) if after else None
        if not (leaves or stop):
            return when, "(no trade) " + re.sub(SHORT, "", t)
        if not same:
            raise ValueError(f"{sym} {strike} {side}: there is no earlier call for this update")
        _, d, mon, _, _ = max(same, key=lambda c: c["when"])["key"]
        name = f"{sym} {d} {mon} {strike} {side}"
        if leaves:
            if re.search(r"\b(?:HALF|PARTIAL|PART|50\s*%)", t):
                raise ValueError(f"{name}: part exits are not followed (the paper trade is 1 lot)")
            return when, f"Exit Alert: {name}"
        return when, f"Update on {name}\nupdate the Stop Loss to {stop:g}"


bib_calls = BibCalls()
