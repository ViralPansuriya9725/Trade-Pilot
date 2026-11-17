"""
Upstox Market Status & Exchange Schedule API.
Endpoint: /v2/market/status/NSE  -> {"data": {"exchange": "NSE", "status": "NORMAL_OPEN", ...}}
Falls back to the local IST session clock if the call fails.
"""

import logging
from datetime import datetime
from typing import Callable, Optional

import httpx
import pytz

from app.schemas.market import MarketStatusSchema

logger = logging.getLogger(__name__)

UPSTOX_BASE_URL = "https://api.upstox.com/v2"
IST = pytz.timezone("Asia/Kolkata")


def _clock_status(now: datetime) -> str:
    if now.weekday() >= 5:
        return "CLOSED"
    minutes = now.hour * 60 + now.minute
    if 9 * 60 <= minutes < 9 * 60 + 15:
        return "PRE_MARKET"
    if 9 * 60 + 15 <= minutes <= 15 * 60 + 30:
        return "OPEN"
    return "CLOSED"


def _map_upstox_status(raw: str) -> str:
    raw = (raw or "").upper()
    if "PRE_OPEN" in raw:
        return "PRE_MARKET"
    if raw.endswith("_OPEN") and "CLOSING" not in raw:
        return "OPEN"
    return "CLOSED"


class UpstoxMarketStatus:
    def __init__(self, token_getter: Callable[[], Optional[str]]):
        self._token_getter = token_getter

    async def get_status(self, provider_connected: bool = False, subscriptions: int = 0) -> MarketStatusSchema:
        now = datetime.now(IST)
        status_str = _clock_status(now)
        token = self._token_getter()

        if token:
            headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(f"{UPSTOX_BASE_URL}/market/status/NSE", headers=headers)
                if resp.status_code == 200:
                    status_str = _map_upstox_status(resp.json().get("data", {}).get("status", ""))
                else:
                    logger.warning("Upstox market status HTTP %s; using IST clock", resp.status_code)
            except Exception as exc:
                logger.warning("Upstox market status failed (%s); using IST clock", exc)

        return MarketStatusSchema(
            exchange="NSE",
            status=status_str,
            current_time_ist=now.strftime("%Y-%m-%d %H:%M:%S IST"),
            session_date=now.strftime("%Y-%m-%d"),
            is_trading_holiday=(now.weekday() >= 5),
            data_provider="UPSTOX_V3",
            provider_connected=provider_connected,
            is_demo_mode=False,
            active_subscriptions_count=subscriptions,
        )
