"""
LIVE TRADING: mirror TradePilot's paper trades as real orders on Zerodha or Upstox (your choice).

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

BROKERS = ("zerodha", "upstox", "upstox2")

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

LOG_PATH = Path(__file__).resolve().parents[2] / "data" / "live_orders.jsonl"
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
    def settings(self) -> dict:
        return {
            "enabled": bool(self.store.setting("live_enabled", False)),
            "broker": self.store.setting("live_broker", "zerodha") if self.store.setting("live_broker") in BROKERS else "zerodha",
            "max_order_value": float(self.store.setting("live_max_order_value", DEFAULT_MAX_ORDER_VALUE)),
            "manual": bool(self.store.setting("live_manual", True)),
            "auto": bool(self.store.setting("live_auto", True)),
            # MCX Chandelier has its own paper account; it goes live only when picked here (off by default)
            "mcx": bool(self.store.setting("live_mcx", False)),
        }

    def update(self, enabled=None, max_order_value=None, manual=None, auto=None, broker=None, mcx=None) -> dict:
        if broker is not None:
            if broker not in BROKERS:
                raise ValueError(f"live broker must be one of {', '.join(BROKERS)}")
            if self.settings()["enabled"] and broker != self.settings()["broker"]:
                raise ValueError("Switch Live Trading off before changing the broker")
            self.store.set_setting("live_broker", broker)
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
        if enabled is not None:
            if enabled and not self.executor().connected:
                name = broker_hub.display_name(self.settings()["broker"])
                raise ValueError(f"Log in to {name} on the Brokers tab before switching Live Trading on")
            self.store.set_setting("live_enabled", bool(enabled))
            self._log({"event": "LIVE_ON" if enabled else "LIVE_OFF"})
        return self.settings()

    @property
    def connector(self):
        return broker_hub.get("zerodha")

    def executor(self, broker: Optional[str] = None):
        """The order sender for the chosen broker (or the one a position was bought with)."""
        broker = broker or self.settings()["broker"]
        if broker in ("upstox", "upstox2"):
            return upstox_orders(broker)
        c = self.connector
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
        """Which dashboard panel a trade belongs to: manual (Manual Trading), mcx (MCX Chandelier)
        or auto (the Paper Trading Terminal's automatic strategies)."""
        strategy = pos.get("strategy") or ""
        return "manual" if strategy == "MANUAL" else "mcx" if strategy == "MCX_CE" else "auto"

    def wanted(self, pos: dict) -> bool:
        s = self.settings()
        return s["enabled"] and s[self.panel(pos)]

    def on_open(self, pos: dict) -> None:
        if not self.wanted(pos):
            return
        pos["live"] = {"status": "SENDING", "filled": 0, "orders": []}
        self._spawn(self.buy(pos["id"]))

    def on_exit(self, pos: dict, qty: int, reason: str) -> None:
        live = pos.get("live") or {}
        held = int(live.get("filled", 0)) - int(live.get("sold", 0))
        if held <= 0:
            return
        sell_qty = held if pos["quantity"] - qty <= 0 else min(qty, held)   # full exit: sell everything held
        live["sold"] = int(live.get("sold", 0)) + sell_qty
        self._spawn(self.sell(pos["id"], sell_qty, reason, dict(pos)))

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

    # ---- buy
    async def buy(self, pos_id: str) -> None:
        await self._sleep(0.5)                       # let the entry finish setting expiry / underlying
        pos = self._pos(pos_id)
        if not pos:
            return
        live = pos.setdefault("live", {"status": "SENDING", "filled": 0, "orders": []})
        units = int(pos["quantity"])
        value = float(pos["entry_price"]) * units
        limit = self.settings()["max_order_value"]
        rec = {"event": "BUY", "position_id": pos_id, "symbol": pos["symbol"], "strategy": pos.get("strategy"),
               "qty": units, "ref_price": round(float(pos["entry_price"]), 2), "value": round(value, 2)}
        if value > limit:
            live["status"] = "BLOCKED"
            self._done(pos, rec, "BLOCKED", f"₹{value:,.0f} is over the ₹{limit:,.0f} max per order: paper only")
            return
        ex = self.executor()
        rec["broker"] = ex.name
        if not ex.connected:
            live["status"] = "FAILED"
            self._done(pos, rec, "FAILED", f"{ex.name.title()} is not logged in: paper only")
            return
        try:
            inst = await ex.find(pos)
            qty = self._order_qty(pos, units, inst["per_lot"])
            price = round_tick(float(pos["current_price"] or pos["entry_price"]) * (1 + BUY_BUFFER), inst["tick"], up=True)
            intraday = not settings.CARRY_FORWARD          # intraday product (MIS / I) when nothing is carried
            oid = await ex.place(inst["symbol"], inst["exchange"], "BUY", qty, price, intraday=intraday)
            live["orders"].append(oid)
            live.update(broker=ex.name, intraday=intraday, tradingsymbol=inst["symbol"], exchange=inst["exchange"], tick=inst["tick"],
                        per_lot=inst["per_lot"])
            st = await self._wait(ex, oid)
            filled_units = self._units(pos, st["filled"], inst["per_lot"])
            live.update(filled=filled_units, avg_price=st["avg_price"])
            live["status"] = "FILLED" if filled_units >= units else ("PARTIAL" if filled_units else "NOT_FILLED")
            rec.update(order_id=oid, tradingsymbol=inst["symbol"], limit_price=price, filled=filled_units,
                       avg_price=st["avg_price"])
            self._done(pos, rec, live["status"], st["message"] or st["status"])
        except BrokerError as exc:
            live["status"] = "FAILED"
            self._done(pos, rec, "FAILED", str(exc))
        except Exception as exc:
            live["status"] = "FAILED"
            logger.exception("Live BUY failed for %s", pos.get("symbol"))
            self._done(pos, rec, "FAILED", type(exc).__name__)

    # ---- sell
    async def sell(self, pos_id: str, units: int, reason: str, snapshot: dict) -> None:
        pos = self._pos(pos_id) or snapshot
        live = pos.get("live") or snapshot.get("live") or {}
        rec = {"event": "SELL", "position_id": pos_id, "symbol": pos["symbol"], "strategy": pos.get("strategy"),
               "qty": units, "reason": reason, "ref_price": round(float(pos.get("current_price") or 0), 2)}
        if not live.get("tradingsymbol"):
            self._done(pos, rec, "FAILED", "no live buy recorded for this position")
            return
        left = units
        ex = self.executor(live.get("broker") or "zerodha")      # sell where it was bought
        rec["broker"] = ex.name
        try:
            for attempt in range(SELL_RETRIES + 1):
                p = self._pos(pos_id) or pos
                ref = float(p.get("current_price") or pos.get("current_price") or 0)
                price = round_tick(ref * (1 - SELL_BUFFER), live.get("tick", 0.05), up=False)
                qty = self._order_qty(pos, left, live.get("per_lot"))
                # sell with the same product it was bought with, or it would open a new position
                oid = await ex.place(live["tradingsymbol"], live["exchange"], "SELL", qty, price,
                                     intraday=bool(live.get("intraday")))
                live.setdefault("orders", []).append(oid)
                st = await self._wait(ex, oid)
                got = self._units(pos, st["filled"], live.get("per_lot"))
                left -= got
                rec.update(order_id=oid, limit_price=price, avg_price=st["avg_price"], filled=units - left)
                if left <= 0 or st["status"] == "REJECTED":
                    break
            status = "FILLED" if left <= 0 else ("REJECTED" if rec.get("filled", 0) == 0 else "PARTIAL")
            note = "" if left <= 0 else f"{left} still held on Zerodha: check and exit there"
            self._done(pos, rec, status, note or st.get("message", ""))
        except Exception as exc:
            logger.exception("Live SELL failed for %s", pos.get("symbol"))
            self._done(pos, rec, "FAILED", f"{exc} · {left} may still be held on Zerodha: check and exit there")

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
        self._log(rec)
        for e in self.engines or ([self.engine] if self.engine else []):
            e.save_open_positions()
        msg = f"{rec['event']} {rec['symbol']} {rec.get('qty')} · {status}" + (f" · {note}" if note else "")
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
