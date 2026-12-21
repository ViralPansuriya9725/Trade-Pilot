"""
MCX EMA 9 / SMA 50 crossover (EMA 18 before 11 Dec 2026), one commodity at a time, inside a price range you set. PAPER ONLY: this
account is never attached to Live Trading, and brokers/live.py refuses the strategy as well.

Candles (MCX_XO_TIMEFRAME, 1h by default; 1m, 3m, 5m, 15m, 30m or 4h from the panel) of the future the option follows:
  Bullish cross   a candle closes with EMA MCX_XO_FAST above the MCX_XO_SLOW line (SMA, or EMA with
                  MCX_XO_SLOW_KIND=ema), the one before at or below
                  -> close a put held by this strategy, buy the ATM call
  Bearish cross   the fast EMA closes below the slow one after being at or above it
                  -> close a call held, buy the ATM put
Price range     a new trade is bought only while the cross candle's close is inside the commodity's
                range (low / high set on the panel; blank = no limit). An opposite cross still closes
                a trade held, inside the range or not.
A cross closes the opposite trade at any time; it buys only between MCX_XO_FIRST_ENTRY and
MCX_XO_LAST_ENTRY (candle close). A same-side trade already held is kept. Other exits: the stop loss on
the premium, an optional target, the option's expiry day (MCX_EXPIRY_EXIT) and, with MCX_XO_CARRY off,
MCX_XO_EXIT the same night.

Dec 2026 backtest on futures (Apr/Jun - Dec 2026, premiums modelled), GOLDM + SILVERM held overnight:
1h +Rs 5.2L (PF ~1.9), 30m +Rs 3.9L, 15m +Rs 3.3L; squared off each night every timeframe lost; CRUDEOIL
lost every way (traded anyway by choice). A guide only: most of the profit came from a few big trends.
11 Dec 2026, EMA 9 / SMA 50 vs EMA 9 / 18, GOLDM + SILVERM + CRUDEOIL held overnight (Apr/Jul/Aug - Dec 2026):
1h +Rs 3.4L vs +Rs 2.2L, 30m +Rs 1.8L vs +Rs 0.2L, 15m about equal (+Rs 0.5L); crude still lost.

The crosses come from the candles alone, so a restart never trades an old one, and a candle counts only
once its final price is confirmed (see mcx_chandelier).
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
from app.paper_trading.mcx import IST, buy_option, fetch_quotes, market_open, mcx_master
from app.strategies.mcx_chandelier import (FRESH_SECONDS, REFETCH_SECONDS, SETTLE_SECONDS, McxChandelier, McxSettings,
                                           bar_close_now, pick_expiry)
from app.strategies.missed import no_login
from app.strategies.mcx_range import hhmm
from app.strategies.nifty_cross import ema, sma

logger = logging.getLogger("tradepilot")

STRATEGY = "MCX_XO"
TIMEFRAMES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}   # MCX candles start at 09:00
BACKTEST = {"1m": "not backtested", "3m": "not backtested", "5m": "not backtested (no 5m history)", "15m": "+₹0.5L",
            "30m": "+₹1.8L", "1h": "+₹3.4L (best)", "4h": "not backtested"}   # EMA 9 / SMA 50, all three, held overnight
SESSION_OPEN = 9 * 60                    # Upstox's MCX 4h candles run 09:00, 13:00, 17:00, 21:00
CANDLES = 200


def default_settings(settings) -> SimpleNamespace:
    """This account's starting values, in the names McxSettings expects."""
    return SimpleNamespace(MCX_CE_LOTS=settings.MCX_XO_LOTS, MCX_CE_CAPITAL=settings.MCX_XO_CAPITAL,
                           MCX_CE_SL_PCT=settings.MCX_XO_SL_PCT,
                           MCX_CE_MIN_DAYS_TO_EXPIRY=settings.MCX_XO_MIN_DAYS_TO_EXPIRY)


def minutes(settings) -> int:
    return TIMEFRAMES.get(settings.MCX_XO_TIMEFRAME, 60)


