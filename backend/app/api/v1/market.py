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
