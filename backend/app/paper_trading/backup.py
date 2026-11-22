"""
Daily backup of TradePilot's data folder (trade history, open positions, settings) to OneDrive.

Live trading keeps reading and writing the local files; this only copies them, once a day after the
close (and on start-up if that day's copy is missing). Layout in OneDrive:

    TradePilot Backup/
        Latest/                  <- always the newest copy
        Daily/2026-11-23/        <- one folder per trading day, older than KEEP_DAYS removed

No login tokens are copied: the Upstox session lives outside the data folder.
"""

import asyncio
import json
import logging
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
BACKUP_FOLDER = "TradePilot Backup"
FILE_PATTERNS = ("*.json", "*.jsonl")


def find_onedrive(configured: str = "") -> Optional[Path]:
    """The OneDrive folder: the configured one, else the OneDrive app's folder on this Mac."""
    if configured:
        p = Path(configured).expanduser()
        return p if p.is_dir() else None
    cloud = Path.home() / "Library" / "CloudStorage"
    if cloud.is_dir():
        found = sorted(p for p in cloud.glob("OneDrive*") if p.is_dir() and "(" not in p.name)
        if found:
            return found[0]
    legacy = Path.home() / "OneDrive"
    return legacy if legacy.is_dir() else None


def _copy_files(src: Path, dest: Path) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for pattern in FILE_PATTERNS:
        for f in sorted(src.glob(pattern)):
            if not f.is_file():
                continue
            tmp = dest / f".{f.name}.tmp"
            shutil.copy2(f, tmp)
            tmp.replace(dest / f.name)          # whole-file swap: OneDrive never syncs half a file
            n += 1
    return n


def backup_data(src: Path, onedrive: Path, day: date, keep_days: int = 60,
                now: Optional[datetime] = None) -> dict:
    root = onedrive / BACKUP_FOLDER
    daily = root / "Daily" / day.isoformat()
    files = _copy_files(src, daily)
    _copy_files(src, root / "Latest")
    info = {"backed_up_at": (now or datetime.now(IST)).isoformat(), "day": day.isoformat(), "files": files}
    for folder in (daily, root / "Latest"):
        (folder / "backup_info.json").write_text(json.dumps(info, indent=2))
    # prune old daily copies
    removed = 0
    for old in (root / "Daily").iterdir():
        try:
            old_day = date.fromisoformat(old.name)
        except ValueError:
            continue
        if (day - old_day).days > keep_days:
            shutil.rmtree(old, ignore_errors=True)
            removed += 1
    return dict(info, folder=str(daily), removed_old=removed)


def backed_up(onedrive: Path, day: date) -> bool:
    return (onedrive / BACKUP_FOLDER / "Daily" / day.isoformat() / "backup_info.json").exists()


class DailyBackup:
    def __init__(self, src: Path = DATA_DIR):
        self.src = src
        self.last: Optional[dict] = None
        self.last_error: Optional[str] = None
        self._task: Optional[asyncio.Task] = None

    def run_now(self, configured_dir: str = "", keep_days: int = 60) -> dict:
        onedrive = find_onedrive(configured_dir)
        if onedrive is None:
            self.last_error = "OneDrive folder not found on this Mac"
            raise FileNotFoundError(self.last_error)
        now = datetime.now(IST)
        try:
            self.last = backup_data(self.src, onedrive, now.date(), keep_days, now)
            self.last_error = None
            logger.info("Backup: %d file(s) copied to %s", self.last["files"], self.last["folder"])
            return self.last
        except OSError as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            raise

    def status(self, configured_dir: str = "") -> dict:
        onedrive = find_onedrive(configured_dir)
        return {"onedrive": str(onedrive) if onedrive else None,
                "folder": str(onedrive / BACKUP_FOLDER) if onedrive else None,
                "last": self.last, "error": self.last_error}

    async def loop(self, settings) -> None:
        """Weekdays after BACKUP_TIME: back up once a day (also catches up after a late start)."""
        at = datetime.strptime(settings.BACKUP_TIME, "%H:%M").time()
        while True:
            try:
                now = datetime.now(IST)
                onedrive = find_onedrive(settings.ONEDRIVE_BACKUP_DIR)
                if now.weekday() < 5 and now.time() >= at and onedrive and not backed_up(onedrive, now.date()):
                    await asyncio.get_running_loop().run_in_executor(
                        None, self.run_now, settings.ONEDRIVE_BACKUP_DIR, settings.BACKUP_KEEP_DAYS)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Backup to OneDrive failed: %s", exc)
                await asyncio.sleep(600)            # don't retry every minute
            await asyncio.sleep(60)

    def start(self, settings) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.loop(settings))

    def stop(self) -> None:
        if self._task:
            self._task.cancel()


daily_backup = DailyBackup()