def bar_close(now: datetime, mins: int) -> datetime:
    """The latest candle boundary at or before `now`. Up to 1h the candles sit on the clock; longer ones
    (4h) count from the 09:00 open."""
    if mins <= 60:
        return bar_close_now(now, mins)
    now = now.astimezone(IST)
    base = now.replace(hour=SESSION_OPEN // 60, minute=SESSION_OPEN % 60, second=0, microsecond=0)
    if now < base:
        base -= timedelta(days=1)
    return base + timedelta(minutes=mins) * ((now - base) // timedelta(minutes=mins))


def in_range(price: float, rng: Optional[dict]) -> bool:
    rng = rng or {}
    lo, hi = rng.get("low"), rng.get("high")
    return (lo is None or price >= lo) and (hi is None or price <= hi)


def evaluate(bars, settings) -> Optional[dict]:
    """The fast EMA / slow line now and the crosses of the latest day, from completed bars (oldest first)."""
    fast, slow = settings.MCX_XO_FAST, settings.MCX_XO_SLOW
    if len(bars) < slow + 1:
        return None
    tf = timedelta(minutes=minutes(settings))
    closes = [b.close for b in bars]
    f = ema(closes, fast)
    s = sma(closes, slow) if getattr(settings, "MCX_XO_SLOW_KIND", "ema") == "sma" else ema(closes, slow)
    at = [b.timestamp.astimezone(IST) for b in bars]
    day = at[-1].date()
    out = {"day": day.isoformat(), "price": closes[-1], "bar_close": at[-1] + tf, "fast": f[-1], "slow": s[-1],
           "trend": "UP" if f[-1] > s[-1] else "DOWN" if f[-1] < s[-1] else None, "crosses": []}
    for i in range(slow, len(bars)):
        if at[i].date() != day:
            continue
        before, now = f[i - 1] - s[i - 1], f[i] - s[i]
        side = "CE" if before <= 0 < now else "PE" if before >= 0 > now else None
        if side:
            out["crosses"].append({"at": at[i] + tf, "side": side, "price": closes[i], "fast": f[i], "slow": s[i]})
    return out


@dataclass
class SymState:
    done_close: Optional[datetime] = None
    last_fetch: float = 0.0
    first_read: Optional[tuple] = None
    status: Dict = field(default_factory=dict)
    actions: Dict[str, str] = field(default_factory=dict)     # cross candle close -> what was done


class McxCross:
    def __init__(self):
        self.state: Dict[str, SymState] = {}
        self.cfg: Optional[McxSettings] = None
        self.ranges: Dict[str, dict] = {}                        # symbol -> {"low": x | None, "high": y | None}
        self.prefs_path = None
        self.actions_path = None
        self.saved: Dict[str, Dict[str, Dict[str, str]]] = {}    # timeframe -> symbol -> cross close -> what was done
        self.active = True                                       # False once the panel's Close stopped it

    # ---- what you pick on the panel (timeframe and price ranges), kept across restarts
    def load_prefs(self, settings, path) -> None:
        self.prefs_path = path
        self.actions_path = path.parent / "cross_actions.json"
        try:
            self.saved = json.loads(self.actions_path.read_text())
        except (OSError, ValueError):
            self.saved = {}
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return
        if data.get("timeframe") in TIMEFRAMES:
            settings.MCX_XO_TIMEFRAME = data["timeframe"]
        self.active = bool(data.get("active", True))
        self.ranges = {k: v for k, v in (data.get("ranges") or {}).items() if isinstance(v, dict)}

    def _save_prefs(self, settings) -> None:
        if self.prefs_path is not None:
            self.prefs_path.parent.mkdir(parents=True, exist_ok=True)
            self.prefs_path.write_text(json.dumps({"timeframe": settings.MCX_XO_TIMEFRAME, "ranges": self.ranges,
                                                   "active": self.active}))

    # ---- the panel's Close / Resume
    def halt(self, settings, engine) -> str:
        """Close every open MCX cross trade now, on every commodity, and take no new ones until resume()."""
        closed = engine.close_positions_where(self._mine, "PANEL_CLOSED")
        self.active = False
        self._save_prefs(settings)
        logger.info("MCX_XO: closed from the panel (%d trade(s) closed); no new trades", closed)
        return f"MCX EMA Cross closed: {closed} open trade(s) closed; no new trades until you resume."

    def resume(self, settings) -> str:
        self.active = True
        self._save_prefs(settings)
        logger.info("MCX_XO: resumed from the panel")
        return "MCX EMA Cross resumed: it buys again at the next confirmed cross."

    # ---- what each cross did, kept across restarts (for the panel)
    def _remember(self, settings, sym: str, key: str, what: str) -> None:
        st = self._state(settings, sym)
        st.actions[key] = what
        per = self.saved.setdefault(settings.MCX_XO_TIMEFRAME, {}).setdefault(sym, {})
        per[key] = what
        cutoff = (datetime.fromisoformat(key) - timedelta(days=5)).isoformat()
        for k in [k for k in per if k < cutoff]:
            del per[k]
        if self.actions_path is not None:
            try:
                self.actions_path.parent.mkdir(parents=True, exist_ok=True)
                self.actions_path.write_text(json.dumps(self.saved))
            except OSError:
                logger.exception("MCX_XO: could not save what the crosses did")

    def _state(self, settings, sym: str) -> SymState:
        if sym not in self.state:
            self.state[sym] = SymState(actions=dict(self.saved.get(settings.MCX_XO_TIMEFRAME, {}).get(sym, {})))
        return self.state[sym]

    def set_timeframe(self, settings, tf: str) -> None:
        if tf not in TIMEFRAMES:
            raise ValueError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
        settings.MCX_XO_TIMEFRAME = tf
        self.state = {}
        self._save_prefs(settings)

    def set_range(self, settings, sym: str, low: Optional[float], high: Optional[float]) -> dict:
        sym = sym.upper()
        if sym not in self.symbols(settings):
            raise ValueError(f"{sym} is not traded by this strategy ({', '.join(self.symbols(settings))})")
        low = float(low) if low not in (None, "", 0) else None
        high = float(high) if high not in (None, "", 0) else None
        if low is not None and high is not None and low >= high:
            raise ValueError("the low must be below the high")
        if low is None and high is None:
            self.ranges.pop(sym, None)
        else:
            self.ranges[sym] = {"low": low, "high": high}
        self._save_prefs(settings)
        return self.ranges.get(sym, {"low": None, "high": None})

    # ---- positions
    def symbols(self, settings) -> List[str]:
        return [s.strip().upper() for s in settings.MCX_XO_SYMBOLS.split(",") if s.strip()]

    @staticmethod
    def _mine(p: dict, sym: Optional[str] = None) -> bool:
        return p.get("strategy") == STRATEGY and (sym is None or (p.get("underlying") or p["symbol"].split(" ")[0]) == sym)

    @staticmethod
    def carried(p: dict, settings) -> bool:
        """An MCX_XO position held overnight (MCX_XO_CARRY)."""
        return p.get("strategy") == STRATEGY and bool(getattr(settings, "MCX_XO_CARRY", False))

    def held(self, engine, sym: str) -> List[dict]:
        return [p for p in engine.positions.values() if p["status"] == "OPEN" and self._mine(p, sym)]

    async def tick(self, provider, engine, settings, now: Optional[datetime] = None) -> None:
        now = (now or datetime.now(IST)).astimezone(IST)
        if not market_open(now):
            return
        no_login.note(provider, now)         # no Upstox login: the panel says so for a missed signal
        if not settings.MCX_XO_CARRY:            # exits first, so trades still close when switched off
            today = now.date().isoformat()
            closed = engine.close_positions_where(
                lambda p: self._mine(p) and (now.time() >= hhmm(settings.MCX_XO_EXIT) or opened_before(p, today)),
                "EOD_CLOSE")
            if closed:
                logger.info("MCX_XO square-off: closed %d position(s)", closed)
            if now.time() >= hhmm(settings.MCX_XO_EXIT):
                return
        if not settings.MCX_XO_ENABLED or not self.active:
            return
        close = bar_close(now, minutes(settings))
        if now - close < timedelta(seconds=SETTLE_SECONDS):
            return
        await mcx_master.ensure()
        for sym in self.symbols(settings):
            st = self._state(settings, sym)
            if st.done_close == close or time.monotonic() - st.last_fetch < REFETCH_SECONDS:
                continue
            st.last_fetch = time.monotonic()
            try:
                await self._check(provider, engine, settings, sym, st, now, close)
            except Exception as exc:
                logger.exception("MCX_XO %s check failed", sym)
                st.status["error"] = str(exc)[:200]

    async def _check(self, provider, engine, settings, sym, st, now, close) -> None:
        cfg = self.cfg or McxSettings(None, default_settings(settings))
        fut = McxChandelier.signal_future(sym, engine, now, cfg, STRATEGY)
        if fut is None:
            st.status, st.done_close = {"error": "no MCX future found"}, close
            return
        tf = timedelta(minutes=minutes(settings))
        candles = await provider.historical.get_candles(fut["key"], timeframe=settings.MCX_XO_TIMEFRAME, limit=CANDLES)
        bars = sorted((c for c in candles if c.timestamp.astimezone(IST) + tf <= now), key=lambda c: c.timestamp)
        ev = evaluate(bars, settings)
        if ev is None:
            st.status, st.done_close = {"error": "not enough candles yet"}, close
            return
        st.status = {**ev, "future": fut["expiry"], "error": None}
        if ev["bar_close"] < close:
            if now - close > timedelta(seconds=FRESH_SECONDS):
                st.done_close = close        # that bar never came (no trades in it): move on
            return
        b = bars[-1]
        read = (fut["key"], ev["bar_close"], b.high, b.low, b.close)
        if st.first_read != read:
            st.first_read = read
            return                           # act only when the next read is the same
        st.done_close = close
        for x in ev["crosses"]:
            if x["at"] != ev["bar_close"]:
                continue
            key = x["at"].isoformat()
            if now - x["at"] > timedelta(seconds=FRESH_SECONDS):
                self._remember(settings, sym, key, "too old to trade (TradePilot was busy or restarting)")
            else:
                self._remember(settings, sym, key, await self._act(provider, engine, settings, cfg, sym, x, now))
            logger.info("MCX_XO %s %s cross at %.2f: %s", sym, x["side"], x["price"], st.actions[key])
            events.emit("signal", strategy="MCX EMA Cross", symbol=sym, underlying=sym, side=x["side"], price=x["price"],
                        at=x["at"], action=st.actions[key],
                        detail=f"EMA {settings.MCX_XO_FAST} crossed {'above' if x['side'] == 'CE' else 'below'} "
                               f"{settings.MCX_XO_SLOW_KIND.upper()} {settings.MCX_XO_SLOW} ({settings.MCX_XO_TIMEFRAME})")
        self._catch_up(engine, settings, sym, st, ev)

    def _catch_up(self, engine, settings, sym, st, ev) -> None:
        """Close a trade left on the wrong side by a cross that was missed (Mac asleep, TradePilot stopped):
        a call while the fast EMA is below the slow one, or a put while it is above."""
        side = {"UP": "CE", "DOWN": "PE"}.get(ev["trend"])
        wrong = [p for p in self.held(engine, sym) if side and not p["symbol"].endswith(side)]
        if not wrong:
            return
        ids = {p["id"] for p in wrong}
        engine.close_positions_where(lambda p: p["id"] in ids, "CROSS")
        missed = [x for x in ev["crosses"] if x["side"] == side]
        what = f"closed the {'PE' if side == 'CE' else 'CE'} late (this cross was missed while the Mac was asleep or TradePilot was off; no new buy)"
        if missed and missed[-1]["at"].isoformat() not in st.actions:
            self._remember(settings, sym, missed[-1]["at"].isoformat(), what)
        logger.info("MCX_XO %s: %s", sym, what)

    async def _act(self, provider, engine, settings, cfg, sym, x, now) -> str:
        side = x["side"]
        if not self.active:
            return "no buy: closed from its panel"
        held = self.held(engine, sym)
        if any(p["symbol"].endswith(side) for p in held):
            return f"already holding a {side}"
        done = ""
        if held:                                 # the opposite trade ends at this cross
            ids = {p["id"] for p in held}
            engine.close_positions_where(lambda p: p["id"] in ids, "CROSS")
            done = f"closed the {'PE' if side == 'CE' else 'CE'}, "
        t = x["at"].time()
        if t < hhmm(settings.MCX_XO_FIRST_ENTRY) or t > hhmm(settings.MCX_XO_LAST_ENTRY):
            return f"{done}no buy: outside {settings.MCX_XO_FIRST_ENTRY}-{settings.MCX_XO_LAST_ENTRY}"
        rng = self.ranges.get(sym)
        if not in_range(x["price"], rng):
            lo, hi = (rng or {}).get("low"), (rng or {}).get("high")
            return f"{done}no buy: {x['price']:g} is outside your range {lo if lo is not None else '…'}-{hi if hi is not None else '…'}"
        if not (settings.ENABLE_AUTO_PAPER_TRADING and engine.risk_manager.is_trading_allowed):
            return f"{done}not bought: auto trading is paused"
        exp = pick_expiry(sym, now, cfg.min_days, cfg.expiry_mode)
        if exp is None:
            return f"{done}not bought: no option expiry for the {cfg.expiry_mode.lower()} setting"
        rows = mcx_master.options[sym][exp]
        q = await fetch_quotes(provider.auth.get_token(), [rows[0]["underlying_key"]])
        spot = (q.get(rows[0]["underlying_key"]) or {}).get("ltp")
        if not spot:
            return f"{done}not bought: no live futures price"
        strike = min({r["strike"] for r in rows if r["type"] == side}, key=lambda k: abs(k - spot))
        try:
            res = await buy_option(provider, engine, sym, exp, strike, side, cfg.lots, cfg.sl_pct, cfg.target_pct or None,
                                   False, settings, now=now, strategy=STRATEGY,
                                   capital_per_trade=cfg.amount if cfg.mode == "AMOUNT" else None)
        except ValueError as exc:
            return f"{done}not bought: {exc}"
        return f"{done}bought {res['symbol']} x{res['lots']} lot(s) @ {res['fill_price']}"

    def _from_record(self, engine, sym: str, at: datetime) -> Optional[str]:
        """What a cross did, read back from the trade record (for crosses from before this was saved)."""
        def ts(v):
            if isinstance(v, str):
                v = datetime.fromisoformat(v)
            return v.astimezone(IST) if v else None
        trades = list(engine.positions.values()) + list(getattr(engine, "closed_trades", []))
        near = lambda v: (t := ts(v)) is not None and at <= t <= at + timedelta(seconds=FRESH_SECONDS)
        mine = [t for t in trades if self._mine(t, sym)]
        bought = [t["symbol"] for t in mine if near(t.get("opened_at"))]
        closed = [t["symbol"][-2:] for t in mine if t.get("exit_reason") == "CROSS" and near(t.get("closed_at"))]
        if not (bought or closed):
            return None
        out = [f"closed the {closed[0]}"] if closed else []
        out += [f"bought {b}" for b in bought]
        return ", ".join(out) + " (from the trade record)"

    def _symbol(self, sym: str, settings, engine, cfg, now: datetime) -> dict:
        st = self.state.get(sym) or SymState(actions=dict(self.saved.get(settings.MCX_XO_TIMEFRAME, {}).get(sym, {})))
        s = st.status
        r2 = lambda v: round(v, 2) if v is not None else None
        rng = self.ranges.get(sym) or {"low": None, "high": None}
        price = s.get("price")
        crosses = []
        for x in s.get("crosses", []):
            key = x["at"].isoformat()
            if key not in st.actions and now - x["at"] < timedelta(seconds=120):
                continue                     # still being confirmed
            crosses.append({"at": key, "side": x["side"], "price": r2(x["price"]), "fast": r2(x["fast"]),
                            "slow": r2(x["slow"]), "action": st.actions.get(key)
                            or self._from_record(engine, sym, x["at"])
                            or no_login.reason(x["at"], settings.MCX_XO_FIRST_ENTRY, settings.MCX_XO_LAST_ENTRY)})
        return {"symbol": sym, "error": s.get("error"), "future": s.get("future"), "price": r2(price),
                "fast": r2(s.get("fast")), "slow": r2(s.get("slow")), "trend": s.get("trend"),
                "bar_close": s["bar_close"].isoformat() if s.get("bar_close") else None,
                "range": rng, "in_range": in_range(price, rng) if price is not None else None,
                "crosses": crosses, **McxChandelier._expiry_info(sym, cfg)}

    def snapshot(self, settings, engine, now: Optional[datetime] = None) -> dict:
        now = (now or datetime.now(IST)).astimezone(IST)
        cfg = self.cfg or McxSettings(None, default_settings(settings))
        return {"enabled": settings.MCX_XO_ENABLED, "active": self.active, "market_open": market_open(now), "settings": cfg.as_dict(),
                "timeframe": settings.MCX_XO_TIMEFRAME,
                "timeframes": [{"value": k, "backtest": BACKTEST[k]} for k in TIMEFRAMES],
                "fast": settings.MCX_XO_FAST, "slow": settings.MCX_XO_SLOW, "slow_kind": settings.MCX_XO_SLOW_KIND,
                "carry": settings.MCX_XO_CARRY,
                "first_entry": settings.MCX_XO_FIRST_ENTRY, "last_entry": settings.MCX_XO_LAST_ENTRY,
                "exit": settings.MCX_XO_EXIT,
                "symbols": [self._symbol(s, settings, engine, cfg, now) for s in self.symbols(settings)]}


mcx_cross = McxCross()
