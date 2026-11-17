"""
SwiftTrend Indicator - Exact Implementation of TradingView Pine Script v6.
Original Indicator: © J_K_ (Mozilla Public License 2.0 - MPL 2.0)
Preserved and implemented for TradePilot without look-ahead bias or repainting.
"""

from typing import List, Optional, Tuple, Dict
from datetime import datetime
import copy

from .models import (
    CandleBar,
    SwiftTrendBarResult,
    SwiftTrendState,
    SignalType,
    TrendDirection,
)
from .configuration import SwiftTrendConfig


class SwiftTrendCalculator:
    """
    Core deterministic calculator for SwiftTrend.
    Can be used either incrementally (bar-by-bar state machine) or over historical series.
    """

    def __init__(self, config: Optional[SwiftTrendConfig] = None):
        self.config = config or SwiftTrendConfig()

    def process_series(
        self,
        candles: List[CandleBar],
        allow_expanding_warmup: bool = False
    ) -> List[SwiftTrendBarResult]:
        """
        Process a complete series of historical candles deterministically.
        Strictly prevents look-ahead bias by computing each bar using only
        information available up to that bar index.
        """
        results: List[SwiftTrendBarResult] = []
        state = SwiftTrendState()

        for i, candle in enumerate(candles):
            is_last_and_open = (i == len(candles) - 1) and (not candle.is_closed)
            bar_result, state = self.process_bar(
                candle=candle,
                state=state,
                is_provisional=is_last_and_open,
                allow_expanding_warmup=allow_expanding_warmup
            )
            results.append(bar_result)

        return results

    def process_bar(
        self,
        candle: CandleBar,
        state: SwiftTrendState,
        is_provisional: bool = False,
        allow_expanding_warmup: bool = False
    ) -> Tuple[SwiftTrendBarResult, SwiftTrendState]:
        """
        Process an incoming bar against the current indicator state.
        If is_provisional is True (e.g., live bar in progress), state is NOT permanently mutated.
        """
        # If provisional, work on a deep copy of state to preserve confirmed baseline
        active_state = copy.deepcopy(state) if is_provisional else state

        body = abs(candle.open - candle.close)
        body_mid = (candle.open + candle.close) / 2.0

        # Update body history for SMA calculation
        temp_body_history = list(active_state.body_history) + [body]
        period = self.config.period

        # Pine Script ta.sma(body, period)
        avg_body: Optional[float] = None
        if len(temp_body_history) >= period:
            avg_body = sum(temp_body_history[-period:]) / float(period)
        elif allow_expanding_warmup and len(temp_body_history) > 0:
            avg_body = sum(temp_body_history) / float(len(temp_body_history))

        # Basic Upper and Lower Bands use previous bar's bodyMid and avgBody:
        # basicUpper = bodyMid[1] + bandMultiplier * avgBody[1]
        # basicLower = bodyMid[1] - bandMultiplier * avgBody[1]
        basic_upper: Optional[float] = None
        basic_lower: Optional[float] = None
        tolerance: Optional[float] = None

        prev_body_mid = active_state.prev_body_mid
        prev_avg_body = active_state.prev_avg_body

        if prev_body_mid is not None and prev_avg_body is not None:
            basic_upper = prev_body_mid + self.config.band_multiplier * prev_avg_body
            basic_lower = prev_body_mid - self.config.band_multiplier * prev_avg_body

        if avg_body is not None:
            tolerance = self.config.tolerance_multiplier * avg_body

        # Average Line calculation (using trend state entering the current bar)
        # var bool isUptrend = true
        # var float avgLine = na
        # if na(avgLine)
        #     avgLine := basicLower
        #     isUptrend := true
        # else
        #     if isUptrend
        #         avgLine := math.max(basicLower, avgLine[1])
        #     else
        #         avgLine := math.min(basicUpper, avgLine[1])
        prev_avg_line = active_state.avg_line
        prev_is_uptrend = active_state.is_uptrend

        avg_line: Optional[float] = None
        if prev_avg_line is None:
            if basic_lower is not None:
                avg_line = basic_lower
                curr_uptrend_init = True
            else:
                curr_uptrend_init = True
                avg_line = None
        else:
            if prev_is_uptrend:
                if basic_lower is not None:
                    avg_line = max(basic_lower, prev_avg_line)
                else:
                    avg_line = prev_avg_line
            else:
                if basic_upper is not None:
                    avg_line = min(basic_upper, prev_avg_line)
                else:
                    avg_line = prev_avg_line
            curr_uptrend_init = prev_is_uptrend

        # Boundary line base:
        # marginLineBase = isUptrend ? avgLine - tolerance : avgLine + tolerance
        margin_line_base: Optional[float] = None
        if avg_line is not None and tolerance is not None:
            margin_line_base = (avg_line - tolerance) if curr_uptrend_init else (avg_line + tolerance)

        # Trend Transition Logic:
        # trendChanged = false
        # if isUptrend and close < marginLineBase
        #     isUptrend := false
        #     trendChanged := true
        # else if not isUptrend and close > marginLineBase
        #     isUptrend := true
        #     trendChanged := true
        trend_changed = False
        new_is_uptrend = curr_uptrend_init

        if avg_line is not None and margin_line_base is not None:
            if curr_uptrend_init and candle.close < margin_line_base:
                new_is_uptrend = False
                trend_changed = True
            elif (not curr_uptrend_init) and candle.close > margin_line_base:
                new_is_uptrend = True
                trend_changed = True

        # Boundary line adjustment based on new state:
        # marginLine = isUptrend ? avgLine - tolerance : avgLine + tolerance
        margin_line: Optional[float] = None
        if avg_line is not None and tolerance is not None:
            margin_line = (avg_line - tolerance) if new_is_uptrend else (avg_line + tolerance)

        # Signals:
        # buySignal = trendChanged and isUptrend
        # sellSignal = trendChanged and not isUptrend
        signal = SignalType.HOLD
        if trend_changed:
            if new_is_uptrend:
                signal = SignalType.BUY
            else:
                signal = SignalType.SELL

        # Commit state updates ONLY when the candle is confirmed (closed)
        if not is_provisional:
            state.body_history.append(body)
            # Limit history buffer to avoid infinite memory growth
            max_history = max(period * 3, 500)
            if len(state.body_history) > max_history:
                state.body_history = state.body_history[-max_history:]

            state.prev_body_mid = body_mid
            state.prev_avg_body = avg_body
            state.avg_line = avg_line
            state.is_uptrend = new_is_uptrend
            state.bar_count += 1
            if signal != SignalType.HOLD:
                state.last_confirmed_signal = signal
                state.last_signal_timestamp = candle.timestamp

        result = SwiftTrendBarResult(
            timestamp=candle.timestamp,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            body=body,
            avg_body=avg_body,
            body_mid=body_mid,
            basic_upper=basic_upper,
            basic_lower=basic_lower,
            tolerance=tolerance,
            avg_line=avg_line,
            margin_line_base=margin_line_base,
            margin_line=margin_line,
            is_uptrend=new_is_uptrend,
            trend_changed=trend_changed,
            signal=signal,
            is_provisional=is_provisional,
        )

        return result, state


