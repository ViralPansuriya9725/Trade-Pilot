"""
All broker connections in one place, and the live-price source choice:

  "auto"    Upstox's live feed while it is connected; otherwise the first connected broker
            (Zerodha, Fyers, Dhan, Angel One)
  "upstox" / "zerodha" / "fyers" / "dhan" / "angel"   always that broker (Upstox fills any gaps)

Only stock / index quotes come from other brokers. Candles, option chains and option premiums
stay on Upstox.
"""

import time
from datetime import datetime
from typing import Dict, List, Optional

from app.brokers.angel import AngelConnector
from app.brokers.base import IST, BrokerConnector, BrokerQuote
from app.brokers.dhan import DhanConnector
from app.brokers.fyers import FyersConnector
from app.brokers.store import BrokerStore
from app.brokers.upstox2 import Upstox2Connector
from app.brokers.zerodha import Zerodha2Connector, ZerodhaConnector

ORDER = ("zerodha", "fyers", "dhan", "angel", "upstox2", "zerodha2")
SOURCES = ("auto", "upstox") + ORDER
QUOTE_MAX_AGE = 3.0          # seconds a broker quote is reused before asking again


class BrokerHub:
    def __init__(self, store: Optional[BrokerStore] = None, redirect_base: str = "http://127.0.0.1:8000/api/v1/brokers"):
        self.store = store or BrokerStore()
        self.brokers: Dict[str, BrokerConnector] = {
            c.id: c(self.store, redirect_base)
            for c in (Upstox2Connector, ZerodhaConnector, Zerodha2Connector, FyersConnector, DhanConnector, AngelConnector)
        }
        self._cache: Dict[str, Dict[str, tuple]] = {}     # broker -> symbol -> (monotonic, BrokerQuote)
        self.last_source: Optional[str] = None

    def get(self, broker_id: str) -> Optional[BrokerConnector]:
        return self.brokers.get(broker_id)

    # ---- your own names for brokers ("Dad's Upstox"), saved with the broker settings
    DEFAULT_NAMES = {"upstox": "Upstox"}

    def display_name(self, broker_id: str) -> str:
        custom = (self.store.setting("broker_names", {}) or {}).get(broker_id)
        if custom:
            return custom
        b = self.brokers.get(broker_id)
        return b.name if b else self.DEFAULT_NAMES.get(broker_id, broker_id)

    def rename(self, broker_id: str, name: str) -> str:
        if broker_id not in self.brokers and broker_id not in self.DEFAULT_NAMES:
            raise ValueError(f"unknown broker {broker_id}")
        name = " ".join((name or "").split())[:40]
        names = dict(self.store.setting("broker_names", {}) or {})
        if name:
            names[broker_id] = name
        else:
            names.pop(broker_id, None)          # empty name: back to the default
        self.store.set_setting("broker_names", names)
        return self.display_name(broker_id)

    def names(self) -> Dict[str, str]:
        return {bid: self.display_name(bid) for bid in ("upstox", *self.brokers)}

    # ---- price source
    @property
    def source_setting(self) -> str:
        s = self.store.setting("price_source", "auto")
        return s if s in SOURCES else "auto"

    def set_source(self, source: str) -> None:
        if source not in SOURCES:
            raise ValueError(f"unknown price source {source}")
        self.store.set_setting("price_source", source)

    def quote_broker(self, upstox_live: bool) -> Optional[BrokerConnector]:
        """The other broker to take live prices from now, or None to use Upstox."""
        choice = self.source_setting
        if choice == "upstox":
            return None
        if choice in self.brokers:
            b = self.brokers[choice]
            return b if b.connected else None
        if upstox_live:
            return None
        return next((self.brokers[i] for i in ORDER if self.brokers[i].connected), None)

    async def quotes(self, broker: BrokerConnector, symbols: List[str]) -> Dict[str, BrokerQuote]:
        cache = self._cache.setdefault(broker.id, {})
        now = time.monotonic()
        stale = [s for s in symbols if s not in cache or now - cache[s][0] > QUOTE_MAX_AGE]
        if stale:
            fresh = await broker.quotes(stale)
            t = time.monotonic()
            for sym, q in fresh.items():
                cache[sym] = (t, q)
        self.last_source = broker.id
        return {s: cache[s][1] for s in symbols if s in cache and now - cache[s][0] <= 30}

    def status(self, upstox_live: bool) -> dict:
        active = self.quote_broker(upstox_live)
        return {
            "price_source": self.source_setting,
            "active_source": active.id if active else "upstox",
            "brokers": [dict(b.status(), name=self.display_name(b.id), default_name=b.name)
                        for b in self.brokers.values()],
        }


broker_hub = BrokerHub()


def to_quote_schema(q: BrokerQuote, source: str):
    from app.schemas.market import QuoteSchema
    return QuoteSchema(symbol=q.symbol, ltp=q.ltp, open=q.open or q.ltp, high=q.high or q.ltp, low=q.low or q.ltp,
                       close=q.close or q.ltp, volume=q.volume, vwap=q.vwap or q.ltp, change_pct=q.change_pct,
                       timestamp=q.at if q.at.tzinfo else IST.localize(q.at), data_source=source.upper(),
                       is_demo=False, freshness="LIVE")
