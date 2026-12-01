"""
MCX auto-trading on the Chandelier Exit signal (see chandelier.py), one commodity at a time.

At each completed bar of MCX_CE_TIMEFRAME on the future the traded option settles into (its own
underlying, not just the nearest one to expire):
  Buy signal  -> exit any open put from this strategy, buy the ATM call
  Sell signal -> exit any open call from this strategy, buy the ATM put
Options only (premium paid, risk limited to it), MCX_CE_LOTS lots, option expiry at least
MCX_CE_MIN_DAYS_TO_EXPIRY days away, a safety stop of MCX_CE_SL_PCT on the premium, no target.
Intraday only: no buys after MCX_EOD_EXIT, and the position manager squares off MCX at that time.
A signal is acted on only within FRESH_SECONDS of its bar closing, so a restart never trades
an old signal. Upstox keeps correcting a bar for some seconds after it closes, so a bar counts only
after SETTLE_SECONDS and once two separate reads of it agree. Paper trades; copied to the broker only when Live Trading is ON with "auto".
"""

import json
import logging
import time
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from app.paper_trading.mcx import IST, buy_option, fetch_quotes, market_open, mcx_master
from app.strategies.chandelier import chandelier

logger = logging.getLogger("tradepilot")

STRATEGY = "MCX_CE"
TF_MINUTES = {"5m": 5, "15m": 15, "30m": 30, "1h": 60}
FRESH_SECONDS = 300          # act on a signal only within 5 min of its bar closing
SETTLE_SECONDS = 25          # first read of a just-closed bar (seen still changing 20s after its close)
REFETCH_SECONDS = 25         # between reads of it; longer than the 20s candle cache, so each is a fresh download


MODES = ("LOTS", "AMOUNT")


class McxSettings:
    """Trade size, capital, stop loss and target for the MCX Chandelier account, changeable from
    the dashboard and saved in data/mcx_chandelier/settings.json (the .env MCX_CE_* values are
    only the starting defaults)."""

    def __init__(self, path: Optional[Path], defaults, label: str = "MCX Chandelier"):
        self.path = path
        self.label = label
        self.mode = "LOTS"
        self.lots = max(1, int(defaults.MCX_CE_LOTS))
        self.amount = 50_000.0
        self.capital = float(defaults.MCX_CE_CAPITAL)
        self.sl_pct = float(defaults.MCX_CE_SL_PCT)
        self.target_pct = 0.0                      # 0 = no target: the opposite signal is the exit
        self.expiry_mode = "AUTO"
        self.min_days = int(defaults.MCX_CE_MIN_DAYS_TO_EXPIRY)
        if path and path.exists():
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                self.mode = d.get("mode", self.mode) if d.get("mode") in MODES else self.mode
                self.lots = int(d.get("lots", self.lots))
                self.amount = float(d.get("amount", self.amount))
                self.capital = float(d.get("capital", self.capital))
                self.sl_pct = float(d.get("sl_pct", self.sl_pct))
                self.target_pct = float(d.get("target_pct", self.target_pct))
                self.expiry_mode = d.get("expiry_mode") if d.get("expiry_mode") in EXPIRY_MODES else self.expiry_mode
                self.min_days = int(d.get("min_days", self.min_days))
            except (OSError, ValueError, TypeError):
                logger.warning("Could not read %s; using defaults", path)

    def as_dict(self) -> dict:
        return {"mode": self.mode, "lots": self.lots, "amount": self.amount, "capital": self.capital,
                "sl_pct": self.sl_pct, "target_pct": self.target_pct, "expiry_mode": self.expiry_mode,
                "min_days": self.min_days}

    def update(self, engine=None, **kw) -> dict:
        """Validate, apply and save. Raises ValueError with a readable message. A new capital moves
        the account's cash by the difference (P&L so far is kept)."""
        mode = (kw.get("mode") or self.mode).upper()
        if mode not in MODES:
            raise ValueError("Mode must be LOTS or AMOUNT.")
        lots = int(kw["lots"]) if kw.get("lots") is not None else self.lots
        amount = float(kw["amount"]) if kw.get("amount") is not None else self.amount
        capital = float(kw["capital"]) if kw.get("capital") is not None else self.capital
        sl = float(kw["sl_pct"]) if kw.get("sl_pct") is not None else self.sl_pct
        tgt = float(kw["target_pct"]) if kw.get("target_pct") is not None else self.target_pct
        emode = (kw.get("expiry_mode") or self.expiry_mode).upper()
        min_days = int(kw["min_days"]) if kw.get("min_days") is not None else self.min_days
        if emode not in EXPIRY_MODES:
            raise ValueError("Expiry must be AUTO, NEAREST or NEXT.")
        if not 0 <= min_days <= 30:
            raise ValueError("Skip expiries closer than 0-30 days.")
        if not 1 <= lots <= 100:
            raise ValueError("Lots must be between 1 and 100.")
        if not 1_000 <= amount <= 10_000_000:
            raise ValueError("Amount per trade must be between ₹1,000 and ₹1,00,00,000.")
        if not 10_000 <= capital <= 100_000_000:
            raise ValueError("Capital must be between ₹10,000 and ₹10,00,00,000.")
        if not 0 < sl < 100:
            raise ValueError("Stop loss must be between 0 and 100%.")
        if not 0 <= tgt <= 1000:
            raise ValueError("Target must be between 0 (none) and 1000%.")
        if engine is not None and capital != engine.initial_capital:
            engine.current_balance += capital - engine.initial_capital
            engine.initial_capital = capital
            engine.save_open_positions()
        self.mode, self.lots, self.amount, self.capital, self.sl_pct, self.target_pct = mode, lots, amount, capital, sl, tgt
        self.expiry_mode, self.min_days = emode, min_days
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.as_dict()), encoding="utf-8")
        logger.info("%s settings: %s", self.label, self.as_dict())
        return self.as_dict()

    def describe(self) -> str:
        size = f"{self.lots} lot(s)" if self.mode == "LOTS" else f"₹{self.amount:,.0f}"
        exp = {"AUTO": f"nearest expiry {self.min_days}+ days away", "NEAREST": "nearest expiry",
               "NEXT": "next expiry"}[self.expiry_mode]
        return (f"{size} per trade, stop loss {self.sl_pct:g}%" + (f", target {self.target_pct:g}%" if self.target_pct else "")
                + f", {exp}")


