"""
NIFTY break of both the opening range and the previous day. PAPER ONLY: this account is never
attached to Live Trading, and brokers/live.py refuses the strategy as well.

15-minute NIFTY candles:
  Upper level   higher of the opening range high (09:15-10:15) and yesterday's high
  Lower level   lower of the opening range low and yesterday's low
  Call          after 10:15, a candle closes above the upper level (the one before closed at or below it)
  Put           after 10:15, a candle closes below the lower level
Only the first break of each side counts, none after NIFTY_BK_LAST_ENTRY. Buys the at-the-money
option of the nearest expiry at least N days away; exits: stop loss on the premium, an optional
target, else NIFTY_BK_EXIT.

At each break the open interest is logged (data/nifty_break/oi_log.jsonl) to judge later whether it
helps. It never decides a trade. The day's breaks come from the candles alone, so a restart never
trades an old one, and a candle counts only once its final price is confirmed (see mcx_chandelier).
"""

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional

from app.paper_trading import events
from app.paper_trading.manual import IST, buy_option, market_open
from app.paper_trading.engine import opened_before
from app.strategies.missed import no_login
from app.strategies.mcx_chandelier import FRESH_SECONDS, REFETCH_SECONDS, SETTLE_SECONDS, McxSettings, bar_close_now

logger = logging.getLogger("tradepilot")

STRATEGY = "NIFTY_BK"
SYMBOL, KEY = "NIFTY", "NSE_INDEX|Nifty 50"
MINUTES = 15
CANDLES = 100
TF = timedelta(minutes=MINUTES)


def hhmm(s: str) -> dtime:
    h, m = (int(x) for x in s.split(":"))
    return dtime(h, m)


def default_settings(settings) -> SimpleNamespace:
    """This account's starting values, in the names McxSettings expects."""
    return SimpleNamespace(MCX_CE_LOTS=settings.NIFTY_BK_LOTS, MCX_CE_CAPITAL=settings.NIFTY_BK_CAPITAL,
                           MCX_CE_SL_PCT=settings.NIFTY_BK_SL_PCT,
                           MCX_CE_MIN_DAYS_TO_EXPIRY=settings.NIFTY_BK_MIN_DAYS_TO_EXPIRY)


def pick_expiry(expiries: List[str], now: datetime, min_days: int, mode: str) -> Optional[str]:
    today = now.date()
    exps = [e for e in sorted(expiries) if e >= today.isoformat()]
    if mode == "NEAREST":
        return exps[0] if exps else None
    if mode == "NEXT":
        return exps[1] if len(exps) > 1 else None
    return next((e for e in exps if (datetime.fromisoformat(e).date() - today).days >= min_days), None)


def evaluate(bars, settings) -> Optional[dict]:
    """The latest day's levels and breaks, from completed bars (oldest first). None without a previous day."""
    at = [b.timestamp.astimezone(IST) for b in bars]
    day = at[-1].date()
    idx = [i for i in range(len(bars)) if at[i].date() == day]
    prev_day = max((t.date() for t in at if t.date() < day), default=None)
    if prev_day is None:
        return None
    prev = [bars[i] for i in range(len(bars)) if at[i].date() == prev_day]
    end, last = hhmm(settings.NIFTY_BK_RANGE_END), hhmm(settings.NIFTY_BK_LAST_ENTRY)
    rng = [i for i in idx if at[i].time() < end]
    need = (end.hour * 60 + end.minute - (9 * 60 + 15)) // MINUTES
    out = {"day": day.isoformat(), "price": bars[-1].close, "bar_close": at[-1] + TF,
           "pdh": max(b.high for b in prev), "pdl": min(b.low for b in prev),
           "orh": max((bars[i].high for i in rng), default=None), "orl": min((bars[i].low for i in rng), default=None),
           "complete": len(rng) >= need, "upper": None, "lower": None, "breaks": []}
    if not out["complete"]:
        return out
    out["upper"], out["lower"] = max(out["pdh"], out["orh"]), min(out["pdl"], out["orl"])
    seen = set()
    for i in idx:
        if at[i].time() < end:
            continue
        if (at[i] + TF).time() > last:
            break
        c, p = bars[i].close, bars[i - 1].close
        side = ("CE" if c > out["upper"] and p <= out["upper"] else
                "PE" if c < out["lower"] and p >= out["lower"] else None)
        if side is None or side in seen:
            continue
        seen.add(side)
        out["breaks"].append({"at": at[i] + TF, "side": side, "price": c,
                              "level": out["upper"] if side == "CE" else out["lower"]})
    return out


