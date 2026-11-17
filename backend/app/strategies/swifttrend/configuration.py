"""
SwiftTrend Strategy Configuration.
License: Mozilla Public License 2.0 (MPL 2.0)
Original Pine Script Indicator: © J_K_
"""

from pydantic import BaseModel, Field
from typing import List
from .models import ConfirmationMode


class SwiftTrendConfig(BaseModel):
    # Core Pine Script v6 indicator parameters
    period: int = Field(default=100, ge=1, description="SMA period for candle body average")
    band_multiplier: float = Field(default=2.5, gt=0, description="Multiplier for basic upper/lower bands")
    tolerance_multiplier: float = Field(default=2.5, gt=0, description="Multiplier for tolerance margin")

    # Strategy & confirmation settings
    mode: ConfirmationMode = Field(
        default=ConfirmationMode.MODE_2_INDICATOR_CONFIRMATION,
        description="Signal generation mode: SwiftTrend Only, With Indicators, or Multi-Timeframe"
    )

    # Indicator confirmation thresholds
    rsi_bullish_min: float = Field(default=50.0, description="Minimum RSI for bullish confirmation")
    rsi_bearish_max: float = Field(default=50.0, description="Maximum RSI for bearish confirmation")
    min_relative_volume: float = Field(default=1.1, description="Minimum Relative Volume (RVOL) multiplier")
    min_adx: float = Field(default=20.0, description="Minimum ADX to confirm trending market")
    require_vwap_alignment: bool = Field(default=True, description="Require price > VWAP for BUY and < VWAP for SELL")
    require_ema_alignment: bool = Field(default=True, description="Require EMA 9 > EMA 20 for BUY")

    # Multi-Timeframe confirmation rules
    required_timeframes: List[str] = Field(
        default=["5m", "15m", "1h"],
        description="Timeframes required for multi-timeframe consensus"
    )
    min_mtf_bullish_count: int = Field(default=4, ge=1, description="Minimum bullish timeframes for MTF BUY")
    min_mtf_bearish_count: int = Field(default=4, ge=1, description="Minimum bearish timeframes for MTF SELL")

    # Risk parameters for level calculations
    atr_period: int = Field(default=14, description="ATR period for stop loss calculations")
    atr_sl_multiplier: float = Field(default=1.5, description="ATR multiplier for stop loss distance")
    target_1_r_multiplier: float = Field(default=1.0, description="Target 1 R-multiple")
    target_2_r_multiplier: float = Field(default=2.0, description="Target 2 R-multiple")
    target_3_r_multiplier: float = Field(default=3.0, description="Target 3 R-multiple")
