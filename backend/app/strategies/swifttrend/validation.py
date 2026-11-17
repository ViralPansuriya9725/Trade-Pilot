"""
TradingView Pine Script v6 Compatibility & Validation Engine for SwiftTrend.
Generates reference datasets, runs Pine Script v6 execution model simulation,
and asserts mathematical equivalence down to floating-point tolerances.
"""

from typing import List, Dict, Any, Tuple
from datetime import datetime, timedelta
import math

from .models import CandleBar, SwiftTrendBarResult, SignalType
from .swifttrend import SwiftTrendCalculator, SwiftTrendConfig


def generate_synthetic_candles(
    count: int = 250,
    start_price: float = 2500.0,
    seed_pattern: str = "regime_shift"
) -> List[CandleBar]:
    """
    Generates synthetic deterministic OHLC bars with known market regimes:
    Uptrend -> Consolidating Top -> Downward Crash -> Base Building -> Breakout.
    """
    candles: List[CandleBar] = []
    base_time = datetime(2026, 11, 16, 9, 15)
    current_price = start_price

    for i in range(count):
        # Deterministic wave pattern simulating market dynamics
        if i < 70:
            # Steady bullish expansion
            drift = 2.5 + math.sin(i / 5.0) * 1.5
            volatility = 4.0
        elif i < 110:
            # High-volatility sideways distribution
            drift = math.sin(i / 3.0) * 3.0
            volatility = 8.0
        elif i < 160:
            # Sharp bearish selloff
            drift = -4.0 + math.cos(i / 4.0) * 2.0
            volatility = 7.0
        elif i < 200:
            # Quiet bottom base
            drift = 0.5 + math.sin(i / 8.0) * 1.0
            volatility = 2.5
        else:
            # Strong second markup phase
            drift = 3.5 + math.sin(i / 6.0) * 2.0
            volatility = 5.0

        bar_open = current_price
        delta = drift
        bar_close = bar_open + delta
        bar_high = max(bar_open, bar_close) + abs(volatility * 0.7)
        bar_low = min(bar_open, bar_close) - abs(volatility * 0.7)
        current_price = bar_close

        candles.append(CandleBar(
            timestamp=base_time + timedelta(minutes=5 * i),
            open=round(bar_open, 4),
            high=round(bar_high, 4),
            low=round(bar_low, 4),
            close=round(bar_close, 4),
            volume=int(10000 + abs(delta) * 5000),
            is_closed=True
        ))

    return candles


