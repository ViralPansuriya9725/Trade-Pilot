"""
LIVE TRADING: mirror TradePilot's paper trades as real orders on Zerodha and/or Upstox.

You pick one or more broker accounts (e.g. both your Upstox accounts, or Zerodha + Zerodha 2):
every trade is bought on each of them with the same quantity, and each account's exit sells
what that account actually holds.

The paper engine stays in charge: it decides every entry and exit (strategies, your manual
buys, stop loss, target, trailing stop, expiry close, Exit buttons). When Live Trading is ON:

  - each new paper option buy is sent to Zerodha as a real BUY of the same contract and quantity,
    unless it costs more than the max-per-order limit (then it stays paper only);
  - each paper exit of a position that was bought for real is sent as a real SELL of the
    quantity actually held. Sells are never blocked, even if Live Trading was switched off since.

Orders are LIMIT orders a little beyond the current price (buy +2%, sell -2%, rounded to the
tick), so they fill like market orders but can't fill at a wild price. Product: intraday (Kite
MIS / Upstox I) when CARRY_FORWARD is off (the default: everything squares off the same day),
otherwise NRML / D; a sell always uses the product its buy used. Unfilled after 30 s:
cancelled; a sell is then retried twice at the newer price.
Every order is logged to data/live_orders.jsonl and announced with a Mac notification.
"""

import asyncio
import json
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import pytz

from app.brokers.base import BrokerError
from app.core.config import settings
from app.brokers.hub import broker_hub
from app.brokers.upstox_orders import upstox_orders
from app.brokers.zerodha import KiteOrders

BROKERS = ("zerodha", "zerodha2", "upstox", "upstox2")

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

LOG_PATH = Path(__file__).resolve().parents[2] / "data" / "live_orders.jsonl"
PAPER_ONLY = ("MCX_RB", "NIFTY_BK", "MCX_XO", "USD_IX", "USD_NQ", "USD_BTC", "USD_ETH", "USD_XAU", "SKIP_REV")      # strategies that may never place a real order
DEFAULT_MAX_ORDER_VALUE = 50000.0
BUY_BUFFER, SELL_BUFFER = 0.02, 0.02
FILL_WAIT_SECONDS = 30
POLL_SECONDS = 2
SELL_RETRIES = 2
DONE = ("COMPLETE", "REJECTED", "CANCELLED")


def round_tick(price: float, tick: float, up: bool) -> float:
    tick = tick or 0.05
    n = price / tick
    n = math.ceil(n - 1e-9) if up else math.floor(n + 1e-9)
    return round(max(n, 1) * tick, 2)


