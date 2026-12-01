"""
High Volume (HV_ORB) exit plan: book part of the trade at the target, let the rest ("the runner")
trail, and carry only runners overnight, for one session.

  - at the target (+40%) sell HV_RUNNER_BOOK_PCT of the lots (rounded down to whole lots)
  - stop loss on the rest moves to +HV_RUNNER_SL_PCT, then trails HV_RUNNER_TRAIL_PCT below the peak
  - at 15:15 only runners are kept; everything else squares off as usual
  - a runner is closed by 15:15 of the next session (NSE holidays and weekends don't count)
  - never carried with HV_CARRY_MIN_DAYS or fewer calendar days to expiry (physical delivery risk)
A 1-lot trade can't be split, so it has no runner: the whole lot is sold at the target.
"""

from datetime import date
from typing import Any, Dict, Optional

from app.paper_trading.engine import opened_before


def days_to_expiry(expiry: Optional[str], today_iso: str) -> Optional[int]:
    try:
        return (date.fromisoformat(str(expiry)[:10]) - date.fromisoformat(today_iso)).days
    except ValueError:
        return None


def can_carry(expiry: Optional[str], today_iso: str, settings) -> bool:
    if not settings.HV_CARRY_RUNNERS:
        return False
    left = days_to_expiry(expiry, today_iso)
    return left is not None and left > settings.HV_CARRY_MIN_DAYS


def lots_to_book(lots: int, book_pct: float) -> int:
    return int(lots * book_pct / 100.0)


def entry_fields(quantity: int, lot_size: int, expiry: Optional[str], today_iso: str, settings) -> Dict[str, Any]:
    """Extra position fields for a new HV_ORB buy ({} = plain full exit at the target)."""
    lots = quantity // max(1, lot_size)
    if not settings.HV_RUNNER_ENABLED or lots_to_book(lots, settings.HV_RUNNER_BOOK_PCT) < 1:
        return {}
    return {
        "runner": {"book_pct": settings.HV_RUNNER_BOOK_PCT, "sl_pct": settings.HV_RUNNER_SL_PCT,
                   "trail_pct": settings.HV_RUNNER_TRAIL_PCT},
        "carry_ok": can_carry(expiry, today_iso, settings),   # live orders then use the overnight product
    }


def keep_overnight(pos: dict, today_iso: str, settings) -> bool:
    """True for a runner the 15:15 square-off and the morning clean-up must leave open."""
    if not (pos.get("runner_active") and pos.get("carry_ok") and settings.HV_CARRY_RUNNERS):
        return False
    left = days_to_expiry(pos.get("expiry"), today_iso)
    if left is None or left < 1:
        return False
    if not opened_before(pos, today_iso):
        return left > settings.HV_CARRY_MIN_DAYS
    return pos.get("runner_exit_day") is None        # its exit session hasn't started (weekend / holiday)

