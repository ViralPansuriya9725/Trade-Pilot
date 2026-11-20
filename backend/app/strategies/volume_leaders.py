"""
High-volume list: F&O stocks trading well above their normal volume right now,
split into call candidates (stock up on the day) and put candidates (stock down).

Relative volume = today's volume so far (live quote) / the average volume traded by
the same time of day over the last 10 sessions (from 5-min candles, loaded once a day).
Display only: nothing here places a trade.
"""

import asyncio
import json
import logging
from pathlib import Path
from datetime import date, datetime, time as dt_time, timedelta
from typing import Callable, Dict, Iterable, List, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

SESSION_OPEN = dt_time(9, 15)
BAR_MINUTES = 5
BARS_PER_DAY = 75            # 09:15-15:30
LOOKBACK_SESSIONS = 10
MIN_SESSIONS = 5
LOAD_PAUSE_SECONDS = 0.8     # one stock at a time, gently: Upstox rate-limits bursts (HTTP 429)
DEFAULT_CACHE = Path(__file__).resolve().parents[2] / "data" / "volume_baselines.json"


def baseline_curve(candles: Iterable, today: date) -> Optional[List[float]]:
    """Average cumulative volume at the end of each 5-min bar (75 values), over the
    last 10 sessions before `today`. None if fewer than 5 sessions are available."""
    by_day: Dict[date, List[float]] = {}
    for c in candles:
        ts = c.timestamp.astimezone(IST) if c.timestamp.tzinfo else IST.localize(c.timestamp)
        d = ts.date()
        if d >= today:
            continue
        idx = (ts.hour * 60 + ts.minute - (SESSION_OPEN.hour * 60 + SESSION_OPEN.minute)) // BAR_MINUTES
        if 0 <= idx < BARS_PER_DAY:
            by_day.setdefault(d, [0.0] * BARS_PER_DAY)[idx] += float(c.volume or 0)
    days = sorted(by_day)[-LOOKBACK_SESSIONS:]
    days = [d for d in days if sum(by_day[d]) > 0]
    if len(days) < MIN_SESSIONS:
        return None
    curve = [0.0] * BARS_PER_DAY
    for d in days:
        cum = 0.0
        for i, v in enumerate(by_day[d]):
            cum += v
            curve[i] += cum
    return [v / len(days) for v in curve]


def expected_volume(curve: List[float], now: datetime) -> Optional[float]:
    """Normal cumulative volume by `now`, interpolated inside the current 5-min bar."""
    now = now.astimezone(IST) if now.tzinfo else IST.localize(now)
    mins = (now.hour * 60 + now.minute + now.second / 60.0) - (SESSION_OPEN.hour * 60 + SESSION_OPEN.minute)
    if mins <= 0:
        return None
    pos = min(mins / BAR_MINUTES, float(BARS_PER_DAY))   # bars elapsed, fractional
    i = int(pos)
    prev = curve[i - 1] if i >= 1 else 0.0
    if i >= BARS_PER_DAY:
        return curve[-1]
    return prev + (curve[i] - prev) * (pos - i)


def first_cross_bar(candles: Iterable, today: date, kind: str, level: float) -> Optional[datetime]:
    """Start time of today's first 5-min bar whose high went above (PDH) / low went below (PDL) the level."""
    for c in sorted(candles, key=lambda c: c.timestamp):
        ts = c.timestamp.astimezone(IST) if c.timestamp.tzinfo else IST.localize(c.timestamp)
        if ts.date() != today:
            continue
        if (kind == "PDH" and c.high > level) or (kind == "PDL" and c.low < level):
            return ts
    return None


