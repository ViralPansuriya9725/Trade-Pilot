"""
MCX evening range break, one commodity at a time. PAPER ONLY: this account is never attached to
Live Trading, and brokers/live.py refuses the strategy as well.

15-minute candles of the future the option follows:
  Range      high and low of the candles from MCX_RB_RANGE_START to MCX_RB_RANGE_END (15:00-18:00)
  Call       after the range, a candle closes above the range high, and above the EMA
  Put        after the range, a candle closes below the range low, and below the EMA
Only the first close beyond each side counts (if the EMA disagrees that side is used up), no signal
after MCX_RB_LAST_ENTRY, one trade per commodity per day. Exits: the stop loss on the premium, an
optional target, else MCX_RB_EXIT. A commodity in MCX_RB_CARRY_SYMBOLS is held overnight instead, until
its stop loss (or target, if one is set), or the option's expiry day. A later day's opposite signal
never closes it: the new side is bought alongside; a same-side signal keeps the trade already held.

The day's signal is worked out from the candles alone, so a restart never trades an old one or
takes a second trade. A candle counts only once its final price is confirmed (see mcx_chandelier).
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from types import SimpleNamespace
from typing import Dict, List, Optional

from app.paper_trading import events
from app.paper_trading.engine import opened_before
from app.paper_trading.mcx import IST, buy_option, fetch_quotes, market_open, mcx_master
from app.strategies.missed import no_login
from app.strategies.mcx_chandelier import (FRESH_SECONDS, REFETCH_SECONDS, SETTLE_SECONDS, McxChandelier, McxSettings,
                                           bar_close_now, pick_expiry)

logger = logging.getLogger("tradepilot")

STRATEGY = "MCX_RB"
MINUTES = 15
CANDLES = 800                # enough for the EMA to have settled


def hhmm(s: str) -> dtime:
    h, m = (int(x) for x in s.split(":"))
    return dtime(h, m)


def default_settings(settings) -> SimpleNamespace:
    """This account's starting values, in the names McxSettings expects."""
    return SimpleNamespace(MCX_CE_LOTS=settings.MCX_RB_LOTS, MCX_CE_CAPITAL=settings.MCX_RB_CAPITAL,
                           MCX_CE_SL_PCT=settings.MCX_RB_SL_PCT,
                           MCX_CE_MIN_DAYS_TO_EXPIRY=settings.MCX_RB_MIN_DAYS_TO_EXPIRY)


def ema_series(closes: List[float], length: int) -> List[float]:
    out, e, k = [], None, 2.0 / (length + 1)
    for c in closes:
        e = c if e is None else e + k * (c - e)
        out.append(e)
    return out


def evaluate(bars, settings) -> dict:
    """The latest day's range and breaks, from completed bars (oldest first, IST times)."""
    tf = timedelta(minutes=MINUTES)
    start, end, last = hhmm(settings.MCX_RB_RANGE_START), hhmm(settings.MCX_RB_RANGE_END), hhmm(settings.MCX_RB_LAST_ENTRY)
    emas = ema_series([b.close for b in bars], settings.MCX_RB_EMA)
    at = [b.timestamp.astimezone(IST) for b in bars]
    day = at[-1].date()
    idx = [i for i in range(len(bars)) if at[i].date() == day]
    rng = [i for i in idx if start <= at[i].time() < end]
    need = ((end.hour - start.hour) * 60 + end.minute - start.minute) // MINUTES
    out = {"day": day.isoformat(), "price": bars[-1].close, "bar_close": at[-1] + tf, "ema": emas[-1],
           "high": max((bars[i].high for i in rng), default=None), "low": min((bars[i].low for i in rng), default=None),
           "range_bars": len(rng), "range_bars_needed": need, "complete": len(rng) >= need, "breaks": [], "signal": None}
    if not out["complete"]:
        return out
    seen = set()
    for i in idx:
        close_at = at[i] + tf
        if at[i].time() < end:
            continue
        if close_at.time() > last or close_at.date() != day:
            break
        c = bars[i].close
        side = "CE" if c > out["high"] else "PE" if c < out["low"] else None
        if side is None or side in seen:
            continue
        seen.add(side)
        agrees = c > emas[i] if side == "CE" else c < emas[i]
        brk = {"at": close_at, "side": side, "price": c, "ema": emas[i], "agrees": agrees}
        out["breaks"].append(brk)
        if agrees:
            out["signal"] = brk
            break                    # one trade a day
    return out


@dataclass
class SymState:
    done_close: Optional[datetime] = None
    last_fetch: float = 0.0
    first_read: Optional[tuple] = None
    status: Dict = field(default_factory=dict)
    actions: Dict[str, str] = field(default_factory=dict)     # bar close -> what was done with that break


