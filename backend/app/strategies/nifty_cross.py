"""
NIFTY EMA / SMA crossover. PAPER ONLY: this account is never attached to Live Trading, and
brokers/live.py refuses the strategy as well.

NIFTY candles (NIFTY_XO_TIMEFRAME, 15m by default), EMA NIFTY_XO_FAST (9) and SMA NIFTY_XO_SLOW (50; 18 before 11 Dec 2026)
of the closes, worked out over the last few days so the lines carry on from yesterday:
  Bullish cross   a candle closes with the EMA above the SMA, the one before at or below it
                  -> close a put held by this strategy, buy the ATM call
  Bearish cross   the EMA closes below the SMA after being at or above it
                  -> close a call held, buy the ATM put
A cross closes the opposite trade at any time of day; it buys only between NIFTY_XO_FIRST_ENTRY and
NIFTY_XO_LAST_ENTRY (candle close). A same-side trade already held is kept. Other exits: the stop
loss on the premium, an optional target, and NIFTY_XO_EXIT (intraday).

Oct 2025 - Oct 2026 backtest (premiums modelled): 15m from 10:00, SL 30% +Rs 88k, PF 1.41, 1.4 trades
a day; 5m -Rs 89k to -Rs 1L; 3m -Rs 3.5L; 30m -Rs 24k; 1h +Rs 4k. Pick it on the panel.
11 Dec 2026, same rules, EMA 9 / SMA 50 (per lot): 5m +Rs 84k, PF 1.33 (best; 9/18 lost Rs 1.03L there); 3m -Rs 8k;
15m -Rs 19k (9/18 +Rs 79k); 30m +Rs 8k; 1h +Rs 29k on only 25 trades.

The day's crosses come from the candles alone, so a restart never trades an old one, and a candle
counts only once its final price is confirmed (see mcx_chandelier).
"""

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Dict, List, Optional

from app.paper_trading import events
from app.paper_trading.engine import opened_before
from app.paper_trading.manual import IST, buy_option, market_open
from app.strategies.mcx_chandelier import FRESH_SECONDS, REFETCH_SECONDS, SETTLE_SECONDS, McxSettings
from app.strategies.missed import no_login
from app.strategies.nifty_break import KEY, SYMBOL, hhmm, pick_expiry

logger = logging.getLogger("tradepilot")

