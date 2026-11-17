"""
Abstract Base Class for Market Data Providers.
Defines the uniform provider-independent contract.
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Optional, Any
from datetime import datetime

from app.schemas.market import (
    QuoteSchema,
    InstrumentSchema,
    MarketStatusSchema,
    OptionChainResponse,
)
from app.strategies.swifttrend.models import CandleBar


class MarketDataProvider(ABC):
    @abstractmethod
    async def connect(self) -> bool:
        """Establish connection to provider services."""
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        """Gracefully disconnect and release resources."""
        pass

    @abstractmethod
    async def authenticate(self) -> bool:
        """Validates or renews API tokens and credentials."""
        pass

    @abstractmethod
    async def get_instruments(self) -> List[InstrumentSchema]:
        """Fetches active instrument master list for NSE/BSE."""
        pass

    @abstractmethod
    async def get_quotes(self, symbols: List[str]) -> Dict[str, QuoteSchema]:
        """Fetches real-time snapshot quotes for given symbols."""
        pass

    @abstractmethod
    async def subscribe_ticks(self, symbols: List[str]) -> bool:
        """Subscribes to live WebSocket tick feed for given symbols."""
        pass

    @abstractmethod
    async def unsubscribe_ticks(self, symbols: List[str]) -> bool:
        """Unsubscribes from WebSocket tick feed."""
        pass

    @abstractmethod
    async def get_historical_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        to_date: Optional[datetime] = None
    ) -> List[CandleBar]:
        """Retrieves historical OHLCV candle bars."""
        pass

    @abstractmethod
    async def get_option_chain(
        self,
        underlying_symbol: str,
        expiry_date: Optional[str] = None
    ) -> OptionChainResponse:
        """Retrieves option chain with strikes, Greeks, PCR, and Max Pain."""
        pass

    @abstractmethod
    async def get_market_status(self) -> MarketStatusSchema:
        """Returns the current trading session status and exchange state."""
        pass

    @abstractmethod
    async def health_check(self) -> Dict[str, Any]:
        """Verifies feed latency, connection health, and freshness."""
        pass
