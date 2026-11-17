"""
Pydantic Schemas for Market Data, SwiftTrend, Options, and System Status.
"""

from typing import List, Optional, Dict, Any
from datetime import datetime, date
from pydantic import BaseModel, Field


class QuoteSchema(BaseModel):
    symbol: str
    exchange: str = "NSE"
    ltp: float
    open: float
    high: float
    low: float
    close: float
    volume: int
    vwap: float
    change_pct: float
    bid: Optional[float] = None
    ask: Optional[float] = None
    timestamp: datetime
    data_source: str = "UPSTOX"  # "UPSTOX" or "DEMO"
    is_demo: bool = False
    freshness: str = "LIVE"  # "LIVE", "STALE", "DELAYED"


class MarketStatusSchema(BaseModel):
    exchange: str = "NSE"
    status: str  # "PRE_MARKET", "OPEN", "CLOSED", "HOLIDAY"
    current_time_ist: str
    session_date: str
    is_trading_holiday: bool
    data_provider: str
    provider_connected: bool
    is_demo_mode: bool
    active_subscriptions_count: int


class InstrumentSchema(BaseModel):
    id: str
    symbol: str
    name: str
    exchange: str
    segment: str
    lot_size: int
    tick_size: float
    is_fno_eligible: bool


class SwiftTrendScannerItem(BaseModel):
    symbol: str
    exchange: str
    ltp: float
    change_pct: float
    volume: int
    relative_volume: float
    swifttrend_direction: str  # "BULLISH" / "BEARISH"
    swifttrend_avg_line: Optional[float]
    swifttrend_tolerance: Optional[float]
    swifttrend_margin_line: Optional[float]
    latest_signal: str  # "BUY", "SELL", "HOLD"
    signal_timestamp: Optional[datetime]
    signal_timeframe: str
    candle_status: str  # "CONFIRMED" / "PROVISIONAL"
    signal_score: float
    is_actionable: bool
    mtf_bullish_count: int
    mtf_bearish_count: int
    rsi: Optional[float]
    macd_hist: Optional[float]
    vwap: Optional[float]
    suggested_entry: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float
    reward_risk_ratio: float


class MTFMatrixRow(BaseModel):
    symbol: str
    exchange: str
    ltp: float
    change_pct: float
    timeframes: Dict[str, str]  # e.g., {"1m": "BUY", "3m": "BUY", "5m": "HOLD", ...}
    bullish_count: int
    bearish_count: int
    consensus: str  # "STRONG_BULLISH", "MODERATE_BULLISH", "NEUTRAL", "BEARISH"
    latest_flip_timeframe: Optional[str] = None


class OptionStrikeData(BaseModel):
    strike_price: float
    ce_ltp: float
    ce_change_pct: float
    ce_volume: int
    ce_oi: int
    ce_oi_change: int
    ce_iv: float
    ce_delta: float
    ce_gamma: float
    ce_theta: float
    ce_vega: float
    ce_intrinsic: float
    ce_time_value: float

    pe_ltp: float
    pe_change_pct: float
    pe_volume: int
    pe_oi: int
    pe_oi_change: int
    pe_iv: float
    pe_delta: float
    pe_gamma: float
    pe_theta: float
    pe_vega: float
    pe_intrinsic: float
    pe_time_value: float


class OptionChainResponse(BaseModel):
    underlying_symbol: str
    underlying_price: float
    expiry_date: str
    available_expiries: List[str]
    atm_strike: float
    pcr_oi: float
    pcr_volume: float
    max_pain: float
    strikes: List[OptionStrikeData]
    data_source: str
    is_demo: bool


class CandleResponse(BaseModel):
    time: int  # Unix timestamp in seconds for TradingView Lightweight Charts
    open: float
    high: float
    low: float
    close: float
    volume: int
    avg_line: Optional[float] = None
    margin_line: Optional[float] = None
    is_uptrend: Optional[bool] = None
    signal: Optional[str] = None
