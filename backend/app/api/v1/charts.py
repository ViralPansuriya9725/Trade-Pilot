"""
Interactive Charting Data Endpoints.
Formats candles and indicator overlays for TradingView Lightweight Charts.
"""

from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Query

from app.providers.factory import get_market_data_provider
from app.strategies.swifttrend.swifttrend import SwiftTrendCalculator, SwiftTrendConfig
from app.schemas.market import CandleResponse

router = APIRouter(prefix="/charts", tags=["Interactive Charts"])


@router.get("/candles/{symbol}", response_model=List[CandleResponse])
async def get_chart_candles(
    symbol: str,
    timeframe: str = Query(default="15m"),
    limit: int = Query(default=150)
):
    provider = get_market_data_provider()
    candles = await provider.get_historical_candles(symbol.upper(), timeframe=timeframe, limit=limit)
    if not candles:
        return []

    # Calculate SwiftTrend overlay
    config = SwiftTrendConfig()
    calc = SwiftTrendCalculator(config)
    st_results = calc.process_series(candles, allow_expanding_warmup=True)

    chart_bars: List[CandleResponse] = []
    for i, c in enumerate(candles):
        st = st_results[i]
        # TradingView Lightweight Charts requires integer unix timestamp in seconds
        ts_unix = int(c.timestamp.timestamp()) if isinstance(c.timestamp, datetime) else 0

        chart_bars.append(CandleResponse(
            time=ts_unix,
            open=round(c.open, 2),
            high=round(c.high, 2),
            low=round(c.low, 2),
            close=round(c.close, 2),
            volume=c.volume,
            avg_line=round(st.avg_line, 2) if st.avg_line is not None else None,
            margin_line=round(st.margin_line, 2) if st.margin_line is not None else None,
            is_uptrend=st.is_uptrend,
            signal=st.signal.value if st.signal.value != "HOLD" else None,
        ))

    return chart_bars

