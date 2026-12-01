"""
High Volume BTST panel settings: changed on the dashboard, saved across restarts (data/hv_btst.json)
and applied to the running config. Trades already open keep the plan they were bought with; only
switching `carry` off also affects them (they square off at 15:15).
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from app.core.config import settings
from app.paper_trading.trade_history import DEFAULT_HISTORY_FILE

logger = logging.getLogger(__name__)

# panel field -> (config name, type, min, max, label)
FIELDS = {
    "runner": ("HV_RUNNER_ENABLED", bool, None, None, "Part booking"),
    "carry": ("HV_CARRY_RUNNERS", bool, None, None, "BTST carry"),
    "sl_pct": ("HV_ORB_SL_PCT", float, 1, 99, "Stop loss"),
    "target_pct": ("HV_ORB_TARGET_PCT", float, 1, 1000, "Target"),
    "book_pct": ("HV_RUNNER_BOOK_PCT", float, 10, 90, "Book at target"),
    "runner_sl_pct": ("HV_RUNNER_SL_PCT", float, 0, 999, "Stop loss after target"),
    "trail_pct": ("HV_RUNNER_TRAIL_PCT", float, 1, 90, "Trail"),
    "min_days": ("HV_CARRY_MIN_DAYS", int, 1, 30, "Days to expiry"),
}


class RunnerSettings:
    def __init__(self, path: Optional[Path]):
        self.path = path
        if path and path.exists():
            try:
                self._apply(self._check(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError, AttributeError):
                logger.exception("Could not read %s; using the default High Volume BTST settings", path)

    @staticmethod
    def as_dict() -> Dict[str, Any]:
        return {k: getattr(settings, f[0]) for k, f in FIELDS.items()}

    def _check(self, body: Dict[str, Any]) -> Dict[str, Any]:
        new = self.as_dict()
        for key, value in body.items():
            if key not in FIELDS or value is None:
                continue
            _, kind, lo, hi, label = FIELDS[key]
            value = kind(value)
            if kind is not bool and not (lo <= value <= hi):
                raise ValueError(f"{label} must be between {lo} and {hi}.")
            new[key] = value
        if new["runner_sl_pct"] >= new["target_pct"]:
            raise ValueError("Stop loss after target must be below the target.")
        return new

    @staticmethod
    def _apply(values: Dict[str, Any]) -> None:
        for key, value in values.items():
            setattr(settings, FIELDS[key][0], value)

    def update(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Validate, save and apply. Raises ValueError with a readable message."""
        new = self._check(body)
        if self.path:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(new), encoding="utf-8")
            tmp.replace(self.path)
        self._apply(new)
        logger.info("High Volume BTST settings: %s", new)
        return new


runner_settings = RunnerSettings(DEFAULT_HISTORY_FILE.parent / "hv_btst.json" if DEFAULT_HISTORY_FILE else None)