async def oi_snapshot(provider, side: str, level: float, spot: float, chain: List[dict], at: datetime) -> dict:
    """What the option chain showed at a break: the strike nearest the broken level and whether its
    writers were leaving (OI lower than 30 min ago), whether the at-the-money premium rose, the
    biggest call and put OI strikes, and the put/call ratio. `at` is the close of the break candle."""
    leg = "call_options" if side == "CE" else "put_options"
    rows = {float(r["strike_price"]): r for r in chain if r.get("strike_price")}
    oi = lambda r, k: float(((r.get(k) or {}).get("market_data") or {}).get("oi") or 0)
    out: Dict = {"level_strike": None, "oi_now": None, "oi_30m_ago": None, "oi_falling": None, "premium_rising": None}
    if not rows:
        return out
    near = [k for k in rows if abs(k - spot) <= 1000] or list(rows)
    out["call_wall"] = max(near, key=lambda k: oi(rows[k], "call_options"))
    out["put_wall"] = max(near, key=lambda k: oi(rows[k], "put_options"))
    ce, pe = sum(oi(r, "call_options") for r in rows.values()), sum(oi(r, "put_options") for r in rows.values())
    out["pcr"] = round(pe / ce, 2) if ce else None

    async def candles(strike):
        key = (rows[strike].get(leg) or {}).get("instrument_key")
        got = await provider.historical.get_candles(key, timeframe="15m", limit=40) if key else []
        return {c.timestamp.astimezone(IST) + TF: c for c in got}

    wall = min(rows, key=lambda k: abs(k - round(level / 100) * 100))
    out["level_strike"] = wall
    c = await candles(wall)
    now_c, old = c.get(at), c.get(at - 2 * TF)
    if now_c and old:
        out.update(oi_now=now_c.open_interest, oi_30m_ago=old.open_interest, oi_falling=now_c.open_interest < old.open_interest)
    atm = min(rows, key=lambda k: abs(k - spot))
    c = await candles(atm)
    if c.get(at) and c.get(at - TF):
        out["premium_rising"] = c[at].close > c[at - TF].close
    return out


@dataclass
class State:
    done_close: Optional[datetime] = None
    last_fetch: float = 0.0
    first_read: Optional[tuple] = None
    status: Dict = field(default_factory=dict)
    actions: Dict[str, str] = field(default_factory=dict)
    expiries: List[str] = field(default_factory=list)


