"""
Common shape of a broker connection: how you log in, whether today's session is valid,
and live quotes for NSE stocks / indices. Paper trading only: no order APIs are used.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

import httpx
import pytz

from app.brokers.store import BrokerStore

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

INDEX_SYMBOLS = ("NIFTY", "BANKNIFTY", "FINNIFTY")


@dataclass
class BrokerQuote:
    symbol: str
    ltp: float
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0          # previous close
    volume: int = 0
    vwap: float = 0.0
    change_pct: float = 0.0
    at: datetime = field(default_factory=lambda: datetime.now(IST))


class BrokerError(Exception):
    pass


class SessionExpired(BrokerError):
    pass


def pct(ltp: float, prev_close: float) -> float:
    return round((ltp / prev_close - 1.0) * 100.0, 2) if prev_close else 0.0


class BrokerConnector:
    id = ""
    name = ""
    login_kind = "oauth"          # "oauth" (redirect), "token" (paste access token), "credentials" (MPIN + TOTP form)
    app_fields: List[Dict[str, str]] = []   # what the dashboard asks for once: [{key, label, secret}]
    docs_url = ""
    batch_size = 50               # symbols per quote request
    min_interval = 1.0            # seconds between quote requests (broker rate limits)

    def __init__(self, store: BrokerStore, redirect_base: str):
        self.store = store
        self.redirect_base = redirect_base.rstrip("/")
        self.last_error: Optional[str] = None
        self._last_call = 0.0
        self._lock: Optional[asyncio.Lock] = None    # made on first use (Python 3.9 binds locks to a loop)

    # ---- configuration
    @property
    def redirect_uri(self) -> str:
        return f"{self.redirect_base}/{self.id}/callback"

    def app(self) -> Dict[str, str]:
        return self.store.app(self.id)

    @property
    def configured(self) -> bool:
        a = self.app()
        return all(a.get(f["key"]) for f in self.app_fields if f.get("required", True))

    def session(self) -> Optional[dict]:
        return self.store.session(self.id)

    @property
    def connected(self) -> bool:
        return self.session() is not None

    # ---- login (overridden per broker)
    def login_url(self) -> str:
        return ""

    async def complete_login(self, params: Dict[str, str]) -> dict:
        raise BrokerError("not supported")

    async def profile(self) -> dict:
        return {}

    # ---- quotes
    async def _fetch(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        raise NotImplementedError

    async def quotes(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        if not self.connected:
            return {}
        out: Dict[str, BrokerQuote] = {}
        for i in range(0, len(symbols), self.batch_size):
            chunk = symbols[i:i + self.batch_size]
            if self._lock is None:
                self._lock = asyncio.Lock()
            async with self._lock:
                wait = self.min_interval - (time.monotonic() - self._last_call)
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last_call = time.monotonic()
                try:
                    out.update(await self._fetch(chunk))
                    self.last_error = None
                except SessionExpired as exc:
                    self.last_error = f"login expired: {exc}"
                    self.store.clear_session(self.id)
                    logger.warning("%s session rejected, please log in again", self.name)
                    break
                except (BrokerError, httpx.HTTPError, ValueError, KeyError) as exc:
                    self.last_error = f"{type(exc).__name__}: {exc}"[:200]
                    logger.warning("%s quotes failed: %s", self.name, self.last_error)
                    break
        return out

    @staticmethod
    def check(resp: httpx.Response) -> dict:
        if resp.status_code in (401, 403):
            raise SessionExpired(f"HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            raise BrokerError(f"HTTP {resp.status_code}: not JSON")
        if resp.status_code >= 400:
            msg = data.get("message") or data.get("errorMessage") or data.get("error") or data
            raise BrokerError(f"HTTP {resp.status_code}: {str(msg)[:150]}")
        return data

    def status(self) -> dict:
        s = self.session()
        return {
            "id": self.id, "name": self.name, "login_kind": self.login_kind, "configured": self.configured,
            "connected": s is not None, "user_name": (s or {}).get("user_name"),
            "user_id": (s or {}).get("user_id"), "expires_at": (s or {}).get("expires_at"),
            "app_fields": [dict(f, has_value=bool(self.app().get(f["key"]))) for f in self.app_fields],
            "redirect_uri": self.redirect_uri if self.login_kind == "oauth" else None,
            "docs_url": self.docs_url, "last_error": self.last_error,
        }