class McxRange:
    def __init__(self):
        self.state: Dict[str, SymState] = {}
        self.cfg: Optional[McxSettings] = None

    def symbols(self, settings) -> List[str]:
        return [s.strip().upper() for s in settings.MCX_RB_SYMBOLS.split(",") if s.strip()]

    @staticmethod
    def _mine(p: dict, sym: Optional[str] = None) -> bool:
        return p.get("strategy") == STRATEGY and (sym is None or (p.get("underlying") or p["symbol"].split(" ")[0]) == sym)

    @staticmethod
    def carry_symbols(settings) -> List[str]:
        return [s.strip().upper() for s in getattr(settings, "MCX_RB_CARRY_SYMBOLS", "").split(",") if s.strip()]

    @classmethod
    def carried(cls, p: dict, settings) -> bool:
        """An MCX_RB position whose commodity is carried overnight."""
        return p.get("strategy") == STRATEGY and (p.get("underlying") or p["symbol"].split(" ")[0]) in cls.carry_symbols(settings)

    def held(self, engine, sym: str) -> List[dict]:
        return [p for p in engine.positions.values() if p["status"] == "OPEN" and self._mine(p, sym)]

    def traded_today(self, engine, sym: str, now: datetime) -> bool:
        rows = list(engine.positions.values()) + list(engine.closed_trades)
        return any(self._mine(p, sym) and engine.opened_on_ist(p) == now.date() for p in rows)

    async def tick(self, provider, engine, settings, now: Optional[datetime] = None) -> None:
        now = (now or datetime.now(IST)).astimezone(IST)
        if not market_open(now):
            return
        no_login.note(provider, now)         # no Upstox login: the panel says so for a missed signal
        # Exits first, so trades still close when the strategy is switched off
        today = now.date().isoformat()
        closed = engine.close_positions_where(
            lambda p: self._mine(p) and not self.carried(p, settings)
            and (now.time() >= hhmm(settings.MCX_RB_EXIT) or opened_before(p, today)), "EOD_CLOSE")
        if closed:
            logger.info("MCX_RB square-off: closed %d position(s)", closed)
        if not settings.MCX_RB_ENABLED or now.time() < hhmm(settings.MCX_RB_RANGE_START) or now.time() >= hhmm(settings.MCX_RB_EXIT):
            return
        close = bar_close_now(now, MINUTES)
        if now - close < timedelta(seconds=SETTLE_SECONDS):
            return
        await mcx_master.ensure()
        for sym in self.symbols(settings):
            st = self.state.setdefault(sym, SymState())
            if st.done_close == close or time.monotonic() - st.last_fetch < REFETCH_SECONDS:
                continue
            st.last_fetch = time.monotonic()
            try:
                await self._check(provider, engine, settings, sym, st, now, close)
            except Exception as exc:
                logger.exception("MCX_RB %s check failed", sym)
                st.status["error"] = str(exc)[:200]

    async def _check(self, provider, engine, settings, sym, st, now, close) -> None:
        cfg = self.cfg or McxSettings(None, default_settings(settings))
        fut = McxChandelier.signal_future(sym, engine, now, cfg, STRATEGY)
        if fut is None:
            st.status, st.done_close = {"error": "no MCX future found"}, close
            return
        tf = timedelta(minutes=MINUTES)
        candles = await provider.historical.get_candles(fut["key"], timeframe="15m", limit=CANDLES)
        bars = sorted((c for c in candles if c.timestamp.astimezone(IST) + tf <= now), key=lambda c: c.timestamp)
        if len(bars) < settings.MCX_RB_EMA:
            st.status, st.done_close = {"error": "not enough candles yet"}, close
            return
        ev = evaluate(bars, settings)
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
        for brk in ev["breaks"]:
            if brk["at"] != ev["bar_close"]:
                continue
            key = brk["at"].isoformat()
            if not brk["agrees"]:
                st.actions[key] = f"not traded: price is on the wrong side of the EMA {settings.MCX_RB_EMA}"
            elif now - brk["at"] > timedelta(seconds=FRESH_SECONDS):
                st.actions[key] = "too old to trade (TradePilot was busy or restarting)"
            else:
                st.actions[key] = await self._act(provider, engine, settings, cfg, sym, brk["side"], now)
            logger.info("MCX_RB %s %s at %.2f: %s", sym, brk["side"], brk["price"], st.actions[key])
            events.emit("signal", strategy="MCX Range Break", symbol=sym, underlying=sym, side=brk["side"],
                        price=brk["price"], at=brk["at"], action=st.actions[key],
                        detail=f"closed {'above' if brk['side'] == 'CE' else 'below'} the opening range")

    async def _act(self, provider, engine, settings, cfg, sym, side, now) -> str:
        if self.traded_today(engine, sym, now):
            return "already traded today"
        if not (settings.ENABLE_AUTO_PAPER_TRADING and engine.risk_manager.is_trading_allowed):
            return "not bought: auto trading is paused"
        held = self.held(engine, sym)
        if any(p["symbol"].endswith(side) for p in held):
            return f"holding the {side} carried from an earlier day"
        # A carried trade on the other side stays until its own stop loss; the new side is bought alongside
        reversed_ = f"kept the carried {'PE' if side == 'CE' else 'CE'} until its stop loss, " if held else ""
        exp = pick_expiry(sym, now, cfg.min_days, cfg.expiry_mode)
        if exp is None:
            return f"not bought: no option expiry for the {cfg.expiry_mode.lower()} setting"
        rows = mcx_master.options[sym][exp]
        q = await fetch_quotes(provider.auth.get_token(), [rows[0]["underlying_key"]])
        spot = (q.get(rows[0]["underlying_key"]) or {}).get("ltp")
        if not spot:
            return "not bought: no live futures price"
        strike = min({r["strike"] for r in rows if r["type"] == side}, key=lambda k: abs(k - spot))
        try:
            res = await buy_option(provider, engine, sym, exp, strike, side, cfg.lots, cfg.sl_pct, cfg.target_pct or None,
                                   False, settings, now=now, strategy=STRATEGY,
                                   capital_per_trade=cfg.amount if cfg.mode == "AMOUNT" else None)
        except ValueError as exc:
            return f"{reversed_}not bought: {exc}"
        return f"{reversed_}bought {res['symbol']} x{res['lots']} lot(s) @ {res['fill_price']}"

    def _symbol(self, sym: str, settings, engine, cfg, now: datetime) -> dict:
        st = self.state.get(sym, SymState())
        s = st.status if st.status.get("day") in (None, now.date().isoformat()) else {}
        traded = self.traded_today(engine, sym, now)
        sig, t = s.get("signal"), now.time()
        if s.get("error"):
            phase = "ERROR"
        elif traded:
            phase = "TRADED"
        elif sig:
            phase = "SIGNAL"                 # the day's signal came but was not bought
        elif t < hhmm(settings.MCX_RB_RANGE_START):
            phase = "WAITING"
        elif t < hhmm(settings.MCX_RB_RANGE_END):
            phase = "FORMING"
        elif t > (datetime.combine(now.date(), hhmm(settings.MCX_RB_LAST_ENTRY)) + timedelta(seconds=FRESH_SECONDS)).time():
            phase = "DONE"
        elif s.get("price") and not s.get("complete"):
            phase = "NO_RANGE"               # e.g. an evening-only session
        else:
            phase = "WATCHING"
        r2 = lambda v: round(v, 2) if v is not None else None
        return {"symbol": sym, "phase": phase, "error": s.get("error"), "future": s.get("future"),
                "price": r2(s.get("price")), "bar_close": s["bar_close"].isoformat() if s.get("bar_close") else None,
                "high": r2(s.get("high")), "low": r2(s.get("low")), "ema": r2(s.get("ema")),
                "breaks": [{"at": b["at"].isoformat(), "side": b["side"], "price": b["price"], "agrees": b["agrees"],
                            "action": st.actions.get(b["at"].isoformat())
                            or ("traded" if traded and b is sig else no_login.reason(b["at"])
                                if b["agrees"] else f"not traded: wrong side of the EMA {settings.MCX_RB_EMA}")}
                           for b in s.get("breaks", []) if b["at"] < now - timedelta(seconds=120)
                           or b["at"].isoformat() in st.actions],
                **McxChandelier._expiry_info(sym, cfg)}

    def snapshot(self, settings, engine, now: Optional[datetime] = None) -> dict:
        now = (now or datetime.now(IST)).astimezone(IST)
        cfg = self.cfg or McxSettings(None, default_settings(settings))
        return {"enabled": settings.MCX_RB_ENABLED, "market_open": market_open(now), "settings": cfg.as_dict(),
                "range_start": settings.MCX_RB_RANGE_START, "range_end": settings.MCX_RB_RANGE_END,
                "last_entry": settings.MCX_RB_LAST_ENTRY, "exit": settings.MCX_RB_EXIT, "ema": settings.MCX_RB_EMA,
                "carry_symbols": self.carry_symbols(settings),
                "symbols": [self._symbol(s, settings, engine, cfg, now) for s in self.symbols(settings)]}


mcx_range = McxRange()
