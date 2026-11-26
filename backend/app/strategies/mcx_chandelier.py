"""
MCX auto-trading on the Chandelier Exit signal (see chandelier.py), one commodity at a time.

At each completed bar of MCX_CE_TIMEFRAME on the commodity's near-month future:
  Buy signal  -> exit any open put from this strategy, buy the ATM call
  Sell signal -> exit any open call from this strategy, buy the ATM put
Options only (premium paid, risk limited to it), MCX_CE_LOTS lots, option expiry at least
MCX_CE_MIN_DAYS_TO_EXPIRY days away, a safety stop of MCX_CE_SL_PCT on the premium, no target.
Intraday only: no buys after MCX_EOD_EXIT, and the position manager squares off MCX at that time.
A signal is acted on only within FRESH_SECONDS of its bar closing, so a restart never trades
an old signal. Paper trades; copied to the broker only when Live Trading is ON with "auto".
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from app.paper_trading.mcx import IST, buy_option, fetch_quotes, market_open, mcx_master
from app.strategies.chandelier import chandelier

logger = logging.getLogger("tradepilot")

STRATEGY = "MCX_CE"
TF_MINUTES = {"5m": 5, "15m": 15, "30m": 30, "1h": 60}
FRESH_SECONDS = 300          # act on a signal only within 5 min of its bar closing
REFETCH_SECONDS = 20         # while waiting for the just-closed bar to appear in Upstox's candles


@dataclass
class SymState:
    done_close: Optional[datetime] = None        # bar close already handled
    last_fetch: float = 0.0
    status: Dict = field(default_factory=dict)   # shown on the dashboard
    signals: List[Dict] = field(default_factory=list)


def bar_close_now(now: datetime, minutes: int) -> datetime:
    """The most recent bar boundary at or before `now` (bars are aligned to the clock)."""
    now = now.astimezone(IST)
    mins = now.hour * 60 + now.minute
    b = mins - mins % minutes
    return now.replace(hour=b // 60, minute=b % 60, second=0, microsecond=0)


def pick_expiry(symbol: str, now: datetime, min_days: int) -> Optional[str]:
    for exp in mcx_master.expiries(symbol, now):
        rows = mcx_master.options[symbol][exp]
        if rows and rows[0]["expiry_at"] - now >= timedelta(days=min_days):
            return exp
    return None


class McxChandelier:
    def __init__(self):
        self.state: Dict[str, SymState] = {}

    def symbols(self, settings) -> List[str]:
        return [s.strip().upper() for s in settings.MCX_CE_SYMBOLS.split(",") if s.strip()]

    async def tick(self, provider, engine, settings, now: Optional[datetime] = None) -> None:
        if not settings.MCX_CE_ENABLED:
            return
        now = (now or datetime.now(IST)).astimezone(IST)
        if not market_open(now):
            return
        minutes = TF_MINUTES.get(settings.MCX_CE_TIMEFRAME, 15)
        close = bar_close_now(now, minutes)
        await mcx_master.ensure()
        for sym in self.symbols(settings):
            st = self.state.setdefault(sym, SymState())
            if st.done_close == close or time.monotonic() - st.last_fetch < REFETCH_SECONDS:
                continue
            st.last_fetch = time.monotonic()
            try:
                await self._check(provider, engine, settings, sym, st, now, close, minutes)
            except Exception as exc:
                logger.exception("MCX_CE %s check failed", sym)
                st.status["error"] = str(exc)[:200]

    async def _check(self, provider, engine, settings, sym, st, now, close, minutes) -> None:
        fut = mcx_master.near_future(sym, now)
        if fut is None:
            st.status = {"symbol": sym, "error": "no MCX future found"}
            st.done_close = close
            return
        tf = timedelta(minutes=minutes)
        candles = await provider.historical.get_candles(fut["key"], timeframe=settings.MCX_CE_TIMEFRAME, limit=300)
        bars = sorted((c for c in candles if c.timestamp.astimezone(IST) + tf <= now), key=lambda c: c.timestamp)
        if len(bars) < settings.MCX_CE_ATR_LENGTH + 2:
            st.status = {"symbol": sym, "future": fut["expiry"], "error": "not enough candles yet"}
            st.done_close = close
            return
        pts = chandelier([b.high for b in bars], [b.low for b in bars], [b.close for b in bars],
                         settings.MCX_CE_ATR_LENGTH, settings.MCX_CE_ATR_MULT, settings.MCX_CE_USE_CLOSE)
        last, pt = bars[-1], pts[-1]
        last_close = last.timestamp.astimezone(IST) + tf
        st.status = {
            "symbol": sym, "future": fut["expiry"], "timeframe": settings.MCX_CE_TIMEFRAME,
            "bar_close": last_close.isoformat(), "price": round(last.close, 2),
            "direction": "LONG" if pt.dir == 1 else "SHORT",
            "stop": round(pt.long_stop if pt.dir == 1 else pt.short_stop, 2) if (pt.long_stop and pt.short_stop) else None,
            "error": None,
        }
        if last_close < close:
            if now - close > timedelta(seconds=FRESH_SECONDS):
                st.done_close = close        # that bar never came (no trades in it): move on
            return                          # just-closed bar not in Upstox's candles yet: try again shortly
        st.done_close = close
        if not (pt.buy or pt.sell):
            return
        side = "CE" if pt.buy else "PE"
        sig = {"at": last_close.isoformat(), "signal": "BUY" if pt.buy else "SELL", "price": round(last.close, 2)}
        if now - last_close > timedelta(seconds=FRESH_SECONDS):
            sig["action"] = "too old to trade (TradePilot was busy or restarting)"
        else:
            sig["action"] = await self._act(provider, engine, settings, sym, side, now)
        st.signals = ([sig] + st.signals)[:10]
        logger.info("MCX_CE %s %s at %.2f: %s", sym, sig["signal"], last.close, sig["action"])

    async def _act(self, provider, engine, settings, sym, side, now) -> str:
        mine = lambda p: (p["status"] == "OPEN" and p.get("strategy") == STRATEGY
                          and (p.get("underlying") or p["symbol"].split(" ")[0]) == sym)
        opp = "PE" if side == "CE" else "CE"
        closed = engine.close_positions_where(lambda p: mine(p) and p["symbol"].endswith(opp), "CE_FLIP")
        note = f"closed {closed} {opp}; " if closed else ""
        if any(mine(p) and p["symbol"].endswith(side) for p in engine.positions.values()):
            return note + f"already holding a {side}"
        if not (settings.ENABLE_AUTO_PAPER_TRADING and engine.risk_manager.is_trading_allowed):
            return note + "auto trading is paused"
        exp = pick_expiry(sym, now, settings.MCX_CE_MIN_DAYS_TO_EXPIRY)
        if exp is None:
            return note + "no option expiry far enough out"
        rows = mcx_master.options[sym][exp]
        q = await fetch_quotes(provider.auth.get_token(), [rows[0]["underlying_key"]])
        spot = (q.get(rows[0]["underlying_key"]) or {}).get("ltp")
        if not spot:
            return note + "no live futures price"
        strike = min({r["strike"] for r in rows if r["type"] == side}, key=lambda k: abs(k - spot))
        sl = settings.MCX_CE_SL_PCT if 0 < settings.MCX_CE_SL_PCT < 100 else 99.0
        try:
            res = await buy_option(provider, engine, sym, exp, strike, side, max(1, settings.MCX_CE_LOTS), sl, None,
                                   False, settings, now=now, strategy=STRATEGY)
        except ValueError as exc:
            return note + f"not bought: {exc}"
        return note + f"bought {res['symbol']} x{res['lots']} lot @ {res['fill_price']}"

    def snapshot(self, settings, engine) -> dict:
        syms = self.symbols(settings)
        open_pos = {}
        for p in engine.positions.values():
            if p["status"] == "OPEN" and p.get("strategy") == STRATEGY:
                open_pos.setdefault(p.get("underlying") or p["symbol"].split(" ")[0], []).append(
                    {"symbol": p["symbol"], "entry": round(p["entry_price"], 2), "ltp": round(p.get("current_price") or 0, 2),
                     "pnl": round(p.get("unrealized_pnl") or 0, 2), "quantity": p["quantity"]})
        return {
            "enabled": settings.MCX_CE_ENABLED, "timeframe": settings.MCX_CE_TIMEFRAME,
            "atr_length": settings.MCX_CE_ATR_LENGTH, "atr_mult": settings.MCX_CE_ATR_MULT,
            "use_close": settings.MCX_CE_USE_CLOSE, "lots": settings.MCX_CE_LOTS, "sl_pct": settings.MCX_CE_SL_PCT,
            "eod_exit": settings.MCX_EOD_EXIT, "market_open": market_open(datetime.now(IST)),
            "symbols": [dict(self.state.get(s, SymState()).status or {"symbol": s}, symbol=s,
                             signals=self.state.get(s, SymState()).signals, positions=open_pos.get(s, []))
                        for s in syms],
        }


mcx_chandelier = McxChandelier()
