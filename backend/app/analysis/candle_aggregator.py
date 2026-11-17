"""
Candle Aggregator & Timeframe Resampler.
Aggregates ticks into 1m candles, and resamples 1m candles into
3m, 5m, 15m, 30m, 1h, 4h, Daily, and Weekly candles aligned to IST market sessions.
"""

from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
import pytz

from app.strategies.swifttrend.models import CandleBar

IST = pytz.timezone("Asia/Kolkata")

TIMEFRAME_MINUTES: Dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 375,  # 9:15 to 15:30 = 375 minutes
    "1w": 1875,
}


class CandleAggregator:
    @staticmethod
    def align_timestamp(ts: datetime, timeframe: str) -> datetime:
        """
        Aligns a timestamp to the timeframe's candle open boundary in IST.
        Market opens at 9:15 AM IST.
        """
        if ts.tzinfo is None:
            ts = pytz.utc.localize(ts).astimezone(IST)
        else:
            ts = ts.astimezone(IST)

        minutes = TIMEFRAME_MINUTES.get(timeframe, 1)
        if timeframe in ("1d", "1w"):
            return ts.replace(hour=9, minute=15, second=0, microsecond=0)

        # Minutes elapsed since 9:15 AM
        market_start_today = ts.replace(hour=9, minute=15, second=0, microsecond=0)
        if ts < market_start_today:
            return market_start_today

        elapsed_seconds = int((ts - market_start_today).total_seconds())
        elapsed_minutes = elapsed_seconds // 60
        bucket_index = elapsed_minutes // minutes
        bucket_start_minute = bucket_index * minutes

        return market_start_today + timedelta(minutes=bucket_start_minute)

    @staticmethod
    def resample_1m_to_higher_timeframe(
        candles_1m: List[CandleBar],
        target_timeframe: str
    ) -> List[CandleBar]:
        """
        Resamples a sorted list of 1-minute candles into target timeframe candles.
        """
        if not candles_1m or target_timeframe == "1m":
            return candles_1m

        buckets: Dict[datetime, List[CandleBar]] = {}
        for c in candles_1m:
            bucket_ts = CandleAggregator.align_timestamp(c.timestamp, target_timeframe)
            if bucket_ts not in buckets:
                buckets[bucket_ts] = []
            buckets[bucket_ts].append(c)

        resampled: List[CandleBar] = []
        for bucket_ts in sorted(buckets.keys()):
            bars = buckets[bucket_ts]
            open_p = bars[0].open
            high_p = max(b.high for b in bars)
            low_p = min(b.low for b in bars)
            close_p = bars[-1].close
            volume = sum(b.volume for b in bars)
            is_closed = bars[-1].is_closed

            resampled.append(CandleBar(
                timestamp=bucket_ts,
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=volume,
                is_closed=is_closed
            ))

        return resampled