class LiveTrader:
    def __init__(self, store=None, log_path: Optional[Path] = LOG_PATH, notify: Optional[Callable] = None):
        self.store = store or broker_hub.store
        self.log_path = log_path
        self.notify = notify
        self.engine = None
        self.engines: list = []               # every paper account mirrored (main + MCX Chandelier)
        self._recent: List[dict] = self._read_log()
        self._sleep = asyncio.sleep           # tests replace this

    # ---- settings (saved with the broker settings, private file)
    def accounts(self) -> List[str]:
        """The broker accounts every live trade goes to (one or more, e.g. both Upstox accounts)."""
        picked = self.store.setting("live_brokers")
        if isinstance(picked, list):
            picked = [b for b in picked if b in BROKERS]
        else:
            old = self.store.setting("live_broker")          # before several accounts could be live
            picked = [old] if old in BROKERS else []
        return list(dict.fromkeys(picked)) or ["zerodha"]

    def settings(self) -> dict:
        accounts = self.accounts()
        return {
            "enabled": bool(self.store.setting("live_enabled", False)),
            "brokers": accounts,
            "broker": accounts[0],
            "max_order_value": float(self.store.setting("live_max_order_value", DEFAULT_MAX_ORDER_VALUE)),
            "manual": bool(self.store.setting("live_manual", True)),
            "auto": bool(self.store.setting("live_auto", True)),
            # MCX Chandelier has its own paper account; it goes live only when picked here (off by default)
            "mcx": bool(self.store.setting("live_mcx", False)),
            # NIFTY EMA/SMA Cross has its own paper account too; live only when picked here (off by default)
            "niftyxo": bool(self.store.setting("live_niftyxo", False)),
        }

    def update(self, enabled=None, max_order_value=None, manual=None, auto=None, broker=None, mcx=None,
               brokers=None, niftyxo=None) -> dict:
        if broker is not None and brokers is None:
            brokers = [broker]
        if brokers is not None:
            brokers = list(dict.fromkeys(brokers))
            bad = [b for b in brokers if b not in BROKERS]
            if bad or not brokers:
                raise ValueError(f"live accounts must be one or more of {', '.join(BROKERS)}")
            if self.settings()["enabled"] and brokers != self.accounts():
                raise ValueError("Switch Live Trading off before changing the accounts")
            self.store.set_setting("live_brokers", brokers)
            self.store.set_setting("live_broker", brokers[0])
        if max_order_value is not None:
            if max_order_value <= 0:
                raise ValueError("max ₹ per order must be more than 0")
            self.store.set_setting("live_max_order_value", float(max_order_value))
        if manual is not None:
            self.store.set_setting("live_manual", bool(manual))
        if auto is not None:
            self.store.set_setting("live_auto", bool(auto))
        if mcx is not None:
            self.store.set_setting("live_mcx", bool(mcx))
        if niftyxo is not None:
            self.store.set_setting("live_niftyxo", bool(niftyxo))
        if enabled is not None:
            if enabled:
                missing = [broker_hub.display_name(b) for b in self.accounts() if not self.executor(b).connected]
                if missing:
                    raise ValueError(f"Log in to {' and '.join(missing)} on the Brokers tab before switching Live Trading on")
            self.store.set_setting("live_enabled", bool(enabled))
            self._log({"event": "LIVE_ON" if enabled else "LIVE_OFF", "brokers": self.accounts()})
        return self.settings()

    @property
    def connector(self):
        return broker_hub.get("zerodha")

    def executor(self, broker: Optional[str] = None):
        """The order sender for a broker account (default: the first picked one)."""
        broker = broker or self.accounts()[0]
        if broker in ("upstox", "upstox2"):
            return upstox_orders(broker)
        c = broker_hub.get(broker) or self.connector
        if not hasattr(c, "_orders"):
            c._orders = KiteOrders(c)
        return c._orders

    # ---- engine hooks (sync; the real work runs as a background task)
    def attach(self, engine) -> None:
        if self.engine is None:
            self.engine = engine
        if engine not in self.engines:
            self.engines.append(engine)
        engine.on_open = self.on_open
        engine.on_exit = self.on_exit

    def _pos(self, pos_id: str) -> Optional[dict]:
        """The live position with this id in whichever attached account holds it."""
        for e in self.engines or ([self.engine] if self.engine else []):
            p = e.positions.get(pos_id)
            if p is not None:
                return p
        return None

    @staticmethod
    def panel(pos: dict) -> str:
        """Which dashboard panel a trade belongs to: manual (Manual Trading), mcx (MCX Chandelier),
        niftyxo (NIFTY EMA/SMA Cross) or auto (the Paper Trading Terminal's automatic strategies)."""
        strategy = pos.get("strategy") or ""
        return {"MANUAL": "manual", "MCX_CE": "mcx", "NIFTY_XO": "niftyxo"}.get(strategy, "auto")

    def wanted(self, pos: dict) -> bool:
        if pos.get("strategy") in PAPER_ONLY or pos.get("paper_only"):   # e.g. trades taken from Telegram
            return False
        s = self.settings()
        return s["enabled"] and s[self.panel(pos)]

    # ---- one live leg per broker account, summed up on pos["live"]
    @staticmethod
    def legs(live: dict) -> Dict[str, dict]:
        """pos['live']['accounts'] (a position saved before several accounts existed is one leg)."""
        if "accounts" not in live:
            if not live:
                return {}
            live["accounts"] = {live.get("broker") or "zerodha": {k: v for k, v in live.items()}}
        return live["accounts"]

    @staticmethod
    def _summarise(live: dict) -> None:
        legs = list((live.get("accounts") or {}).values())
        if not legs:
            return
        live["filled"] = sum(int(l.get("filled", 0)) for l in legs)
        live["sold"] = sum(int(l.get("sold", 0)) for l in legs)
        st = {l.get("status") for l in legs}
        if len(st) == 1:
            live["status"] = st.pop()
        elif "SENDING" in st:
            live["status"] = "SENDING"
        elif st & {"FILLED", "PARTIAL"}:
            live["status"] = "PARTIAL"                     # filled on some accounts only
        else:
            live["status"] = sorted(st)[0]

    def on_open(self, pos: dict) -> None:
        if not self.wanted(pos):
            return
        accounts = self.accounts()
        pos["live"] = {"status": "SENDING", "filled": 0, "sold": 0,
                       "accounts": {b: {"status": "SENDING", "filled": 0, "sold": 0, "orders": [], "broker": b}
                                    for b in accounts}}
        for b in accounts:
            self._spawn(self.buy(pos["id"], b))

    def on_exit(self, pos: dict, qty: int, reason: str) -> None:
        live = pos.get("live") or {}
        full = pos["quantity"] - qty <= 0
        for broker, leg in self.legs(live).items():
            held = int(leg.get("filled", 0)) - int(leg.get("sold", 0))
            if held <= 0:
                continue
            sell_qty = held if full else min(qty, held)        # full exit: sell everything held
            leg["sold"] = int(leg.get("sold", 0)) + sell_qty
            self._spawn(self.sell(pos["id"], sell_qty, reason, dict(pos), broker))
        self._summarise(live)

    @staticmethod
    def _spawn(coro) -> None:
        try:
            asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()

    # ---- quantity: TradePilot counts units; MCX orders are in lots (x the broker's lot unit)
    @staticmethod
    def _order_qty(pos: dict, units: int, per_lot: Optional[int]) -> int:
        if not per_lot:
            return units
        return max(1, units // max(1, int(pos.get("lot_size") or 1))) * per_lot

    @staticmethod
    def _units(pos: dict, filled: int, per_lot: Optional[int]) -> int:
        if not per_lot:
            return filled
        return (filled // per_lot) * int(pos.get("lot_size") or 1)

    # ---- buy (one account)
    async def buy(self, pos_id: str, broker: Optional[str] = None) -> None:
        await self._sleep(0.5)                       # let the entry finish setting expiry / underlying
        pos = self._pos(pos_id)
        if not pos:
            return
        broker = broker or self.accounts()[0]
        live = pos.setdefault("live", {"status": "SENDING", "filled": 0, "sold": 0, "accounts": {}})
        leg = self.legs(live).setdefault(broker, {"status": "SENDING", "filled": 0, "sold": 0, "orders": [], "broker": broker})
        units = int(pos["quantity"])
        value = float(pos["entry_price"]) * units
        limit = self.settings()["max_order_value"]
        rec = {"event": "BUY", "position_id": pos_id, "symbol": pos["symbol"], "strategy": pos.get("strategy"),
               "qty": units, "ref_price": round(float(pos["entry_price"]), 2), "value": round(value, 2), "broker": broker}
        if value > limit:
            leg["status"] = "BLOCKED"
            self._done(pos, rec, "BLOCKED", f"₹{value:,.0f} is over the ₹{limit:,.0f} max per order: paper only")
            return
        ex = self.executor(broker)
        if not ex.connected:
            leg["status"] = "FAILED"
            self._done(pos, rec, "FAILED", f"{broker_hub.display_name(broker)} is not logged in: paper only")
            return
        try:
            inst = await ex.find(pos)
            qty = self._order_qty(pos, units, inst["per_lot"])
            price = round_tick(float(pos["current_price"] or pos["entry_price"]) * (1 + BUY_BUFFER), inst["tick"], up=True)
            # intraday product (MIS / I) unless the trade may be held overnight (a High Volume runner)
            intraday = not (settings.CARRY_FORWARD or (settings.HV_CARRY_RUNNERS and pos.get("carry_ok")))
            oid = await ex.place(inst["symbol"], inst["exchange"], "BUY", qty, price, intraday=intraday)
            leg["orders"].append(oid)
            leg.update(broker=broker, intraday=intraday, tradingsymbol=inst["symbol"], exchange=inst["exchange"],
                       tick=inst["tick"], per_lot=inst["per_lot"])
            st = await self._wait(ex, oid)
            filled_units = self._units(pos, st["filled"], inst["per_lot"])
            leg.update(filled=filled_units, avg_price=st["avg_price"])
            leg["status"] = "FILLED" if filled_units >= units else ("PARTIAL" if filled_units else "NOT_FILLED")
            rec.update(order_id=oid, tradingsymbol=inst["symbol"], limit_price=price, filled=filled_units,
                       avg_price=st["avg_price"])
            self._done(pos, rec, leg["status"], st["message"] or st["status"])
        except BrokerError as exc:
            leg["status"] = "FAILED"
            self._done(pos, rec, "FAILED", str(exc))
        except Exception as exc:
            leg["status"] = "FAILED"
            logger.exception("Live BUY failed for %s on %s", pos.get("symbol"), broker)
            self._done(pos, rec, "FAILED", type(exc).__name__)

    # ---- sell (one account: always the one the leg was bought on)
    async def sell(self, pos_id: str, units: int, reason: str, snapshot: dict, broker: Optional[str] = None) -> None:
        pos = self._pos(pos_id) or snapshot
        live = pos.get("live") or snapshot.get("live") or {}
        legs = self.legs(live)
        broker = broker or next(iter(legs), "zerodha")
        leg = legs.get(broker) or {}
        name = broker_hub.display_name(broker)
        rec = {"event": "SELL", "position_id": pos_id, "symbol": pos["symbol"], "strategy": pos.get("strategy"),
               "qty": units, "reason": reason, "ref_price": round(float(pos.get("current_price") or 0), 2),
               "broker": broker}
        if not leg.get("tradingsymbol"):
            self._done(pos, rec, "FAILED", f"no live buy recorded on {name} for this position")
            return
        left = units
        ex = self.executor(broker)
        st: dict = {}
        try:
            for attempt in range(SELL_RETRIES + 1):
                p = self._pos(pos_id) or pos
                ref = float(p.get("current_price") or pos.get("current_price") or 0)
                price = round_tick(ref * (1 - SELL_BUFFER), leg.get("tick", 0.05), up=False)
                qty = self._order_qty(pos, left, leg.get("per_lot"))
                # sell with the same product it was bought with, or it would open a new position
                oid = await ex.place(leg["tradingsymbol"], leg["exchange"], "SELL", qty, price,
                                     intraday=bool(leg.get("intraday")))
                leg.setdefault("orders", []).append(oid)
                st = await self._wait(ex, oid)
                got = self._units(pos, st["filled"], leg.get("per_lot"))
                left -= got
                rec.update(order_id=oid, limit_price=price, avg_price=st["avg_price"], filled=units - left)
                if left <= 0 or st["status"] == "REJECTED":
                    break
            status = "FILLED" if left <= 0 else ("REJECTED" if rec.get("filled", 0) == 0 else "PARTIAL")
            note = "" if left <= 0 else f"{left} still held on {name}: check and exit there"
            self._done(pos, rec, status, note or st.get("message", ""))
        except Exception as exc:
            logger.exception("Live SELL failed for %s on %s", pos.get("symbol"), broker)
            self._done(pos, rec, "FAILED", f"{exc} · {left} may still be held on {name}: check and exit there")

    async def _wait(self, ex, order_id: str) -> dict:
        st = {"status": "UNKNOWN", "filled": 0, "avg_price": 0.0, "message": ""}
        waited = 0
        while waited < FILL_WAIT_SECONDS:
            st = await ex.status(order_id)
            if st["status"] in DONE:
                return st
            await self._sleep(POLL_SECONDS)
            waited += POLL_SECONDS
        try:
            await ex.cancel(order_id)                         # not filled in time: don't leave it working
        except BrokerError:
            pass
        st = await ex.status(order_id)
        st["message"] = st.get("message") or f"not filled in {FILL_WAIT_SECONDS}s, cancelled"
        return st

    # ---- log + notifications
    def _done(self, pos: dict, rec: dict, status: str, note: str) -> None:
        rec.update(status=status, note=note)
        if pos.get("live"):
            self._summarise(pos["live"])
        self._log(rec)
        for e in self.engines or ([self.engine] if self.engine else []):
            e.save_open_positions()
        msg = (f"{rec['event']} {rec['symbol']} {rec.get('qty')}"
               + (f" on {broker_hub.display_name(rec['broker'])}" if rec.get("broker") else "") + f" · {status}") + (f" · {note}" if note else "")
        (logger.warning if status in ("FAILED", "REJECTED", "BLOCKED", "PARTIAL", "NOT_FILLED") else logger.info)("LIVE %s", msg)
        if self.notify:
            try:
                self.notify(f"TradePilot LIVE: {rec['event']} {status}", msg)
            except Exception:
                pass

    def _log(self, rec: dict) -> None:
        rec = dict(rec, at=datetime.now(IST).isoformat())
        self._recent.append(rec)
        self._recent = self._recent[-300:]
        if self.log_path:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")
            except OSError:
                logger.warning("Could not write %s", self.log_path)

    def _read_log(self) -> List[dict]:
        if not self.log_path or not self.log_path.exists():
            return []
        out = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines()[-300:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def recent(self, limit: int = 100) -> List[dict]:
        return list(reversed(self._recent[-limit:]))


live_trader = LiveTrader()
