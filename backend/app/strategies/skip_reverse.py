"""
Reverse skipped signals. PAPER ONLY, its own account (data/skip_reverse/): never attached to Live
Trading, and brokers/live.py refuses the strategy as well.

When the main account skips a PDH call, PDL put or High Volume signal (low volume, NIFTY rule, faded
opening break, ...; see paper_trading/skip_log), this account buys the opposite ATM option instead:
a skipped call buys the put, a skipped put buys the call. The same as the "Reversed" column of the
Skipped Trades Result panel, but traded live on paper:

  option      ATM strike nearest the stock price, nearest expiry after today
  size        OPTION_CAPITAL_PER_TRADE in whole lots
  PDH / PDL   stop loss OPTION_SL_PCT, target OPTION_TARGET_PCT, trailing stop OPTION_TRAIL_SL_PCT
              once up OPTION_TRAIL_START_PCT
  High Volume stop loss HV_ORB_SL_PCT, target HV_ORB_TARGET_PCT
  refused     premium below the strategy's minimum, or the option not traded in the last few minutes
  not         a stock the main account already holds, or a skip only because auto trading was paused
              or the daily loss limit was hit
  when        a new skip only (not one seen before a restart), between ENTRY_START and ENTRY_CUTOFF,
              while auto trading is on; one trade per stock and direction a day
  square-off  OPTION_EOD_EXIT, like every NSE option trade
"""

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from app.paper_trading.manual import IST, buy_option, market_open
from app.paper_trading.skip_replay import reason_group, wanted

logger = logging.getLogger("tradepilot")

STRATEGY = "SKIP_REV"
FRESH_SECONDS = 180          # a skip older than this when we get to it is not traded
# skips that say nothing about the signal: the main account was paused or hit its loss limit
NOT_A_FILTER = ("auto trading paused", "daily loss limit")
NAMES = {"PDH_BREAKOUT": "PDH call", "PDL_BREAKDOWN": "PDL put", "HV_ORB": "High Volume"}


def hhmm(s: str):
    return datetime.strptime(s, "%H:%M").time()


def rules(strategy: str, settings) -> dict:
    if strategy == "HV_ORB":
        return {"sl": settings.HV_ORB_SL_PCT, "tgt": settings.HV_ORB_TARGET_PCT, "trail": False,
                "min_premium": settings.HV_ORB_MIN_PREMIUM}
    return {"sl": settings.OPTION_SL_PCT, "tgt": settings.OPTION_TARGET_PCT, "trail": True,
            "min_premium": settings.PDH_MIN_PREMIUM}


