"""
Trade size for automatic option buys, changeable from the dashboard and saved across restarts.

  AMOUNT: as many whole lots as fit in a fixed rupee amount per trade
  LOTS:   a fixed number of lots per trade, whatever the premium
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from app.core.config import settings
from app.paper_trading.trade_history import DEFAULT_HISTORY_FILE

logger = logging.getLogger(__name__)

MODES = ("AMOUNT", "LOTS")
MIN_AMOUNT, MAX_AMOUNT = 1_000.0, 10_000_000.0
MIN_LOTS, MAX_LOTS = 1, 100


class SizingStore:
    def __init__(self, path: Optional[Path]):
        self.path = path
        self.mode = "AMOUNT"
        self.amount = float(settings.OPTION_CAPITAL_PER_TRADE or 50_000.0)
        self.lots = 1
        self._load()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text())
            self.mode = d.get("mode", self.mode) if d.get("mode") in MODES else self.mode
            self.amount = float(d.get("amount", self.amount))
            self.lots = int(d.get("lots", self.lots))
        except (OSError, ValueError, TypeError):
            logger.exception("Could not read %s; using default trade size", self.path)

    def _save(self) -> None:
        if not self.path:
            return
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.as_dict()))
        tmp.replace(self.path)

    def as_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode, "amount": self.amount, "lots": self.lots}

    def update(self, mode: Optional[str] = None, amount: Optional[float] = None,
               lots: Optional[int] = None) -> Dict[str, Any]:
        """Validate and save. Raises ValueError with a readable message."""
        new_mode = (mode or self.mode).upper()
        if new_mode not in MODES:
            raise ValueError("Mode must be AMOUNT or LOTS.")
        if amount is not None and not (MIN_AMOUNT <= float(amount) <= MAX_AMOUNT):
            raise ValueError(f"Amount must be between ₹{MIN_AMOUNT:,.0f} and ₹{MAX_AMOUNT:,.0f}.")
        if lots is not None and not (MIN_LOTS <= int(lots) <= MAX_LOTS):
            raise ValueError(f"Lots must be between {MIN_LOTS} and {MAX_LOTS}.")
        self.mode = new_mode
        if amount is not None:
            self.amount = round(float(amount), 2)
        if lots is not None:
            self.lots = int(lots)
        self._save()
        logger.info("Trade size set to %s", self.describe())
        return self.as_dict()

    def describe(self) -> str:
        return f"{self.lots} lot(s) per trade" if self.mode == "LOTS" else f"₹{self.amount:,.0f} per trade"

    def entry_kwargs(self, n_strikes: int = 1) -> Dict[str, Any]:
        """Arguments for PaperTradingEngine.execute_signal_entry."""
        if self.mode == "LOTS":
            return {"fixed_lots": self.lots}
        return {"capital_per_trade": self.amount / max(1, n_strikes)}


sizing = SizingStore(DEFAULT_HISTORY_FILE.parent / "trade_sizing.json" if DEFAULT_HISTORY_FILE else None)
