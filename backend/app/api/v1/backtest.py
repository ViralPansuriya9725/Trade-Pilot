"""
Historical Strategy Backtesting Endpoints.
Supports 3-Year backtesting across Daily, Hourly, and Intraday candles.
"""

from fastapi import APIRouter

from app.providers.factory import get_market_data_provider
from app.strategies.swifttrend.configuration import SwiftTrendConfig
from app.backtesting.engine import BacktestEngine
from app.schemas.trading import BacktestRequest, BacktestSummary

router = APIRouter(prefix="/backtest", tags=["Backtesting"])


@router.post("/run", response_model=BacktestSummary)
async def run_backtest(req: BacktestRequest):
    provider = get_market_data_provider()

    # Determine bar limit based on days_back and timeframe
    # For 3 years (1095 days): Daily = 750 trading bars; 1h = 4500 bars; 15m = 5000 bars
    if req.days_back >= 1000:
        if req.timeframe == "1d":
            bar_limit = 750
        elif req.timeframe == "1h":
            bar_limit = 4500
        elif req.timeframe in ("15m", "30m"):
            bar_limit = 5000
        else:
            bar_limit = 2500
    else:
        bar_limit = min(1000, max(150, req.days_back * 2))

    candles = await provider.get_historical_candles(
        req.symbol.upper(),
        timeframe=req.timeframe,
        limit=bar_limit
    )

    config = SwiftTrendConfig(
        period=req.swifttrend_period,
        band_multiplier=req.swifttrend_band_mult,
        tolerance_multiplier=req.swifttrend_tol_mult,
        target_1_r_multiplier=req.target_1_r,
        target_2_r_multiplier=req.target_2_r,
        target_3_r_multiplier=req.target_3_r,
    )

    engine = BacktestEngine(initial_capital=req.initial_capital)
    return engine.run_swifttrend_backtest(
        symbol=req.symbol.upper(),
        timeframe=req.timeframe,
        candles=candles,
        config=config
    )
