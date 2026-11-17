"""
Quantitative Technical Indicators Suite.
Calculates EMA, SMA, RSI, MACD, Supertrend, ADX, ATR, Bollinger Bands,
VWAP, Relative Volume, and Support/Resistance without look-ahead bias.
"""

from typing import List, Dict, Tuple, Optional
import math
import numpy as np
import pandas as pd


class TechnicalIndicators:
    @staticmethod
    def calculate_ema(series: List[float], period: int) -> List[Optional[float]]:
        """Calculates Exponential Moving Average."""
        if len(series) < period:
            return [None] * len(series)
        s = pd.Series(series)
        ema = s.ewm(span=period, adjust=False).mean()
        # Pine/standard: output None until period bars
        res: List[Optional[float]] = []
        for i, val in enumerate(ema):
            res.append(None if i < period - 1 or np.isnan(val) else float(val))
        return res

    @staticmethod
    def calculate_sma(series: List[float], period: int) -> List[Optional[float]]:
        """Calculates Simple Moving Average."""
        if len(series) < period:
            return [None] * len(series)
        s = pd.Series(series)
        sma = s.rolling(window=period).mean()
        return [None if np.isnan(v) else float(v) for v in sma]

    @staticmethod
    def calculate_rsi(closes: List[float], period: int = 14) -> List[Optional[float]]:
        """Calculates Wilder's RSI."""
        n = len(closes)
        if n <= period:
            return [None] * n

        deltas = np.diff(closes)
        gains = np.where(deltas > 0, deltas, 0.0)
        losses = np.where(deltas < 0, -deltas, 0.0)

        rsi = [None] * n
        avg_gain = float(np.mean(gains[:period]))
        avg_loss = float(np.mean(losses[:period]))

        if avg_loss == 0:
            rsi[period] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[period] = 100.0 - (100.0 / (1.0 + rs))

        for i in range(period + 1, n):
            delta_gain = gains[i - 1]
            delta_loss = losses[i - 1]
            avg_gain = (avg_gain * (period - 1) + delta_gain) / period
            avg_loss = (avg_loss * (period - 1) + delta_loss) / period

            if avg_loss == 0:
                rsi[i] = 100.0
            else:
                rs = avg_gain / avg_loss
                rsi[i] = 100.0 - (100.0 / (1.0 + rs))

        return rsi

    @staticmethod
    def calculate_macd(
        closes: List[float],
        fast: int = 12,
        slow: int = 26,
        signal_period: int = 9
    ) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
        """Calculates MACD line, Signal line, and Histogram."""
        n = len(closes)
        if n < slow:
            return [None] * n, [None] * n, [None] * n

        s = pd.Series(closes)
        ema_fast = s.ewm(span=fast, adjust=False).mean()
        ema_slow = s.ewm(span=slow, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
        hist = macd_line - signal_line

        m_res = [None if i < slow - 1 else float(v) for i, v in enumerate(macd_line)]
        s_res = [None if i < slow + signal_period - 2 else float(v) for i, v in enumerate(signal_line)]
        h_res = [None if i < slow + signal_period - 2 else float(v) for i, v in enumerate(hist)]
        return m_res, s_res, h_res

    @staticmethod
    def calculate_atr(
        highs: List[float],
        lows: List[float],
        closes: List[float],
        period: int = 14
    ) -> List[Optional[float]]:
        """Calculates Average True Range."""
        n = len(closes)
        if n < 2:
            return [None] * n

        tr = [highs[0] - lows[0]]
        for i in range(1, n):
            hl = highs[i] - lows[i]
            hc = abs(highs[i] - closes[i - 1])
            lc = abs(lows[i] - closes[i - 1])
            tr.append(max(hl, hc, lc))

        if n < period:
            return [None] * n

        atr = [None] * n
        atr[period - 1] = float(np.mean(tr[:period]))
        for i in range(period, n):
            atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period

        return atr

    @staticmethod
    def calculate_supertrend(
        highs: List[float],
        lows: List[float],
        closes: List[float],
        period: int = 10,
        multiplier: float = 3.0
    ) -> Tuple[List[Optional[float]], List[str]]:
        """Calculates Supertrend line and Direction ('BULLISH'/'BEARISH')."""
        atr = TechnicalIndicators.calculate_atr(highs, lows, closes, period)
        n = len(closes)
        st = [None] * n
        direction = ["NEUTRAL"] * n

        upper_band = [0.0] * n
        lower_band = [0.0] * n
        trend = True  # True = Bullish, False = Bearish

        for i in range(n):
            if atr[i] is None:
                continue

            hl2 = (highs[i] + lows[i]) / 2.0
            basic_upper = hl2 + (multiplier * atr[i])
            basic_lower = hl2 - (multiplier * atr[i])

            if i > 0 and upper_band[i - 1] > 0:
                upper_band[i] = basic_upper if basic_upper < upper_band[i - 1] or closes[i - 1] > upper_band[i - 1] else upper_band[i - 1]
                lower_band[i] = basic_lower if basic_lower > lower_band[i - 1] or closes[i - 1] < lower_band[i - 1] else lower_band[i - 1]
            else:
                upper_band[i] = basic_upper
                lower_band[i] = basic_lower

            if trend:
                if closes[i] < lower_band[i]:
                    trend = False
                    st[i] = upper_band[i]
                    direction[i] = "BEARISH"
                else:
                    st[i] = lower_band[i]
                    direction[i] = "BULLISH"
            else:
                if closes[i] > upper_band[i]:
                    trend = True
                    st[i] = lower_band[i]
                    direction[i] = "BULLISH"
                else:
                    st[i] = upper_band[i]
                    direction[i] = "BEARISH"

        return st, direction

    @staticmethod
    def calculate_bollinger_bands(
        closes: List[float],
        period: int = 20,
        std_dev: float = 2.0
    ) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
        """Calculates Bollinger Bands: Upper, Middle (SMA), Lower."""
        s = pd.Series(closes)
        middle = s.rolling(window=period).mean()
        rolling_std = s.rolling(window=period).std()
        upper = middle + (rolling_std * std_dev)
        lower = middle - (rolling_std * std_dev)

        u_res = [None if np.isnan(v) else float(v) for v in upper]
        m_res = [None if np.isnan(v) else float(v) for v in middle]
        l_res = [None if np.isnan(v) else float(v) for v in lower]
        return u_res, m_res, l_res

    @staticmethod
    def calculate_vwap(
        highs: List[float],
        lows: List[float],
        closes: List[float],
        volumes: List[int]
    ) -> List[float]:
        """Calculates intraday VWAP."""
        typical_prices = [(h + l + c) / 3.0 for h, l, c in zip(highs, lows, closes)]
        cumulative_vp = 0.0
        cumulative_vol = 0
        vwap: List[float] = []

        for tp, vol in zip(typical_prices, volumes):
            cumulative_vp += tp * vol
            cumulative_vol += vol
            if cumulative_vol > 0:
                vwap.append(cumulative_vp / cumulative_vol)
            else:
                vwap.append(tp)

        return vwap

    @staticmethod
    def calculate_relative_volume(volumes: List[int], period: int = 20) -> List[float]:
        """Calculates Relative Volume (RVOL) = current volume / SMA(volume, period)."""
        s = pd.Series(volumes, dtype=float)
        vol_sma = s.rolling(window=period).mean()
        rvol: List[float] = []
        for v, avg in zip(volumes, vol_sma):
            if np.isnan(avg) or avg <= 0:
                rvol.append(1.0)
            else:
                rvol.append(float(v / avg))
        return rvol

    @staticmethod
    def calculate_support_resistance(
        highs: List[float],
        lows: List[float],
        lookback: int = 20
    ) -> Tuple[float, float]:
        """Identifies recent swing support and resistance."""
        if not highs or not lows:
            return 0.0, 0.0
        recent_highs = highs[-lookback:] if len(highs) >= lookback else highs
        recent_lows = lows[-lookback:] if len(lows) >= lookback else lows
        return min(recent_lows), max(recent_highs)
