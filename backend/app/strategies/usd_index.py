"""
US-dollar EMA 9 / EMA 18 crossover (gold: EMA 9 / SMA 50) on four markets, each in its own US-dollar paper account: the Nasdaq-100
(NQ=F), Bitcoin (BTC-USD), Ether (ETH-USD) and gold (XAUUSD, read from COMEX gold futures). Nasdaq replaced the US
Dollar Index (DXY) in Dec 2026: DXY is still defined below but no longer runs, and its record stays in
data/usd_index/. Most of what follows is said of DXY; INSTRUMENTS holds each market's contract, hours and backtest.

Nasdaq: Yahoo NQ=F (CME E-mini Nasdaq-100 future), about 10 min delayed, Sunday 18:00 - Friday 17:00 New York with a
daily 17-18 break. A contract is the Micro E-mini (MNQ), $2 a point, $2.50 a side, $3,000 set aside. Backtest
(Dec 2026, 1 MNQ): 30m +$7.1k, 15m +$3.8k, 5m -$7.0k over 71 days, 1h +$6.1k over 2.4 years. PAPER ONLY: it never
touches a broker or the rupee accounts, and brokers/live.py lists it as paper only as well.

Prices: Yahoo Finance's DX-Y.NYB (ICE US Dollar Index), about 10 minutes delayed. Upstox has no DXY.
Candles (USD_IX_TIMEFRAME, 30m by default; 5m / 15m / 1h from the panel), counted only once Yahoo's own data
time is past the candle's close and two reads REFETCH_SECONDS apart agree.
  Cross up    fast EMA closes above the slow one  -> close a short, go long
  Cross down  fast EMA closes below the slow one  -> close a long, go short
Each trade is USD_IX_CONTRACTS contracts at $1,000 a point (the ICE DX future), filled at Yahoo's last price,
$2.50 a side per contract; $2,500 a contract is set aside while it is open. Exits: the opposite cross, the
stop loss / target in index points (0 = none), or the panel's Exit button. A cross missed while TradePilot was
off (or the Mac asleep) closes the wrong-side trade at the next candle.
Joining the trend: with nothing held, a confirmed candle enters on the side the EMAs point to now (long while the
fast EMA is above the slow one, short while below), so a missed cross is not waited out. After a stop loss, target
or manual exit it sits out that side until the trend turns.

DXY trades Sunday 18:00 - Friday 17:00 New York time, with a break 17:00 - 18:00 each day.

Backtest on Yahoo data, 1 contract, always in the market (Dec 2026): 30m +$1.9k and 15m +$1.0k over 60 days,
5m -$1.2k over 60 days, 1h -$0.7k over 2.4 years. No clear edge: a guide, not a promise.

Bitcoin: Yahoo BTC-USD, round the clock, 7 days a week. A contract is 0.1 BTC (the CME Micro Bitcoin future), $0.10 a
$1 move, $2.50 a side, $1,500 set aside. Backtest (Dec 2026): 30m +$0.1k over 60 days (about flat), 15m -$2.2k,
5m -$4.0k over 60 days, 1h -$3.0k over 2 years.
Ether: Yahoo ETH-USD, round the clock, 7 days a week. A contract is 1 ETH, $1 a $1 move, $2.50 a side, $500 set
aside. Backtest (Dec 2026, 1 ETH): 30m -$0.5k, 15m -$0.8k, 5m -$4.4k over 60 days, 1h -$3.9k over 2 years: no edge.
Gold: Yahoo GC=F (COMEX gold future; Yahoo has no spot XAUUSD), same hours as DXY. A contract is 10 oz (the CME
Micro Gold future), $10 a $1 move, $2.50 a side, $2,000 set aside. Backtest (Dec 2026): 1h +$23.8k over 2.4 years,
15m +$1.8k, 30m +$0.2k, 5m -$0.2k over 71 days.
"""

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import httpx
import pytz

from app.paper_trading import events
from app.strategies.nifty_cross import ema, sma

logger = logging.getLogger("tradepilot")

STRATEGY = "USD_IX"
SYMBOL = "DXY"
YAHOO_SYMBOL = "DX-Y.NYB"
TIMEFRAMES = {"5m": 5, "15m": 15, "30m": 30, "1h": 60}
YAHOO_INTERVAL = {"5m": ("5m", "5d"), "15m": ("15m", "1mo"), "30m": ("30m", "1mo"), "1h": ("60m", "3mo")}
BACKTEST = {"5m": "−$1.2k / 60 days", "15m": "+$1.0k / 60 days", "30m": "+$1.9k / 60 days (best)",
            "1h": "−$0.7k / 2.4 years"}
POINT_VALUE = 1000.0          # $ per index point per contract (ICE DX)
FEE = 2.5                     # $ per contract per side
MARGIN = 2500.0               # $ set aside per open contract
REFETCH_SECONDS = 20
FRESH_SECONDS = 25 * 60       # Yahoo is ~10 min behind: a cross older than this is not traded
TICK_SECONDS = 15
NY = pytz.timezone("America/New_York")
IST = pytz.timezone("Asia/Kolkata")
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "usd_index"
BS = {"LONG": "BUY", "SHORT": "SELL"}   # how an entry is named on screen