def run_pine_reference_model(
    candles: List[CandleBar],
    period: int = 100,
    band_multiplier: float = 2.5,
    tolerance_multiplier: float = 2.5
) -> List[Dict[str, Any]]:
    """
    Exact emulation of TradingView Pine Script v6 runtime bar execution:
    // Inputs
    period = 100, bandMultiplier = 2.5, toleranceMultiplier = 2.5
    body = math.abs(open - close)
    avgBody = ta.sma(body, period)
    bodyMid = (open + close) / 2
    basicUpper = bodyMid[1] + bandMultiplier * avgBody[1]
    basicLower = bodyMid[1] - bandMultiplier * avgBody[1]
    tolerance = toleranceMultiplier * avgBody
    var bool isUptrend = true
    var float avgLine = na
    if na(avgLine)
        avgLine := basicLower
        isUptrend := true
    else
        if isUptrend
            avgLine := math.max(basicLower, avgLine[1])
        else
            avgLine := math.min(basicUpper, avgLine[1])
    marginLineBase = isUptrend ? avgLine - tolerance : avgLine + tolerance
    trendChanged = false
    if isUptrend and close < marginLineBase
        isUptrend := false
        trendChanged := true
    else if not isUptrend and close > marginLineBase
        isUptrend := true
        trendChanged := true
    marginLine = isUptrend ? avgLine - tolerance : avgLine + tolerance
    buySignal = trendChanged and isUptrend
    sellSignal = trendChanged and not isUptrend
    """
    pine_results: List[Dict[str, Any]] = []

    # Historical series arrays (0-indexed where len-1 is current, len-2 is [1])
    hist_body: List[float] = []
    hist_avg_body: List[Any] = []
    hist_body_mid: List[float] = []
    hist_avg_line: List[Any] = []
    hist_is_uptrend: List[bool] = []

    is_uptrend_var = True
    avg_line_var = None

    for i, bar in enumerate(candles):
        body = abs(bar.open - bar.close)
        body_mid = (bar.open + bar.close) / 2.0
        hist_body.append(body)
        hist_body_mid.append(body_mid)

        # ta.sma(body, period) returns na if i < period - 1
        if len(hist_body) < period:
            avg_body = None
        else:
            avg_body = sum(hist_body[-period:]) / float(period)
        hist_avg_body.append(avg_body)

        # Basic upper / lower use [1]
        if i == 0:
            basic_upper = None
            basic_lower = None
        else:
            prev_mid = hist_body_mid[i - 1]
            prev_avg = hist_avg_body[i - 1]
            if prev_avg is None:
                basic_upper = None
                basic_lower = None
            else:
                basic_upper = prev_mid + band_multiplier * prev_avg
                basic_lower = prev_mid - band_multiplier * prev_avg

        tolerance = (tolerance_multiplier * avg_body) if avg_body is not None else None

        # Average line state calculation
        if avg_line_var is None:
            if basic_lower is not None:
                avg_line_var = basic_lower
                is_uptrend_var = True
            else:
                avg_line_var = None
                is_uptrend_var = True
        else:
            prev_avg_l = hist_avg_line[i - 1]
            if is_uptrend_var:
                avg_line_var = max(basic_lower, prev_avg_l) if basic_lower is not None else prev_avg_l
            else:
                avg_line_var = min(basic_upper, prev_avg_l) if basic_upper is not None else prev_avg_l

        # Margin line base
        if avg_line_var is not None and tolerance is not None:
            margin_line_base = (avg_line_var - tolerance) if is_uptrend_var else (avg_line_var + tolerance)
        else:
            margin_line_base = None

        # Trend transition
        trend_changed = False
        if avg_line_var is not None and margin_line_base is not None:
            if is_uptrend_var and bar.close < margin_line_base:
                is_uptrend_var = False
                trend_changed = True
            elif (not is_uptrend_var) and bar.close > margin_line_base:
                is_uptrend_var = True
                trend_changed = True

        # Margin line
        if avg_line_var is not None and tolerance is not None:
            margin_line = (avg_line_var - tolerance) if is_uptrend_var else (avg_line_var + tolerance)
        else:
            margin_line = None

        buy_signal = trend_changed and is_uptrend_var
        sell_signal = trend_changed and (not is_uptrend_var)

        hist_avg_line.append(avg_line_var)
        hist_is_uptrend.append(is_uptrend_var)

        pine_results.append({
            "index": i,
            "timestamp": bar.timestamp,
            "body": body,
            "avg_body": avg_body,
            "body_mid": body_mid,
            "basic_upper": basic_upper,
            "basic_lower": basic_lower,
            "tolerance": tolerance,
            "avg_line": avg_line_var,
            "margin_line_base": margin_line_base,
            "margin_line": margin_line,
            "is_uptrend": is_uptrend_var,
            "trend_changed": trend_changed,
            "buy_signal": buy_signal,
            "sell_signal": sell_signal,
        })

    return pine_results


