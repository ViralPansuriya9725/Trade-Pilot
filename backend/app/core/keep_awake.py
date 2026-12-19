"""
Keeps the Mac awake on weekdays while the markets are open (NSE and MCX), so entries, stop losses
and exits are not missed. Uses macOS `caffeinate`, tied to this process: it ends with TradePilot and
changes no system setting. The display may still turn off.

caffeinate can't stop sleep when the lid is closed. With KEEP_AWAKE_LID_CLOSED and the one-time sudo rule from
setup_lid_awake.sh, it also runs `pmset -a disablesleep 1` in the same window (and 0 outside it, when TradePilot
stops, or when the battery runs low off the charger), so a closed lid doesn't put the Mac to sleep either.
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

import re

import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")
CHECK_SECONDS = 30.0
SLEEP_GAP_SECONDS = 90.0       # a longer gap between checks means the Mac slept
PMSET = "/usr/bin/pmset"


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
        self._cmd = lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        self.lid_awake: Optional[bool] = None   # what disablesleep was last set to (None: not set yet)
        self._lid_warned = False

    def battery(self) -> Optional[tuple]:
        """(percent, on the charger) from pmset, or None when unknown (no battery)."""
        try:
            out = self._cmd([PMSET, "-g", "batt"]).stdout
        except Exception:
            return None
        m = re.search(r"(\d+)%", out)
        return (int(m.group(1)), "AC Power" in out) if m else None

    def lid_now(self) -> Optional[bool]:
        """Whether closed-lid sleep is off right now (pmset SleepDisabled), or None when unknown."""
        try:
            m = re.search(r"SleepDisabled\s+(\d)", self._cmd([PMSET, "-g"]).stdout)
        except Exception:
            return None
        return m.group(1) == "1" if m else None

    def set_lid(self, want: bool, settings=None, why: str = "") -> None:
        """Closed-lid sleep off (disablesleep 1) while wanted, on otherwise; needs the setup_lid_awake.sh rule."""
        if want and settings is not None:
            batt = self.battery()
            low = getattr(settings, "KEEP_AWAKE_MIN_BATTERY", 20)
            if batt and not batt[1] and batt[0] < low:
                if self.lid_awake:
                    logger.warning("Keep awake: battery %d%% off the charger, letting a closed lid sleep the Mac again", batt[0])
                want = False
        now = self.lid_now()
        if now is not None:
            self.lid_awake = now             # trust the Mac, not memory: another TradePilot may have changed it
        if want == self.lid_awake:
            return
        try:
            r = self._cmd(["sudo", "-n", PMSET, "-a", "disablesleep", "1" if want else "0"])
            ok = r.returncode == 0
        except Exception:
            ok = False
        if ok:
            self.lid_awake = want
            logger.info("Keep awake: closed-lid sleep %s", "OFF (Mac stays awake with the lid closed)" if want
                        else f"back ON ({why})" if why else "back ON")
        elif not self._lid_warned:
            self._lid_warned = True
            logger.warning("Keep awake: can't change closed-lid sleep; run setup_lid_awake.sh once (asks your Mac password)")

    @property
    def active(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def apply(self, want: bool, why: str = "outside market hours") -> None:
        if want and not self.active:
            # -i: no idle sleep (battery too), -s: no system sleep on the charger, -w: end with TradePilot
            self._proc = self._popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())])
            logger.info("Keep awake: ON (Mac won't idle-sleep; keep the lid open)")
        elif not want and self._proc is not None:
            if self.active:
                self._proc.terminate()
                logger.info("Keep awake: OFF (%s)", why)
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
                    from app.paper_trading import events
                    events.emit("system", text=f"The Mac was asleep for about {gap / 60:.0f} min until "
                                               f"{now.strftime('%H:%M')}: no entries, stops or exits ran meanwhile.")
                self.apply(want)
                if getattr(settings, "KEEP_AWAKE_LID_CLOSED", False) or self.lid_awake:
                    self.set_lid(want and getattr(settings, "KEEP_AWAKE_LID_CLOSED", False), settings)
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
        self.apply(False, "TradePilot stopping")
        if self.lid_awake:
            self.set_lid(False, why="TradePilot stopping")


keep_awake = KeepAwake()