@dataclass(frozen=True)
class Instrument:
    key: str                    # dxy / btc / xau (the API's ?instrument=)
    strategy: str
    symbol: str
    name: str
    yahoo: str
    point_value: float          # $ per point per contract
    fee: float                  # $ per contract per side
    margin: float               # $ set aside per open contract
    max_points: float           # largest stop loss / target allowed
    decimals: int
    hours: str                  # "ice" (Sun 18:00 - Fri 17:00 New York, break 17-18) or "24x7"
    timeframe: str              # defaults (DXY's come from settings)
    sl_points: float
    contract: str
    source: str
    backtest: Dict[str, str] = field(default_factory=dict)
    slow_len: int = 0           # 0: the slow line from settings (EMA 18)
    slow_kind: str = "ema"      # "ema" or "sma"

    def lines(self, settings) -> tuple:
        """(fast length, slow length, slow kind) this market trades."""
        return settings.USD_IX_FAST, self.slow_len or settings.USD_IX_SLOW, self.slow_kind


DXY = Instrument("dxy", STRATEGY, SYMBOL, "US Dollar Index", YAHOO_SYMBOL, POINT_VALUE, FEE, MARGIN, 10.0, 3, "ice",
                 "30m", 0.5, "ICE DX future, $1,000 a point", "Yahoo Finance DX-Y.NYB, about 10 min delayed", BACKTEST)
BTC = Instrument("btc", "USD_BTC", "BTC", "Bitcoin", "BTC-USD", 0.1, 2.5, 1500.0, 20_000.0, 2, "24x7",
                 "30m", 1000.0, "0.1 BTC (CME Micro Bitcoin), $0.10 a $1 move", "Yahoo Finance BTC-USD",
                 {"5m": "−$4.0k / 60 days", "15m": "−$2.2k / 60 days", "30m": "+$0.1k / 60 days (best, about flat)",
                  "1h": "−$3.0k / 2 years"})
NQ = Instrument("nq", "USD_NQ", "NASDAQ", "Nasdaq-100", "NQ=F", 2.0, 2.5, 3000.0, 2_000.0, 2, "ice",
                "30m", 100.0, "Micro E-mini Nasdaq-100 (MNQ), $2 a point",
                "Yahoo Finance NQ=F (CME E-mini Nasdaq-100 future), about 10 min delayed",
                {"5m": "−$7.0k / 71 days", "15m": "+$3.8k / 71 days", "30m": "+$7.1k / 71 days (best)",
                 "1h": "+$6.1k / 2.4 years"})
ETH = Instrument("eth", "USD_ETH", "ETH", "Ether", "ETH-USD", 1.0, 2.5, 500.0, 5_000.0, 2, "24x7",
                 "30m", 50.0, "1 ETH, $1 a $1 move", "Yahoo Finance ETH-USD",
                 {"5m": "−$4.4k / 60 days", "15m": "−$0.8k / 60 days", "30m": "−$0.5k / 60 days (least bad)",
                  "1h": "−$3.9k / 2 years"})
XAU = Instrument("xau", "USD_XAU", "XAUUSD", "Gold", "GC=F", 10.0, 2.5, 2000.0, 500.0, 2, "ice",
                 "1h", 15.0, "10 oz (CME Micro Gold), $10 a $1 move",
                 "Yahoo Finance GC=F (COMEX gold future, tracks XAUUSD), about 10 min delayed",
                 {"5m": "+$2.0k / 71 days", "15m": "−$1.7k / 71 days", "30m": "+$6.8k / 71 days",
                  "1h": "+$19.0k / 2.4 years (best)"},
                 slow_len=50, slow_kind="sma")     # EMA 9 / SMA 50: backtest 11 Dec 2026 beat EMA 9 / 18 on gold
INSTRUMENTS = {i.key: i for i in (NQ, BTC, ETH, XAU, DXY)}


def market_open(now: datetime, hours: str = "ice") -> bool:
    """ICE / CME hours: Sunday 18:00 to Friday 17:00 New York time, closed 17:00-18:00 each day. "24x7": always."""
    if hours == "24x7":
        return True
    ny = now.astimezone(NY)
    wd, h = ny.weekday(), ny.hour
    if wd == 5 or (wd == 6 and h < 18) or (wd == 4 and h >= 17):
        return False
    return h != 17


@dataclass
class Bar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float


def _yahoo_url(yahoo: str) -> str:
    return "https://query1.finance.yahoo.com/v8/finance/chart/" + yahoo


