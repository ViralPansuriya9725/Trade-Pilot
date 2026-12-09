"""
Today's skipped auto trades: every signal TradePilot saw but did not buy, with the reason.

Covers the main paper account's automatic strategies (PDH breakout, PDL breakdown, High Volume
opening-range break). The same stock skipped again for the same reason is one row with a count
and the latest time, so a signal re-checked every few seconds does not flood the list.
Saved to data/skipped_trades_today.json so the list survives a restart; it starts empty each IST day.
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger(__name__)

SIDE = {"PDH_BREAKOUT": "CALL", "PDL_BREAKDOWN": "PUT"}


class SkipLog:
    def __init__(self, path: Optional[Path] = None):
        self.path = path
        self.day: str = ""
        self.rows: Dict[str, dict] = {}
        self.listeners: List = []            # called with each new row (e.g. Reverse Skips); never with a repeat
        self._load()

    def _today(self, now: Optional[datetime] = None) -> str:
        return (now or datetime.now(IST)).astimezone(IST).date().isoformat()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("day") == self._today():
                self.day = data["day"]
                self.rows = {r["key"]: r for r in data.get("rows", [])}
        except (OSError, ValueError, TypeError, KeyError):
            logger.warning("Could not read %s; starting an empty skip list", self.path)

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"day": self.day, "rows": list(self.rows.values())}), encoding="utf-8")
        except OSError:
            logger.warning("Could not save %s", self.path)

    def record(self, strategy: str, symbol: str, reason: str, side: Optional[str] = None,
               now: Optional[datetime] = None) -> None:
        now = (now or datetime.now(IST)).astimezone(IST)
        day = self._today(now)
        if day != self.day:
            self.day, self.rows = day, {}
        side = side or SIDE.get(strategy)
        key = f"{strategy}|{symbol}|{side}|{reason}"
        t = now.strftime("%H:%M:%S")
        row = self.rows.get(key)
        if row:
            row["last"] = t
            row["count"] += 1
        else:
            self.rows[key] = {"key": key, "strategy": strategy, "symbol": symbol, "side": side,
                              "reason": reason, "first": t, "last": t, "count": 1}
            for fn in self.listeners:
                try:
                    fn(self.rows[key], now)
                except Exception:                # a listener never stops the skip being logged
                    logger.exception("skip listener failed")
        self._save()

    def today(self) -> List[dict]:
        """Newest first."""
        if self.day != self._today():
            return []
        return sorted(self.rows.values(), key=lambda r: r["last"], reverse=True)


_default_path = None
try:
    from app.paper_trading.trade_history import DEFAULT_HISTORY_FILE
    _default_path = DEFAULT_HISTORY_FILE.parent / "skipped_trades_today.json" if DEFAULT_HISTORY_FILE else None
except Exception:      # pragma: no cover
    pass

skip_log = SkipLog(_default_path)
