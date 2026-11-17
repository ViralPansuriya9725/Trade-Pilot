"""
Upstox Option Chain & Option Contract APIs.
Endpoints:
- /v2/option/contract?instrument_key=...                -> contracts (used for the expiry list)
- /v2/option/chain?instrument_key=...&expiry_date=...   -> per-strike CE/PE market data + greeks
"""

import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

UPSTOX_BASE_URL = "https://api.upstox.com/v2"
EXPIRY_CACHE_SECONDS = 3600.0


class UpstoxOptions:
    def __init__(self, token_getter: Callable[[], Optional[str]]):
        self._token_getter = token_getter
        self._expiry_cache: Dict[str, Tuple[float, List[str]]] = {}
        self.last_error: Optional[str] = None

    def _headers(self) -> Optional[Dict[str, str]]:
        token = self._token_getter()
        if not token:
            return None
        return {"Accept": "application/json", "Authorization": f"Bearer {token}"}

    async def get_expiries(self, instrument_key: str) -> List[str]:
        cached = self._expiry_cache.get(instrument_key)
        if cached and time.monotonic() - cached[0] < EXPIRY_CACHE_SECONDS:
            return cached[1]
        headers = self._headers()
        if headers is None:
            return []
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{UPSTOX_BASE_URL}/option/contract",
                                        params={"instrument_key": instrument_key}, headers=headers)
            if resp.status_code != 200:
                self.last_error = f"option/contract HTTP {resp.status_code}: {resp.text[:200]}"
                logger.warning("Upstox %s", self.last_error)
                return []
            expiries = sorted({c.get("expiry") for c in resp.json().get("data", []) if c.get("expiry")})
            self._expiry_cache[instrument_key] = (time.monotonic(), expiries)
            return expiries
        except Exception as exc:
            self.last_error = f"option/contract failed: {exc}"
            logger.warning("Upstox %s", self.last_error)
            return []

    async def get_option_chain(self, instrument_key: str, expiry_date: str) -> List[Dict[str, Any]]:
        headers = self._headers()
        if headers is None or not expiry_date:
            return []
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{UPSTOX_BASE_URL}/option/chain",
                                        params={"instrument_key": instrument_key, "expiry_date": expiry_date},
                                        headers=headers)
            if resp.status_code != 200:
                self.last_error = f"option/chain HTTP {resp.status_code}: {resp.text[:200]}"
                logger.warning("Upstox %s", self.last_error)
                return []
            return resp.json().get("data", []) or []
        except Exception as exc:
            self.last_error = f"option/chain failed: {exc}"
            logger.warning("Upstox %s", self.last_error)
            return []
