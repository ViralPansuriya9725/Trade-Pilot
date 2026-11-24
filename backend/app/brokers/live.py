"""
LIVE TRADING: mirror TradePilot's paper trades as real orders on Zerodha.

The paper engine stays in charge: it decides every entry and exit (strategies, your manual
buys, stop loss, target, trailing stop, expiry close, Exit buttons). When Live Trading is ON:

  - each new paper option buy is sent to Zerodha as a real BUY of the same contract and quantity,
    unless it costs more than the max-per-order limit (then it stays paper only);
  - each paper exit of a position that was bought for real is sent as a real SELL of the
    quantity actually held. Sells are never blocked, even if Live Trading was switched off since.

Orders are LIMIT orders a little beyond the current price (buy +2%, sell -2%, rounded to the
tick), so they fill like market orders but can't fill at a wild price. Unfilled after 30 s:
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
from app.brokers.hub import broker_hub
from app.brokers.zerodha import KiteOrders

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
        self._recent: List[dict] = self._read_log()
        self._sleep = asyncio.sleep           # tests replace this

    # ---- settings (saved with the broker settings, private file)
    def settings(self) -> dict:
        return {
            "enabled": bool(self.store.setting("live_enabled", False)),
            "broker": "zerodha",
            "max_order_value": float(self.store.setting("live_max_order_value", DEFAULT_MAX_ORDER_VALUE)),
            "manual": bool(self.store.setting("live_manual", True)),
            "auto": bool(self.store.setting("live_auto", True)),
        }

    def update(self, enabled=None, max_order_value=None, manual=None, auto=None) -> dict:
        if max_order_value is not None:
            if max_order_value <= 0:
                raise ValueError("max ₹ per order must be more than 0")
            self.store.set_setting("live_max_order_value", float(max_order_value))
        if manual is not None:
            self.store.set_setting("live_manual", bool(manual))
        if auto is not None:
            self.store.set_setting("live_auto", bool(auto))
        if enabled is not None:
            if enabled and not self.connector.connected:
                raise ValueError("Log in to Zerodha on the Brokers tab before switching Live Trading on")
            self.store.set_setting("live_enabled", bool(enabled))
            self._log({"event": "LIVE_ON" if enabled else "LIVE_OFF"})
        return self.settings()

    @property
    def connector(self):
        return broker_hub.get("zerodha")

    def orders(self) -> KiteOrders:
        c = self.connector
        if not hasattr(c, "_orders"):
            c._orders = KiteOrders(c)
        return c._orders

    # ---- engine hooks (sync; the real work runs as a background task)
    def attach(self, engine) -> None:
        self.engine = engine
        engine.on_open = self.on_open
        engine.on_exit = self.on_exit

    def wanted(self, pos: dict) -> bool:
        s = self.settings()
        manual = (pos.get("strategy") or "") == "MANUAL"
        return s["enabled"] and (s["manual"] if manual else s["auto"])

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

    # ---- contract
    async def _contract(self, pos: dict) -> dict:
        from app.paper_trading.position_chart import parse_option_symbol
        opt = parse_option_symbol(pos["symbol"])
        if not pos.get("is_option") or not opt or not pos.get("expiry"):
            raise BrokerError("only option positions can be traded live")
        underlying, strike, kind = opt
        exchange = "MCX" if pos.get("exchange") == "MCX" else "NFO"
        inst = await self.orders().find_option(pos.get("underlying") or underlying, pos["expiry"][:10], strike, kind, exchange)
        if not inst:
            raise BrokerError(f"{pos['symbol']} not found in Zerodha's {exchange} contracts")
        return inst

    @staticmethod
    def _order_qty(pos: dict, units: int, exchange: str) -> int:
        """NFO orders are in units (multiples of the lot); MCX orders are in lots."""
        if exchange == "MCX":
            return max(1, units // max(1, int(pos.get("lot_size") or 1)))
        return units

    # ---- buy
    async def buy(self, pos_id: str) -> None:
        await self._sleep(0.5)                       # let the entry finish setting expiry / underlying
        pos = self.engine.positions.get(pos_id) if self.engine else None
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
        if not self.connector.connected:
            live["status"] = "FAILED"
            self._done(pos, rec, "FAILED", "Zerodha is not logged in: paper only")
            return
        try:
            inst = await self._contract(pos)
            qty = self._order_qty(pos, units, inst["exchange"])
            price = round_tick(float(pos["current_price"] or pos["entry_price"]) * (1 + BUY_BUFFER), inst["tick"], up=True)
            oid = await self.orders().place(inst["tradingsymbol"], inst["exchange"], "BUY", qty, price)
            live["orders"].append(oid)
            live.update(tradingsymbol=inst["tradingsymbol"], exchange=inst["exchange"], tick=inst["tick"])
            st = await self._wait(oid)
            filled_units = st["filled"] * (int(pos.get("lot_size") or 1) if inst["exchange"] == "MCX" else 1)
            live.update(filled=filled_units, avg_price=st["avg_price"])
            live["status"] = "FILLED" if filled_units >= units else ("PARTIAL" if filled_units else "NOT_FILLED")
            rec.update(order_id=oid, tradingsymbol=inst["tradingsymbol"], limit_price=price, filled=filled_units,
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
        pos = (self.engine.positions.get(pos_id) if self.engine else None) or snapshot
        live = pos.get("live") or snapshot.get("live") or {}
        rec = {"event": "SELL", "position_id": pos_id, "symbol": pos["symbol"], "strategy": pos.get("strategy"),
               "qty": units, "reason": reason, "ref_price": round(float(pos.get("current_price") or 0), 2)}
        if not live.get("tradingsymbol"):
            self._done(pos, rec, "FAILED", "no live buy recorded for this position")
            return
        left = units
        try:
            for attempt in range(SELL_RETRIES + 1):
                p = self.engine.positions.get(pos_id, pos) if self.engine else pos
                ref = float(p.get("current_price") or pos.get("current_price") or 0)
                price = round_tick(ref * (1 - SELL_BUFFER), live.get("tick", 0.05), up=False)
                qty = self._order_qty(pos, left, live["exchange"])
                oid = await self.orders().place(live["tradingsymbol"], live["exchange"], "SELL", qty, price)
                live.setdefault("orders", []).append(oid)
                st = await self._wait(oid)
                got = st["filled"] * (int(pos.get("lot_size") or 1) if live["exchange"] == "MCX" else 1)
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

    async def _wait(self, order_id: str) -> dict:
        st = {"status": "UNKNOWN", "filled": 0, "avg_price": 0.0, "message": ""}
        waited = 0
        while waited < FILL_WAIT_SECONDS:
            st = await self.orders().status(order_id)
            if st["status"] in DONE:
                return st
            await self._sleep(POLL_SECONDS)
            waited += POLL_SECONDS
        try:
            await self.orders().cancel(order_id)            # not filled in time: don't leave it working
        except BrokerError:
            pass
        st = await self.orders().status(order_id)
        st["message"] = st.get("message") or f"not filled in {FILL_WAIT_SECONDS}s, cancelled"
        return st

    # ---- log + notifications
    def _done(self, pos: dict, rec: dict, status: str, note: str) -> None:
        rec.update(status=status, note=note)
        self._log(rec)
        if self.engine:
            self.engine.save_open_positions()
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