async def fetch(tf: str, yahoo: str = YAHOO_SYMBOL) -> dict:
    """Completed candles (oldest first), Yahoo's last price and its data time."""
    interval, rng = YAHOO_INTERVAL[tf]
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "Mozilla/5.0"}) as client:
        r = await client.get(_yahoo_url(yahoo), params={"interval": interval, "range": rng})
        r.raise_for_status()
        res = r.json()["chart"]["result"][0]
    meta, q = res["meta"], res["indicators"]["quote"][0]
    data_time = datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)
    step = TIMEFRAMES[tf] * 60
    bars = []
    for i, t in enumerate(res.get("timestamp") or []):
        vals = [q[k][i] for k in ("open", "high", "low", "close")]
        if None in vals or t % step:            # Yahoo adds an unaligned "latest" bar: skip it
            continue
        start = datetime.fromtimestamp(t, timezone.utc)
        if start + timedelta(seconds=step) <= data_time:
            bars.append(Bar(start, *vals))
    return {"bars": bars, "price": meta["regularMarketPrice"], "data_time": data_time}


CHART_SECONDS = 15                  # the chart's Yahoo read is reused this long (several viewers, one request)
LIVE_CHART_SECONDS = 3              # Bitcoin / Ether: Yahoo's crypto prices are real time, so the chart reads oftener
_chart_cache: Dict[str, tuple] = {}


async def chart_bars(tf: str, client_get=None, yahoo: str = YAHOO_SYMBOL, ttl: float = CHART_SECONDS) -> dict:
    """Every candle for the chart, the one still forming included (Yahoo's aligned bars; the unaligned
    trailing "latest" bar is folded into it), with Yahoo's last price and data time. Cached CHART_SECONDS."""
    hit = _chart_cache.get(yahoo + "|" + tf)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    interval, rng = YAHOO_INTERVAL[tf]
    if client_get is None:
        async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "Mozilla/5.0"}) as client:
            r = await client.get(_yahoo_url(yahoo), params={"interval": interval, "range": rng})
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
    else:
        res = await client_get(interval, rng)
    meta, q = res["meta"], res["indicators"]["quote"][0]
    step = TIMEFRAMES[tf] * 60
    bars: List[Bar] = []
    for i, t in enumerate(res.get("timestamp") or []):
        vals = [q[k][i] for k in ("open", "high", "low", "close")]
        if None in vals:
            continue
        start = t - t % step
        if bars and int(bars[-1].timestamp.timestamp()) == start:     # the trailing "latest" bar: same candle
            b = bars[-1]
            b.high, b.low, b.close = max(b.high, vals[1]), min(b.low, vals[2]), vals[3]
        else:
            bars.append(Bar(datetime.fromtimestamp(start, timezone.utc), *vals))
    out = {"bars": bars, "price": float(meta["regularMarketPrice"]),
           "data_time": datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)}
    _chart_cache[yahoo + "|" + tf] = (time.monotonic(), out)
    return out


# Yahoo's Nasdaq futures (NQ=F) run ~10 min late, but the Nasdaq-100 cash index (^NDX) is real time while the US
# cash market is open (09:30-16:00 New York). The chart fills the futures' missing minutes from ^NDX plus the
# futures' premium over it, so it moves live in those hours. Chart only: the strategy still trades NQ=F's own prices.
LIVE_PROXY = {"nq": "^NDX"}
LIVE_MAX_LAG = 90                   # seconds: an older ^NDX read is not live
_proxy_cache: Dict[str, tuple] = {}


async def proxy_read(yahoo: str, client_get=None) -> dict:
    """Today's 1-minute bars of a real-time index, cached LIVE_CHART_SECONDS."""
    hit = _proxy_cache.get(yahoo)
    if hit and time.monotonic() - hit[0] < LIVE_CHART_SECONDS:
        return hit[1]
    if client_get is None:
        async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "Mozilla/5.0"}) as client:
            r = await client.get(_yahoo_url(yahoo), params={"interval": "1m", "range": "1d"})
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
    else:
        res = await client_get("1m", "1d")
    _proxy_cache[yahoo] = (time.monotonic(), res)
    return res


