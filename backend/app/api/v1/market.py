"""
Market Reference & Quote Snapshot Endpoints.
"""

from typing import List, Dict, Optional
from fastapi import APIRouter, HTTPException, Query

from app.providers.factory import get_market_data_provider
from app.schemas.market import (
    QuoteSchema,
    InstrumentSchema,
    MarketStatusSchema,
)

router = APIRouter(prefix="/market", tags=["Market Data"])


@router.get("/status", response_model=MarketStatusSchema)
async def get_market_status():
    provider = get_market_data_provider()
    return await provider.get_market_status()


@router.get("/instruments", response_model=List[InstrumentSchema])
async def get_instruments():
    provider = get_market_data_provider()
    return await provider.get_instruments()


@router.get("/quotes/{symbol}", response_model=QuoteSchema)
async def get_single_quote(symbol: str):
    provider = get_market_data_provider()
    quotes = await provider.get_quotes([symbol.upper()])
    if symbol.upper() not in quotes:
        raise HTTPException(status_code=404, detail=f"Quote for symbol {symbol} not found")
    return quotes[symbol.upper()]


@router.get("/scanner", response_model=List[QuoteSchema])
async def get_all_market_quotes():
    provider = get_market_data_provider()
    instruments = await provider.get_instruments()
    symbols = [inst.symbol for inst in instruments]
    quotes_dict = await provider.get_quotes(symbols)
    return list(quotes_dict.values())


@router.get("/indices/live")
async def get_live_indices():
    """NIFTY, BANK NIFTY and SENSEX from the live feed (in memory, so near-instant)."""
    from datetime import datetime
    import pytz
    from app.providers.upstox.instruments import DISPLAY_INDICES
    provider = get_market_data_provider()
    quotes = await provider.get_quotes(list(DISPLAY_INDICES))
    now = datetime.now(pytz.timezone("Asia/Kolkata"))
    out = []
    for sym in DISPLAY_INDICES:
        q = quotes.get(sym)
        if not q:
            out.append({"symbol": sym, "ltp": None})
            continue
        out.append({"symbol": sym, "ltp": q.ltp, "prev_close": q.close, "open": q.open, "high": q.high, "low": q.low,
                    "change": round(q.ltp - q.close, 2), "change_pct": q.change_pct,
                    "time": int(q.timestamp.timestamp()), "freshness": q.freshness})
    return {"indices": out, "server_time": int(now.timestamp())}