@dataclass
class SymState:
    done_close: Optional[datetime] = None        # bar close already handled
    last_fetch: float = 0.0
    first_read: Optional[tuple] = None           # (contract, bar close, high, low, close) awaiting a second read that agrees
    status: Dict = field(default_factory=dict)   # shown on the dashboard
    signals: List[Dict] = field(default_factory=list)


def bar_close_now(now: datetime, minutes: int) -> datetime:
    """The most recent bar boundary at or before `now` (bars are aligned to the clock)."""
    now = now.astimezone(IST)
    mins = now.hour * 60 + now.minute
    b = mins - mins % minutes
    return now.replace(hour=b // 60, minute=b % 60, second=0, microsecond=0)


EXPIRY_MODES = ("AUTO", "NEAREST", "NEXT")


def pick_expiry(symbol: str, now: datetime, min_days: int, mode: str = "AUTO") -> Optional[str]:
    """Option expiry for a new trade. AUTO: the nearest at least `min_days` away (skips one about
    to expire); NEAREST: the nearest, however close; NEXT: the one after the nearest."""
    exps = mcx_master.expiries(symbol, now)
    if mode == "NEAREST":
        return exps[0] if exps else None
    if mode == "NEXT":
        return exps[1] if len(exps) > 1 else None
    for exp in exps:
        rows = mcx_master.options[symbol][exp]
        if rows and rows[0]["expiry_at"] - now >= timedelta(days=min_days):
            return exp
    return None


class McxChandelier:
    def __init__(self):
        self.state: Dict[str, SymState] = {}
        self.cfg: Optional[McxSettings] = None       # set by the API module (saved dashboard settings)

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
        if now - close < timedelta(seconds=SETTLE_SECONDS):
            return                              # the bar's last trades are still arriving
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

    @staticmethod
    def signal_future(sym: str, engine, now: datetime, cfg: "McxSettings", strategy: str = STRATEGY) -> Optional[dict]:
        """The future to read signals from: the underlying of the option held, else of the option a
        new trade would buy, so entries and exits follow the price the premium follows. Falls back
        to the nearest future."""
        held = next((p.get("expiry") for p in engine.positions.values()
                     if p["status"] == "OPEN" and p.get("strategy") == strategy
                     and (p.get("underlying") or p["symbol"].split(" ")[0]) == sym), None)
        for exp in (held, pick_expiry(sym, now, cfg.min_days, cfg.expiry_mode)):
            rows = mcx_master.options.get(sym, {}).get(exp) if exp else None
            fut = mcx_master.by_key.get(rows[0]["underlying_key"]) if rows else None
            if fut and fut["expiry_at"] > now:
                return fut
        return mcx_master.near_future(sym, now)

    async def _check(self, provider, engine, settings, sym, st, now, close, minutes) -> None:
        fut = self.signal_future(sym, engine, now, self.cfg or McxSettings(None, settings))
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
        read = (fut["key"], last_close, last.high, last.low, last.close)
        if st.first_read != read:
            if st.first_read and st.first_read[:2] == read[:2]:
                logger.info("MCX_CE %s: Upstox corrected the %s bar, close %.2f -> %.2f", sym,
                            last_close.strftime("%H:%M"), st.first_read[4], last.close)
            st.first_read = read
            return                              # act only when the next read is the same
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
        cfg = self.cfg or McxSettings(None, settings)
        exp = pick_expiry(sym, now, cfg.min_days, cfg.expiry_mode)
        if exp is None:
            return note + f"no option expiry for the {cfg.expiry_mode.lower()} setting"
        rows = mcx_master.options[sym][exp]
        q = await fetch_quotes(provider.auth.get_token(), [rows[0]["underlying_key"]])
        spot = (q.get(rows[0]["underlying_key"]) or {}).get("ltp")
        if not spot:
            return note + "no live futures price"
        strike = min({r["strike"] for r in rows if r["type"] == side}, key=lambda k: abs(k - spot))
        sl = cfg.sl_pct if 0 < cfg.sl_pct < 100 else 99.0
        try:
            res = await buy_option(provider, engine, sym, exp, strike, side, cfg.lots, sl, cfg.target_pct or None,
                                   False, settings, now=now, strategy=STRATEGY,
                                   capital_per_trade=cfg.amount if cfg.mode == "AMOUNT" else None)
        except ValueError as exc:
            return note + f"not bought: {exc}"
        return note + f"bought {res['symbol']} x{res['lots']} lot(s) @ {res['fill_price']}"

    @staticmethod
    def _expiry_info(sym: str, cfg: "McxSettings") -> dict:
        """The option expiry a new trade would use now, and the next few on offer."""
        now = datetime.now(IST)
        if not mcx_master.options:
            return {"option_expiry": None, "option_expiries": []}
        exps = mcx_master.expiries(sym, now)[:4]
        return {"option_expiry": pick_expiry(sym, now, cfg.min_days, cfg.expiry_mode), "option_expiries": exps}

    def snapshot(self, settings, engine) -> dict:
        syms = self.symbols(settings)
        open_pos = {}
        for p in engine.positions.values():
            if p["status"] == "OPEN" and p.get("strategy") == STRATEGY:
                open_pos.setdefault(p.get("underlying") or p["symbol"].split(" ")[0], []).append(
                    {"symbol": p["symbol"], "expiry": p.get("expiry"), "entry": round(p["entry_price"], 2), "ltp": round(p.get("current_price") or 0, 2),
                     "pnl": round(p.get("unrealized_pnl") or 0, 2), "quantity": p["quantity"]})
        cfg = self.cfg or McxSettings(None, settings)
        return {
            "enabled": settings.MCX_CE_ENABLED, "timeframe": settings.MCX_CE_TIMEFRAME,
            "atr_length": settings.MCX_CE_ATR_LENGTH, "atr_mult": settings.MCX_CE_ATR_MULT,
            "use_close": settings.MCX_CE_USE_CLOSE, "lots": cfg.lots, "sl_pct": cfg.sl_pct,
            "settings": cfg.as_dict(),
            "eod_exit": settings.MCX_EOD_EXIT, "market_open": market_open(datetime.now(IST)),
            "symbols": [dict(self.state.get(s, SymState()).status or {"symbol": s}, symbol=s,
                             signals=self.state.get(s, SymState()).signals, positions=open_pos.get(s, []),
                             **self._expiry_info(s, cfg))
                        for s in syms],
        }


mcx_chandelier = McxChandelier()
