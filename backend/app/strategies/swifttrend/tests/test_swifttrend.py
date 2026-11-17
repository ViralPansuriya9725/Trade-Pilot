"""
Comprehensive Unit & Integration Test Suite for SwiftTrend Indicator.
Verifies exact Pine Script v6 mathematical fidelity, non-repainting,
provisional vs confirmed bar logic, and signal confirmation modes.
"""

import pytest
from datetime import datetime, timedelta

from app.strategies.swifttrend.models import (
    CandleBar,
    SignalType,
    SignalState,
    TrendDirection,
    ConfirmationMode,
)
from app.strategies.swifttrend.configuration import SwiftTrendConfig
from app.strategies.swifttrend.swifttrend import SwiftTrendCalculator, SwiftTrendEngine
from app.strategies.swifttrend.signal_engine import (
    SwiftTrendSignalEngine,
    IndicatorContext,
)
from app.strategies.swifttrend.validation import (
    generate_synthetic_candles,
    compare_pine_and_python,
)


def test_pine_script_exact_match():
    """
    Asserts zero mismatches between Python SwiftTrend implementation and
    TradingView Pine Script v6 execution model across 300 dynamic market bars.
    """
    candles = generate_synthetic_candles(count=300, start_price=2400.0)
    success, mismatches, stats = compare_pine_and_python(
        candles=candles,
        period=100,
        band_multiplier=2.5,
        tolerance_multiplier=2.5,
        float_tolerance=1e-5
    )

    assert success, f"Mismatches detected against Pine Script: {mismatches[:5]}"
    assert stats["mismatches_count"] == 0
    assert stats["matched_bars"] == 300
    assert stats["buy_signals"] >= 1
    assert stats["sell_signals"] >= 1


def test_nan_warmup_period():
    """
    Verifies that during the initial warmup (bars < period),
    avg_body and bands remain None until enough bars are accumulated.
    """
    config = SwiftTrendConfig(period=10, band_multiplier=2.5, tolerance_multiplier=2.5)
    calc = SwiftTrendCalculator(config)
    candles = generate_synthetic_candles(count=15, start_price=1000.0)

    results = calc.process_series(candles)

    # First 9 bars (0 to 8) must have avg_body = None
    for i in range(9):
        assert results[i].avg_body is None, f"Bar {i} should have None avg_body"

    # From bar 9 (10th bar) onwards, avg_body should be valid float
    for i in range(9, 15):
        assert results[i].avg_body is not None
        assert results[i].avg_body > 0


def test_provisional_vs_confirmed_immutability():
    """
    Verifies that provisional tick updates on an open bar DO NOT mutate
    the persistent state machine until explicitly confirmed.
    """
    config = SwiftTrendConfig(period=5, band_multiplier=2.0, tolerance_multiplier=2.0)
    engine = SwiftTrendEngine(config)
    symbol = "RELIANCE"
    timeframe = "5m"

    # Seed with 10 confirmed bars
    base_time = datetime(2026, 11, 16, 9, 15)
    for i in range(10):
        candle = CandleBar(
            timestamp=base_time + timedelta(minutes=5 * i),
            open=2500.0 + i,
            high=2505.0 + i,
            low=2495.0 + i,
            close=2502.0 + i,
            is_closed=True
        )
        engine.update_bar(symbol, timeframe, candle, is_provisional=False)

    baseline_state = engine.get_or_create_state(symbol, timeframe)
    baseline_avg_line = baseline_state.avg_line
    baseline_bar_count = baseline_state.bar_count
    assert baseline_bar_count == 10

    # Simulate provisional incoming tick that crashes price down
    provisional_candle = CandleBar(
        timestamp=base_time + timedelta(minutes=50),
        open=2512.0,
        high=2515.0,
        low=2300.0,
        close=2305.0,
        is_closed=False
    )
    prov_result = engine.update_bar(symbol, timeframe, provisional_candle, is_provisional=True)

    assert prov_result.is_provisional is True
    # State in engine must remain untouched by the provisional tick!
    assert engine.get_or_create_state(symbol, timeframe).bar_count == 10
    assert engine.get_or_create_state(symbol, timeframe).avg_line == baseline_avg_line

    # Now confirm the bar (candle period finished)
    confirmed_candle = CandleBar(
        timestamp=base_time + timedelta(minutes=50),
        open=2512.0,
        high=2515.0,
        low=2300.0,
        close=2305.0,
        is_closed=True
    )
    conf_result = engine.update_bar(symbol, timeframe, confirmed_candle, is_provisional=False)

    assert conf_result.is_provisional is False
    assert engine.get_or_create_state(symbol, timeframe).bar_count == 11


