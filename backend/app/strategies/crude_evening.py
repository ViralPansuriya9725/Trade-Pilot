"""
MCX crude oil "evening breakout" (paper only), matching the best setup in
upstox-paper-trader/crude_backtest.py (15-min bars, Jul–Nov 2026):

- range = high/low of today's session before 18:00 IST (Indian hours)
- from 18:00 (US trading) the first COMPLETED 15-min bar closing above the range high
  goes LONG, below the range low goes SHORT
- stop = 1.5 x ATR(14, 15-min) from entry; no target
- one trade per day, no entries after 22:30, squared off before the MCX close
- traded on the CRUDEOIL mini future (10 barrels per lot: Rs 10 per Rs 1 move)
"""

import gzip
import json
import logging
import time as _time
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Iterable, List, Optional

import httpx
import pytz

logger = logging.getLogger(__name__)

IST = pytz.timezone("Asia/Kolkata")
MCX_URL = "https://assets.upstox.com/market-quote/instruments/exchange/MCX.json.gz"
BAR_MINUTES = 15
ATR_LEN = 14
MASTER_TTL_SECONDS = 6 * 3600


@dataclass
class CrudeSignal:
    side: str            # "BUY" or "SELL"
    range_high: float
    range_low: float
    bar_close: float
    atr: float
    bar_time: datetime


def _ist(ts: datetime) -> datetime:
    return ts.astimezone(IST) if ts.tzinfo else IST.localize(ts)


def atr(candles: List, length: int = ATR_LEN) -> Optional[float]:
    """Wilder-style ATR (EWM alpha 1/length), same as the backtest."""
    if len(candles) < 2:
        return None
    value, prev_close = None, None
    for c in candles:
        h, l = float(c.high), float(c.low)
        tr = h - l if prev_close is None else max(h - l, abs(h - prev_close), abs(l - prev_close))
        value = tr if value is None else value + (tr - value) / length
        prev_close = float(c.close)
    return value


def evening_signal(candles: Iterable, now: datetime, range_end: time = time(18, 0),
                   last_entry: time = time(22, 30)) -> Optional[CrudeSignal]:
    """Signal from the latest COMPLETED 15-min bar of today, or None.

    Only the first breakout bar of the evening counts: if an earlier evening bar already
    closed beyond the range, the setup has been used (the caller also tracks this per day).
    """
    now = _ist(now)
    today = now.date()
    bars = sorted(candles, key=lambda c: c.timestamp)
    done = [c for c in bars if _ist(c.timestamp) + timedelta(minutes=BAR_MINUTES) <= now]
    todays = [c for c in done if _ist(c.timestamp).date() == today]
    day_part = [c for c in todays if _ist(c.timestamp).time() < range_end]
    evening = [c for c in todays if _ist(c.timestamp).time() >= range_end]
    if not day_part or not evening:
        return None
    hi = max(float(c.high) for c in day_part)
    lo = min(float(c.low) for c in day_part)
    for c in evening:
        close = float(c.close)
        side = "BUY" if close > hi else "SELL" if close < lo else None
        if side is None:
            continue
        if c is not evening[-1]:
            return None                      # breakout already happened on an earlier bar
        if _ist(c.timestamp).time() > last_entry:
            return None
        a = atr(done[: done.index(c) + 1])
        if not a:
            return None
        return CrudeSignal(side, hi, lo, close, a, _ist(c.timestamp))
    return None


def first_breakout(candles: Iterable, now: datetime, range_end: time = time(18, 0)) -> Optional[tuple]:
    """(side, bar start) of tonight's first completed bar closing outside the range, or None."""
    now = _ist(now)
    todays = [c for c in sorted(candles, key=lambda c: c.timestamp)
              if _ist(c.timestamp).date() == now.date() and _ist(c.timestamp) + timedelta(minutes=BAR_MINUTES) <= now]
    day_part = [c for c in todays if _ist(c.timestamp).time() < range_end]
    if not day_part:
        return None
    hi, lo = max(float(c.high) for c in day_part), min(float(c.low) for c in day_part)
    for c in todays:
        if _ist(c.timestamp).time() >= range_end and (float(c.close) > hi or float(c.close) < lo):
            return ("BUY" if float(c.close) > hi else "SELL", _ist(c.timestamp))
    return None


# ------------------------------------------------------------------ contract lookup
_master: dict = {"at": 0.0, "rows": []}


async def _load_master() -> list:
    if _master["rows"] and _time.monotonic() - _master["at"] < MASTER_TTL_SECONDS:
        return _master["rows"]
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(MCX_URL)
        resp.raise_for_status()
    rows = json.loads(gzip.decompress(resp.content))
    _master.update(at=_time.monotonic(),
                   rows=[r for r in rows if r.get("instrument_type") == "FUT"
                         and r.get("segment") == "MCX_FO"])
    return _master["rows"]


async def current_future(underlying: str, today: date, roll_days: int) -> Optional[dict]:
    """Nearest future of `underlying` (e.g. CRUDEOILM) expiring more than roll_days from today."""
    try:
        rows = await _load_master()
    except Exception as exc:
        logger.warning("MCX instrument list failed: %s", exc)
        return None
    live = []
    for r in rows:
        if r.get("underlying_symbol") != underlying:
            continue
        exp = datetime.fromtimestamp(r["expiry"] / 1000, IST).date()
        if (exp - today).days > roll_days:
            live.append((exp, r))
    if not live:
        return None
    exp, r = min(live, key=lambda x: x[0])
    return {"instrument_key": r["instrument_key"], "symbol": r["trading_symbol"],
            "lot_size": int(r.get("lot_size") or 10), "expiry": exp.isoformat()}


# ------------------------------------------------------------------ per-day state
class CrudeState:
    """Remembers whether today's crude trade was taken, and the last status, across restarts."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path
        self.data = {"traded_day": None, "status": "", "contract": None}
        if path and path.exists():
            try:
                self.data.update(json.loads(path.read_text()))
            except Exception:
                logger.warning("crude state unreadable, starting fresh")

    def save(self) -> None:
        if not self.path:
            return
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data))
        tmp.replace(self.path)

    def traded_on(self, day: date) -> bool:
        return self.data.get("traded_day") == day.isoformat()

    def mark_traded(self, day: date) -> None:
        self.data["traded_day"] = day.isoformat()
        self.save()

    def set_status(self, text: str, contract: Optional[dict] = None) -> None:
        changed = text != self.data.get("status") or (contract and contract != self.data.get("contract"))
        self.data["status"] = text
        if contract:
            self.data["contract"] = contract
        if changed:
            self.save()
