"""
Chart data for one open paper position: the option contract's own candles, or the underlying
stock's candles, with the buy price, stop loss and target drawn as levels (with % from entry).

On the stock chart the option's stop loss / target are shown as approximate stock prices
(converted with the option's delta at entry); a stock-based stop (spot_stop) is exact.
"""

import math
import re
from datetime import datetime, timezone
from typing import List, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
RATE = 0.065


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _bs(kind: str, spot: float, strike: float, years: float, vol: float) -> float:
    years = max(years, 1e-5)
    d1 = (math.log(spot / strike) + (RATE + vol * vol / 2) * years) / (vol * math.sqrt(years))
    d2 = d1 - vol * math.sqrt(years)
    call = spot * _ncdf(d1) - strike * math.exp(-RATE * years) * _ncdf(d2)
    return call if kind == "CE" else call - spot + strike * math.exp(-RATE * years)


def option_delta(kind: str, spot: float, strike: float, years: float, premium: float) -> Optional[float]:
    """Delta at entry from the implied volatility of the entry premium. None if it can't be solved."""
    if min(spot, strike, premium) <= 0 or years <= 0:
        return None
    lo, hi = 0.01, 5.0
    if not (_bs(kind, spot, strike, years, lo) <= premium <= _bs(kind, spot, strike, years, hi)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if _bs(kind, spot, strike, years, mid) < premium:
            lo = mid
        else:
            hi = mid
    vol = (lo + hi) / 2
    d1 = (math.log(spot / strike) + (RATE + vol * vol / 2) * years) / (vol * math.sqrt(years))
    return _ncdf(d1) if kind == "CE" else _ncdf(d1) - 1.0


def parse_option_symbol(symbol: str):
    """'TECHM 23NOV 1740 CE' -> ('TECHM', 1740.0, 'CE'); None for a stock."""
    m = re.match(r"^(\S+)\s+\S+\s+([\d.]+)\s+(CE|PE)$", symbol.strip())
    return (m.group(1), float(m.group(2)), m.group(3)) if m else None


def _pct(price: float, base: float) -> Optional[float]:
    return round((price / base - 1.0) * 100.0, 2) if base else None


def _level(kind: str, label: str, price: float, base: float, approx: bool = False) -> dict:
    return {"kind": kind, "label": label, "price": round(price, 2), "pct": _pct(price, base), "approx": approx}


def _as_dt(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _years_to_expiry(expiry: Optional[str], at: datetime) -> Optional[float]:
    if not expiry:
        return None
    try:
        exp = IST.localize(datetime.strptime(expiry[:10], "%Y-%m-%d").replace(hour=15, minute=30))
    except ValueError:
        return None
    return max((exp - at).total_seconds(), 60.0) / (365.0 * 24 * 3600)


def spot_at(candles: List, when: Optional[datetime]) -> Optional[float]:
    """Close of the candle that contains `when` (the stock price when the option was bought)."""
    if when is None or not candles:
        return None
    best = None
    for c in candles:
        ts = c.timestamp if c.timestamp.tzinfo else IST.localize(c.timestamp)
        if ts <= when:
            best = c
        else:
            break
    return float(best.close) if best is not None else None


def option_levels(pos: dict) -> List[dict]:
    """Buy, stop loss, target and LTP on the option premium."""
    entry = float(pos["entry_price"])
    out = [_level("entry", "Buy", entry, entry)]
    sl = float(pos.get("stop_loss") or 0.0)
    if sl > 0:
        out.append(_level("sl", "Trailing SL" if pos.get("trailing_active") else "SL", sl, entry))
    tgt = float(pos.get("target_1") or 0.0)
    if tgt > 0 and pos.get("has_target", True):
        out.append(_level("target", "Target", tgt, entry))
    ltp = float(pos.get("current_price") or 0.0)
    if ltp > 0:
        out.append(_level("ltp", "LTP", ltp, entry))
    return out


def stock_levels(pos: dict, entry_spot: Optional[float], spot_ltp: Optional[float]) -> List[dict]:
    """Buy point and stop / target on the stock's own price."""
    if not entry_spot:
        return []
    out = [_level("entry", "Buy (stock price)", entry_spot, entry_spot)]
    opt = parse_option_symbol(pos["symbol"])
    if not pos.get("is_option") or not opt:
        # a stock position: its levels are already stock prices
        sl = float(pos.get("stop_loss") or 0.0)
        tgt = float(pos.get("target_1") or 0.0)
        if sl > 0:
            out.append(_level("sl", "SL", sl, entry_spot))
        if tgt > 0:
            out.append(_level("target", "Target", tgt, entry_spot))
    else:
        _, strike, kind = opt
        opened = _as_dt(pos.get("opened_at")) or datetime.now(timezone.utc)
        years = _years_to_expiry(pos.get("expiry"), opened.astimezone(IST))
        entry = float(pos["entry_price"])
        delta = option_delta(kind, entry_spot, strike, years, entry) if years else None
        if delta is None or abs(delta) < 0.05:
            delta = 0.5 if kind == "CE" else -0.5
        spot_stop = float(pos.get("spot_stop") or 0.0)
        if spot_stop > 0:
            out.append(_level("sl", "SL (stock stop)", spot_stop, entry_spot))
        sl = float(pos.get("stop_loss") or 0.0)
        if sl > 0:
            out.append(_level("sl", "≈ SL", entry_spot + (sl - entry) / delta, entry_spot, approx=True))
        tgt = float(pos.get("target_1") or 0.0)
        if tgt > 0 and pos.get("has_target", True):
            out.append(_level("target", "≈ Target", entry_spot + (tgt - entry) / delta, entry_spot, approx=True))
    if spot_ltp:
        out.append(_level("ltp", "LTP", spot_ltp, entry_spot))
    return out
