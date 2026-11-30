"""
Keeps the Mac awake on weekdays while the markets are open (NSE and MCX), so entries, stop losses
and exits are not missed. Uses macOS `caffeinate`, tied to this process: it ends with TradePilot and
changes no system setting. The display may still turn off. It can't stop sleep when the lid is closed.
"""

import asyncio
import logging
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, time as dt_time
from typing import Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")
CHECK_SECONDS = 30.0
SLEEP_GAP_SECONDS = 90.0       # a longer gap between checks means the Mac slept


def _hm(text: str) -> dt_time:
    h, m = (int(x) for x in text.split(":"))
    return dt_time(h, m)


def in_window(now: datetime, start: str, end: str) -> bool:
    now = now.astimezone(IST)
    return now.weekday() < 5 and _hm(start) <= now.time() < _hm(end)


class KeepAwake:
    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._task: Optional[asyncio.Task] = None
        self._last: Optional[float] = None
        self._popen = subprocess.Popen      # tests replace this

    @property
    def active(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def apply(self, want: bool) -> None:
        if want and not self.active:
            # -i: no idle sleep (battery too), -s: no system sleep on the charger, -w: end with TradePilot
            self._proc = self._popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())])
            logger.info("Keep awake: ON (Mac won't idle-sleep; keep the lid open)")
        elif not want and self._proc is not None:
            if self.active:
                self._proc.terminate()
                logger.info("Keep awake: OFF (outside market hours)")
            self._proc = None

    def note_gap(self, wall: float) -> Optional[float]:
        """Seconds asleep since the last check, if the gap shows the Mac slept."""
        last, self._last = self._last, wall
        gap = wall - last if last is not None else 0.0
        return gap if gap > SLEEP_GAP_SECONDS else None

    async def _run(self, settings) -> None:
        while True:
            try:
                now = datetime.now(IST)
                want = in_window(now, settings.KEEP_AWAKE_START, settings.KEEP_AWAKE_END)
                gap = self.note_gap(time.time())
                if gap and want:
                    logger.warning("The Mac was asleep for about %.0f min until %s: no entries, stops or exits ran",
                                   gap / 60, now.strftime("%H:%M"))
                self.apply(want)
            except Exception:
                logger.exception("Keep awake check failed")
            await asyncio.sleep(CHECK_SECONDS)

    def start(self, settings) -> None:
        if sys.platform != "darwin" or not shutil.which("caffeinate"):
            return
        self._task = asyncio.create_task(self._run(settings))

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        self.apply(False)


keep_awake = KeepAwake()