def compare_pine_and_python(
    candles: List[CandleBar],
    period: int = 100,
    band_multiplier: float = 2.5,
    tolerance_multiplier: float = 2.5,
    float_tolerance: float = 1e-5
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """
    Executes Python implementation and reference Pine Script simulation on identical candles,
    comparing all 10 analytical outputs on each bar.
    """
    config = SwiftTrendConfig(
        period=period,
        band_multiplier=band_multiplier,
        tolerance_multiplier=tolerance_multiplier
    )
    calc = SwiftTrendCalculator(config)
    py_results = calc.process_series(candles)
    pine_results = run_pine_reference_model(candles, period, band_multiplier, tolerance_multiplier)

    mismatches: List[str] = []
    tested_bars = len(candles)
    matched_bars = 0
    buy_signals_count = 0
    sell_signals_count = 0

    for i in range(tested_bars):
        py = py_results[i]
        p = pine_results[i]

        # Check body and mid
        if abs(py.body - p["body"]) > float_tolerance:
            mismatches.append(f"Bar {i}: body mismatch Py={py.body} vs Pine={p['body']}")

        if abs(py.body_mid - p["body_mid"]) > float_tolerance:
            mismatches.append(f"Bar {i}: body_mid mismatch Py={py.body_mid} vs Pine={p['body_mid']}")

        # Check avg_body
        if py.avg_body is None and p["avg_body"] is not None:
            mismatches.append(f"Bar {i}: avg_body None in Py but {p['avg_body']} in Pine")
        elif py.avg_body is not None and p["avg_body"] is None:
            mismatches.append(f"Bar {i}: avg_body {py.avg_body} in Py but None in Pine")
        elif py.avg_body is not None and p["avg_body"] is not None:
            if abs(py.avg_body - p["avg_body"]) > float_tolerance:
                mismatches.append(f"Bar {i}: avg_body mismatch Py={py.avg_body} vs Pine={p['avg_body']}")

        # Check avg_line
        if py.avg_line is None and p["avg_line"] is not None:
            mismatches.append(f"Bar {i}: avg_line None in Py but {p['avg_line']} in Pine")
        elif py.avg_line is not None and p["avg_line"] is None:
            mismatches.append(f"Bar {i}: avg_line {py.avg_line} in Py but None in Pine")
        elif py.avg_line is not None and p["avg_line"] is not None:
            if abs(py.avg_line - p["avg_line"]) > float_tolerance:
                mismatches.append(f"Bar {i}: avg_line mismatch Py={py.avg_line} vs Pine={p['avg_line']}")

        # Check margin_line
        if py.margin_line is None and p["margin_line"] is not None:
            mismatches.append(f"Bar {i}: margin_line None in Py but {p['margin_line']} in Pine")
        elif py.margin_line is not None and p["margin_line"] is None:
            mismatches.append(f"Bar {i}: margin_line {py.margin_line} in Py but None in Pine")
        elif py.margin_line is not None and p["margin_line"] is not None:
            if abs(py.margin_line - p["margin_line"]) > float_tolerance:
                mismatches.append(f"Bar {i}: margin_line mismatch Py={py.margin_line} vs Pine={p['margin_line']}")

        # Check trend state and trend changed
        if py.is_uptrend != p["is_uptrend"]:
            mismatches.append(f"Bar {i}: is_uptrend mismatch Py={py.is_uptrend} vs Pine={p['is_uptrend']}")

        if py.trend_changed != p["trend_changed"]:
            mismatches.append(f"Bar {i}: trend_changed mismatch Py={py.trend_changed} vs Pine={p['trend_changed']}")

        # Check canonical signals
        py_buy = py.signal == SignalType.BUY
        py_sell = py.signal == SignalType.SELL

        if py_buy != p["buy_signal"]:
            mismatches.append(f"Bar {i}: BUY signal mismatch Py={py_buy} vs Pine={p['buy_signal']}")
        if py_sell != p["sell_signal"]:
            mismatches.append(f"Bar {i}: SELL signal mismatch Py={py_sell} vs Pine={p['sell_signal']}")

        if py_buy:
            buy_signals_count += 1
        if py_sell:
            sell_signals_count += 1

        if not mismatches:
            matched_bars += 1

    success = len(mismatches) == 0
    stats = {
        "total_bars": tested_bars,
        "matched_bars": matched_bars,
        "buy_signals": buy_signals_count,
        "sell_signals": sell_signals_count,
        "mismatches_count": len(mismatches),
    }

    return success, mismatches, stats
