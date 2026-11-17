"""
Previous-Day-High (PDH) breakout detector.

Fires once per symbol per day when the live price CROSSES the previous
session's high from below (and, optionally, crosses the previous day's low
from above). A price that is already above the level when TradePilot first
sees it (gap-up open, or a restart after the break) does not count: the stock
has to come back under the level and break it again. That avoids chasing a
move that has already happened.
"""

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Dict, Optional


@dataclass
class DayLevels:
    day: date        # the trading day these levels are for (today)
    prev_high: float
    prev_low: float


class PDHBreakoutDetector:
    def __init__(
        self,
        entry_start: time = time(9, 15),
        entry_cutoff: time = time(15, 0),
        trade_pdl_breakdown: bool = False,
    ):
        self.entry_start = entry_start
        self.entry_cutoff = entry_cutoff
        self.trade_pdl_breakdown = trade_pdl_breakdown
        self._levels: Dict[str, DayLevels] = {}
        self._last_price: Dict[str, float] = {}
        self._fired: Dict[str, date] = {}

    def set_levels(self, symbol: str, day: date, prev_high: float, prev_low: float) -> None:
        old = self._levels.get(symbol)
        if old is None or old.day != day:
            self._last_price.pop(symbol, None)  # new day: start crossing detection fresh
        self._levels[symbol] = DayLevels(day, prev_high, prev_low)

    def levels(self, symbol: str) -> Optional[DayLevels]:
        return self._levels.get(symbol)

    def has_levels_for(self, symbol: str, day: date) -> bool:
        lv = self._levels.get(symbol)
        return lv is not None and lv.day == day

    def check(self, symbol: str, ltp: float, now: datetime) -> Optional[str]:
        """Returns "PDH_BREAKOUT", "PDL_BREAKDOWN" or None. Call on every price update."""
        lv = self._levels.get(symbol)
        if lv is None or lv.day != now.date() or not ltp:
            return None

        prev = self._last_price.get(symbol)
        self._last_price[symbol] = ltp
        if prev is None:
            return None  # first price seen today: only a later cross counts
        if self._fired.get(symbol) == now.date():
            return None
        if not (self.entry_start <= now.time() <= self.entry_cutoff):
            return None

        if prev <= lv.prev_high < ltp:
            self._fired[symbol] = now.date()
            return "PDH_BREAKOUT"
        if self.trade_pdl_breakdown and prev >= lv.prev_low > ltp:
            self._fired[symbol] = now.date()
            return "PDL_BREAKDOWN"
        return None
