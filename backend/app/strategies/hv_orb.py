"""
High-volume opening-range break ("HV_ORB"), from the Nov 2026 backtest
(upstox-paper-trader/hv_options_backtest.py: +Rs 19.6L over a year, profit factor 1.20,
both halves and 10/13 months positive):

At each 5-min bar close from 09:35 to 15:00, a stock that is
  - trading at >= 3x its normal volume for the time of day, and
  - closes above its 09:15-09:30 high while up on the day and NIFTY is above its open -> buy ATM call
  - closes below its 09:15-09:30 low while down on the day and NIFTY is below its open -> buy ATM put
Exit: stop loss -20%, target +40% on the option premium, no trailing. One trade per stock per day.
"""

import json
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

RANGE_END = time(9, 30)          # opening range = the 09:15, 09:20 and 09:25 bars
FIRST_SIGNAL = time(9, 35)       # first bar that can close beyond the range
LAST_SIGNAL = time(15, 0)
CHECK_WINDOW_SECONDS = 60        # check within this long after each 5-min bar close


def opening_range(candles: Iterable, day: date) -> Optional[Tuple[float, float]]:
    """(high, low) of today's 09:15-09:30 bars; None until all three are in."""
    bars = []
    for c in candles:
        ts = c.timestamp.astimezone(IST) if c.timestamp.tzinfo else IST.localize(c.timestamp)
        if ts.date() == day and ts.time() < RANGE_END:
            bars.append(c)
    if len(bars) < 3:
        return None
    return max(b.high for b in bars), min(b.low for b in bars)


class HVOpeningRangeBreak:
    def __init__(self, state_path: Optional[Path] = None) -> None:
        self._ranges: Dict[str, tuple] = {}     # symbol -> (day, high, low)
        self._fired: Dict[str, str] = {}        # symbol -> ISO day it traded (one trade per stock per day)
        self._last_check: Optional[datetime] = None
        self.state_path = state_path
        if state_path and state_path.exists():
            try:
                self._fired = json.loads(state_path.read_text())
            except (OSError, ValueError):
                self._fired = {}

    # ---- opening range
    def set_range(self, symbol: str, day: date, high: float, low: float) -> None:
        if high and low and high >= low:
            self._ranges[symbol] = (day, high, low)

    def range_for(self, symbol: str, day: date) -> Optional[Tuple[float, float]]:
        r = self._ranges.get(symbol)
        return (r[1], r[2]) if r and r[0] == day else None

    # ---- timing
    def due(self, now: datetime) -> Optional[datetime]:
        """The 5-min bar close to check now (once each), or None."""
        now = now.astimezone(IST) if now.tzinfo else IST.localize(now)
        boundary = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
        if not (FIRST_SIGNAL <= boundary.time() <= LAST_SIGNAL):
            return None
        if (now - boundary).total_seconds() > CHECK_WINDOW_SECONDS:
            return None
        if self._last_check is not None and boundary <= self._last_check:
            return None
        self._last_check = boundary
        return boundary

    # ---- signal
    def traded_today(self, symbol: str, day: date) -> bool:
        return self._fired.get(symbol) == day.isoformat()

    def mark_traded(self, symbol: str, day: date) -> None:
        self._fired = {s: d for s, d in self._fired.items() if d == day.isoformat()}
        self._fired[symbol] = day.isoformat()
        if self.state_path:
            try:
                self.state_path.parent.mkdir(parents=True, exist_ok=True)
                self.state_path.write_text(json.dumps(self._fired))
            except OSError:
                logger.warning("Could not save %s", self.state_path)

    def unmark_traded(self, symbol: str) -> None:
        if self._fired.pop(symbol, None) and self.state_path:
            try:
                self.state_path.write_text(json.dumps(self._fired))
            except OSError:
                logger.warning("Could not save %s", self.state_path)

    def signal(self, symbol: str, day: date, ltp: float, change_pct: float, rvol: Optional[float],
               nifty_side: int, min_rvol: float, nifty_calls: bool = True, nifty_puts: bool = True) -> Optional[str]:
        """'CE', 'PE' or None. nifty_side: +1 NIFTY above its open, -1 below, 0 unknown/flat.
        nifty_calls: calls only while NIFTY is above its open; nifty_puts: puts only while below."""
        if self.traded_today(symbol, day) or rvol is None or rvol < min_rvol or not ltp:
            return None
        rng = self.range_for(symbol, day)
        if rng is None:
            return None
        high, low = rng
        if ltp > high and change_pct > 0 and (not nifty_calls or nifty_side > 0):
            return "CE"
        if ltp < low and change_pct < 0 and (not nifty_puts or nifty_side < 0):
            return "PE"
        return None


DEFAULT_STATE = Path(__file__).resolve().parents[2] / "data" / "hv_orb_traded_today.json"
hv_orb = HVOpeningRangeBreak(state_path=DEFAULT_STATE)
