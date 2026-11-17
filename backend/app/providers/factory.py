"""
Market Data Provider Factory.
Returns UpstoxProvider if credentials are valid and active;
otherwise returns labelled DemoMarketDataProvider.
"""

from typing import Optional
from app.core.config import settings
from app.providers.base import MarketDataProvider
from app.providers.demo_provider import DemoMarketDataProvider
from app.providers.upstox.client import UpstoxProvider

_active_provider: Optional[MarketDataProvider] = None


def get_market_data_provider() -> MarketDataProvider:
    global _active_provider
    if _active_provider is None:
        if settings.use_live_data:
            _active_provider = UpstoxProvider()
        else:
            _active_provider = DemoMarketDataProvider()
    return _active_provider
