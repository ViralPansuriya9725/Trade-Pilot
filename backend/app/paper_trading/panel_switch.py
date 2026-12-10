"""A panel's Close / Resume switch: Close exits the panel's open trades (through its engine, so a live trade gets its
exit order too) and stops new ones; Resume lets it trade again. The choice is kept across restarts."""

import json
import logging
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger("tradepilot")


class PanelSwitch:
    def __init__(self, path: Optional[Path], name: str):
        self.path, self.name = path, name
        self.active = True
        try:
            self.active = bool(json.loads(path.read_text()).get("active", True)) if path else True
        except (OSError, ValueError):
            self.active = True

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"active": self.active}))
        except OSError:
            logger.exception("%s: could not save the Close / Resume choice", self.name)

    def halt(self, engine, mine: Callable[[dict], bool]) -> str:
        closed = engine.close_positions_where(mine, "PANEL_CLOSED")
        self.active = False
        self._save()
        logger.info("%s: closed from the panel (%d trade(s) closed); no new trades", self.name, closed)
        return f"{self.name} closed: {closed} open trade(s) closed; no new trades until you resume."

    def resume(self) -> str:
        self.active = True
        self._save()
        logger.info("%s: resumed from the panel", self.name)
        return f"{self.name} resumed: it trades again from the next signal."
