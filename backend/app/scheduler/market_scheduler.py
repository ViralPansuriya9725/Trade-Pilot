"""
Automated Market Session Scheduler.
Orchestrates the complete Asia/Kolkata trading schedule:
8:45 AM Pre-init, 9:00 AM Pre-market, 9:15 AM Session Open, 3:30 PM Session Close, EOD Analytics.
"""

from typing import Optional, Callable, List
from datetime import datetime
import pytz
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import settings

IST = pytz.timezone("Asia/Kolkata")


class MarketScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler(timezone=IST)
        self.current_phase: str = "OFF_HOURS"  # PRE_INIT, PRE_MARKET, REGULAR_OPEN, POST_MARKET, OFF_HOURS
        self._on_phase_change_callbacks: List[Callable[[str], None]] = []

    def register_callback(self, cb: Callable[[str], None]) -> None:
        self._on_phase_change_callbacks.append(cb)

    def _notify(self, phase: str) -> None:
        self.current_phase = phase
        for cb in self._on_phase_change_callbacks:
            try:
                cb(phase)
            except Exception:
                pass

    def start(self) -> None:
        # 1. 8:45 AM Pre-init (Mon-Fri)
        self.scheduler.add_job(
            self._job_pre_init,
            "cron",
            day_of_week="mon-fri",
            hour=8,
            minute=45,
            id="market_pre_init",
            replace_existing=True
        )

        # 2. 9:00 AM Pre-market monitoring (Mon-Fri)
        self.scheduler.add_job(
            self._job_pre_market,
            "cron",
            day_of_week="mon-fri",
            hour=9,
            minute=0,
            id="market_pre_open",
            replace_existing=True
        )

        # 3. 9:15 AM Regular session start (Mon-Fri)
        self.scheduler.add_job(
            self._job_regular_open,
            "cron",
            day_of_week="mon-fri",
            hour=9,
            minute=15,
            id="market_regular_open",
            replace_existing=True
        )

        # 4. 3:30 PM Regular session close & EOD (Mon-Fri)
        self.scheduler.add_job(
            self._job_regular_close,
            "cron",
            day_of_week="mon-fri",
            hour=15,
            minute=30,
            id="market_regular_close",
            replace_existing=True
        )

        self.scheduler.start()
        # Initialize phase based on current time
        self._evaluate_current_phase()

    def _evaluate_current_phase(self) -> None:
        now = datetime.now(IST)
        if now.weekday() >= 5:
            self._notify("OFF_HOURS_WEEKEND")
            return

        minutes = now.hour * 60 + now.minute
        if 8 * 60 + 45 <= minutes < 9 * 60:
            self._notify("PRE_INIT")
        elif 9 * 60 <= minutes < 9 * 60 + 15:
            self._notify("PRE_MARKET")
        elif 9 * 60 + 15 <= minutes <= 15 * 60 + 30:
            self._notify("REGULAR_OPEN")
        elif 15 * 60 + 30 < minutes <= 17 * 60:
            self._notify("POST_MARKET")
        else:
            self._notify("OFF_HOURS")

    async def _job_pre_init(self) -> None:
        self._notify("PRE_INIT")

    async def _job_pre_market(self) -> None:
        self._notify("PRE_MARKET")

    async def _job_regular_open(self) -> None:
        self._notify("REGULAR_OPEN")

    async def _job_regular_close(self) -> None:
        self._notify("POST_MARKET")

    def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown()
