"""
Closed paper-trade history, one JSON line per finished trade (round trip).
Kept on disk so history and P&L survive TradePilot restarts.
"""

import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_FILE = Path(__file__).resolve().parents[2] / "data" / "trade_history.jsonl"


class TradeHistoryStore:
    def __init__(self, path: Optional[Path] = DEFAULT_HISTORY_FILE):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()

    def load(self) -> List[Dict[str, Any]]:
        if not self.path or not self.path.exists():
            return []
        trades: List[Dict[str, Any]] = []
        with self.path.open(encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    trades.append(json.loads(line))
                except ValueError:
                    logger.warning("Skipping unreadable line %d in %s", line_no, self.path)
        return trades

    def append(self, trade: Dict[str, Any]) -> None:
        if not self.path:
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(trade, default=_json_default) + "\n")


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")