def live_fill(bars: List[Bar], fut_price: float, fut_time: datetime, proxy: dict, tf: str,
              now: datetime) -> Optional[dict]:
    """The futures candles with the minutes after their last quote filled from the real-time index plus the
    futures' premium; None when the index is not live (cash market closed, or its read is stale)."""
    meta = proxy.get("meta") or {}
    t_now = meta.get("regularMarketTime")
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    if not t_now or now.timestamp() - t_now > LIVE_MAX_LAG or not period.get("start", 0) <= t_now <= period.get("end", 0):
        return None
    q = proxy["indicators"]["quote"][0]
    rows = [(t, q["open"][k], q["high"][k], q["low"][k], q["close"][k]) for k, t in enumerate(proxy.get("timestamp") or [])
            if None not in (q["open"][k], q["high"][k], q["low"][k], q["close"][k])]
    ref = [r[4] for r in rows if r[0] <= fut_time.timestamp()]
    if not rows or not ref:
        return None
    basis = fut_price - ref[-1]                     # futures premium over the index at the futures' last quote
    step = TIMEFRAMES[tf] * 60
    out = [Bar(b.timestamp, b.open, b.high, b.low, b.close) for b in bars]      # never touch the cached bars
    start = int(fut_time.timestamp()) - int(fut_time.timestamp()) % 60 + 60    # first whole minute the futures lack
    for t, o, h, l, c in rows:
        if t < start:
            continue
        o, h, l, c = o + basis, h + basis, l + basis, c + basis
        bucket = t - t % step
        if out and int(out[-1].timestamp.timestamp()) == bucket:
            b = out[-1]
            b.high, b.low, b.close = max(b.high, h), min(b.low, l), c
        else:
            out.append(Bar(datetime.fromtimestamp(bucket, timezone.utc), o, h, l, c))
    price = float(meta.get("regularMarketPrice", rows[-1][4])) + basis
    if out:
        b = out[-1]
        b.high, b.low, b.close = max(b.high, price), min(b.low, price), price
    return {"bars": out, "price": round(price, 2), "data_time": datetime.fromtimestamp(t_now, timezone.utc),
            "basis": round(basis, 2)}


def _lines(closes: List[float], fast: int, slow: int, kind: str) -> tuple:
    return ema(closes, fast), (sma(closes, slow) if kind == "sma" else ema(closes, slow))


def chart_lines(bars: List[Bar], tf: str, fast: int, slow: int, kind: str = "ema") -> dict:
    """The fast EMA, the slow EMA / SMA and the crosses on them (a cross is marked on the candle where it closed)."""
    closes = [b.close for b in bars]
    f, s = _lines(closes, fast, slow, kind)
    t = [int(b.timestamp.timestamp()) for b in bars]
    crosses = []
    for i in range(slow, len(bars) - 1):          # the last candle is still forming: not a cross yet
        before, now = f[i - 1] - s[i - 1], f[i] - s[i]
        side = "LONG" if before <= 0 < now else "SHORT" if before >= 0 > now else None
        if side:
            crosses.append({"time": t[i], "side": side, "price": closes[i]})
    return {"fast": [{"time": x, "value": round(v, 4)} for x, v in zip(t[slow:], f[slow:])],
            "slow": [{"time": x, "value": round(v, 4)} for x, v in zip(t[slow:], s[slow:])], "crosses": crosses}


def evaluate(bars: List[Bar], tf: str, fast: int = 9, slow: int = 18, kind: str = "ema") -> Optional[dict]:
    """The EMAs now and the crosses of the last 24 hours, from completed bars."""
    if len(bars) < slow + 1:
        return None
    step = timedelta(minutes=TIMEFRAMES[tf])
    closes = [b.close for b in bars]
    f, s = _lines(closes, fast, slow, kind)
    last = bars[-1].timestamp + step
    out = {"price": closes[-1], "bar_close": last, "fast": f[-1], "slow": s[-1],
           "trend": "UP" if f[-1] > s[-1] else "DOWN" if f[-1] < s[-1] else None, "crosses": []}
    for i in range(slow, len(bars)):
        at = bars[i].timestamp + step
        if last - at > timedelta(hours=24):
            continue
        before, now = f[i - 1] - s[i - 1], f[i] - s[i]
        side = "LONG" if before <= 0 < now else "SHORT" if before >= 0 > now else None
        if side:
            out["crosses"].append({"at": at, "side": side, "price": closes[i], "fast": f[i], "slow": s[i]})
    return out


def _iso(v: datetime) -> str:
    return v.astimezone(timezone.utc).isoformat()


