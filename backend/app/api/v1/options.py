"""
Options Intelligence Endpoints.
Serves NIFTY and BANKNIFTY option chains, PCR, Max Pain, and Greeks.
"""

from typing import Optional
from fastapi import APIRouter, HTTPException, Query

from app.providers.factory import get_market_data_provider
from app.schemas.market import OptionChainResponse

router = APIRouter(prefix="/options", tags=["Options Analytics"])


@router.get("/chain/{symbol}", response_model=OptionChainResponse)
async def get_option_chain(
    symbol: str,
    expiry_date: Optional[str] = Query(default=None)
):
    symbol_clean = symbol.upper()
    if symbol_clean not in ("NIFTY", "BANKNIFTY", "FINNIFTY", "RELIANCE"):
        symbol_clean = "NIFTY"

    provider = get_market_data_provider()
    return await provider.get_option_chain(symbol_clean, expiry_date)


@router.get("/most-active")
async def most_active(sort: str = Query(default="volume"), limit: int = Query(default=20, ge=1, le=50),
                      refresh: bool = Query(default=False)):
    """Stock calls and puts traded the most today (nearest expiry), with strikes."""
    from app.options.most_active import most_active_options
    return await most_active_options.get(get_market_data_provider(), sort=sort, limit=limit, refresh=refresh)