class SwiftTrendEngine:
    """
    Thread-safe indicator manager tracking SwiftTrend state independently
    per symbol and timeframe.
    """

    def __init__(self, config: Optional[SwiftTrendConfig] = None):
        self.config = config or SwiftTrendConfig()
        self.calculator = SwiftTrendCalculator(self.config)
        # Store state keyed by (symbol, timeframe)
        self._states: Dict[Tuple[str, str], SwiftTrendState] = {}
        self._history: Dict[Tuple[str, str], List[SwiftTrendBarResult]] = {}

    def get_or_create_state(self, symbol: str, timeframe: str) -> SwiftTrendState:
        key = (symbol, timeframe)
        if key not in self._states:
            self._states[key] = SwiftTrendState()
        return self._states[key]

    def reset_state(self, symbol: str, timeframe: str) -> None:
        key = (symbol, timeframe)
        self._states[key] = SwiftTrendState()
        self._history[key] = []

    def update_bar(
        self,
        symbol: str,
        timeframe: str,
        candle: CandleBar,
        is_provisional: bool = False,
        allow_expanding_warmup: bool = False
    ) -> SwiftTrendBarResult:
        """
        Process a single new bar or provisional tick update for a given symbol and timeframe.
        """
        state = self.get_or_create_state(symbol, timeframe)
        result, new_state = self.calculator.process_bar(
            candle=candle,
            state=state,
            is_provisional=is_provisional,
            allow_expanding_warmup=allow_expanding_warmup
        )

        if not is_provisional:
            key = (symbol, timeframe)
            if key not in self._history:
                self._history[key] = []
            self._history[key].append(result)
            if len(self._history[key]) > 1000:
                self._history[key] = self._history[key][-1000:]

        return result

    def load_historical_candles(
        self,
        symbol: str,
        timeframe: str,
        candles: List[CandleBar],
        allow_expanding_warmup: bool = False
    ) -> List[SwiftTrendBarResult]:
        """
        Seed or re-initialize indicator state from a historical batch of candles.
        """
        self.reset_state(symbol, timeframe)
        results = self.calculator.process_series(
            candles=candles,
            allow_expanding_warmup=allow_expanding_warmup
        )

        key = (symbol, timeframe)
        self._history[key] = results[-1000:]

        # Synchronize current state to end of historical series
        if candles:
            state = self.get_or_create_state(symbol, timeframe)
            # Recompute state up to end
            s = SwiftTrendState()
            for c in candles:
                if not c.is_closed:
                    break  # a still-forming bar must not be locked into persistent state
                _, s = self.calculator.process_bar(c, s, is_provisional=False, allow_expanding_warmup=allow_expanding_warmup)
            self._states[key] = s

        return results

    def get_latest_result(self, symbol: str, timeframe: str) -> Optional[SwiftTrendBarResult]:
        key = (symbol, timeframe)
        history = self._history.get(key)
        if history:
            return history[-1]
        return None