class VolumeLeaders:
    def __init__(self, cache_path: Optional[Path] = None) -> None:
        self._curves: Dict[str, tuple] = {}      # symbol -> (day, curve or None)
        self._quotes: Dict[str, object] = {}
        self._loader: Optional[asyncio.Task] = None
        self._loader_started = 0.0
        self._first_seen: Dict[str, tuple] = {}  # symbol -> (day, "HH:MM:SS" it first turned high-volume)
        # symbol -> (day, "PDH"/"PDL", "HH:MM" it first broke the level today, exact: bool)
        self._cross: Dict[str, tuple] = {}
        self._cross_loader: Optional[asyncio.Task] = None
        self._cross_failed: Dict[str, date] = {}
        self.missing_cross: List[tuple] = []   # (symbol, "PDH"/"PDL", level) past the level with no time yet
        self.cache_path = cache_path
        self._read_cache()

    def _read_cache(self) -> None:
        """Today's baselines from disk, so a restart doesn't fetch them all again."""
        if not self.cache_path or not self.cache_path.exists():
            return
        try:
            data = json.loads(self.cache_path.read_text())
            day = date.fromisoformat(data["day"])
            for sym, curve in data["curves"].items():
                self._curves[sym] = (day, curve)
            for sym, t in data.get("first_seen", {}).items():
                self._first_seen[sym] = (day, t)
            for sym, (kind, t, exact) in data.get("cross", {}).items():
                self._cross[sym] = (day, kind, t, exact)
        except Exception:
            logger.warning("Could not read %s; high-volume baselines will be reloaded", self.cache_path)

    def _write_cache(self, day: date) -> None:
        if not self.cache_path:
            return
        try:
            curves = {s: c for s, (d, c) in self._curves.items() if d == day and c}
            first_seen = {s: t for s, (d, t) in self._first_seen.items() if d == day}
            cross = {s: [k, t, e] for s, (d, k, t, e) in self._cross.items() if d == day}
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps({"day": day.isoformat(), "curves": curves,
                                                   "first_seen": first_seen, "cross": cross}))
        except OSError:
            logger.warning("Could not save %s", self.cache_path)

    def record_cross(self, symbol: str, kind: str, when: datetime, exact: bool = True) -> None:
        """First time today `symbol` broke its previous-day high ("PDH") or low ("PDL")."""
        when = when.astimezone(IST) if when.tzinfo else IST.localize(when)
        old = self._cross.get(symbol)
        if old and old[0] == when.date() and old[1] == kind and old[3]:
            return  # keep the first exact time
        if old and old[0] == when.date() and old[1] == kind and not exact:
            return
        self._cross[symbol] = (when.date(), kind, when.strftime("%H:%M:%S" if exact else "%H:%M"), exact)
        self._write_cache(when.date())

    def cross_time(self, symbol: str, kind: str, day: date) -> Optional[dict]:
        c = self._cross.get(symbol)
        if c and c[0] == day and c[1] == kind:
            return {"time": c[2], "exact": c[3]}
        return None

    def ensure_cross_times(self, provider, needed: List[tuple], day: date) -> None:
        """For listed stocks past their level with no recorded break (it happened before TradePilot
        was watching), find the first 5-min bar of today that went past the level. Background, gentle."""
        if self._cross_loader is not None and not self._cross_loader.done():
            return
        todo = [(s, k, lvl) for s, k, lvl in needed if self._cross_failed.get(s) != day]
        if todo:
            self._cross_loader = asyncio.create_task(self._load_cross(provider, todo, day))

    async def _load_cross(self, provider, todo: List[tuple], day: date) -> None:
        for sym, kind, level in todo:
            try:
                candles = await provider.get_historical_candles(sym, timeframe="5m", limit=BARS_PER_DAY)
                t = first_cross_bar(candles, day, kind, level)
                if t:
                    self.record_cross(sym, kind, t, exact=False)
                else:
                    self._cross_failed[sym] = day
            except Exception:
                self._cross_failed[sym] = day
                logger.exception("Breakout time lookup failed for %s", sym)
            await asyncio.sleep(LOAD_PAUSE_SECONDS)

    def rvol(self, symbol: str, now: datetime) -> Optional[float]:
        """Today's volume so far / normal volume by this time of day, or None if unknown."""
        now = now.astimezone(IST) if now.tzinfo else IST.localize(now)
        entry = self._curves.get(symbol)
        q = self._quotes.get(symbol)
        if not entry or entry[0] != now.date() or not entry[1] or q is None or not getattr(q, "volume", 0):
            return None
        exp = expected_volume(entry[1], now)
        return q.volume / exp if exp else None

    def update_quotes(self, quotes: Dict[str, object]) -> None:
        self._quotes.update(quotes)

    def has_baseline(self, symbol: str, day: date) -> bool:
        entry = self._curves.get(symbol)
        return bool(entry and entry[0] == day)

    def set_baseline(self, symbol: str, day: date, curve: Optional[List[float]]) -> None:
        self._curves[symbol] = (day, curve)

    def ensure_baselines(self, provider, symbols: List[str], day: date) -> None:
        """Load missing baselines in the background (once a day), never blocking the caller."""
        if self._loader is not None and not self._loader.done():
            return
        now = asyncio.get_running_loop().time()
        if self._loader is not None and now - self._loader_started < 120.0:
            return  # wait before retrying stocks that failed to load
        todo = [s for s in symbols if not self.has_baseline(s, day)]
        if todo:
            self._loader_started = now
            self._loader = asyncio.create_task(self._load(provider, todo, day))

    async def _load(self, provider, symbols: List[str], day: date) -> None:
        loaded = failures = 0
        for sym in symbols:
            try:
                candles = await provider.get_historical_candles(sym, timeframe="5m", limit=12 * BARS_PER_DAY)
                if candles:   # empty = fetch failed (e.g. rate limit): leave it missing so it is retried later
                    self.set_baseline(sym, day, baseline_curve(candles, day))
                    loaded += 1
                    failures = 0
                else:
                    failures += 1
            except Exception:
                failures += 1
                logger.exception("High-volume baseline load failed for %s", sym)
            if failures >= 5:
                logger.warning("High-volume baselines: 5 fetches in a row failed (Upstox rate limit?); retrying later")
                break
            await asyncio.sleep(LOAD_PAUSE_SECONDS)
        self._write_cache(day)
        logger.info("High-volume baselines: loaded %d/%d stocks", loaded, len(symbols))

    def leaders(self, now: datetime, min_rvol: float, limit: int,
                levels: Callable[[str], Optional[object]] = lambda s: None) -> dict:
        now = now.astimezone(IST) if now.tzinfo else IST.localize(now)
        day = now.date()
        calls, puts = [], []
        self.missing_cross: List[tuple] = []
        loaded = 0
        new_entries = False
        for sym, (d, curve) in self._curves.items():
            if d != day or not curve:
                continue
            loaded += 1
            q = self._quotes.get(sym)
            if q is None or getattr(q, "is_demo", False) or not q.volume or not q.ltp:
                continue
            exp = expected_volume(curve, now)
            if not exp:
                continue
            rvol = q.volume / exp
            if rvol < min_rvol:
                continue
            seen = self._first_seen.get(sym)
            if not seen or seen[0] != day:
                seen = self._first_seen[sym] = (day, now.strftime("%H:%M:%S"))
                new_entries = True
            lv = levels(sym)
            pdh = getattr(lv, "prev_high", None)
            pdl = getattr(lv, "prev_low", None)
            breakout = None
            if pdh and q.ltp > pdh:
                level = "Above PDH"
                breakout = self.cross_time(sym, "PDH", day)
                if not breakout:
                    self.missing_cross.append((sym, "PDH", pdh))
            elif pdl and q.ltp < pdl:
                level = "Below PDL"
                breakout = self.cross_time(sym, "PDL", day)
                if not breakout:
                    self.missing_cross.append((sym, "PDL", pdl))
            elif pdh is None or pdl is None:
                level = "Levels loading"   # previous-day levels not loaded yet (e.g. just after a restart)
            else:
                level = "Inside range"
            row = {
                "symbol": sym, "since": seen[1], "ltp": round(q.ltp, 2), "change_pct": round(q.change_pct or 0.0, 2),
                "rvol": round(rvol, 2), "volume": int(q.volume),
                "pdh": pdh, "pdl": pdl, "level": level, "breakout": breakout,
            }
            (calls if (q.change_pct or 0.0) >= 0 else puts).append(row)
        if new_entries:
            self._write_cache(day)   # keep the times across a restart
        calls.sort(key=lambda r: r["rvol"], reverse=True)
        puts.sort(key=lambda r: r["rvol"], reverse=True)
        return {
            "min_rvol": min_rvol,
            "updated": now.strftime("%H:%M:%S"),
            "stocks_tracked": loaded,
            "calls": calls[:limit],
            "puts": puts[:limit],
        }


volume_leaders = VolumeLeaders(cache_path=DEFAULT_CACHE)
