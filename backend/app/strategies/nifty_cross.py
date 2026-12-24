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
21 Dec 2026, 9/50 with half sold at +10% as this account trades: 5m +Rs 23k, PF 1.12 (+Rs 87k without the half);
3m -Rs 80k; 15m -Rs 3k; 30m -Rs 2k; 1h +Rs 33k on 37 trades. Buying from 09:20 instead of 10:00: 5m about zero.
25 Dec 2026, Jan 2023 - Dec 2026, half-selling off: 15m 9/50 +Rs 1.47L, PF 1.42, up in all four calendar years but
-Rs 5k over Oct 2025 - Oct 2026; 5m 9/50 +Rs 35k; 5m 9/18 -Rs 3.18L (-Rs 5.88L with the half). The half cost money on
all 20 settings tried, so this account no longer sells it.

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
# Jan 2023 - Dec 2026 backtest of the rules as traded (EMA 9 / SMA 50, from 10:00, SL 30%, no half-selling, premiums
# modelled, 1 lot, after charges), shown with the choice. Run 25 Dec 2026. EMA 9 / SMA 18 on 5m lost in all four years.
BACKTEST = {"3m": "-₹91k", "5m": "+₹35k", "15m": "+₹1.47L", "30m": "+₹92k", "1h": "+₹85k (only 130 trades)"}
SESSION_START = 9 * 60 + 15  # NSE candles start at 09:15
CANDLES = 150
SETTINGS_CHANGED = "came before you changed this panel's settings"
# What the panel can change: name -> setting. BACKTEST above was run on these starting values only.
RULES = {"fast": "NIFTY_XO_FAST", "slow": "NIFTY_XO_SLOW", "first_entry": "NIFTY_XO_FIRST_ENTRY",
         "last_entry": "NIFTY_XO_LAST_ENTRY", "exit": "NIFTY_XO_EXIT"}
BACKTESTED = {"fast": 9, "slow": 50, "first_entry": "10:00", "last_entry": "15:00", "exit": "15:15"}
FAST_RANGE, SLOW_RANGE = (2, 100), (5, 200)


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


def candles_needed(settings) -> int:
    """Enough candles for the SMA to be ready before today's first one, on every timeframe."""
    return max(CANDLES, settings.NIFTY_XO_SLOW + 150)


def rules(settings) -> dict:
    return {k: getattr(settings, name) for k, name in RULES.items()}


def check_rules(settings, new: dict) -> dict:
    """The current EMA / SMA lengths and times with `new` applied. Raises ValueError with a readable message."""
    out = {**rules(settings), **{k: v for k, v in new.items() if k in RULES and v is not None}}
    try:
        for k in ("fast", "slow"):
            if isinstance(out[k], bool) or int(out[k]) != out[k]:
                raise ValueError
            out[k] = int(out[k])
    except (TypeError, ValueError):
        raise ValueError("EMA and SMA lengths must be whole numbers.")
    for k, name, (lo, hi) in (("fast", "EMA", FAST_RANGE), ("slow", "SMA", SLOW_RANGE)):
        if not lo <= out[k] <= hi:
            raise ValueError(f"{name} length must be between {lo} and {hi}.")
    if out["fast"] >= out["slow"]:
        raise ValueError(f"The EMA ({out['fast']}) must be shorter than the SMA ({out['slow']}).")
    try:
        t = {k: hhmm(out[k]) for k in ("first_entry", "last_entry", "exit")}
        limits = {"cutoff": hhmm(settings.ENTRY_CUTOFF), "eod": hhmm(settings.OPTION_EOD_EXIT)}
    except (AttributeError, TypeError, ValueError):
        raise ValueError("Times must look like 10:00.")
    out.update({k: v.strftime("%H:%M") for k, v in t.items()})
    if t["first_entry"] < hhmm("09:20"):
        raise ValueError("Buying can start at 09:20 at the earliest (the first 5-minute candle's close).")
    if t["last_entry"] > limits["cutoff"]:
        raise ValueError(f"Buying must stop by {settings.ENTRY_CUTOFF}, TradePilot's last entry time.")
    if t["first_entry"] >= t["last_entry"]:
        raise ValueError("The buying start must be before the buying end.")
    if t["exit"] <= t["last_entry"]:
        raise ValueError("The square-off must be after the buying end.")
    if t["exit"] > limits["eod"]:
        raise ValueError(f"The square-off must be {settings.OPTION_EOD_EXIT} or earlier.")
    return out


def load_rules(settings, path) -> None:
    """The EMA / SMA lengths and times saved from the dashboard, else the .env values."""
    try:
        saved = json.loads(path.read_text())
        new = check_rules(settings, saved)
    except (OSError, ValueError, AttributeError):
        return
    for k, v in new.items():
        setattr(settings, RULES[k], v)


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
    since: Optional[datetime] = None         # when the candles or lines were last changed from the panel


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
        candles = await provider.historical.get_candles(KEY, timeframe=settings.NIFTY_XO_TIMEFRAME, limit=candles_needed(settings))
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
        self.state = State(expiries=self.state.expiries, since=datetime.now(IST))
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"timeframe": tf}))

    def set_rules(self, settings, new: dict, path=None, now: Optional[datetime] = None) -> dict:
        """Change the EMA / SMA lengths, the buying times or the square-off (kept across restarts). New lengths
        work the lines out again, so an earlier cross is never traded late; an open trade is kept until the next
        opposite cross, its stop loss or the square-off."""
        before, after = rules(settings), check_rules(settings, new)
        for k, v in after.items():
            setattr(settings, RULES[k], v)
        if (before["fast"], before["slow"]) != (after["fast"], after["slow"]):
            self.state = State(expiries=self.state.expiries, since=now or datetime.now(IST))
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(after))
        logger.info("NIFTY_XO rules set to EMA %d / SMA %d, buys %s-%s, square-off %s", after["fast"], after["slow"],
                    after["first_entry"], after["last_entry"], after["exit"])
        return after

    def _missed(self, settings, x) -> str:
        """Why a cross that was not acted on was missed."""
        if self.state.since and x["at"] < self.state.since:
            return SETTINGS_CHANGED
        return no_login.reason(x["at"], settings.NIFTY_XO_FIRST_ENTRY, settings.NIFTY_XO_LAST_ENTRY)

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
                            or self._missed(settings, x)})
        return {"enabled": settings.NIFTY_XO_ENABLED, "active": self.active, "market_open": market_open(now), "settings": cfg.as_dict(),
                "timeframe": settings.NIFTY_XO_TIMEFRAME,
                "timeframes": [{"value": k, "backtest": BACKTEST[k]} for k in TIMEFRAMES], "fast": settings.NIFTY_XO_FAST, "slow": settings.NIFTY_XO_SLOW,
                "first_entry": settings.NIFTY_XO_FIRST_ENTRY, "last_entry": settings.NIFTY_XO_LAST_ENTRY,
                "exit": settings.NIFTY_XO_EXIT, "backtested": BACKTESTED, "is_backtested": rules(settings) == BACKTESTED,
                "phase": phase, "error": s.get("error"),
                "price": r2(s.get("price")), "ema": r2(s.get("ema")), "sma": r2(s.get("sma")), "trend": s.get("trend"),
                "bar_close": s["bar_close"].isoformat() if s.get("bar_close") else None, "crosses": crosses,
                "option_expiry": pick_expiry(st.expiries, now, cfg.min_days, cfg.expiry_mode)}


nifty_cross = NiftyCross()
