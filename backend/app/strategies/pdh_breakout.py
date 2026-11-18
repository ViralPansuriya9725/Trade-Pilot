"""
Previous-Day-High (PDH) breakout detector.

Fires once per symbol per day when the live price CROSSES the previous
session's high from below (and, optionally, crosses the previous day's low
from above). A price that is already above the level when TradePilot first
sees it (gap-up open, or a restart after the break) does not count: the stock
has to come back under the level and break it again. That avoids chasing a
move that has already happened.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from datetime import date, datetime, time
from typing import Dict, Optional, Union

logger = logging.getLogger(__name__)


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
        state_path: Optional[Union[str, Path]] = None,
    ):
        self.entry_start = entry_start
        self.entry_cutoff = entry_cutoff
        self.trade_pdl_breakdown = trade_pdl_breakdown
        self._levels: Dict[str, DayLevels] = {}
        self._last_price: Dict[str, float] = {}
        self._fired: Dict[str, date] = {}
        # Which stocks already fired today is saved, so a restart can't trade them again
        self.state_path: Optional[Path] = Path(state_path) if state_path else None
        self._load_fired()

    def _load_fired(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text())
            self._fired = {sym: date.fromisoformat(d) for sym, d in data.items()}
        except (OSError, ValueError, TypeError):
            logger.exception("Could not read %s; starting with no fired breakouts", self.state_path)

    def _save_fired(self) -> None:
        if not self.state_path:
            return
        latest = max(self._fired.values(), default=None)
        keep = {s: d.isoformat() for s, d in self._fired.items() if d == latest}  # only the latest day matters
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(keep))
            tmp.replace(self.state_path)
        except OSError:
            logger.exception("Could not save %s", self.state_path)

    def mark_fired(self, symbol: str, day: date) -> None:
        self._fired[symbol] = day
        self._save_fired()

    def fired_today(self, symbol: str, day: date) -> bool:
        return self._fired.get(symbol) == day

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
            self.mark_fired(symbol, now.date())
            return "PDH_BREAKOUT"
        if self.trade_pdl_breakdown and prev >= lv.prev_low > ltp:
            self.mark_fired(symbol, now.date())
            return "PDL_BREAKDOWN"
        return None