class NiftyBreak:
    def __init__(self):
        self.state = State()
        self.cfg: Optional[McxSettings] = None
        self.log_path: Optional[Path] = None         # oi_log.jsonl, set by the API module

    @staticmethod
    def _mine(p: dict) -> bool:
        return p.get("strategy") == STRATEGY

    def traded_today(self, engine, side: str, now: datetime) -> bool:
        rows = list(engine.positions.values()) + list(engine.closed_trades)
        return any(self._mine(p) and p["symbol"].endswith(side) and engine.opened_on_ist(p) == now.date() for p in rows)

    async def tick(self, provider, engine, settings, now: Optional[datetime] = None) -> None:
        now = (now or datetime.now(IST)).astimezone(IST)
        if not market_open(now):
            return
        no_login.note(provider, now)         # no Upstox login: the panel says so for a missed signal
        today = now.date().isoformat()
        closed = engine.close_positions_where(
            lambda p: self._mine(p) and (now.time() >= hhmm(settings.NIFTY_BK_EXIT) or opened_before(p, today)), "EOD_CLOSE")
        if closed:
            logger.info("NIFTY_BK square-off: closed %d position(s)", closed)
        if not settings.NIFTY_BK_ENABLED or now.time() >= hhmm(settings.NIFTY_BK_EXIT):
            return
        close = bar_close_now(now, MINUTES)
        st = self.state
        if (now - close < timedelta(seconds=SETTLE_SECONDS) or st.done_close == close
                or time.monotonic() - st.last_fetch < REFETCH_SECONDS):
            return
        st.last_fetch = time.monotonic()
        try:
            await self._check(provider, engine, settings, st, now, close)
        except Exception as exc:
            logger.exception("NIFTY_BK check failed")
            st.status["error"] = str(exc)[:200]

    async def _check(self, provider, engine, settings, st, now, close) -> None:
        if not st.expiries or st.expiries[0] < now.date().isoformat():
            st.expiries = sorted(await provider.options.get_expiries(KEY))
        candles = await provider.historical.get_candles(KEY, timeframe="15m", limit=CANDLES)
        bars = sorted((c for c in candles if c.timestamp.astimezone(IST) + TF <= now), key=lambda c: c.timestamp)
        ev = evaluate(bars, settings) if bars else None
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
        for brk in ev["breaks"]:
            if brk["at"] != ev["bar_close"]:
                continue
            key, pos_id = brk["at"].isoformat(), None
            if now - brk["at"] > timedelta(seconds=FRESH_SECONDS):
                st.actions[key] = "too old to trade (TradePilot was busy or restarting)"
            else:
                st.actions[key], pos_id = await self._act(provider, engine, settings, brk, now)
            logger.info("NIFTY_BK %s at %.2f: %s", brk["side"], brk["price"], st.actions[key])
            events.emit("signal", strategy="NIFTY Break", symbol=SYMBOL, underlying=SYMBOL, side=brk["side"],
                        price=brk["price"], at=brk["at"], action=st.actions[key],
                        detail=f"closed {'above' if brk['side'] == 'CE' else 'below'} the range ({brk['level']:.2f})")
            await self._log_oi(provider, brk, st.actions[key], pos_id, now)

    async def _act(self, provider, engine, settings, brk, now):
        side, cfg = brk["side"], self.cfg or McxSettings(None, default_settings(settings))
        if self.traded_today(engine, side, now):
            return "already traded this side today", None
        if not (settings.ENABLE_AUTO_PAPER_TRADING and engine.risk_manager.is_trading_allowed):
            return "not bought: auto trading is paused", None
        exp = pick_expiry(self.state.expiries, now, cfg.min_days, cfg.expiry_mode)
        if exp is None:
            return f"not bought: no option expiry for the {cfg.expiry_mode.lower()} setting", None
        chain = await provider.options.get_option_chain(KEY, exp)
        spot = float((chain[0].get("underlying_spot_price") if chain else 0) or brk["price"])
        strikes = [float(r["strike_price"]) for r in chain if r.get("strike_price")]
        if not strikes:
            return "not bought: no option chain", None
        strike = min(strikes, key=lambda k: abs(k - spot))
        try:
            res = await buy_option(provider, engine, SYMBOL, exp, strike, side, cfg.lots, cfg.sl_pct,
                                   cfg.target_pct or None, False, settings, now=now, strategy=STRATEGY,
                                   capital_per_trade=cfg.amount if cfg.mode == "AMOUNT" else None)
        except ValueError as exc:
            return f"not bought: {exc}", None
        return f"bought {res['symbol']} x{res['lots']} lot(s) @ {res['fill_price']}", res["position_id"]

    async def _log_oi(self, provider, brk, action, pos_id, now) -> None:
        """Best effort: a missing chain never affects a trade."""
        row = {"at": brk["at"].isoformat(), "side": brk["side"], "price": brk["price"], "level": brk["level"],
               "action": action, "position_id": pos_id}
        try:
            cfg_exp = pick_expiry(self.state.expiries, now, self.cfg.min_days if self.cfg else 3,
                                  self.cfg.expiry_mode if self.cfg else "AUTO")
            chain = await provider.options.get_option_chain(KEY, cfg_exp) if cfg_exp else []
            row.update(expiry=cfg_exp, **await oi_snapshot(provider, brk["side"], brk["level"], brk["price"], chain, brk["at"]))
        except Exception as exc:
            row["oi_error"] = str(exc)[:200]
        if self.log_path:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
            except OSError:
                logger.warning("Could not write %s", self.log_path)

    def oi_log(self, engine, limit: int = 100) -> List[dict]:
        """Logged breaks, newest first, with each trade's result once it has closed."""
        if not self.log_path or not self.log_path.exists():
            return []
        pnl = {t["id"]: (t["net_pnl"], t["pnl_pct"]) for t in engine.closed_trades}
        rows = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            r["net_pnl"], r["pnl_pct"] = pnl.get(r.get("position_id"), (None, None))
            rows.append(r)
        return rows[::-1][:limit]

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
        elif t < hhmm(settings.NIFTY_BK_RANGE_END):
            phase = "FORMING"
        elif t > (datetime.combine(now.date(), hhmm(settings.NIFTY_BK_LAST_ENTRY)) + timedelta(seconds=FRESH_SECONDS)).time():
            phase = "DONE"
        elif s.get("price") and not s.get("complete"):
            phase = "NO_RANGE"
        else:
            phase = "WATCHING"
        r2 = lambda v: round(v, 2) if v is not None else None
        breaks = []
        for b in s.get("breaks", []):
            key = b["at"].isoformat()
            if key not in st.actions and now - b["at"] < timedelta(seconds=120):
                continue                     # still being confirmed
            breaks.append({**b, "at": key, "action": st.actions.get(key)
                           or ("traded" if self.traded_today(engine, b["side"], now) else no_login.reason(b["at"]))})
        return {"enabled": settings.NIFTY_BK_ENABLED, "market_open": market_open(now), "settings": cfg.as_dict(),
                "range_end": settings.NIFTY_BK_RANGE_END, "last_entry": settings.NIFTY_BK_LAST_ENTRY,
                "exit": settings.NIFTY_BK_EXIT, "phase": phase, "error": s.get("error"),
                "price": r2(s.get("price")), "bar_close": s["bar_close"].isoformat() if s.get("bar_close") else None,
                **{k: r2(s.get(k)) for k in ("pdh", "pdl", "orh", "orl", "upper", "lower")},
                "breaks": breaks, "option_expiry": pick_expiry(st.expiries, now, cfg.min_days, cfg.expiry_mode),
                "oi_log": self.oi_log(engine)}


nifty_break = NiftyBreak()