class UsdIndex:
    def __init__(self, data_dir: Optional[Path] = DATA_DIR, inst: Instrument = DXY):
        self.dir = data_dir
        self.inst = inst
        self.prefs: Dict = {}
        self.balance = 0.0
        self.positions: List[dict] = []
        self.history: List[dict] = []
        self.actions: Dict[str, str] = {}       # timeframe|cross close -> what was done
        self.sat_out: Optional[str] = None      # side left by a stop loss / target / manual exit: no rejoin until the trend turns
        self.last_join: Optional[str] = None
        self.status: Dict = {}
        self.price: Optional[float] = None
        self.data_time: Optional[datetime] = None
        self.done_close: Optional[datetime] = None
        self.first_read = None
        self.last_fetch = float("-inf")
        self._task: Optional[asyncio.Task] = None

    # ---- saved state
    def load(self, settings) -> None:
        dxy = self.inst.key == "dxy"
        self.prefs = {"timeframe": settings.USD_IX_TIMEFRAME if dxy else self.inst.timeframe,
                      "contracts": settings.USD_IX_CONTRACTS if dxy else 1,
                      "sl_points": settings.USD_IX_SL_POINTS if dxy else self.inst.sl_points,
                      "target_points": settings.USD_IX_TARGET_POINTS if dxy else 0.0,
                      # trailing stop, as in the Paper Trading Terminal: once a trade is trail_start_points in profit
                      # the stop follows trail_points behind the best price, only ever tightening (0 = off). Equal
                      # values put the stop at break-even the moment trailing starts.
                      "trail_start_points": self.inst.sl_points, "trail_points": self.inst.sl_points,
                      "capital": settings.USD_IX_CAPITAL}
        self.balance = float(settings.USD_IX_CAPITAL)
        if self.dir is None:
            return
        try:
            data = json.loads((self.dir / "state.json").read_text())
            self.prefs.update(data.get("prefs") or {})
            self.balance = float(data.get("balance", self.balance))
            self.positions = data.get("positions") or []
            self.actions = data.get("actions") or {}
            self.sat_out = data.get("sat_out")
            self.last_join = data.get("last_join")
        except (OSError, ValueError):
            pass
        try:
            self.history = [json.loads(line) for line in (self.dir / "trade_history.jsonl").read_text().splitlines() if line.strip()]
        except (OSError, ValueError):
            self.history = []

    def _save(self) -> None:
        if self.dir is None:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            if self.actions:                 # keep 5 days back from the newest cross (not the clock: tests replay old days)
                newest = max(k.split("|")[-1] for k in self.actions)
                cutoff = _iso(datetime.fromisoformat(newest) - timedelta(days=5))
                self.actions = {k: v for k, v in self.actions.items() if k.split("|")[-1] >= cutoff}
            tmp = self.dir / "state.json.tmp"
            tmp.write_text(json.dumps({"prefs": self.prefs, "balance": self.balance, "positions": self.positions,
                                       "actions": self.actions, "sat_out": self.sat_out,
                                       "last_join": self.last_join}))
            tmp.replace(self.dir / "state.json")
        except OSError:
            logger.exception("%s: could not save the account", self.inst.strategy)

    def set_prefs(self, **changes) -> dict:
        p = dict(self.prefs)
        for k, v in changes.items():
            if v is None:
                continue
            if k == "timeframe":
                if v not in TIMEFRAMES:
                    raise ValueError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
            elif k == "contracts":
                v = int(v)
                if not 1 <= v <= 20:
                    raise ValueError("contracts must be 1 to 20")
            elif k in ("sl_points", "target_points", "trail_start_points", "trail_points"):
                v = float(v)
                if v < 0 or v > self.inst.max_points:
                    raise ValueError(f"stop loss / target / trail must be 0 to {self.inst.max_points:,g} points (0 = none)")
            elif k == "capital":
                v = float(v)
                if v < self.inst.margin:
                    raise ValueError(f"capital must be at least ${self.inst.margin:,.0f}")
                self.balance += v - float(p.get("capital", v))
            else:
                continue
            p[k] = v
        if p["timeframe"] != self.prefs.get("timeframe"):
            self.done_close, self.first_read, self.status, self.last_fetch = None, None, {}, float("-inf")
        self.prefs = p
        self._save()
        return p

    # ---- account
    def _pnl(self, pos: dict, price: float) -> float:
        sign = 1 if pos["side"] == "LONG" else -1
        return (price - pos["entry_price"]) * sign * pos["contracts"] * self.inst.point_value

    def free_cash(self) -> float:
        return self.balance - sum(p["contracts"] * self.inst.margin for p in self.positions)

    def open(self, side: str, price: float, now: datetime, why: str) -> Optional[dict]:
        n, i = int(self.prefs["contracts"]), self.inst
        if self.free_cash() < n * i.margin + n * i.fee:
            return None
        sl, tgt = float(self.prefs["sl_points"]), float(self.prefs["target_points"])
        sign = 1 if side == "LONG" else -1
        pos = {"id": uuid.uuid4().hex[:8], "symbol": i.symbol, "side": side, "contracts": n, "entry_price": price,
               "stop_loss": round(price - sign * sl, 3) if sl else None, "peak": price, "trailing": False,
               "trail_start_points": float(self.prefs.get("trail_start_points") or 0),
               "trail_points": float(self.prefs.get("trail_points") or 0),
               "target": round(price + sign * tgt, 3) if tgt else None,
               "opened_at": _iso(now), "fees": n * i.fee, "reason": why, "strategy": i.strategy}
        self.balance -= n * i.fee
        self.positions.append(pos)
        self._save()
        logger.info("%s: %s %d %s @ %.3f (%s)", i.strategy, side, n, i.symbol, price, why)
        events.emit("open", account=f"USD Index · {i.name}", pos={**pos, "usd": True, "quantity": n})
        return pos

    def close(self, pos_id: str, price: float, now: datetime, reason: str) -> Optional[dict]:
        pos = next((p for p in self.positions if p["id"] == pos_id), None)
        if pos is None:
            return None
        fee = pos["contracts"] * self.inst.fee
        gross = self._pnl(pos, price)
        self.balance += gross - fee
        self.positions.remove(pos)
        if reason in ("STOP_LOSS", "TRAIL_STOP", "TARGET", "MANUAL_EXIT"):
            self.sat_out = pos["side"]
        trade = {**pos, "exit_price": price, "closed_at": _iso(now), "exit_reason": reason,
                 "fees": pos["fees"] + fee, "pnl": round(gross - pos["fees"] - fee, 2)}
        self.history.append(trade)
        events.emit("exit", account=f"USD Index · {self.inst.name}", pos={**pos, "usd": True, "quantity": pos["contracts"]},
                    qty=pos["contracts"], price=price, reason=reason, pnl=trade["pnl"], partial=False)
        if self.dir is not None:
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                with open(self.dir / "trade_history.jsonl", "a") as fh:
                    fh.write(json.dumps(trade) + "\n")
            except OSError:
                logger.exception("%s: could not record the trade", self.inst.strategy)
        self._save()
        logger.info("%s: closed %s %s @ %.3f (%s) P&L $%.2f", self.inst.strategy, pos["side"], self.inst.symbol, price,
                    reason, trade["pnl"])
        return trade

    def close_all(self, price: float, now: datetime, reason: str, side: Optional[str] = None) -> int:
        ids = [p["id"] for p in self.positions if side is None or p["side"] == side]
        for i in ids:
            self.close(i, price, now, reason)
        return len(ids)

    def trail(self, p: dict, price: float) -> bool:
        """Move a trade's stop behind its best price once it is trail_start_points in profit; True if it moved."""
        pick = lambda k: p[k] if k in p else self.prefs.get(k)       # trades opened before trailing use today's setting
        step, start = float(pick("trail_points") or 0), float(pick("trail_start_points") or 0)
        if not step:
            return False
        long = p["side"] == "LONG"
        peak = p.get("peak", p["entry_price"])
        p["peak"] = peak = max(peak, price) if long else min(peak, price)
        if (peak - p["entry_price"] if long else p["entry_price"] - peak) < start:
            return False
        level = round(peak - step if long else peak + step, 3)
        old = p.get("stop_loss")
        if old is not None and (level <= old if long else level >= old):
            return False                            # a stop only ever tightens
        if not p.get("trailing"):
            events.emit("stop", account=f"USD Index · {self.inst.name}", pos={**p, "usd": True, "quantity": p["contracts"]},
                        stop=level, why=f"trailing started ({step:g} pts behind the best price)")
        p["stop_loss"], p["trailing"] = level, True
        logger.info("%s: trailing stop on the %s moved to %.3f (best %.3f)", self.inst.strategy, BS[p["side"]], level, peak)
        return True

    def check_exits(self, price: float, now: datetime) -> None:
        moved = False
        for p in list(self.positions):
            long = p["side"] == "LONG"
            if p.get("stop_loss") is not None and (price <= p["stop_loss"] if long else price >= p["stop_loss"]):
                self.close(p["id"], price, now, "TRAIL_STOP" if p.get("trailing") else "STOP_LOSS")
                continue
            moved = self.trail(p, price) or moved
            if p.get("stop_loss") is not None and (price <= p["stop_loss"] if long else price >= p["stop_loss"]):
                self.close(p["id"], price, now, "TRAIL_STOP")
            elif p.get("target") is not None and (price >= p["target"] if long else price <= p["target"]):
                self.close(p["id"], price, now, "TARGET")
        if moved:
            self._save()

    # ---- the strategy
    def _key(self, at: datetime) -> str:
        return f"{self.prefs['timeframe']}|{_iso(at)}"

    async def tick(self, settings, now: Optional[datetime] = None, fetcher=None) -> None:
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        fetcher = fetcher or (lambda tf: fetch(tf, self.inst.yahoo))
        is_open = market_open(now, self.inst.hours)              # closed: the price is still read now and then, for the panel
        if time.monotonic() - self.last_fetch < (REFETCH_SECONDS if is_open else 300):
            return
        self.last_fetch = time.monotonic()
        tf = self.prefs["timeframe"]
        try:
            data = await fetcher(tf)
        except Exception as exc:
            self.status = {**self.status, "error": f"Yahoo {self.inst.symbol} prices unavailable: {str(exc)[:150]}"}
            return
        self.price, self.data_time = float(data["price"]), data["data_time"]
        ev = evaluate(data["bars"], tf, *self.inst.lines(settings))
        self.status = {**ev, "error": None} if ev else {"error": "not enough candles yet"}
        if not is_open or ev is None:
            return
        self.check_exits(self.price, now)
        if ev["bar_close"] == self.done_close:
            return
        b = data["bars"][-1]
        read = (tf, ev["bar_close"], b.high, b.low, b.close)
        if self.first_read != read:
            self.first_read = read
            return                              # act only when the next read is the same
        self.done_close = ev["bar_close"]
        for x in ev["crosses"]:
            key = self._key(x["at"])
            if x["at"] != ev["bar_close"] or key in self.actions:
                continue
            if now - x["at"] > timedelta(seconds=FRESH_SECONDS):
                self.actions[key] = "too old to trade (TradePilot was off or busy)"
            else:
                self.actions[key] = self._act(settings, x, now)
            logger.info("%s %s cross at %.3f: %s", self.inst.strategy, x["side"], x["price"], self.actions[key])
            fast, slow, kind = self.inst.lines(settings)
            events.emit("signal", strategy=f"USD Index · {self.inst.name}", symbol=self.inst.symbol, underlying=None,
                        side=BS[x["side"]], price=x["price"], at=x["at"], action=self.actions[key],
                        detail=f"EMA {fast} crossed {'above' if x['side'] == 'LONG' else 'below'} {kind.upper()} {slow}")
        self._catch_up(ev, now)
        self._join(settings, ev, now)
        self._save()

    def _act(self, settings, x: dict, now: datetime) -> str:
        side, other = x["side"], "SHORT" if x["side"] == "LONG" else "LONG"
        if any(p["side"] == side for p in self.positions):
            return f"already in a {BS[side]}"
        done = ""
        if self.close_all(self.price, now, "CROSS", other):
            done = f"closed the {BS[other]}, "
        if not self.active:
            return f"{done}no entry: this market was closed from its panel"
        if not settings.USD_IX_ENABLED:
            return f"{done}no entry: the strategy is off"
        if not settings.ENABLE_AUTO_PAPER_TRADING:
            return f"{done}no entry: auto trading is paused"
        pos = self.open(side, self.price, now, f"EMA cross {side.lower()}")
        if pos is None:
            return f"{done}no entry: not enough free cash (${self.free_cash():,.0f})"
        return f"{done}{BS[side]} {pos['contracts']} contract(s) @ {pos['entry_price']:.{self.inst.decimals}f}"

    def _join(self, settings, ev: dict, now: datetime) -> None:
        """With nothing held, enter on the side of the current trend (no cross needed)."""
        want = {"UP": "LONG", "DOWN": "SHORT"}.get(ev["trend"])
        if self.sat_out and self.sat_out != want:
            self.sat_out = None                 # the trend turned: free to join again
        if (self.positions or not want or want == self.sat_out or not self.active or not settings.USD_IX_ENABLED
                or not settings.ENABLE_AUTO_PAPER_TRADING):
            return
        pos = self.open(want, self.price, now, f"joined the {want.lower()} trend")
        if pos is not None:
            self.last_join = (f"{_iso(now)}|joined the {'up' if want == 'LONG' else 'down'} trend: {BS[want]} "
                              f"{pos['contracts']} contract(s) @ {pos['entry_price']:.{self.inst.decimals}f}")
            logger.info("%s: %s", self.inst.strategy, self.last_join.split("|")[1])

    def _catch_up(self, ev: dict, now: datetime) -> None:
        """Close a trade left on the wrong side by a cross that was missed while TradePilot was off."""
        want = {"UP": "LONG", "DOWN": "SHORT"}.get(ev["trend"])
        if not want or not any(p["side"] != want for p in self.positions):
            return
        other = "SHORT" if want == "LONG" else "LONG"
        self.close_all(self.price, now, "CROSS", other)
        missed = [x for x in ev["crosses"] if x["side"] == want]
        if missed and self._key(missed[-1]["at"]) not in self.actions:
            self.actions[self._key(missed[-1]["at"])] = f"closed the {BS[other]} late (this cross was missed while TradePilot was off or the Mac asleep)"

    @property
    def active(self) -> bool:
        """False once the panel's Close button stopped this market: no new trades until Resume."""
        return bool(self.prefs.get("active", True))

    def halt(self) -> str:
        """The panel's Close: close every open trade here at the current price and take no new ones."""
        if self.positions and self.price is None:
            raise ValueError(f"no {self.inst.symbol} price yet: try again in a few seconds")
        now = datetime.now(timezone.utc)
        trades = [self.close(p["id"], self.price, now, "PANEL_CLOSED") for p in list(self.positions)]
        self.prefs["active"] = False
        self._save()
        logger.info("%s: closed from the panel (%d trade(s) closed); no new trades", self.inst.strategy, len(trades))
        booked = sum(t["pnl"] for t in trades if t)
        return (f"{self.inst.symbol} closed: {len(trades)} open trade(s) closed"
                + (f" (P&L ${booked:,.2f})" if trades else "") + "; no new trades until you resume.")

    def resume(self) -> str:
        self.prefs["active"] = True
        self._save()
        logger.info("%s: resumed from the panel", self.inst.strategy)
        return f"{self.inst.symbol} resumed: it joins the current trend at the next confirmed candle."

    def manual_exit(self, pos_id: str) -> str:
        if self.price is None:
            raise ValueError(f"no {self.inst.symbol} price yet")
        trade = self.close(pos_id, self.price, datetime.now(timezone.utc), "MANUAL_EXIT")
        if trade is None:
            raise ValueError("no such open position")
        return (f"Closed the {BS[trade['side']]} {self.inst.symbol} @ {trade['exit_price']:.{self.inst.decimals}f}: "
                f"P&L ${trade['pnl']:,.2f}")

    # ---- background loop (independent of Upstox)
    def start(self, settings) -> None:
        self.load(settings)

        async def run():
            while True:
                try:
                    await self.tick(settings)
                except Exception:
                    logger.exception("%s tick failed", self.inst.strategy)
                await asyncio.sleep(TICK_SECONDS)
        self._task = asyncio.create_task(run())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()

    # ---- for the panel
    def snapshot(self, settings, now: Optional[datetime] = None) -> dict:
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        i = self.inst
        r3 = lambda v: round(v, max(i.decimals, 3)) if v is not None else None
        s, price = self.status, self.price
        crosses = [{"at": _iso(x["at"]), "side": x["side"], "price": r3(x["price"]),
                    "action": self.actions.get(self._key(x["at"]))
                    or ("being confirmed" if now - x["at"] < timedelta(seconds=FRESH_SECONDS)
                        else "came while TradePilot was not running")}
                   for x in s.get("crosses", [])]
        # invested = the money set aside for the trade (margin); value = what the contracts control (notional)
        inv = lambda t: round(t["contracts"] * i.margin, 2)
        value = lambda t, px: round(px * t["contracts"] * i.point_value, 2) if px else None
        positions = [{**p, "current_price": price, "pnl": round(self._pnl(p, price) - p["fees"], 2) if price else None,
                      "invested": inv(p), "entry_value": value(p, p["entry_price"]), "value": value(p, price)}
                     for p in self.positions]
        unreal = sum(p["pnl"] or 0 for p in positions)
        today = now.astimezone(IST).date().isoformat()
        realized = sum(t["pnl"] for t in self.history)
        today_pnl = sum(t["pnl"] for t in self.history
                        if datetime.fromisoformat(t["closed_at"]).astimezone(IST).date().isoformat() == today)
        wins = [t for t in self.history if t["pnl"] > 0]
        capital = float(self.prefs.get("capital", settings.USD_IX_CAPITAL))
        return {"enabled": settings.USD_IX_ENABLED, "active": self.active, "market_open": market_open(now, i.hours),
                "instrument": i.key, "symbol": i.symbol, "name": i.name, "source": i.source, "contract": i.contract,
                "hours": "24 x 7" if i.hours == "24x7" else "Sun 18:00 - Fri 17:00 New York, 1-hour break daily",
                "decimals": i.decimals, "max_points": i.max_points, "live": i.hours == "24x7",
                "price": r3(price), "data_time": _iso(self.data_time) if self.data_time else None,
                "fast_len": i.lines(settings)[0], "slow_len": i.lines(settings)[1], "slow_kind": i.slow_kind,
                "fast": r3(s.get("fast")), "slow": r3(s.get("slow")), "trend": s.get("trend"),
                "bar_close": _iso(s["bar_close"]) if s.get("bar_close") else None, "error": s.get("error"),
                "timeframe": self.prefs["timeframe"],
                "timeframes": [{"value": k, "backtest": i.backtest.get(k, "")} for k in TIMEFRAMES],
                "settings": {k: self.prefs[k] for k in ("contracts", "sl_points", "target_points", "trail_start_points",
                                                        "trail_points", "capital")},
                "point_value": i.point_value, "fee": i.fee, "margin": i.margin,
                "crosses": crosses, "sat_out": self.sat_out,
                "last_join": ({"at": self.last_join.split("|")[0], "action": self.last_join.split("|")[1],
                               "side": "LONG" if "up trend" in self.last_join else "SHORT"}
                              if self.last_join else None),
                "account": {"capital": capital, "balance": round(self.balance, 2),
                            "equity": round(self.balance + unreal, 2), "free_cash": round(self.free_cash(), 2),
                            "invested": round(sum(p["invested"] for p in positions), 2),
                            "exposure": round(sum(p["value"] or 0 for p in positions), 2),
                            "realized": round(realized, 2), "unrealized": round(unreal, 2),
                            "today": round(today_pnl + unreal, 2), "trades": len(self.history),
                            "win_rate": round(100 * len(wins) / len(self.history), 1) if self.history else None},
                "positions": positions,
                "history": [{**t, "invested": inv(t), "entry_value": value(t, t["entry_price"]),
                             "return_pct": round(100 * t["pnl"] / inv(t), 2) if inv(t) else None}
                            for t in list(reversed(self.history))[:300]]}


usd_index = UsdIndex()                                       # DXY: no longer runs; its record stays in data/usd_index/
nq_usd = UsdIndex(DATA_DIR / "nq", NQ)
btc_usd = UsdIndex(DATA_DIR / "btc", BTC)
eth_usd = UsdIndex(DATA_DIR / "eth", ETH)
xau_usd = UsdIndex(DATA_DIR / "xau", XAU)
MARKETS = {"nq": nq_usd, "btc": btc_usd, "eth": eth_usd, "xau": xau_usd}         # the markets that run
