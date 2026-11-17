"""
SwiftTrend Scanner, Multi-Timeframe Matrix, and Indicator Endpoints.
"""

from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Query

from app.providers.factory import get_market_data_provider
from app.strategies.swifttrend.swifttrend import SwiftTrendCalculator, SwiftTrendEngine
from app.strategies.swifttrend.configuration import SwiftTrendConfig
from app.strategies.swifttrend.signal_engine import (
    SwiftTrendSignalEngine,
    IndicatorContext,
)
from app.analysis.multi_timeframe import MultiTimeframeEngine
from app.analysis.indicators import TechnicalIndicators
from app.schemas.market import SwiftTrendScannerItem, MTFMatrixRow

router = APIRouter(prefix="/swifttrend", tags=["SwiftTrend"])

_st_config = SwiftTrendConfig()
_st_engine = SwiftTrendEngine(_st_config)
_signal_engine = SwiftTrendSignalEngine(_st_config)
_mtf_engine = MultiTimeframeEngine(_st_engine)


@router.get("/config")
async def get_swifttrend_config():
    return _st_config.model_dump()


@router.post("/config")
async def update_swifttrend_config(config: SwiftTrendConfig):
    global _st_config, _st_engine, _signal_engine, _mtf_engine
    _st_config = config
    _st_engine = SwiftTrendEngine(_st_config)
    _signal_engine = SwiftTrendSignalEngine(_st_config)
    _mtf_engine = MultiTimeframeEngine(_st_engine)
    return {"status": "SUCCESS", "config": _st_config.model_dump()}


@router.get("/scanner", response_model=List[SwiftTrendScannerItem])
async def get_swifttrend_scanner(
    timeframe: str = Query(default="15m"),
    filter_signal: Optional[str] = Query(default=None)  # "BUY", "SELL"
):
    provider = get_market_data_provider()
    instruments = await provider.get_instruments()
    symbols = [inst.symbol for inst in instruments]
    quotes = await provider.get_quotes(symbols)

    items: List[SwiftTrendScannerItem] = []

    for inst in instruments:
        sym = inst.symbol
        quote = quotes.get(sym)
        if not quote:
            continue

        candles = await provider.get_historical_candles(sym, timeframe=timeframe, limit=120)
        if not candles:
            continue

        results = _st_engine.load_historical_candles(sym, timeframe, candles, allow_expanding_warmup=True)
        if not results:
            continue

        latest_bar = results[-1]

        # Extract indicator context
        closes = [c.close for c in candles]
        highs = [c.high for c in candles]
        lows = [c.low for c in candles]
        volumes = [c.volume for c in candles]

        rsi_series = TechnicalIndicators.calculate_rsi(closes)
        _, _, macd_hist = TechnicalIndicators.calculate_macd(closes)
        vwap_series = TechnicalIndicators.calculate_vwap(highs, lows, closes, volumes)
        rvol_series = TechnicalIndicators.calculate_relative_volume(volumes)
        atr_series = TechnicalIndicators.calculate_atr(highs, lows, closes)

        ctx = IndicatorContext(
            rsi=rsi_series[-1] if rsi_series else None,
            macd_hist=macd_hist[-1] if macd_hist else None,
            vwap=vwap_series[-1] if vwap_series else None,
            relative_volume=rvol_series[-1] if rvol_series else 1.0,
            atr=atr_series[-1] if atr_series else None,
        )

        signal_payload = _signal_engine.evaluate(
            symbol=sym,
            timeframe=timeframe,
            bar_result=latest_bar,
            indicator_ctx=ctx
        )

        if filter_signal and signal_payload.signal_type.value != filter_signal.upper():
            continue

        items.append(SwiftTrendScannerItem(
            symbol=sym,
            exchange="NSE",
            ltp=quote.ltp,
            change_pct=quote.change_pct,
            volume=quote.volume,
            relative_volume=ctx.relative_volume or 1.0,
            swifttrend_direction=signal_payload.swifttrend_direction.value,
            swifttrend_avg_line=signal_payload.swifttrend_avg_line,
            swifttrend_tolerance=round(latest_bar.tolerance, 2) if latest_bar.tolerance else None,
            swifttrend_margin_line=signal_payload.swifttrend_margin_line,
            latest_signal=signal_payload.signal_type.value,
            signal_timestamp=signal_payload.timestamp,
            signal_timeframe=timeframe,
            candle_status=signal_payload.signal_state.value,
            signal_score=signal_payload.signal_score,
            is_actionable=signal_payload.is_actionable,
            mtf_bullish_count=signal_payload.mtf_bullish_count or 0,
            mtf_bearish_count=signal_payload.mtf_bearish_count or 0,
            rsi=round(ctx.rsi, 1) if ctx.rsi else None,
            macd_hist=round(ctx.macd_hist, 2) if ctx.macd_hist else None,
            vwap=round(ctx.vwap, 2) if ctx.vwap else None,
            suggested_entry=signal_payload.suggested_entry,
            stop_loss=signal_payload.stop_loss,
            target_1=signal_payload.target_1,
            target_2=signal_payload.target_2,
            target_3=signal_payload.target_3,
            reward_risk_ratio=signal_payload.reward_risk_ratio,
        ))

    return items


@router.get("/matrix", response_model=List[MTFMatrixRow])
async def get_swifttrend_matrix():
    provider = get_market_data_provider()
    instruments = await provider.get_instruments()
    symbols = [inst.symbol for inst in instruments]
    quotes = await provider.get_quotes(symbols)

    rows: List[MTFMatrixRow] = []

    for inst in instruments:
        sym = inst.symbol
        quote = quotes.get(sym)
        if not quote:
            continue

        candles_1m = await provider.get_historical_candles(sym, timeframe="1m", limit=300)
        candles_by_tf = {"1m": candles_1m}

        row = _mtf_engine.build_matrix_row(
            symbol=sym,
            exchange="NSE",
            ltp=quote.ltp,
            change_pct=quote.change_pct,
            candles_by_tf=candles_by_tf
        )
        rows.append(row)

    return rows
