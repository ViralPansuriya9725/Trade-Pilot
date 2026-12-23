"""
Upstox Instrument Master & TradePilot Watchlist.

The full NSE instrument master (~tens of thousands of rows) is downloaded at most
once per day and only used to resolve trading symbols -> instrument keys.
The dashboard works on a fixed watchlist (indices + liquid F&O stocks), kept small
so the live feed, scanner and matrix stay within Upstox rate limits.
"""

import gzip
import json
import logging
import time
from typing import Dict, List, Optional

import httpx

from app.schemas.market import InstrumentSchema

logger = logging.getLogger(__name__)

UPSTOX_NSE_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
MASTER_TTL_SECONDS = 12 * 3600
MASTER_RETRY_SECONDS = 15.0        # after a failed download (no internet)

# Index keys are fixed names in Upstox, not ISIN-based
INDEX_KEYS: Dict[str, Dict[str, object]] = {
    "NIFTY": {"key": "NSE_INDEX|Nifty 50", "name": "Nifty 50 Index", "lot": 75},
    "BANKNIFTY": {"key": "NSE_INDEX|Nifty Bank", "name": "Nifty Bank Index", "lot": 35},
    "FINNIFTY": {"key": "NSE_INDEX|Nifty Fin Service", "name": "Nifty Financial Services", "lot": 65},
    "SENSEX": {"key": "BSE_INDEX|SENSEX", "name": "BSE Sensex", "lot": 20},
}

# Indices charted live on the Overview (always streamed, even if not on the watchlist)
DISPLAY_INDICES = ("NIFTY", "BANKNIFTY", "SENSEX")

DEFAULT_WATCHLIST: List[str] = [
    "NIFTY", "BANKNIFTY",
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "BHARTIARTL", "ITC",
    "LT", "AXISBANK", "TMPV", "MARUTI", "SUNPHARMA", "BAJFINANCE", "TITAN",
]


