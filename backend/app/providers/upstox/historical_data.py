"""
Upstox API V3 Historical & Intraday Candle Ingestion.

Endpoints (v3 supports custom intervals, unlike v2):
- /v3/historical-candle/{instrument_key}/{unit}/{interval}/{to_date}/{from_date}   (completed sessions)
- /v3/historical-candle/intraday/{instrument_key}/{unit}/{interval}                 (today's session)

v3 limits the date range per historical request (minutes 1-15: ~1 month, larger
minute/hour intervals: ~1 quarter, days: ~1 decade), so longer look-backs are
fetched in backwards chunks and merged.
"""

import logging
import math
import time
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
import pytz

from app.strategies.swifttrend.models import CandleBar

logger = logging.getLogger(__name__)

UPSTOX_V3_URL = "https://api.upstox.com/v3"
IST = pytz.timezone("Asia/Kolkata")

# TradePilot timeframe -> (unit, interval, bar length in minutes)
TIMEFRAME_MAP: Dict[str, Tuple[str, int, int]] = {
    "1m": ("minutes", 1, 1),
    "3m": ("minutes", 3, 3),
    "5m": ("minutes", 5, 5),
    "15m": ("minutes", 15, 15),
    "30m": ("minutes", 30, 30),
    "1h": ("hours", 1, 60),
    "4h": ("hours", 4, 240),
    "1d": ("days", 1, 1440),
    "1w": ("weeks", 1, 10080),
}

SESSION_MINUTES = 375  # 09:15 - 15:30
CACHE_TTL_SECONDS = 20.0
MAX_CHUNKS = 8
RATE_LIMIT_PAUSE_SECONDS = 60.0  # after an HTTP 429, send no candle requests for this long


def _chunk_days(unit: str, interval: int) -> int:
    if unit == "minutes":
        return 28 if interval <= 15 else 88
    if unit == "hours":
        return 88
    if unit == "days":
        return 3600
    return 3650 * 2


def _lookback_days(unit: str, minutes_per_bar: int, limit: int) -> int:
    if unit == "weeks":
        return limit * 7 + 14
    if unit == "days":
        return math.ceil(limit * 1.5) + 10
    # hours: Upstox builds hourly bars inside the session, roughly ceil(375 / len) per day
    bars_per_day = max(1, math.ceil(SESSION_MINUTES / minutes_per_bar))
    trading_days = math.ceil(limit / bars_per_day)
    return math.ceil(trading_days * 1.5) + 4  # weekends + holidays


class UpstoxHistoricalData:
    def __init__(self, token_getter: Callable[[], Optional[str]]):
        self._token_getter = token_getter
        self._cache: Dict[Tuple[str, str, int], Tuple[float, List[CandleBar]]] = {}
        self.last_error: Optional[str] = None
        self._paused_until = 0.0   # monotonic time; set when Upstox answers 429

    @property
    def rate_limited(self) -> bool:
        return time.monotonic() < self._paused_until

    def _headers(self) -> Optional[Dict[str, str]]:
        token = self._token_getter()
        if not token:
            return None
        return {"Accept": "application/json", "Authorization": f"Bearer {token}"}

    async def _fetch(self, client: httpx.AsyncClient, url: str, headers: Dict[str, str]) -> List[list]:
        # While rate-limited, don't send anything: retries would only keep the block going
        if self.rate_limited:
            return []
        resp = await client.get(url, headers=headers)
        if resp.status_code == 429:
            self._paused_until = time.monotonic() + RATE_LIMIT_PAUSE_SECONDS
            self.last_error = f"HTTP 429 (rate limited) for {url.split('/v3/')[-1]}"
            logger.warning("Upstox candles: rate limited (HTTP 429); pausing candle requests for %.0fs",
                           RATE_LIMIT_PAUSE_SECONDS)
            return []
        if resp.status_code != 200:
            self.last_error = f"HTTP {resp.status_code} for {url.split('/v3/')[-1]}: {resp.text[:200]}"
            logger.warning("Upstox candles: %s", self.last_error)
            return []
        return resp.json().get("data", {}).get("candles", []) or []

    async def get_candles(
        self,
        instrument_key: str,
        timeframe: str = "15m",
        limit: int = 300,
        to_date: Optional[datetime] = None,
    ) -> List[CandleBar]:
        headers = self._headers()
        if headers is None:
            return []
        if timeframe not in TIMEFRAME_MAP:
            timeframe = "15m"
        unit, interval, minutes_per_bar = TIMEFRAME_MAP[timeframe]

        cache_key = (instrument_key, timeframe, limit)
        cached = self._cache.get(cache_key)
        if to_date is None and cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]

        key_enc = quote(instrument_key, safe="")
        today = datetime.now(IST).date()
        end: date = to_date.astimezone(IST).date() if to_date else today
        rows: Dict[str, list] = {}

        async with httpx.AsyncClient(timeout=15.0) as client:
            # Today's forming session (not available for weekly bars)
            if end == today and unit != "weeks":
                for row in await self._fetch(client, f"{UPSTOX_V3_URL}/historical-candle/intraday/{key_enc}/{unit}/{interval}", headers):
                    rows[row[0]] = row

            # Completed sessions, newest chunk first, until we have enough bars
            remaining_days = _lookback_days(unit, minutes_per_bar, limit)
            chunk = _chunk_days(unit, interval)
            chunk_end = end
            extended = False
            for _ in range(MAX_CHUNKS):
                if len(rows) >= limit:
                    break
                if remaining_days <= 0:
                    if extended or not rows:
                        break
                    # Holidays/short sessions ate into the window: extend once by another chunk
                    remaining_days, extended = chunk, True
                span = min(chunk, remaining_days)
                chunk_start = chunk_end - timedelta(days=span)
                url = (f"{UPSTOX_V3_URL}/historical-candle/{key_enc}/{unit}/{interval}/"
                       f"{chunk_end.isoformat()}/{chunk_start.isoformat()}")
                for row in await self._fetch(client, url, headers):
                    rows.setdefault(row[0], row)
                remaining_days -= span
                chunk_end = chunk_start - timedelta(days=1)

        candles: List[CandleBar] = []
        for ts_str in sorted(rows, key=lambda s: datetime.fromisoformat(s)):
            row = rows[ts_str]
            try:
                candles.append(CandleBar(
                    timestamp=datetime.fromisoformat(ts_str),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=int(row[5] or 0),
                    open_interest=int(row[6] or 0) if len(row) > 6 else 0,
                    is_closed=True,
                ))
            except (TypeError, ValueError, IndexError):
                continue

        candles = candles[-limit:]
        if candles and to_date is None:
            candles[-1].is_closed = self._bar_is_closed(candles[-1].timestamp, unit, minutes_per_bar)

        if to_date is None:
            self._cache[cache_key] = (time.monotonic(), candles)
        return candles

    @staticmethod
    def _bar_is_closed(bar_start: datetime, unit: str, minutes_per_bar: int) -> bool:
        """A bar is still forming if 'now' is before its end (capped at today's 15:30 close)."""
        now = datetime.now(IST)
        start = bar_start.astimezone(IST) if bar_start.tzinfo else IST.localize(bar_start)
        session_close = start.replace(hour=15, minute=30, second=0, microsecond=0)
        if unit == "weeks":
            week_end = (start + timedelta(days=4 - start.weekday())).replace(hour=15, minute=30, second=0, microsecond=0)
            return now >= week_end
        if unit == "days":
            return now >= session_close
        bar_end = min(start + timedelta(minutes=minutes_per_bar), session_close)
        return now >= bar_end
