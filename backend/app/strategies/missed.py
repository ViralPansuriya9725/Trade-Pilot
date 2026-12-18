"""
Why a panel's signal went untraded when nothing was done with it at the time.

TradePilot reads its candles from Upstox, so while it runs in market hours without an Upstox login it
sees no prices and a cross or break passes by. Those times are noted here (in memory: a restart forgets
them) so the panel can say "Upstox was not logged in" instead of blaming a stopped app or a sleeping Mac.
"""

from datetime import datetime, timedelta
from typing import List

ASLEEP = "came while TradePilot was not running or the Mac was asleep"
NO_UPSTOX = "came while Upstox was not logged in (no prices): log in before 09:15"
GAP = timedelta(seconds=120)          # ticks closer than this belong to one span


class NoLogin:
    def __init__(self) -> None:
        self.spans: List[List[datetime]] = []

    def note(self, provider, now: datetime) -> bool:
        """Call on every market-hours tick: records the moment if Upstox has no login. True if it has none."""
        getter = getattr(getattr(provider, "auth", None), "get_token", None)
        if getter is None or getter():
            return False
        if self.spans and now - self.spans[-1][1] <= GAP:
            self.spans[-1][1] = now
        else:
            self.spans.append([now, now])
            del self.spans[:-50]
        return True

    def reason(self, at: datetime) -> str:
        """Why a signal at `at` (its candle close) was not acted on."""
        return NO_UPSTOX if any(s - GAP <= at <= e + GAP for s, e in self.spans) else ASLEEP


no_login = NoLogin()