class UpstoxInstruments:
    def __init__(self, watchlist: Optional[List[str]] = None):
        self.watchlist = [s.upper() for s in (watchlist or DEFAULT_WATCHLIST)]
        self._symbol_map: Dict[str, str] = {k: v["key"] for k, v in INDEX_KEYS.items()}
        self._key_to_symbol: Dict[str, str] = {v: k for k, v in self._symbol_map.items()}
        self._meta: Dict[str, dict] = {}
        self._loaded_at: float = 0.0
        self._next_try: float = 0.0       # no new download before this (monotonic)
        self._watchlist_cache: List[InstrumentSchema] = []
        self._fno_cache: List[InstrumentSchema] = []
        self._fno_loaded_at: float = 0.0
        self._stock_options: List[dict] = []

    @property
    def loaded(self) -> bool:
        """The stock list has been downloaded (it may be from an earlier day if today's download failed)."""
        return bool(self._meta)

    async def _load_master(self) -> None:
        now = time.monotonic()
        if self._meta and now - self._loaded_at < MASTER_TTL_SECONDS:
            return
        if now < self._next_try:
            return      # another caller is downloading it, or it just failed
        self._next_try = now + 60.0
        try:
            await self._download_master()
        finally:
            self._next_try = time.monotonic() + MASTER_RETRY_SECONDS

    async def _download_master(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(UPSTOX_NSE_URL)
            if resp.status_code != 200:
                logger.warning("Upstox instrument master HTTP %s", resp.status_code)
                return
            raw_list = json.loads(gzip.decompress(resp.content).decode("utf-8"))
        except Exception as exc:
            logger.warning("Upstox instrument master download failed: %s", exc)
            return

        meta: Dict[str, dict] = {}
        lots: Dict[str, int] = {}
        stock_options: List[dict] = []
        for item in raw_list:
            seg = item.get("segment")
            if seg == "NSE_EQ" and item.get("instrument_type") == "EQ":
                sym = item.get("trading_symbol")
                if sym and item.get("instrument_key"):
                    meta[sym] = item
            elif seg == "NSE_FO" and item.get("instrument_type") == "FUT":
                underlying = item.get("underlying_symbol")
                if underlying and item.get("lot_size"):
                    lots[underlying] = int(item["lot_size"])
            elif (seg == "NSE_FO" and item.get("instrument_type") in ("CE", "PE")
                  and item.get("underlying_type") == "EQUITY" and item.get("instrument_key")):
                stock_options.append({"key": item["instrument_key"], "underlying": item.get("underlying_symbol"),
                                      "type": item["instrument_type"], "strike": float(item.get("strike_price") or 0),
                                      "expiry_ms": int(item.get("expiry") or 0), "lot_size": int(item.get("lot_size") or 1),
                                      "symbol": item.get("trading_symbol")})

        for sym, item in meta.items():
            self._symbol_map[sym] = item["instrument_key"]
            self._key_to_symbol[item["instrument_key"]] = sym
        self._meta = meta
        self._lots = lots
        self._stock_options = stock_options     # every stock CE/PE contract (for the most-active scan)
        self._loaded_at = time.monotonic()
        self._watchlist_cache, self._fno_cache = [], []      # built from the old list, or without one
        logger.info("Upstox instrument master loaded: %d NSE equities", len(self._symbol_map))

    async def sync_instruments(self) -> List[InstrumentSchema]:
        """Returns the watchlist as instruments, resolving keys from the master (cached)."""
        if self._watchlist_cache and time.monotonic() - self._loaded_at < MASTER_TTL_SECONDS:
            return self._watchlist_cache
        await self._load_master()

        instruments: List[InstrumentSchema] = []
        lots = getattr(self, "_lots", {})
        for sym in self.watchlist:
            if sym in INDEX_KEYS:
                idx = INDEX_KEYS[sym]
                instruments.append(InstrumentSchema(
                    id=str(idx["key"]), symbol=sym, name=str(idx["name"]), exchange="NSE",
                    segment="INDEX", lot_size=lots.get(sym, int(idx["lot"])), tick_size=0.05, is_fno_eligible=True,
                ))
                continue
            item = self._meta.get(sym)
            if not item:
                if not self._meta:
                    continue            # list not downloaded yet
                logger.warning("Watchlist symbol %s not found in Upstox NSE master; skipped", sym)
                continue
            lot = lots.get(sym) or item.get("lot_size") or 1
            instruments.append(InstrumentSchema(
                id=item["instrument_key"], symbol=sym, name=item.get("name", sym), exchange="NSE",
                segment="EQUITY", lot_size=int(lot), tick_size=float(item.get("tick_size") or 0.05),
                is_fno_eligible=sym in lots,
            ))
        if instruments and self._meta:   # never keep a list made before the stocks were downloaded
            self._watchlist_cache = instruments
        return instruments

    async def stock_options(self) -> List[dict]:
        """All stock option contracts in the master: key, underlying, type, strike, expiry_ms, lot_size, symbol."""
        await self._load_master()
        return self._stock_options

    async def fno_stocks(self) -> List[InstrumentSchema]:
        """Every NSE stock that has F&O contracts (stock futures exist), with its lot size."""
        if self._fno_cache and time.monotonic() - self._fno_loaded_at < MASTER_TTL_SECONDS:
            return self._fno_cache
        await self._load_master()
        lots = getattr(self, "_lots", {})
        out: List[InstrumentSchema] = []
        for sym in sorted(lots):
            item = self._meta.get(sym)
            if not item or sym in INDEX_KEYS:
                continue   # index futures (NIFTY, BANKNIFTY...) have no NSE_EQ row
            out.append(InstrumentSchema(
                id=item["instrument_key"], symbol=sym, name=item.get("name", sym), exchange="NSE",
                segment="EQUITY", lot_size=int(lots[sym]), tick_size=float(item.get("tick_size") or 0.05),
                is_fno_eligible=True,
            ))
        if out:
            self._fno_cache = out
            self._fno_loaded_at = time.monotonic()
            logger.info("F&O stock universe: %d stocks", len(out))
        return out

    async def find(self, symbol: str) -> Optional[InstrumentSchema]:
        """Watchlist or F&O-universe instrument by symbol."""
        sym = symbol.upper()
        for inst in await self.sync_instruments():
            if inst.symbol == sym:
                return inst
        for inst in await self.fno_stocks():
            if inst.symbol == sym:
                return inst
        return None

    def get_instrument_key(self, symbol: str) -> Optional[str]:
        return self._symbol_map.get(symbol.upper())

    def get_symbol(self, instrument_key: str) -> Optional[str]:
        return self._key_to_symbol.get(instrument_key)