class SkipReverse:
    def __init__(self, path: Optional[Path] = None):
        self.path = path
        self.day = ""
        self.queue: List[tuple] = []             # (row, seen at)
        self.done: Dict[str, dict] = {}          # "SYMBOL|CE" -> what happened, today
        self.actions: List[dict] = []            # today's skips and what this account did, newest last
        self._load()

    def _today(self, now: Optional[datetime] = None) -> str:
        return (now or datetime.now(IST)).astimezone(IST).date().isoformat()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if d.get("day") == self._today():
                self.day, self.done, self.actions = d["day"], d.get("done", {}), d.get("actions", [])
        except (OSError, ValueError, TypeError, KeyError):
            logger.warning("Could not read %s; starting empty", self.path)

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"day": self.day, "done": self.done, "actions": self.actions[-500:]}),
                                 encoding="utf-8")
        except OSError:
            logger.warning("Could not save %s", self.path)

    def _new_day(self, now: datetime) -> None:
        day = self._today(now)
        if day != self.day:
            self.day, self.done, self.actions = day, {}, []      # queued skips stay (each is checked for age)

    def on_skip(self, row: dict, now: Optional[datetime] = None) -> None:
        """skip_log calls this for each new skip row (sync, so it only queues)."""
        if wanted(row) and not any(x in row.get("reason", "").lower() for x in NOT_A_FILTER):
            self.queue.append((dict(row), (now or datetime.now(IST)).astimezone(IST)))

    def _note(self, row: dict, side: str, now: datetime, text: str, option: Optional[str] = None) -> str:
        self.actions.append({"at": now.isoformat(), "symbol": row["symbol"], "strategy": row["strategy"],
                             "skipped": "CE" if side == "PE" else "PE", "side": side, "reason": row["reason"],
                             "group": reason_group(row["reason"]), "option": option, "action": text})
        self._save()
        return text

    async def tick(self, provider, engine, settings, now: Optional[datetime] = None) -> None:
        now = (now or datetime.now(IST)).astimezone(IST)
        self._new_day(now)
        todo, self.queue = self.queue, []
        for row, seen in todo:
            side = "PE" if row.get("side") in ("CALL", "CE") else "CE"
            key = f"{row['symbol']}|{side}"
            if key in self.done:
                continue                          # one trade per stock and direction a day
            try:
                text, option = await self._act(provider, engine, settings, row, side, seen, now)
            except Exception as exc:              # one bad skip never stops the rest
                logger.warning("SKIP_REV %s failed: %s", row.get("symbol"), exc)
                text, option = f"not bought: {str(exc)[:120]}", None
            if text.startswith("bought"):             # a refusal leaves the stock free for a later skip
                self.done[key] = {"at": now.isoformat(), "option": option}
            self._note(row, side, now, text, option)
            logger.info("SKIP_REV %s %s (skipped %s, %s): %s", row["symbol"], side, NAMES.get(row["strategy"]),
                        row["reason"][:60], text)

    async def _act(self, provider, engine, settings, row, side, seen, now) -> tuple:
        if not settings.SKIP_REV_ENABLED:
            return "not bought: Reverse Skips is switched off", None
        if not market_open(now):
            return "not bought: market closed", None
        if now - seen > timedelta(seconds=FRESH_SECONDS):
            return "not bought: skip too old (TradePilot was busy)", None
        t = now.time()
        if t < hhmm(settings.ENTRY_START) or t > hhmm(settings.ENTRY_CUTOFF):
            return f"not bought: outside {settings.ENTRY_START}-{settings.ENTRY_CUTOFF}", None
        if not (settings.ENABLE_AUTO_PAPER_TRADING and engine.risk_manager.is_trading_allowed):
            return "not bought: auto trading is paused", None
        sym = row["symbol"]
        inst = await provider.instruments.find(sym)
        if inst is None:
            return "not bought: stock not found", None
        today = now.date().isoformat()
        upcoming = sorted(e for e in await provider.options.get_expiries(inst.id) if e > today)
        if not upcoming:
            return "not bought: no option expiry", None
        expiry = upcoming[0]
        chain = await provider.options.get_option_chain(inst.id, expiry)
        spot = float((chain[0].get("underlying_spot_price") if chain else 0) or 0)
        legs = [r for r in chain if r.get("strike_price") and (r.get("call_options" if side == "CE" else "put_options") or {}).get("instrument_key")]
        if not legs or spot <= 0:
            return "not bought: no option chain", None
        r = min(legs, key=lambda x: abs(float(x["strike_price"]) - spot))
        strike = float(r["strike_price"])
        option = f"{sym} {expiry} {strike:g} {side}"
        rl = rules(row["strategy"], settings)
        ltp = float(((r.get("call_options" if side == "CE" else "put_options") or {}).get("market_data") or {}).get("ltp") or 0)
        if rl["min_premium"] and ltp < rl["min_premium"]:
            return f"not bought: premium {ltp:.2f} below {rl['min_premium']:g}", option
        try:
            res = await buy_option(provider, engine, sym, expiry, strike, side, 1, rl["sl"], rl["tgt"] or None,
                                   rl["trail"], settings, now=now, strategy=STRATEGY,
                                   capital_per_trade=settings.OPTION_CAPITAL_PER_TRADE or None)
        except ValueError as exc:
            return f"not bought: {exc}", option
        engine.set_position_fields(res["position_id"], reversed_from=row["strategy"], skip_reason=row["reason"])
        return f"bought {res['symbol']} x{res['lots']} lot(s) @ {res['fill_price']}", option

    def snapshot(self, settings, now: Optional[datetime] = None) -> dict:
        now = (now or datetime.now(IST)).astimezone(IST)
        today = self.day == self._today(now)
        acts = list(reversed(self.actions)) if today else []
        return {"enabled": settings.SKIP_REV_ENABLED, "market_open": market_open(now),
                "entry_start": settings.ENTRY_START, "entry_cutoff": settings.ENTRY_CUTOFF, "exit": settings.OPTION_EOD_EXIT,
                "amount": settings.OPTION_CAPITAL_PER_TRADE,
                "rules": {"PDH / PDL": rules("PDH_BREAKOUT", settings), "High Volume": rules("HV_ORB", settings)},
                "trail": {"start": settings.OPTION_TRAIL_START_PCT, "sl": settings.OPTION_TRAIL_SL_PCT},
                "bought_today": sum(1 for a in acts if a["action"].startswith("bought")),
                "actions": acts[:300], "waiting": len(self.queue)}


_path = None
try:
    from app.paper_trading.trade_history import DEFAULT_HISTORY_FILE
    _path = DEFAULT_HISTORY_FILE.parent / "skip_reverse" / "state.json" if DEFAULT_HISTORY_FILE else None
except Exception:      # pragma: no cover
    pass

skip_reverse = SkipReverse(_path)
