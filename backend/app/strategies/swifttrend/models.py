"""
SwiftTrend Data Models & State Containers.
License: Mozilla Public License 2.0 (MPL 2.0)
Original Pine Script Indicator: © J_K_
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any


class TrendDirection(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"


class SignalType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class SignalState(str, Enum):
    PROVISIONAL = "PROVISIONAL"
    CONFIRMED = "CONFIRMED"


class ConfirmationMode(str, Enum):
    MODE_1_SWIFTTREND_ONLY = "SWIFTTREND_ONLY"
    MODE_2_INDICATOR_CONFIRMATION = "INDICATOR_CONFIRMATION"
    MODE_3_MULTI_TIMEFRAME = "MULTI_TIMEFRAME"


@dataclass
class CandleBar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    open_interest: int = 0
    is_closed: bool = True


@dataclass
class SwiftTrendBarResult:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    body: float
    avg_body: Optional[float]
    body_mid: float
    basic_upper: Optional[float]
    basic_lower: Optional[float]
    tolerance: Optional[float]
    avg_line: Optional[float]
    margin_line_base: Optional[float]
    margin_line: Optional[float]
    is_uptrend: bool
    trend_changed: bool
    signal: SignalType
    is_provisional: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat() if isinstance(self.timestamp, datetime) else str(self.timestamp),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "body": self.body,
            "avg_body": self.avg_body,
            "body_mid": self.body_mid,
            "basic_upper": self.basic_upper,
            "basic_lower": self.basic_lower,
            "tolerance": self.tolerance,
            "avg_line": self.avg_line,
            "margin_line_base": self.margin_line_base,
            "margin_line": self.margin_line,
            "is_uptrend": self.is_uptrend,
            "direction": TrendDirection.BULLISH.value if self.is_uptrend else TrendDirection.BEARISH.value,
            "trend_changed": self.trend_changed,
            "signal": self.signal.value,
            "is_provisional": self.is_provisional,
        }


@dataclass
class SwiftTrendState:
    is_uptrend: bool = True
    avg_line: Optional[float] = None
    prev_body_mid: Optional[float] = None
    prev_avg_body: Optional[float] = None
    body_history: List[float] = field(default_factory=list)
    bar_count: int = 0
    last_confirmed_signal: SignalType = SignalType.HOLD
    last_signal_timestamp: Optional[datetime] = None
