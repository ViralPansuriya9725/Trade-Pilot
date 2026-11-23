"""
Local, private storage for broker connections (git-ignored, readable only by you, mode 600).

  backend/.broker_apps.json      API app details you enter once (API key / secret / client id)
  backend/.broker_sessions.json  today's login sessions (access tokens), replaced at each login

Never stored: passwords, MPIN, PIN, OTP or TOTP codes. Those go straight to the broker at login.
"""

import base64
import json
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
BACKEND_DIR = Path(__file__).resolve().parents[2]
APPS_FILE = BACKEND_DIR / ".broker_apps.json"
SESSIONS_FILE = BACKEND_DIR / ".broker_sessions.json"
_lock = threading.Lock()


def _read(path: Optional[Path]) -> Dict[str, Any]:
    if not path:
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(path: Optional[Path], data: Dict[str, Any]) -> None:
    if not path:
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def jwt_expiry(token: str) -> Optional[datetime]:
    """'exp' of a JWT (no signature check: only used to know when to ask for a fresh login)."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        exp = json.loads(base64.urlsafe_b64decode(payload)).get("exp")
        return datetime.fromtimestamp(int(exp), IST) if exp else None
    except (IndexError, ValueError, TypeError):
        return None


def next_boundary(saved_at: datetime, hour: int, minute: int = 0) -> datetime:
    """First hh:mm IST after saved_at (brokers expire daily tokens at a fixed time of day)."""
    b = saved_at.astimezone(IST).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return b if b > saved_at else b + timedelta(days=1)


class BrokerStore:
    def __init__(self, apps_path: Optional[Path] = APPS_FILE, sessions_path: Optional[Path] = SESSIONS_FILE):
        self.apps_path = apps_path
        self.sessions_path = sessions_path
        self._apps = _read(apps_path)
        self._sessions = _read(sessions_path)

    # ---- app details (API key etc.)
    def app(self, broker: str) -> Dict[str, str]:
        return dict(self._apps.get(broker) or {})

    def save_app(self, broker: str, fields: Dict[str, str]) -> None:
        with _lock:
            cur = dict(self._apps.get(broker) or {})
            for k, v in fields.items():
                if v is None:
                    continue
                v = str(v).strip()
                if v:
                    cur[k] = v
            self._apps[broker] = cur
            _write(self.apps_path, self._apps)

    def clear_app(self, broker: str) -> None:
        with _lock:
            self._apps.pop(broker, None)
            _write(self.apps_path, self._apps)

    # ---- settings shared by all brokers
    def setting(self, key: str, default=None):
        return (self._apps.get("_settings") or {}).get(key, default)

    def set_setting(self, key: str, value) -> None:
        with _lock:
            self._apps.setdefault("_settings", {})[key] = value
            _write(self.apps_path, self._apps)

    # ---- login sessions
    def save_session(self, broker: str, token: str, expires_at: datetime, **extra) -> None:
        with _lock:
            self._sessions[broker] = dict(extra, access_token=token, saved_at=datetime.now(IST).isoformat(),
                                          expires_at=expires_at.isoformat())
            _write(self.sessions_path, self._sessions)

    def session(self, broker: str) -> Optional[Dict[str, Any]]:
        s = self._sessions.get(broker)
        if not s or not s.get("access_token"):
            return None
        try:
            if datetime.fromisoformat(s["expires_at"]) <= datetime.now(IST):
                return None
        except (KeyError, ValueError):
            return None
        return dict(s)

    def clear_session(self, broker: str) -> None:
        with _lock:
            if self._sessions.pop(broker, None) is not None:
                _write(self.sessions_path, self._sessions)