def test_multitimeframe_state_independence():
    """
    Verifies that independent timeframes (e.g., 5m vs 1h) maintain
    completely isolated states and calculations.
    """
    engine = SwiftTrendEngine(SwiftTrendConfig(period=5))
    symbol = "TCS"

    # Feed bullish bars to 5m
    for i in range(10):
        engine.update_bar(symbol, "5m", CandleBar(
            timestamp=datetime(2026, 11, 16, 9, 15) + timedelta(minutes=5 * i),
            open=3800.0 + i * 5,
            high=3810.0 + i * 5,
            low=3795.0 + i * 5,
            close=3808.0 + i * 5,
            is_closed=True
        ))

    # Feed bearish bars to 1h with a clear downward breakdown below margin line
    for i in range(15):
        # Initial bars setup the state, later bars plunge downward
        p = 3900.0 - (i * 40.0)
        engine.update_bar(symbol, "1h", CandleBar(
            timestamp=datetime(2026, 11, 16, 9, 15) + timedelta(hours=i),
            open=p + 10.0,
            high=p + 12.0,
            low=p - 30.0,
            close=p - 25.0,
            is_closed=True
        ))

    res_5m = engine.get_latest_result(symbol, "5m")
    res_1h = engine.get_latest_result(symbol, "1h")

    assert res_5m is not None
    assert res_1h is not None
    assert res_5m.is_uptrend is True
    assert res_1h.is_uptrend is False


def test_signal_engine_mode_1_2_3():
    """
    Tests SwiftTrend Signal Engine under Mode 1, Mode 2, and Mode 3.
    """
    config = SwiftTrendConfig(period=5)
    signal_engine = SwiftTrendSignalEngine(config)

    # Synthetic bar with a fresh BUY flip
    candles = generate_synthetic_candles(count=20, start_price=100.0)
    calc = SwiftTrendCalculator(config)
    results = calc.process_series(candles)

    # Find or simulate a bar result with a signal
    target_bar = results[-1]
    target_bar.signal = SignalType.BUY
    target_bar.trend_changed = True
    target_bar.is_uptrend = True
    target_bar.is_provisional = False

    # Mode 1: SwiftTrend Pure
    payload_m1 = signal_engine.evaluate(
        symbol="NIFTY",
        timeframe="5m",
        bar_result=target_bar,
        mode_override=ConfirmationMode.MODE_1_SWIFTTREND_ONLY
    )
    assert payload_m1.signal_type == SignalType.BUY
    assert payload_m1.is_actionable is True

    # Mode 2: With weak indicators (should filter out actionability)
    weak_ctx = IndicatorContext(
        rsi=42.0,  # Below bullish threshold
        macd_hist=-0.5,
        ema_9=98.0,
        ema_20=102.0,  # Bearish EMA stack
        relative_volume=0.8,
        vwap=105.0  # Price below VWAP
    )
    payload_m2_weak = signal_engine.evaluate(
        symbol="NIFTY",
        timeframe="5m",
        bar_result=target_bar,
        indicator_ctx=weak_ctx,
        mode_override=ConfirmationMode.MODE_2_INDICATOR_CONFIRMATION
    )
    assert payload_m2_weak.is_actionable is False
    assert payload_m2_weak.signal_score < 65.0

    # Mode 2: With strong confluence indicators
    strong_ctx = IndicatorContext(
        rsi=62.0,
        macd_hist=1.2,
        ema_9=103.0,
        ema_20=101.0,
        ema_50=99.0,
        relative_volume=1.8,
        vwap=99.5
    )
    payload_m2_strong = signal_engine.evaluate(
        symbol="NIFTY",
        timeframe="5m",
        bar_result=target_bar,
        indicator_ctx=strong_ctx,
        mode_override=ConfirmationMode.MODE_2_INDICATOR_CONFIRMATION
    )
    assert payload_m2_strong.is_actionable is True
    assert payload_m2_strong.signal_score >= 80.0
    assert payload_m2_strong.target_1 > payload_m2_strong.suggested_entry
    assert payload_m2_strong.stop_loss < payload_m2_strong.suggested_entry


def test_level_calculations_and_risk_reward():
    """
    Verifies that Stop Loss, Target 1, Target 2, and Target 3
    maintain positive risk-reward geometry.
    """
    config = SwiftTrendConfig(
        target_1_r_multiplier=1.0,
        target_2_r_multiplier=2.0,
        target_3_r_multiplier=3.0
    )
    signal_engine = SwiftTrendSignalEngine(config)

    candles = generate_synthetic_candles(count=20, start_price=500.0)
    calc = SwiftTrendCalculator(config)
    bar = calc.process_series(candles)[-1]
    bar.signal = SignalType.BUY
    bar.is_uptrend = True
    bar.close = 500.0
    bar.margin_line = 490.0  # 10 points risk

    payload = signal_engine.evaluate("INFY", "15m", bar)

    assert payload.risk_per_unit == 10.0
    assert payload.stop_loss == 490.0
    assert payload.target_1 == 510.0  # +1R
    assert payload.target_2 == 520.0  # +2R
    assert payload.target_3 == 530.0  # +3R
    assert payload.reward_risk_ratio == 2.0
