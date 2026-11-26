"""
Paper Trading Risk Management & Guardrails.
Enforces daily loss circuit breakers, position caps, and duplicate signal suppression.
"""

from typing import Callable, List, Dict, Set, Optional, Tuple
from datetime import datetime, date

from app.core.config import settings
from app.strategies.swifttrend.models import SignalType


class RiskManager:
    def __init__(
        self,
        max_risk_pct: float = 1.0,
        max_positions: int = 5,
        max_daily_loss_pct: float = 3.0
    ):
        self.max_risk_pct = max_risk_pct
        self.max_positions = max_positions
        self.max_daily_loss_pct = max_daily_loss_pct

        self._is_paused: bool = False
        self._active_symbols: Set[str] = set()
        # Daily loss stop: fed by the engine with today's NET realised P&L of auto trades OPENED
        # today (IST), and the equity at the start of the day. Worked out from the trade history
        # on every check, so it survives restarts, nets wins against losses, and positions carried
        # in from an earlier day never count toward today's limit.
        self.today_pnl: Callable[[], float] = lambda: 0.0
        self.day_start_equity: Callable[[], float] = lambda: 0.0

    def check_daily_reset(self) -> None:
        """Kept for callers; the daily figures are recomputed on every check (IST day)."""

    @property
    def daily_loss_limit(self) -> float:
        return self.day_start_equity() * (self.max_daily_loss_pct / 100.0)

    @property
    def _circuit_tripped(self) -> bool:
        limit = self.daily_loss_limit
        return limit > 0 and self.today_pnl() <= -limit

    def pause_trading(self) -> None:
        self._is_paused = True

    def resume_trading(self) -> None:
        self._is_paused = False

    @property
    def is_trading_allowed(self) -> bool:
        self.check_daily_reset()
        return (not self._is_paused) and (not self._circuit_tripped)

    def validate_new_order(
        self,
        symbol: str,
        current_open_positions_count: int,
        equity: float,
        risk_per_trade_inr: float
    ) -> Tuple[bool, Optional[str]]:
        self.check_daily_reset()

        if self._is_paused:
            return False, "Paper trading is manually PAUSED."

        if self._circuit_tripped:
            return False, f"Daily max loss circuit breaker tripped ({self.max_daily_loss_pct}% limit reached)."

        if current_open_positions_count >= self.max_positions:
            return False, f"Max simultaneous open positions ({self.max_positions}) reached."

        if symbol in self._active_symbols:
            return False, f"Duplicate entry rejected: Position already active in {symbol}."

        max_risk_allowed = equity * (self.max_risk_pct / 100.0)
        if risk_per_trade_inr > max_risk_allowed:
            return False, f"Risk per trade (₹{risk_per_trade_inr:.2f}) exceeds max allowed limit (₹{max_risk_allowed:.2f})."

        return True, None

    def register_position_opened(self, symbol: str) -> None:
        self._active_symbols.add(symbol)

    def register_position_closed(self, symbol: str, net_pnl: float, equity: float) -> None:
        self._active_symbols.discard(symbol)      # the loss stop reads the trade history itself
