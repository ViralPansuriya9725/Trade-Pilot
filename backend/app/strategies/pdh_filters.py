"""
Entry filters for PDH-breakout option buys, matching the no-look-ahead backtest
(upstox-paper-trader/pdh_options_backtest.py, Nov 2026):

- relative volume: the stock's volume so far today (completed 5-min bars only) vs the
  average volume by the same time of day over the previous 10 sessions
- NIFTY above its day open
- minimum option premium (checked at entry)
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, List, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
BAR_MINUTES = 5
LOOKBACK_SESSIONS = 10
MIN_SESSIONS = 5


def relative_volume(candles: Iterable, now: datetime) -> Optional[float]:
    """Today's cumulative volume (completed 5-min bars) / avg cumulative volume at the same
    time of day over the last 10 sessions. None if it can't be computed yet (e.g. before 09:20)."""
    now = now.astimezone(IST) if now.tzinfo else IST.localize(now)
    today = now.date()
    by_day = {}
    for c in candles:
        ts = c.timestamp.astimezone(IST) if c.timestamp.tzinfo else IST.localize(c.timestamp)
        by_day.setdefault(ts.date(), []).append((ts, float(c.volume or 0)))
    todays = [(ts, v) for ts, v in by_day.get(today, []) if ts + timedelta(minutes=BAR_MINUTES) <= now]
    if not todays:
        return None
    cutoff = max(ts for ts, _ in todays).time()
    today_cum = sum(v for _, v in todays)
    past_days = sorted(d for d in by_day if d < today)[-LOOKBACK_SESSIONS:]
    past = [sum(v for ts, v in by_day[d] if ts.time() <= cutoff) for d in past_days]
    past = [p for p in past if p > 0]
    if len(past) < MIN_SESSIONS:
        return None
    avg = sum(past) / len(past)
    return today_cum / avg if avg > 0 else None


# Breakouts the entry filters turned down today (shown on the dashboard).
# Saved to SKIPS_PATH (set by app.main) so the reasons survive a restart.
_skips: List[dict] = []
SKIPS_PATH: Optional[Path] = None


def load_skips(path: Optional[Path]) -> None:
    global SKIPS_PATH
    SKIPS_PATH = path
    if not path or not path.exists():
        return
    try:
        today = datetime.now(IST).date().isoformat()
        _skips[:] = [x for x in json.loads(path.read_text()) if x.get("day") == today]
    except (OSError, ValueError, TypeError):
        pass


def record_skip(symbol: str, reason: str) -> None:
    """A PDH / PDL breakout turned down (reason starting "PDL: " for a breakdown). Also goes to the
    combined skipped-trades list on the Paper Trading Terminal."""
    try:
        from app.paper_trading.skip_log import skip_log
        is_pdl = reason.startswith("PDL: ")
        skip_log.record("PDL_BREAKDOWN" if is_pdl else "PDH_BREAKOUT", symbol, reason[5:] if is_pdl else reason)
    except Exception:
        pass
    now = datetime.now(IST)
    today = now.date().isoformat()
    _skips[:] = [x for x in _skips if x["day"] == today]
    _skips.append({"day": today, "time": now.strftime("%H:%M:%S"), "symbol": symbol, "reason": reason})
    if SKIPS_PATH:
        try:
            SKIPS_PATH.parent.mkdir(parents=True, exist_ok=True)
            SKIPS_PATH.write_text(json.dumps(_skips))
        except OSError:
            pass


def todays_skips() -> List[dict]:
    today = datetime.now(IST).date().isoformat()
    return [x for x in reversed(_skips) if x["day"] == today]
