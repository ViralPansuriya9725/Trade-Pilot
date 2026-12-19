"""
Automated Paper Trading Engine.
Simulates realistic trade execution, order fills, statutory charges,
trailing stops, multi-target booking, and emergency liquidation controls.
"""

from typing import List, Dict, Optional, Tuple, Any
from datetime import datetime, timezone
from pathlib import Path
import json
import logging
import uuid

from app.core.config import settings
from app.paper_trading import events
from app.paper_trading.risk_manager import RiskManager
from app.paper_trading.trade_history import TradeHistoryStore
logger = logging.getLogger(__name__)

OPEN_POSITIONS_FILE = "open_positions.json"   # kept next to the trade history file


from app.schemas.trading import (
    PaperAccountSummary,
    PaperPositionSchema,
    PaperTradeAuditSchema,
)


def _iso(ts) -> Optional[str]:
    if ts is None:
        return None
    if isinstance(ts, str):
        return ts
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.isoformat()


def _sizing():
    from app.paper_trading.sizing import sizing
    return sizing


class PaperTradingEngine:
    def __init__(self, initial_capital: float = 1_000_000.0, history_path: Optional[Path] = None):
        self.initial_capital = initial_capital
        self.current_balance = initial_capital
        # Finished trades persist on disk (when a path is given) and carry the account's
        # realised P&L across restarts.
        self.history = TradeHistoryStore(history_path)
        self.closed_trades: List[Dict[str, Any]] = self.history.load()
        self.current_balance += sum(t.get("net_pnl", 0.0) for t in self.closed_trades)
        self.risk_manager = RiskManager(
            max_risk_pct=settings.MAX_RISK_PER_TRADE_PCT,
            max_positions=settings.MAX_CONCURRENT_POSITIONS,
            max_daily_loss_pct=settings.MAX_DAILY_LOSS_PCT,
        )
        self.risk_manager.today_pnl = self.today_auto_pnl
        self.risk_manager.day_start_equity = lambda: self.get_current_equity() - self.today_auto_pnl()

        self.positions: Dict[str, Dict] = {}  # keyed by position_id
        self.on_close = None  # optional callback(pos, exit_reason) after a position fully closes
        self.on_open = None   # optional callback(pos) after a new position opens (live order mirroring)
        self.on_exit = None   # optional callback(pos, qty, reason) for every exit, partial or full
        self.entries_blocked: Optional[str] = None   # set (the reason) while the panel is closed: no new trades
        self.name = "Paper account"                  # which panel, in alerts (set where each account is made)
        # Paper Trading Terminal rule (main account only): at +HALF_BOOK_GAIN_PCT book HALF_BOOK_PCT of a
        # bought position and move the stop on the rest to the entry price (break-even)
        self.half_book = False
        # ...and (terminal only) the rest has no target: it rides a trailing stop, never below the entry price
        self.half_trail_rest = False
        self.trade_history: List[Dict] = []
        self.audit_log: List[Dict] = []
        self.trade_counter = 0

        # Open (carry-forward) positions survive restarts too, with the cash balance they imply
        self.open_path: Optional[Path] = (Path(history_path).parent / OPEN_POSITIONS_FILE) if history_path else None
        self._load_open_positions()

    # ---------- carry-forward persistence ----------
    def _load_open_positions(self) -> None:
        if not self.open_path or not self.open_path.exists():
            return
        try:
            data = json.loads(self.open_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Could not read %s; starting with no open positions", self.open_path)
            return
        for pos in data.get("positions", []):
            if pos.get("status") != "OPEN":
                continue
            for key in ("opened_at",):
                if isinstance(pos.get(key), str):
                    pos[key] = datetime.fromisoformat(pos[key])
            self.positions[pos["id"]] = pos
            self.risk_manager.register_position_opened(pos["symbol"])
        if "current_balance" in data:
            self.current_balance = float(data["current_balance"])
        if self.positions:
            logger.info("Carried forward %d open paper position(s)", len(self.positions))

    def save_open_positions(self) -> None:
        if not self.open_path:
            return
        open_pos = [p for p in self.positions.values() if p["status"] == "OPEN"]
        payload = {"current_balance": self.current_balance, "positions": open_pos}
        tmp = self.open_path.with_suffix(".tmp")
        try:
            self.open_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, default=lambda v: _iso(v) if isinstance(v, datetime) else str(v)),
                           encoding="utf-8")
            tmp.replace(self.open_path)
        except OSError:
            logger.exception("Could not save open positions to %s", self.open_path)

    @staticmethod
    def opened_on_ist(pos: Dict):
        """IST calendar date the position was opened."""
        import pytz
        ts = pos.get("opened_at")
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        if ts is None:
            return None
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(pytz.timezone("Asia/Kolkata")).date()

    def is_carried_forward(self, pos: Dict, today=None) -> bool:
        import pytz
        today = today or datetime.now(pytz.timezone("Asia/Kolkata")).date()
        opened = self.opened_on_ist(pos)
        return bool(opened and opened < today)

    @staticmethod
    def _today_ist_iso() -> str:
        import pytz
        return datetime.now(pytz.timezone("Asia/Kolkata")).date().isoformat()

    def today_pnl(self, today=None, where=None) -> Dict[str, Any]:
        """Today's P&L: trades closed today (net) + partial bookings today + today's move on open trades.

        Open trades bought today count from entry; carried trades from yesterday's close
        (Upstox 'cp'), or from the first price seen today if the close isn't known."""
        import pytz
        ist = pytz.timezone("Asia/Kolkata")
        today = today or datetime.now(ist).date()
        iso = today.isoformat()

        def closed_today(t):
            ts = t.get("closed_at")
            if not ts:
                return False
            d = datetime.fromisoformat(ts)
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return d.astimezone(ist).date() == today

        keep = where or (lambda _t: True)     # e.g. only manual trades
        closed = [t for t in self.closed_trades if closed_today(t) and keep(t)]
        # parts booked on an earlier day were counted that day
        booked = sum(t["net_pnl"] - sum(v for d, v in (t.get("booked_by_day") or {}).items() if d != iso)
                     for t in closed)
        open_mtm = 0.0
        for p in self.positions.values():
            if p["status"] != "OPEN" or not keep(p):
                continue
            booked += (p.get("realized_by_day") or {}).get(iso, 0.0)
            ref = p["entry_price"]
            if self.is_carried_forward(p, today):
                if p.get("prev_close_day") == iso and p.get("prev_close"):
                    ref = p["prev_close"]
                elif p.get("day_ref_date") == iso and p.get("day_ref"):
                    ref = p["day_ref"]
            move = (p["current_price"] - ref) * p["quantity"]
            open_mtm += move if p["side"] == "LONG" else -move
        return {
            "today_pnl": round(booked + open_mtm, 2),
            "today_booked": round(booked, 2),
            "today_open_mtm": round(open_mtm, 2),
            "today_closed_count": len(closed),
            "today_wins": sum(1 for t in closed if t["net_pnl"] > 0),
            "today_losses": sum(1 for t in closed if t["net_pnl"] < 0),
        }

    def set_position_fields(self, position_id: str, **fields) -> None:
        pos = self.positions.get(position_id)
        if pos:
            pos.update(fields)
            self.save_open_positions()

    def calculate_charges(
        self,
        side: str,  # "BUY" or "SELL"
        price: float,
        quantity: int,
        is_option: bool = False
    ) -> Dict[str, float]:
        """Calculates exact Indian market statutory taxes and charges."""
        turnover = price * quantity
        brokerage = settings.BROKERAGE_FLAT_INR

        if is_option:
            stt = turnover * (settings.STT_OPTIONS_SELL_PCT / 100.0) if side == "SELL" else 0.0
        else:
            stt = turnover * (settings.STT_EQUITY_INTRA_SELL_PCT / 100.0) if side == "SELL" else 0.0

        exchange_charges = turnover * (settings.EXCHANGE_TURNOVER_PCT / 100.0)
        gst = (brokerage + exchange_charges) * (settings.GST_PCT / 100.0)
        sebi_charges = turnover * (settings.SEBI_CHARGES_PCT / 100.0)
        stamp_duty = turnover * (settings.STAMP_DUTY_BUY_PCT / 100.0) if side == "BUY" else 0.0

        total_charges = brokerage + stt + exchange_charges + gst + sebi_charges + stamp_duty
        return {
            "brokerage": round(brokerage, 2),
            "stt": round(stt, 2),
            "exchange_charges": round(exchange_charges, 2),
            "gst": round(gst, 2),
            "sebi_charges": round(sebi_charges, 2),
            "stamp_duty": round(stamp_duty, 2),
            "total_charges": round(total_charges, 2),
        }

    def execute_signal_entry(
        self,
        symbol: str,
        side: str,  # "BUY" or "SELL"
        price: float,
        stop_loss: float,
        target_1: float,
        target_2: float,
        target_3: float,
        signal_id: Optional[int] = None,
        lot_size: int = 1,
        is_option: bool = False,
        strategy: str = "SWIFTTREND",
        instrument_key: Optional[str] = None,
        risk_fraction: float = 1.0,
        book_full_at_target: bool = False,
        capital_per_trade: Optional[float] = None,
        fixed_lots: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Calculates position size using risk budget and executes simulated order.
        Options: quantity is whole lots and the full premium is paid (no leverage).
        """
        if self.entries_blocked:
            return False, self.entries_blocked, None
        equity = self.get_current_equity()
        risk_per_unit = abs(price - stop_loss)
        if risk_per_unit <= 0:
            return False, "Risk per unit must be greater than zero.", None

        # Risk budget: 1% of total equity
        risk_budget = equity * (settings.MAX_RISK_PER_TRADE_PCT / 100.0) * max(0.0, min(1.0, risk_fraction))
        lot_size = max(1, int(lot_size))
        if fixed_lots and fixed_lots > 0:
            # Fixed number of lots per trade, whatever it costs (free cash is checked below)
            quantity = int(fixed_lots) * lot_size
            risk_budget = quantity * risk_per_unit
        elif capital_per_trade and capital_per_trade > 0:
            # Fixed amount per trade: as many whole lots as fit in capital_per_trade (incl. slippage)
            unit_cost = price * (1 + settings.CONSERVATIVE_SLIPPAGE_BPS / 10000.0)
            lots = int(capital_per_trade / (unit_cost * lot_size))
            if lots < 1:
                return False, (f"1 lot ({lot_size} qty) costs ₹{unit_cost * lot_size:,.0f}, "
                               f"over the fixed ₹{capital_per_trade:,.0f} per trade."), None
            quantity = lots * lot_size
            risk_budget = quantity * risk_per_unit
        elif lot_size > 1:
            lots = int(risk_budget / (risk_per_unit * lot_size))
            if lots < 1:
                return False, (f"1 lot ({lot_size} qty) risks ₹{risk_per_unit * lot_size:,.0f}, "
                               f"over the ₹{risk_budget:,.0f} per-trade risk budget."), None
            quantity = lots * lot_size
        else:
            quantity = max(1, int(risk_budget / risk_per_unit))

        # Check risk limits
        allowed, reason = self.risk_manager.validate_new_order(
            symbol=symbol,
            current_open_positions_count=self.open_position_count(),
            equity=equity,
            # a fixed per-trade amount sets its own risk (amount x SL %), so skip the 1% risk cap
            risk_per_trade_inr=0.0 if (capital_per_trade or fixed_lots) else quantity * risk_per_unit
        )
        if not allowed:
            return False, reason, None

        # Apply conservative slippage (e.g. 5 bps = 0.05%)
        slippage_pct = settings.CONSERVATIVE_SLIPPAGE_BPS / 10000.0
        slippage = price * slippage_pct
        fill_price = price + slippage if side == "BUY" else price - slippage

        charges = self.calculate_charges(side, fill_price, quantity, is_option=is_option)
        # Option buying needs the full premium; equity intraday uses 5x MIS leverage
        margin_required = fill_price * quantity if is_option else (fill_price * quantity) / 5.0

        book = "MANUAL" if strategy == "MANUAL" else "AUTO"   # each book has its own virtual capital
        free_cash = self.book(book)["free_cash"]
        if free_cash < margin_required + charges["total_charges"]:
            return False, (f"Not enough free cash in the {book.lower()} account: needs "
                           f"₹{margin_required + charges['total_charges']:,.0f}, ₹{free_cash:,.0f} available."), None

        position_id = str(uuid.uuid4())[:8]
        order_id = f"ORD_{uuid.uuid4().hex[:6].upper()}"

        self.current_balance -= charges["total_charges"]
        self.positions[position_id] = {
            "id": position_id,
            "order_id": order_id,
            "signal_id": signal_id,
            "symbol": symbol,
            "side": "LONG" if side == "BUY" else "SHORT",
            "quantity": quantity,
            "initial_quantity": quantity,
            "entry_price": fill_price,
            "current_price": fill_price,
            "stop_loss": stop_loss,
            "target_1": target_1,
            "target_2": target_2,
            "target_3": target_3,
            "target_1_hit": False,
            "target_2_hit": False,
            "unrealized_pnl": 0.0,
            "realized_pnl": 0.0,
            "total_charges": charges["total_charges"],
            "entry_charges": charges["total_charges"],
            "book_full_at_target": book_full_at_target,
            "status": "OPEN",
            "opened_at": datetime.now(timezone.utc),
            "lot_size": lot_size,
            "is_option": is_option,
            "strategy": strategy,
            "instrument_key": instrument_key,
            **(extra or {}),                 # e.g. a label and paper_only, set before live mirroring sees it
        }

        self.risk_manager.register_position_opened(symbol)
        self.save_open_positions()
        self._fire(self.on_open, self.positions[position_id])
        events.emit("open", account=self.name, pos=dict(self.positions[position_id]))
        return True, "Simulated order filled successfully.", position_id

    @staticmethod
    def _fire(cb, *args) -> None:
        if cb:
            try:
                cb(*args)
            except Exception:
                logging.getLogger(__name__).exception("position callback failed")

    def update_price_tick(self, symbol: str, current_price: float, high: float, low: float) -> None:
        """
        Updates open positions for a symbol and checks SL / Targets.
        Applies conservative fill logic (stop loss priority).
        """
        open_pos_ids = [pid for pid, pos in self.positions.items() if pos["symbol"] == symbol and pos["status"] == "OPEN"]

        for pid in open_pos_ids:
            pos = self.positions[pid]
            is_long = pos["side"] == "LONG"
            qty = pos["quantity"]

            # First price of the day: remember the last known price as today's reference
            day = self._today_ist_iso()
            if pos.get("day_ref_date") != day:
                pos["day_ref"] = pos["current_price"]
                pos["day_ref_date"] = day

            # Update current mark-to-market price & unrealized P&L
            pos["current_price"] = current_price
            if is_long:
                pos["unrealized_pnl"] = (current_price - pos["entry_price"]) * qty
            else:
                pos["unrealized_pnl"] = (pos["entry_price"] - current_price) * qty

            # 1. Stop Loss Hit Check (Conservative first check)
            if (is_long and low <= pos["stop_loss"]) or ((not is_long) and high >= pos["stop_loss"]):
                reason = "TRAIL_STOP" if pos.get("trailing_active") else "STOP_LOSS"
                fill = pos["stop_loss"]
                if is_long and self.is_carried_forward(pos):
                    fill = min(fill, current_price)      # held overnight: a gap below the stop fills at the market
                self._close_position(pid, fill, exit_reason=reason)
                continue

            # 1b. Trailing stop (long): once up trail_start_pct, keep the stop trail_pct below the peak
            self._trail_stop(pos, high)

            # 1c. Half at +10% (Paper Trading Terminal): book half, the rest at break-even
            if self.half_book and settings.HALF_BOOK_ENABLED and is_long and not pos.get("half_booked"):
                level = round(pos["entry_price"] * (1 + settings.HALF_BOOK_GAIN_PCT / 100.0), 2)
                if high >= level:
                    self._book_half(pid, level)
                    if pos["status"] != "OPEN":
                        continue

            # 2. Book part at the target and let the rest run (High Volume trades)
            if pos.get("runner") and not pos.get("runner_active"):
                if is_long and high >= pos["target_1"]:
                    self._start_runner(pid, high)
                continue

            # 2a. Single profit-booking target: exit the whole position
            if pos.get("book_full_at_target"):
                if (is_long and high >= pos["target_1"]) or ((not is_long) and low <= pos["target_1"]):
                    self._close_position(pid, pos["target_1"], exit_reason="TARGET")
                continue

            # 2. Target 1 Check: Book 1/3 and move SL to breakeven
            if not pos["target_1_hit"]:
                if (is_long and high >= pos["target_1"]) or ((not is_long) and low <= pos["target_1"]):
                    pos["target_1_hit"] = True
                    # Book partial
                    partial_qty = self._partial_qty(pos, 3)
                    self._book_partial(pid, pos["target_1"], partial_qty, "TARGET_1")
                    # Trail SL to entry
                    pos["stop_loss"] = pos["entry_price"]
                    self.save_open_positions()
                    if pos["status"] != "OPEN":
                        continue  # whole position booked (e.g. a single option lot)

            # 3. Target 2 Check: Book 1/3
            if pos["target_1_hit"] and (not pos["target_2_hit"]):
                if (is_long and high >= pos["target_2"]) or ((not is_long) and low <= pos["target_2"]):
                    pos["target_2_hit"] = True
                    partial_qty = self._partial_qty(pos, 2)
                    self._book_partial(pid, pos["target_2"], partial_qty, "TARGET_2")
                    if pos["status"] != "OPEN":
                        continue

            # 4. Target 3 Check: Exit final runner
            if pos["target_2_hit"]:
                if (is_long and high >= pos["target_3"]) or ((not is_long) and low <= pos["target_3"]):
                    self._close_position(pid, pos["target_3"], exit_reason="TARGET_3")

    def _book_half(self, position_id: str, price: float) -> None:
        """Book HALF_BOOK_PCT of the lots at `price` and move the stop on the rest to the entry price.
        One lot (or one share) can't be split: nothing is sold, only the stop moves to break-even."""
        pos = self.positions[position_id]
        lot = pos.get("lot_size", 1) or 1
        book = int(pos["quantity"] // lot * settings.HALF_BOOK_PCT / 100.0) * lot
        # state first: _book_partial saves the position, so a restart can't book the half twice
        pos.update(half_booked=True, stop_loss=max(pos["stop_loss"], pos["entry_price"]))
        events.emit("stop", account=self.name, pos=dict(pos), stop=pos["stop_loss"], why="moved to break-even (half booked)")
        if self.half_trail_rest:
            trail = pos.get("trail_pct") or settings.OPTION_TRAIL_SL_PCT or 10.0
            pos.update(target_1=self.NO_TARGET, target_2=self.NO_TARGET, target_3=self.NO_TARGET,
                       trail_pct=trail, trail_start_pct=0.0, peak_price=max(pos.get("peak_price") or 0.0, price))
        if book > 0:
            self._book_partial(position_id, price, book, "HALF_BOOKED")
        else:
            self.save_open_positions()

    def _start_runner(self, position_id: str, high: float) -> None:
        """Target hit: sell part of the lots, move the stop on the rest into profit and trail it."""
        pos = self.positions[position_id]
        plan, lot = pos["runner"], pos.get("lot_size", 1) or 1
        book = int(pos["quantity"] // lot * plan["book_pct"] / 100.0) * lot
        if book <= 0:                       # only 1 lot (left): it can't be split
            self._close_position(position_id, pos["target_1"], exit_reason="TARGET")
            return
        price = pos["target_1"]
        # state first: _book_partial saves the position, so a crash can't book the half twice
        pos.update(runner_active=True, target_1_hit=True, target_1=self.NO_TARGET, trail_pct=plan["trail_pct"],
                   trail_start_pct=0.0, trailing_active=True, peak_price=max(high, price),
                   stop_loss=max(pos["stop_loss"], round(pos["entry_price"] * (1 + plan["sl_pct"] / 100.0), 2)))
        self._book_partial(position_id, price, book, "TARGET_PARTIAL")
        self._trail_stop(pos, high)

    def _trail_stop(self, pos: Dict, high: float) -> None:
        trail, start = pos.get("trail_pct") or 0.0, pos.get("trail_start_pct") or 0.0
        if pos["side"] != "LONG" or trail <= 0:
            return
        peak = max(pos.get("peak_price") or pos["entry_price"], high)
        pos["peak_price"] = peak
        if peak < pos["entry_price"] * (1 + start / 100.0):
            return
        new_stop = round(peak * (1 - trail / 100.0), 2)
        if new_stop > pos["stop_loss"]:
            pos["stop_loss"] = new_stop
            if not pos.get("trailing_active"):
                pos["trailing_active"] = True
                events.emit("stop", account=self.name, pos=dict(pos), stop=new_stop,
                            why=f"trailing started ({trail:g}% below the best price)")
            self.save_open_positions()

    @staticmethod
    def _partial_qty(pos: Dict, parts: int) -> int:
        """Quantity to book at a target: a 1/parts share, rounded to whole lots for options."""
        lot = pos.get("lot_size", 1) or 1
        lots_open = pos["quantity"] // lot
        return max(1, lots_open // parts) * lot if lot > 1 else max(1, pos["quantity"] // parts)

    @staticmethod
    def invested_amount(pos: Dict) -> float:
        """Money put into the open quantity at entry (options: premium x qty)."""
        return pos["entry_price"] * pos["quantity"]

    @staticmethod
    def capital_blocked(pos: Dict) -> float:
        """Cash blocked by a position: full premium for options, 1/5 (MIS margin) for shares."""
        value = pos["entry_price"] * pos["quantity"]
        return value if pos.get("is_option") else value / 5.0

    def capital_in_use(self) -> float:
        return sum(self.capital_blocked(p) for p in self.positions.values() if p["status"] == "OPEN")

    def open_position_count(self) -> int:
        return sum(1 for p in self.positions.values() if p["status"] == "OPEN")

    def close_positions_where(self, predicate, exit_reason: str) -> int:
        """Close every open position matching predicate(pos) at its last price (e.g. EOD square-off)."""
        ids = [pid for pid, p in self.positions.items() if p["status"] == "OPEN" and predicate(p)]
        for pid in ids:
            self._close_position(pid, self.positions[pid]["current_price"], exit_reason=exit_reason)
        return len(ids)

    def _book_partial(self, position_id: str, exit_price: float, qty_to_book: int, reason: str) -> None:
        pos = self.positions[position_id]
        if qty_to_book >= pos["quantity"]:
            self._close_position(position_id, exit_price, exit_reason=reason)
            return
        is_long = pos["side"] == "LONG"
        exit_side = "SELL" if is_long else "BUY"

        self._fire(self.on_exit, pos, qty_to_book, reason)
        charges = self.calculate_charges(exit_side, exit_price, qty_to_book, is_option=pos.get("is_option", False))
        gross_pnl = (exit_price - pos["entry_price"]) * qty_to_book if is_long else (pos["entry_price"] - exit_price) * qty_to_book
        net_pnl = gross_pnl - charges["total_charges"]

        pos["realized_pnl"] += net_pnl
        pos["total_charges"] += charges["total_charges"]
        pos["quantity"] -= qty_to_book
        self.current_balance += net_pnl
        by_day = pos.setdefault("realized_by_day", {})
        day = self._today_ist_iso()
        by_day[day] = by_day.get(day, 0.0) + net_pnl

        # kept on the position (the audit log is in memory only), so the final trade record is
        # complete even when TradePilot restarts between the part booking and the last exit
        pos.setdefault("partial_exits", []).append({
            "price": exit_price, "quantity": qty_to_book, "net_realized_pnl": net_pnl, "exit_reason": reason})
        events.emit("exit", account=self.name, pos=dict(pos), qty=qty_to_book, price=exit_price, reason=reason,
                    pnl=net_pnl, partial=True)

        self.trade_counter += 1
        self.audit_log.append({
            "id": self.trade_counter,
            "position_id": position_id,
            "symbol": pos["symbol"],
            "side": exit_side,
            "price": exit_price,
            "quantity": qty_to_book,
            "total_charges": charges["total_charges"],
            "net_realized_pnl": net_pnl,
            "exit_reason": reason,
            "executed_at": datetime.now(timezone.utc),
        })
        self.save_open_positions()

    def _close_position(self, position_id: str, exit_price: float, exit_reason: str) -> None:
        pos = self.positions.get(position_id)
        if not pos or pos["status"] != "OPEN":
            return

        qty = pos["quantity"]
        is_long = pos["side"] == "LONG"
        exit_side = "SELL" if is_long else "BUY"
        self._fire(self.on_exit, pos, qty, exit_reason)

        charges = self.calculate_charges(exit_side, exit_price, qty, is_option=pos.get("is_option", False))
        gross_pnl = (exit_price - pos["entry_price"]) * qty if is_long else (pos["entry_price"] - exit_price) * qty
        net_pnl = gross_pnl - charges["total_charges"]

        pos["realized_pnl"] += net_pnl
        pos["total_charges"] += charges["total_charges"]
        pos["unrealized_pnl"] = 0.0
        pos["status"] = "CLOSED"
        pos["closed_at"] = datetime.now(timezone.utc)
        self.current_balance += net_pnl

        self.trade_counter += 1
        self.audit_log.append({
            "id": self.trade_counter,
            "position_id": position_id,
            "symbol": pos["symbol"],
            "side": exit_side,
            "price": exit_price,
            "quantity": qty,
            "total_charges": charges["total_charges"],
            "net_realized_pnl": net_pnl,
            "exit_reason": exit_reason,
            "executed_at": datetime.now(timezone.utc),
        })

        self.risk_manager.register_position_closed(pos["symbol"], net_pnl, self.get_current_equity())
        self._record_closed_trade(pos)
        self.save_open_positions()
        events.emit("exit", account=self.name, pos=dict(pos), qty=qty, price=exit_price, reason=exit_reason,
                    pnl=self.closed_trades[-1]["net_pnl"] if self.closed_trades else net_pnl, partial=False)
        if self.on_close:
            try:
                self.on_close(pos, exit_reason)
            except Exception:
                logging.getLogger(__name__).exception("on_close callback failed for %s", position_id)

    def _record_closed_trade(self, pos: Dict) -> None:
        """One history row per finished trade: entry, average exit, invested, net P&L."""
        final = [a for a in self.audit_log if a["position_id"] == pos["id"]][-1:]
        exits = list(pos.get("partial_exits") or []) + final
        qty = pos.get("initial_quantity") or sum(e["quantity"] for e in exits)
        exit_qty = sum(e["quantity"] for e in exits) or qty
        avg_exit = sum(e["price"] * e["quantity"] for e in exits) / exit_qty if exits else pos["current_price"]
        entry_charges = pos.get("entry_charges", 0.0)
        net_pnl = sum(e["net_realized_pnl"] for e in exits) - entry_charges
        invested = pos["entry_price"] * qty
        lot = pos.get("lot_size", 1) or 1
        trade = {
            "id": pos["id"],
            "symbol": pos["symbol"],
            "strategy": pos.get("strategy"),
            "label": pos.get("label"),
            "is_option": pos.get("is_option", False),
            "side": pos["side"],
            "quantity": qty,
            "lot_size": lot,
            "lots": qty // lot if lot > 1 else None,
            "entry_price": round(pos["entry_price"], 2),
            "exit_price": round(avg_exit, 2),
            "invested": round(invested, 2),
            "gross_pnl": round(net_pnl + pos["total_charges"], 2),
            "charges": round(pos["total_charges"], 2),
            "net_pnl": round(net_pnl, 2),
            "pnl_pct": round(net_pnl / invested * 100.0, 2) if invested else 0.0,
            "exit_reason": exits[-1]["exit_reason"] if exits else None,
            "exits": [{"reason": e["exit_reason"], "quantity": e["quantity"], "price": round(e["price"], 2)}
                      for e in exits],
            "expiry": pos.get("expiry"),
            "booked_by_day": dict(pos.get("realized_by_day") or {}),
            "opened_at": _iso(pos["opened_at"]),
            "closed_at": _iso(pos.get("closed_at")),
        }
        self.closed_trades.append(trade)
        try:
            self.history.append(trade)
        except OSError:
            import logging
            logging.getLogger(__name__).exception("Could not save trade %s to history", pos["id"])

    def history_summary(self, trades: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        trades = self.closed_trades if trades is None else trades
        wins = [t for t in trades if t["net_pnl"] > 0]
        losses = [t for t in trades if t["net_pnl"] < 0]
        total = sum(t["net_pnl"] for t in trades)
        gross_win = sum(t["net_pnl"] for t in wins)
        gross_loss = abs(sum(t["net_pnl"] for t in losses))
        return {
            "trades": len(trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate_pct": round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
            "net_pnl": round(total, 2),
            "total_invested": round(sum(t["invested"] for t in trades), 2),
            "charges": round(sum(t["charges"] for t in trades), 2),
            "best_trade": round(max((t["net_pnl"] for t in trades), default=0.0), 2),
            "worst_trade": round(min((t["net_pnl"] for t in trades), default=0.0), 2),
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        }

    # ---- two books: TradePilot's automatic trades and your manual trades, each with its own capital
    def book(self, which: str) -> Dict[str, float]:
        """Cash and P&L of one book. AUTO starts with initial_capital, MANUAL with settings.MANUAL_CAPITAL.
        The engine keeps one running balance; a book's share is worked out from its own trades."""
        is_manual = lambda t: (t.get("strategy") or "") == "MANUAL"
        mine = is_manual if which == "MANUAL" else (lambda t: not is_manual(t))
        open_pos = [p for p in self.positions.values() if p["status"] == "OPEN"]
        man_open = [p for p in open_pos if is_manual(p)]
        man_closed = [t for t in self.closed_trades if is_manual(t)]
        # what manual trades have done to the running balance: booked net P&L, minus entry charges still open
        manual_cash = sum(t["net_pnl"] for t in man_closed) - sum(p.get("total_charges", 0.0) for p in man_open)
        if which == "MANUAL":
            balance = float(getattr(settings, "MANUAL_CAPITAL", self.initial_capital)) + manual_cash
            start = float(getattr(settings, "MANUAL_CAPITAL", self.initial_capital))
        else:
            balance = self.current_balance - manual_cash
            start = self.initial_capital
        mine_open = [p for p in open_pos if mine(p)]
        used = sum(self.capital_blocked(p) for p in mine_open)
        unrealized = sum(p["unrealized_pnl"] for p in mine_open)
        return {"capital": start, "balance": balance, "used": used, "free_cash": balance - used,
                "unrealized": unrealized, "equity": balance + unrealized}

    def _auto_summary(self) -> PaperAccountSummary:
        is_manual = lambda t: (t.get("strategy") or "") == "MANUAL"
        auto = lambda t: not is_manual(t)
        open_pos = [p for p in self.positions.values() if p["status"] == "OPEN"]
        auto_open = [p for p in open_pos if auto(p)]
        b = self.book("AUTO")
        equity, used = b["equity"], b["used"]
        hist = self.history_summary([t for t in self.closed_trades if auto(t)])
        gross_loss = abs(sum(t["net_pnl"] for t in self.closed_trades if auto(t) and t["net_pnl"] < 0))
        return PaperAccountSummary(
            initial_capital=self.initial_capital,
            current_equity=round(equity, 2),
            available_balance=round(b["free_cash"], 2),
            used_margin=round(used, 2),
            total_invested=round(sum(self.invested_amount(p) for p in auto_open), 2),
            current_value=round(sum(p["current_price"] * p["quantity"] for p in auto_open), 2),
            capital_per_trade=float(_sizing().amount) if _sizing().mode == "AMOUNT" else 0.0,
            sizing_mode=_sizing().mode,
            lots_per_trade=_sizing().lots,
            carried_count=sum(1 for p in auto_open if self.is_carried_forward(p)),
            carried_invested=round(sum(self.invested_amount(p) for p in auto_open if self.is_carried_forward(p)), 2),
            unrealized_pnl=round(sum(p["unrealized_pnl"] for p in auto_open), 2),
            realized_pnl=round(sum(p["realized_pnl"] for p in self.positions.values() if auto(p)), 2),
            total_charges_paid=hist["charges"],
            open_positions_count=len(auto_open),
            win_rate_pct=hist["win_rate_pct"],
            profit_factor=hist["profit_factor"] if hist["profit_factor"] is not None else (99.0 if hist["net_pnl"] > 0 and not gross_loss else 1.0),
            total_trades_count=hist["trades"],
            is_auto_trading_active=self.risk_manager.is_trading_allowed,
            is_circuit_tripped=self.risk_manager._circuit_tripped,
            **self.today_pnl(where=auto),
        )

    def manual_exit(self, position_id: str, portion: str = "ALL") -> Tuple[bool, str]:
        """Exit one position by hand at its last price. portion: ALL or HALF (whole lots)."""
        pos = self.positions.get(position_id)
        if not pos or pos["status"] != "OPEN":
            return False, "Position not found or already closed."
        price = pos["current_price"]
        portion = portion.upper()
        if portion == "ALL":
            qty = pos["quantity"]
            self._close_position(position_id, price, exit_reason="MANUAL_EXIT")
            return True, f"Exited {pos['symbol']}: {qty} qty @ ₹{price:.2f}."
        if portion == "HALF":
            lot = pos.get("lot_size", 1) or 1
            half = (pos["quantity"] // 2 // lot) * lot
            if half <= 0:
                return False, f"{pos['symbol']} has only 1 lot; it can't be split. Use Exit to close it."
            self._book_partial(position_id, price, half, reason="MANUAL_PARTIAL")
            return True, f"Exited half of {pos['symbol']}: {half} qty @ ₹{price:.2f}, {pos['quantity']} left."
        return False, f"Unknown exit portion '{portion}'."

    NO_TARGET = 1e12  # "no target": hold until stop loss, manual exit or expiry

    def set_exit_levels(self, position_id: str, target: Optional[float] = None,
                        stop_loss: Optional[float] = None, no_target: bool = False) -> Tuple[bool, str]:
        """Change a trade's own target and/or stop loss. They apply from the next price tick."""
        pos = self.positions.get(position_id)
        if not pos or pos["status"] != "OPEN":
            return False, "Position not found or already closed."
        is_long = pos["side"] == "LONG"
        ltp = pos["current_price"]
        new_t = self.NO_TARGET if no_target else target
        if new_t is not None and not no_target:
            if new_t <= 0:
                return False, "Target must be above zero."
            if (is_long and new_t <= ltp) or ((not is_long) and new_t >= ltp):
                return False, (f"Target \u20b9{new_t:.2f} is already reached (price \u20b9{ltp:.2f}). "
                               "Use Exit to close now, or set a target beyond the current price.")
        if stop_loss is not None:
            if stop_loss < 0:
                return False, "Stop loss can't be negative."
            if (is_long and stop_loss >= ltp) or ((not is_long) and stop_loss <= ltp):
                return False, (f"Stop loss \u20b9{stop_loss:.2f} is already hit (price \u20b9{ltp:.2f}). "
                               "Use Exit to close now, or set it on the other side of the price.")
        if new_t is None and stop_loss is None:
            return False, "Nothing to change."
        parts = []
        if new_t is not None:
            if not pos.get("runner_active"):
                pos.pop("runner", None)      # your own target replaces the part-booking plan
            pos["target_1"] = new_t
            if pos.get("book_full_at_target") is not True:
                pos["book_full_at_target"] = True  # a manual target books the whole trade
            parts.append("no target" if no_target else f"target \u20b9{new_t:.2f}")
        if stop_loss is not None:
            pos["stop_loss"] = stop_loss
            pos.pop("spot_stop", None)   # your own stop loss replaces the stock-based stop
            parts.append(f"stop loss \u20b9{stop_loss:.2f}")
        pos["manual_levels"] = True
        self.save_open_positions()
        if stop_loss is not None:
            events.emit("stop", account=self.name, pos=dict(pos), stop=stop_loss, why="changed by hand")
        if new_t is not None:
            events.emit("target", account=self.name, pos=dict(pos), target=None if no_target else new_t)
        return True, f"{pos['symbol']}: " + ", ".join(parts) + "."

    def manual_exit_group(self, which: str, today_ist_date=None) -> int:
        """Exit every open position in a group: ALL, PROFIT, LOSS, CARRIED or TODAY."""
        which = which.upper()
        tests = {
            "ALL": lambda p: True,
            "PROFIT": lambda p: p["unrealized_pnl"] > 0,
            "LOSS": lambda p: p["unrealized_pnl"] < 0,
            "CARRIED": lambda p: self.is_carried_forward(p, today_ist_date),
            "TODAY": lambda p: not self.is_carried_forward(p, today_ist_date),
        }
        if which not in tests:
            raise ValueError(f"Unknown group '{which}'")
        return self.close_positions_where(tests[which], exit_reason=f"MANUAL_EXIT_{which}")

    def close_all_positions(self) -> int:
        """Emergency panic liquidation of all open paper positions."""
        closed_count = 0
        open_ids = [pid for pid, pos in self.positions.items() if pos["status"] == "OPEN"]
        for pid in open_ids:
            pos = self.positions[pid]
            self._close_position(pid, pos["current_price"], exit_reason="MANUAL_CLOSE_ALL")
            closed_count += 1
        return closed_count

    def today_auto_pnl(self, today_iso: Optional[str] = None) -> float:
        """Net realised P&L of auto trades (not MANUAL) opened AND closed on today's IST day.
        Positions carried in from an earlier day are left out: they belong to that day."""
        import pytz
        today_iso = today_iso or datetime.now(pytz.timezone("Asia/Kolkata")).date().isoformat()
        total = 0.0
        for t in self.closed_trades:
            if t.get("strategy") == "MANUAL" or not t.get("closed_at"):
                continue
            if opened_before(t, today_iso) or opened_before({"opened_at": t["closed_at"]}, today_iso):
                continue
            total += float(t.get("net_pnl") or 0.0)
        return total

    def get_current_equity(self) -> float:
        unrealized = sum(p["unrealized_pnl"] for p in self.positions.values() if p["status"] == "OPEN")
        return self.current_balance + unrealized

    def get_summary(self, auto_only: bool = False) -> PaperAccountSummary:
        """Account summary. auto_only: leave out your manual trades (strategy MANUAL) everywhere,
        as if they were a separate account; capital and free cash are adjusted by their P&L and cash."""
        if auto_only:
            return self._auto_summary()
        open_pos = [p for p in self.positions.values() if p["status"] == "OPEN"]
        closed_trades = [a for a in self.audit_log]

        unrealized = sum(p["unrealized_pnl"] for p in open_pos)
        realized = sum(p["realized_pnl"] for p in self.positions.values())
        total_charges = sum(a["total_charges"] for a in self.audit_log)

        winning = [t for t in closed_trades if t["net_realized_pnl"] > 0]
        losing = [t for t in closed_trades if t["net_realized_pnl"] < 0]

        win_rate = (len(winning) / len(closed_trades) * 100.0) if closed_trades else 0.0
        gross_win = sum(t["net_realized_pnl"] for t in winning)
        gross_loss = abs(sum(t["net_realized_pnl"] for t in losing))
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (1.0 if gross_win == 0 else 99.0)

        used_margin = self.capital_in_use()
        total_invested = sum(self.invested_amount(p) for p in open_pos)
        current_value = sum(p["current_price"] * p["quantity"] for p in open_pos)

        return PaperAccountSummary(
            initial_capital=self.initial_capital,
            current_equity=round(self.get_current_equity(), 2),
            available_balance=round(self.current_balance - used_margin, 2),
            used_margin=round(used_margin, 2),
            total_invested=round(total_invested, 2),
            current_value=round(current_value, 2),
            capital_per_trade=float(_sizing().amount) if _sizing().mode == "AMOUNT" else 0.0,
            sizing_mode=_sizing().mode,
            lots_per_trade=_sizing().lots,
            carried_count=sum(1 for p in open_pos if self.is_carried_forward(p)),
            carried_invested=round(sum(self.invested_amount(p) for p in open_pos if self.is_carried_forward(p)), 2),
            unrealized_pnl=round(unrealized, 2),
            realized_pnl=round(realized, 2),
            total_charges_paid=round(total_charges, 2),
            open_positions_count=len(open_pos),
            win_rate_pct=round(win_rate, 1),
            profit_factor=round(profit_factor, 2),
            total_trades_count=len(closed_trades),
            is_auto_trading_active=self.risk_manager.is_trading_allowed,
            is_circuit_tripped=self.risk_manager._circuit_tripped,
            **self.today_pnl(),
        )


def opened_before(pos: dict, today_iso: str) -> bool:
    """True when the position was opened on an IST day before `today_iso` (YYYY-MM-DD)."""
    import pytz
    opened = pos.get("opened_at")
    if isinstance(opened, str):
        opened = datetime.fromisoformat(opened.replace("Z", "+00:00"))
    if not opened:
        return False
    if opened.tzinfo is None:
        opened = opened.replace(tzinfo=timezone.utc)
    return opened.astimezone(pytz.timezone("Asia/Kolkata")).date().isoformat() < today_iso
