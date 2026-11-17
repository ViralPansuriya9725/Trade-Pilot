"""
Saved Upstox login session (written by the one-click "Connect Upstox" flow).

Upstox access tokens all expire at 03:30 IST the next morning, so a saved
session counts as valid only if it was created after the most recent 03:30 IST.
The file lives next to the backend, is git-ignored and readable only by you.
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
SESSION_FILE = Path(__file__).resolve().parents[3] / ".upstox_session.json"


def _last_expiry_boundary(now: datetime) -> datetime:
    boundary = now.replace(hour=3, minute=30, second=0, microsecond=0)
    return boundary if now >= boundary else boundary - timedelta(days=1)


def _read() -> Optional[Dict[str, Any]]:
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(access_token: str, user_name: Optional[str] = None) -> None:
    data = {
        "access_token": access_token,
        "user_name": user_name,
        "saved_at": datetime.now(IST).isoformat(),
    }
    tmp = SESSION_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SESSION_FILE)


def clear() -> None:
    try:
        SESSION_FILE.unlink()
    except OSError:
        pass


def load_valid() -> Optional[Dict[str, Any]]:
    """The saved session if it is from today's Upstox session window, else None."""
    data = _read()
    if not data or not data.get("access_token") or not data.get("saved_at"):
        return None
    try:
        saved_at = datetime.fromisoformat(data["saved_at"])
    except ValueError:
        return None
    now = datetime.now(IST)
    if saved_at < _last_expiry_boundary(now):
        return None
    data["expires_at"] = (_last_expiry_boundary(now) + timedelta(days=1)).isoformat()
    return data


def get_token() -> Optional[str]:
    data = load_valid()
    return data["access_token"] if data else None