STRATEGY = "NIFTY_XO"
TIMEFRAMES = {"3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60}
# Oct 2025 - Oct 2026 backtest (EMA 9 / SMA 50, from 10:00, SL 30%, premiums modelled, 1 lot), shown with the choice
BACKTEST = {"3m": "-₹8k", "5m": "+₹84k (best)", "15m": "-₹19k", "30m": "+₹8k", "1h": "+₹29k (25 trades)"}
SESSION_START = 9 * 60 + 15  # NSE candles start at 09:15
CANDLES = 150


def default_settings(settings) -> SimpleNamespace:
    """This account's starting values, in the names McxSettings expects."""
    return SimpleNamespace(MCX_CE_LOTS=settings.NIFTY_XO_LOTS, MCX_CE_CAPITAL=settings.NIFTY_XO_CAPITAL,
                           MCX_CE_SL_PCT=settings.NIFTY_XO_SL_PCT,
                           MCX_CE_MIN_DAYS_TO_EXPIRY=settings.NIFTY_XO_MIN_DAYS_TO_EXPIRY)


def minutes(settings) -> int:
    return TIMEFRAMES.get(settings.NIFTY_XO_TIMEFRAME, 15)


def bar_close(now: datetime, mins: int) -> datetime:
    """The latest candle close at or before `now`, with candles counted from 09:15 (09:15, 09:45, ... for 30m;
    09:15, 10:15, ... for 1h). Same as the clock for 3m, 5m and 15m."""
    now = now.astimezone(IST)
    m = now.hour * 60 + now.minute
    b = SESSION_START + (m - SESSION_START) // mins * mins if m >= SESSION_START else m - m % mins
    return now.replace(hour=b // 60, minute=b % 60, second=0, microsecond=0)


def load_timeframe(settings, path) -> None:
    """The timeframe picked in the dashboard (saved next to the account), else the .env value."""
    try:
        tf = json.loads(path.read_text()).get("timeframe")
    except (OSError, ValueError):
        return
    if tf in TIMEFRAMES:
        settings.NIFTY_XO_TIMEFRAME = tf


def ema(values: List[float], length: int) -> List[float]:
    out, e, k = [], None, 2.0 / (length + 1)
    for v in values:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def sma(values: List[float], length: int) -> List[Optional[float]]:
    out, run = [], 0.0
    for i, v in enumerate(values):
        run += v
        if i >= length:
            run -= values[i - length]
        out.append(run / length if i >= length - 1 else None)
    return out


def evaluate(bars, settings) -> Optional[dict]:
    """The latest day's EMA / SMA and crosses, from completed bars (oldest first). None if too few bars."""
    fast, slow = settings.NIFTY_XO_FAST, settings.NIFTY_XO_SLOW
    if len(bars) < slow + 1:
        return None
    tf = timedelta(minutes=minutes(settings))
    closes = [b.close for b in bars]
    e, s = ema(closes, fast), sma(closes, slow)
    at = [b.timestamp.astimezone(IST) for b in bars]
    day = at[-1].date()
    out = {"day": day.isoformat(), "price": closes[-1], "bar_close": at[-1] + tf, "ema": e[-1], "sma": s[-1],
           "trend": "UP" if e[-1] > s[-1] else "DOWN" if e[-1] < s[-1] else None, "crosses": []}
    for i in range(1, len(bars)):
        if at[i].date() != day or s[i - 1] is None:
            continue
        before, now = e[i - 1] - s[i - 1], e[i] - s[i]
        side = "CE" if before <= 0 < now else "PE" if before >= 0 > now else None
        if side:
            out["crosses"].append({"at": at[i] + tf, "side": side, "price": closes[i], "ema": e[i], "sma": s[i]})
    return out


@dataclass
class State:
    done_close: Optional[datetime] = None
    last_fetch: float = 0.0
    first_read: Optional[tuple] = None
    status: Dict = field(default_factory=dict)
    actions: Dict[str, str] = field(default_factory=dict)
    expiries: List[str] = field(default_factory=list)


class NiftyCross:
    def __init__(self):
        self.state = State()
        self.cfg: Optional[McxSettings] = None
        self.active = True                  # False once the panel's Close button stopped it: no new trades
        self.panel_path = None              # where that choice is kept across restarts

    # ---- the panel's Close / Resume
    def load_active(self, path) -> None:
        self.panel_path = path
        try:
            self.active = bool(json.loads(path.read_text()).get("active", True))
        except (OSError, ValueError):
            self.active = True

    def _save_active(self) -> None:
        if self.panel_path is None:
            return
        try:
            self.panel_path.parent.mkdir(parents=True, exist_ok=True)
            self.panel_path.write_text(json.dumps({"active": self.active}))
        except OSError:
            logger.exception("NIFTY_XO: could not save the Close / Resume choice")

    def halt(self, engine) -> str:
        """Close every open NIFTY cross trade now (through the engine, so a live trade gets its exit order too)
        and take no new ones until resume()."""
        closed = engine.close_positions_where(self._mine, "PANEL_CLOSED")
        self.active = False
        self._save_active()
        logger.info("NIFTY_XO: closed from the panel (%d trade(s) closed); no new trades", closed)
        return f"NIFTY EMA/SMA Cross closed: {closed} open trade(s) closed; no new trades until you resume."

    def resume(self) -> str:
        self.active = True
        self._save_active()
        logger.info("NIFTY_XO: resumed from the panel")
        return "NIFTY EMA/SMA Cross resumed: it buys again at the next confirmed cross."

    @staticmethod
    def _mine(p: dict) -> bool:
        return p.get("strategy") == STRATEGY

    def held(self, engine) -> List[dict]:
        return [p for p in engine.positions.values() if p["status"] == "OPEN" and self._mine(p)]

    async def tick(self, provider, engine, settings, now: Optional[datetime] = None) -> None:
        now = (now or datetime.now(IST)).astimezone(IST)
        if not market_open(now):
            return
        no_login.note(provider, now)         # no Upstox login: the panel says so for a missed signal
        today = now.date().isoformat()
        closed = engine.close_positions_where(
            lambda p: self._mine(p) and (now.time() >= hhmm(settings.NIFTY_XO_EXIT) or opened_before(p, today)), "EOD_CLOSE")
        if closed:
            logger.info("NIFTY_XO square-off: closed %d position(s)", closed)
        if not settings.NIFTY_XO_ENABLED or not self.active or now.time() >= hhmm(settings.NIFTY_XO_EXIT):
            return
        close = bar_close(now, minutes(settings))
        st = self.state
        if (now - close < timedelta(seconds=SETTLE_SECONDS) or st.done_close == close
                or time.monotonic() - st.last_fetch < REFETCH_SECONDS):
            return
        st.last_fetch = time.monotonic()
        try:
            await self._check(provider, engine, settings, st, now, close)
        except Exception as exc:
            logger.exception("NIFTY_XO check failed")
            st.status["error"] = str(exc)[:200]

    async def _check(self, provider, engine, settings, st, now, close) -> None:
        if not st.expiries or st.expiries[0] < now.date().isoformat():
            st.expiries = sorted(await provider.options.get_expiries(KEY))
        tf = timedelta(minutes=minutes(settings))
        candles = await provider.historical.get_candles(KEY, timeframe=settings.NIFTY_XO_TIMEFRAME, limit=CANDLES)
        bars = sorted((c for c in candles if c.timestamp.astimezone(IST) + tf <= now), key=lambda c: c.timestamp)
        ev = evaluate(bars, settings)
        if ev is None:
            st.status, st.done_close = {"error": "not enough candles yet"}, close
            return
        st.status = {**ev, "error": None}
        if ev["bar_close"] < close:
            if now - close > timedelta(seconds=FRESH_SECONDS):
                st.done_close = close
            return
        b = bars[-1]
        read = (ev["bar_close"], b.high, b.low, b.close)
        if st.first_read != read:
            st.first_read = read
            return                           # act only when the next read is the same
        st.done_close = close
        for x in ev["crosses"]:
            if x["at"] != ev["bar_close"]:
                continue
            key = x["at"].isoformat()
            if now - x["at"] > timedelta(seconds=FRESH_SECONDS):
                st.actions[key] = "too old to trade (TradePilot was busy or restarting)"
            else:
                st.actions[key] = await self._act(provider, engine, settings, x, now)
            logger.info("NIFTY_XO %s cross at %.2f: %s", x["side"], x["price"], st.actions[key])
            events.emit("signal", strategy="NIFTY EMA/SMA Cross", symbol="NIFTY", underlying="NIFTY", side=x["side"],
                        price=x["price"], at=x["at"], action=st.actions[key],
                        detail=f"EMA {settings.NIFTY_XO_FAST} crossed {'above' if x['side'] == 'CE' else 'below'} SMA {settings.NIFTY_XO_SLOW}")

    async def _act(self, provider, engine, settings, x, now) -> str:
        side, cfg = x["side"], self.cfg or McxSettings(None, default_settings(settings))
        if not self.active:
            return "no buy: closed from its panel"
        held = self.held(engine)
        if any(p["symbol"].endswith(side) for p in held):
            return f"already holding a {side}"
        done = ""
        if held:                                 # the opposite trade ends at this cross
            ids = {p["id"] for p in held}
            engine.close_positions_where(lambda p: p["id"] in ids, "CROSS")
            done = f"closed the {'PE' if side == 'CE' else 'CE'}, "
        t = x["at"].time()
        if t < hhmm(settings.NIFTY_XO_FIRST_ENTRY) or t > hhmm(settings.NIFTY_XO_LAST_ENTRY):
            return f"{done}no buy: outside {settings.NIFTY_XO_FIRST_ENTRY}-{settings.NIFTY_XO_LAST_ENTRY}"
        if not (settings.ENABLE_AUTO_PAPER_TRADING and engine.risk_manager.is_trading_allowed):
            return f"{done}not bought: auto trading is paused"
        exp = pick_expiry(self.state.expiries, now, cfg.min_days, cfg.expiry_mode)
        if exp is None:
            return f"{done}not bought: no option expiry for the {cfg.expiry_mode.lower()} setting"
        chain = await provider.options.get_option_chain(KEY, exp)
        spot = float((chain[0].get("underlying_spot_price") if chain else 0) or x["price"])
        strikes = [float(r["strike_price"]) for r in chain if r.get("strike_price")]
        if not strikes:
            return f"{done}not bought: no option chain"
        strike = min(strikes, key=lambda k: abs(k - spot))
        try:
            res = await buy_option(provider, engine, SYMBOL, exp, strike, side, cfg.lots, cfg.sl_pct,
                                   cfg.target_pct or None, False, settings, now=now, strategy=STRATEGY,
                                   capital_per_trade=cfg.amount if cfg.mode == "AMOUNT" else None)
        except ValueError as exc:
            return f"{done}not bought: {exc}"
        return f"{done}bought {res['symbol']} x{res['lots']} lot(s) @ {res['fill_price']}"

    def set_timeframe(self, settings, tf: str, path=None) -> None:
        """Switch candle size. Today's crosses are worked out again on the new candles; an open trade is
        kept until the next opposite cross, its stop loss or the square-off."""
        if tf not in TIMEFRAMES:
            raise ValueError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
        settings.NIFTY_XO_TIMEFRAME = tf
        self.state = State(expiries=self.state.expiries)
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"timeframe": tf}))

    def snapshot(self, settings, engine, now: Optional[datetime] = None) -> dict:
        now = (now or datetime.now(IST)).astimezone(IST)
        cfg = self.cfg or McxSettings(None, default_settings(settings))
        st = self.state
        s = st.status if st.status.get("day") in (None, now.date().isoformat()) else {}
        t = now.time()
        if s.get("error"):
            phase = "ERROR"
        elif not market_open(now):
            phase = "CLOSED"
        elif t > (datetime.combine(now.date(), hhmm(settings.NIFTY_XO_LAST_ENTRY)) + timedelta(seconds=FRESH_SECONDS)).time():
            phase = "DONE"
        else:
            phase = "WATCHING"
        r2 = lambda v: round(v, 2) if v is not None else None
        crosses = []
        for x in s.get("crosses", []):
            key = x["at"].isoformat()
            if key not in st.actions and now - x["at"] < timedelta(seconds=120):
                continue                     # still being confirmed
            crosses.append({"at": key, "side": x["side"], "price": r2(x["price"]), "ema": r2(x["ema"]),
                            "sma": r2(x["sma"]), "action": st.actions.get(key)
                            or no_login.reason(x["at"], settings.NIFTY_XO_FIRST_ENTRY, settings.NIFTY_XO_LAST_ENTRY)})
        return {"enabled": settings.NIFTY_XO_ENABLED, "active": self.active, "market_open": market_open(now), "settings": cfg.as_dict(),
                "timeframe": settings.NIFTY_XO_TIMEFRAME,
                "timeframes": [{"value": k, "backtest": BACKTEST[k]} for k in TIMEFRAMES], "fast": settings.NIFTY_XO_FAST, "slow": settings.NIFTY_XO_SLOW,
                "first_entry": settings.NIFTY_XO_FIRST_ENTRY, "last_entry": settings.NIFTY_XO_LAST_ENTRY,
                "exit": settings.NIFTY_XO_EXIT, "phase": phase, "error": s.get("error"),
                "price": r2(s.get("price")), "ema": r2(s.get("ema")), "sma": r2(s.get("sma")), "trend": s.get("trend"),
                "bar_close": s["bar_close"].isoformat() if s.get("bar_close") else None, "crosses": crosses,
                "option_expiry": pick_expiry(st.expiries, now, cfg.min_days, cfg.expiry_mode)}


nifty_cross = NiftyCross()
