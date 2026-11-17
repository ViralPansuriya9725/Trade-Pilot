"""
Multi-Timeframe Engine.
Evaluates SwiftTrend and technical consensus across all 9 timeframes:
1m, 3m, 5m, 15m, 30m, 1h, 4h, Daily, Weekly.
"""

from typing import Dict, List, Optional
from datetime import datetime

from app.strategies.swifttrend.models import (
    CandleBar,
    SwiftTrendBarResult,
    TrendDirection,
    SignalType,
)
from app.strategies.swifttrend.swifttrend import SwiftTrendEngine
from app.analysis.candle_aggregator import CandleAggregator
from app.schemas.market import MTFMatrixRow

SUPPORTED_TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"]


class MultiTimeframeEngine:
    def __init__(self, swifttrend_engine: SwiftTrendEngine):
        self.st_engine = swifttrend_engine

    def build_matrix_row(
        self,
        symbol: str,
        exchange: str,
        ltp: float,
        change_pct: float,
        candles_by_tf: Dict[str, List[CandleBar]]
    ) -> MTFMatrixRow:
        tf_states: Dict[str, str] = {}
        bullish_count = 0
        bearish_count = 0
        latest_flip_tf: Optional[str] = None

        for tf in SUPPORTED_TIMEFRAMES:
            bars = candles_by_tf.get(tf)
            if not bars:
                # If higher tf not directly available, resample from 1m if available
                bars_1m = candles_by_tf.get("1m")
                if bars_1m:
                    bars = CandleAggregator.resample_1m_to_higher_timeframe(bars_1m, tf)

            if bars:
                results = self.st_engine.load_historical_candles(
                    symbol=symbol,
                    timeframe=tf,
                    candles=bars,
                    allow_expanding_warmup=True
                )
                if results:
                    latest = results[-1]
                    direction = "BUY" if latest.is_uptrend else "SELL"
                    tf_states[tf] = direction
                    if latest.is_uptrend:
                        bullish_count += 1
                    else:
                        bearish_count += 1

                    if latest.trend_changed:
                        latest_flip_tf = tf
                else:
                    tf_states[tf] = "HOLD"
            else:
                tf_states[tf] = "HOLD"

        # Determine consensus
        total = bullish_count + bearish_count
        if total == 0:
            consensus = "NEUTRAL"
        elif bullish_count >= 7:
            consensus = "STRONG_BULLISH"
        elif bullish_count >= 5:
            consensus = "MODERATE_BULLISH"
        elif bearish_count >= 7:
            consensus = "STRONG_BEARISH"
        elif bearish_count >= 5:
            consensus = "MODERATE_BEARISH"
        else:
            consensus = "NEUTRAL"

        return MTFMatrixRow(
            symbol=symbol,
            exchange=exchange,
            ltp=ltp,
            change_pct=change_pct,
            timeframes=tf_states,
            bullish_count=bullish_count,
            bearish_count=bearish_count,
            consensus=consensus,
            latest_flip_timeframe=latest_flip_tf,
        )
