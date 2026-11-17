"""
SwiftTrend Signal Engine & Confirmation Orchestrator.
Supports Mode 1 (SwiftTrend Only), Mode 2 (With Indicators), and Mode 3 (Multi-Timeframe).
"""

from typing import Dict, List, Optional, Any
from datetime import datetime
from pydantic import BaseModel, Field

from .models import (
    SignalType,
    SignalState,
    TrendDirection,
    ConfirmationMode,
    SwiftTrendBarResult,
)
from .configuration import SwiftTrendConfig


class IndicatorContext(BaseModel):
    """Snapshot of technical indicators on the current bar for confirmation."""
    rsi: Optional[float] = None
    macd_line: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_hist: Optional[float] = None
    ema_9: Optional[float] = None
    ema_20: Optional[float] = None
    ema_50: Optional[float] = None
    ema_200: Optional[float] = None
    vwap: Optional[float] = None
    adx: Optional[float] = None
    atr: Optional[float] = None
    volume: Optional[int] = None
    avg_volume: Optional[float] = None
    relative_volume: Optional[float] = None
    supertrend_direction: Optional[str] = None


class IndicatorConfirmationDetail(BaseModel):
    indicator: str
    status: str  # "CONFIRMED", "CONFLICT", "NEUTRAL"
    score_awarded: float
    max_score: float
    description: str


class SwiftTrendSignalPayload(BaseModel):
    symbol: str
    timeframe: str
    timestamp: datetime
    signal_type: SignalType
    signal_state: SignalState
    price_at_signal: float
    suggested_entry: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float
    risk_per_unit: float
    reward_risk_ratio: float
    signal_score: float  # 0 to 100
    swifttrend_direction: TrendDirection
    swifttrend_avg_line: Optional[float] = None
    swifttrend_margin_line: Optional[float] = None
    confirmation_mode: ConfirmationMode
    confirmations: List[IndicatorConfirmationDetail] = Field(default_factory=list)
    mtf_bullish_count: Optional[int] = None
    mtf_bearish_count: Optional[int] = None
    mtf_total_count: Optional[int] = None
    is_actionable: bool = False
    explanation: str = ""


class SwiftTrendSignalEngine:
    """
    Evaluates SwiftTrend transitions against the configured mode and filters,
    producing rich actionable signals with risk levels and scoring.
    """

    def __init__(self, config: Optional[SwiftTrendConfig] = None):
        self.config = config or SwiftTrendConfig()

    def evaluate(
        self,
        symbol: str,
        timeframe: str,
        bar_result: SwiftTrendBarResult,
        indicator_ctx: Optional[IndicatorContext] = None,
        mtf_directions: Optional[Dict[str, TrendDirection]] = None,
        mode_override: Optional[ConfirmationMode] = None,
    ) -> SwiftTrendSignalPayload:
        mode = mode_override or self.config.mode
        signal_state = SignalState.PROVISIONAL if bar_result.is_provisional else SignalState.CONFIRMED
        signal_type = bar_result.signal
        current_price = bar_result.close

        confirmations: List[IndicatorConfirmationDetail] = []
        score = 0.0

        # Base SwiftTrend Contribution (25 points)
        if signal_type != SignalType.HOLD:
            score += 25.0
            confirmations.append(IndicatorConfirmationDetail(
                indicator="SwiftTrend",
                status="CONFIRMED",
                score_awarded=25.0,
                max_score=25.0,
                description=f"SwiftTrend flipped to {bar_result.is_uptrend and 'BULLISH' or 'BEARISH'}"
            ))
        else:
            trend_str = "BULLISH" if bar_result.is_uptrend else "BEARISH"
            score += 15.0
            confirmations.append(IndicatorConfirmationDetail(
                indicator="SwiftTrend",
                status="NEUTRAL",
                score_awarded=15.0,
                max_score=25.0,
                description=f"SwiftTrend continues in steady {trend_str} trend"
            ))

        # Mode 2 & Mode 3 Indicator Confirmation Scoring
        ctx = indicator_ctx or IndicatorContext()
        is_buy_candidate = (signal_type == SignalType.BUY) or (bar_result.is_uptrend and signal_type == SignalType.HOLD)

        # 1. Trend Alignment / EMAs (20 points max)
        ema_awarded = 0.0
        if ctx.ema_9 is not None and ctx.ema_20 is not None:
            if is_buy_candidate and ctx.ema_9 > ctx.ema_20:
                ema_awarded = 15.0
                if ctx.ema_50 is not None and ctx.ema_20 > ctx.ema_50:
                    ema_awarded = 20.0
                confirmations.append(IndicatorConfirmationDetail(
                    indicator="EMA Alignment",
                    status="CONFIRMED",
                    score_awarded=ema_awarded,
                    max_score=20.0,
                    description="Bullish EMA stack (EMA 9 > EMA 20)"
                ))
            elif (not is_buy_candidate) and ctx.ema_9 < ctx.ema_20:
                ema_awarded = 15.0
                if ctx.ema_50 is not None and ctx.ema_20 < ctx.ema_50:
                    ema_awarded = 20.0
                confirmations.append(IndicatorConfirmationDetail(
                    indicator="EMA Alignment",
                    status="CONFIRMED",
                    score_awarded=ema_awarded,
                    max_score=20.0,
                    description="Bearish EMA stack (EMA 9 < EMA 20)"
                ))
            else:
                confirmations.append(IndicatorConfirmationDetail(
                    indicator="EMA Alignment",
                    status="CONFLICT",
                    score_awarded=0.0,
                    max_score=20.0,
                    description="EMA stack opposes candidate direction"
                ))
        score += ema_awarded

        # 2. Momentum / RSI & MACD (20 points max)
        mom_awarded = 0.0
        if ctx.rsi is not None:
            if is_buy_candidate and ctx.rsi >= self.config.rsi_bullish_min:
                mom_awarded += 10.0
            elif (not is_buy_candidate) and ctx.rsi <= self.config.rsi_bearish_max:
                mom_awarded += 10.0

        if ctx.macd_hist is not None:
            if is_buy_candidate and ctx.macd_hist > 0:
                mom_awarded += 10.0
            elif (not is_buy_candidate) and ctx.macd_hist < 0:
                mom_awarded += 10.0

        confirmations.append(IndicatorConfirmationDetail(
            indicator="Momentum (RSI & MACD)",
            status="CONFIRMED" if mom_awarded >= 15.0 else ("NEUTRAL" if mom_awarded > 0 else "CONFLICT"),
            score_awarded=mom_awarded,
            max_score=20.0,
            description=f"RSI: {ctx.rsi or 'N/A'}, MACD Hist: {ctx.macd_hist or 'N/A'}"
        ))
        score += mom_awarded

        # 3. Volume Confirmation (15 points max)
        vol_awarded = 0.0
        rvol = ctx.relative_volume or 1.0
        if rvol >= self.config.min_relative_volume:
            vol_awarded = 15.0
            status_vol = "CONFIRMED"
        elif rvol >= 1.0:
            vol_awarded = 8.0
            status_vol = "NEUTRAL"
        else:
            vol_awarded = 2.0
            status_vol = "CONFLICT"

        confirmations.append(IndicatorConfirmationDetail(
            indicator="Relative Volume (RVOL)",
            status=status_vol,
            score_awarded=vol_awarded,
            max_score=15.0,
            description=f"RVOL is {rvol:.2f}x of average volume"
        ))
        score += vol_awarded

        # 4. VWAP Positioning (10 points max)
        vwap_awarded = 0.0
        if ctx.vwap is not None:
            if is_buy_candidate and current_price >= ctx.vwap:
                vwap_awarded = 10.0
                confirmations.append(IndicatorConfirmationDetail(
                    indicator="VWAP",
                    status="CONFIRMED",
                    score_awarded=10.0,
                    max_score=10.0,
                    description=f"Price ({current_price:.2f}) above VWAP ({ctx.vwap:.2f})"
                ))
            elif (not is_buy_candidate) and current_price <= ctx.vwap:
                vwap_awarded = 10.0
                confirmations.append(IndicatorConfirmationDetail(
                    indicator="VWAP",
                    status="CONFIRMED",
                    score_awarded=10.0,
                    max_score=10.0,
                    description=f"Price ({current_price:.2f}) below VWAP ({ctx.vwap:.2f})"
                ))
            else:
                confirmations.append(IndicatorConfirmationDetail(
                    indicator="VWAP",
                    status="CONFLICT",
                    score_awarded=0.0,
                    max_score=10.0,
                    description="Price on unfavorable side of intraday VWAP"
                ))
        score += vwap_awarded

        # 5. Multi-Timeframe Alignment (10 points max)
        mtf_awarded = 0.0
        bullish_count = 0
        bearish_count = 0
        total_mtf = 0

        if mtf_directions:
            total_mtf = len(mtf_directions)
            bullish_count = sum(1 for d in mtf_directions.values() if d == TrendDirection.BULLISH)
            bearish_count = sum(1 for d in mtf_directions.values() if d == TrendDirection.BEARISH)

            if is_buy_candidate and bullish_count >= (total_mtf * 0.6):
                mtf_awarded = 10.0
            elif (not is_buy_candidate) and bearish_count >= (total_mtf * 0.6):
                mtf_awarded = 10.0
            elif is_buy_candidate and bullish_count >= (total_mtf * 0.4):
                mtf_awarded = 5.0
            elif (not is_buy_candidate) and bearish_count >= (total_mtf * 0.4):
                mtf_awarded = 5.0

        confirmations.append(IndicatorConfirmationDetail(
            indicator="Multi-Timeframe",
            status="CONFIRMED" if mtf_awarded >= 8.0 else ("NEUTRAL" if mtf_awarded > 0 else "CONFLICT"),
            score_awarded=mtf_awarded,
            max_score=10.0,
            description=f"MTF Consensus: {bullish_count} Bullish / {bearish_count} Bearish across {total_mtf} timeframes"
        ))
        score += mtf_awarded

        # Normalize total score to range [0, 100]
        final_score = min(100.0, max(0.0, score))

        # Risk Calculation: Entry, Stop Loss, Targets
        entry = current_price
        stop_loss = self._calculate_stop_loss(bar_result, ctx)
        risk_per_unit = abs(entry - stop_loss)
        if risk_per_unit <= 0.0:
            risk_per_unit = max(entry * 0.005, 0.05)  # fallback 0.5% default

        # Targets based on multiples of Risk (1R, 2R, 3R)
        if is_buy_candidate:
            target_1 = entry + (self.config.target_1_r_multiplier * risk_per_unit)
            target_2 = entry + (self.config.target_2_r_multiplier * risk_per_unit)
            target_3 = entry + (self.config.target_3_r_multiplier * risk_per_unit)
        else:
            target_1 = entry - (self.config.target_1_r_multiplier * risk_per_unit)
            target_2 = entry - (self.config.target_2_r_multiplier * risk_per_unit)
            target_3 = entry - (self.config.target_3_r_multiplier * risk_per_unit)

        reward_risk_ratio = (abs(target_2 - entry) / risk_per_unit) if risk_per_unit > 0 else 2.0

        # Actionable filter logic based on mode
        is_actionable = False
        if signal_state == SignalState.CONFIRMED and signal_type in (SignalType.BUY, SignalType.SELL):
            if mode == ConfirmationMode.MODE_1_SWIFTTREND_ONLY:
                is_actionable = True
            elif mode == ConfirmationMode.MODE_2_INDICATOR_CONFIRMATION:
                is_actionable = final_score >= 65.0
            elif mode == ConfirmationMode.MODE_3_MULTI_TIMEFRAME:
                req_count = self.config.min_mtf_bullish_count if signal_type == SignalType.BUY else self.config.min_mtf_bearish_count
                matching_count = bullish_count if signal_type == SignalType.BUY else bearish_count
                is_actionable = (final_score >= 60.0) and (matching_count >= req_count)

        explanation = self._build_explanation(signal_type, signal_state, final_score, is_actionable, confirmations)

        return SwiftTrendSignalPayload(
            symbol=symbol,
            timeframe=timeframe,
            timestamp=bar_result.timestamp,
            signal_type=signal_type,
            signal_state=signal_state,
            price_at_signal=current_price,
            suggested_entry=round(entry, 2),
            stop_loss=round(stop_loss, 2),
            target_1=round(target_1, 2),
            target_2=round(target_2, 2),
            target_3=round(target_3, 2),
            risk_per_unit=round(risk_per_unit, 2),
            reward_risk_ratio=round(reward_risk_ratio, 2),
            signal_score=round(final_score, 1),
            swifttrend_direction=TrendDirection.BULLISH if bar_result.is_uptrend else TrendDirection.BEARISH,
            swifttrend_avg_line=round(bar_result.avg_line, 2) if bar_result.avg_line is not None else None,
            swifttrend_margin_line=round(bar_result.margin_line, 2) if bar_result.margin_line is not None else None,
            confirmation_mode=mode,
            confirmations=confirmations,
            mtf_bullish_count=bullish_count,
            mtf_bearish_count=bearish_count,
            mtf_total_count=total_mtf,
            is_actionable=is_actionable,
            explanation=explanation,
        )

    def _calculate_stop_loss(self, bar_result: SwiftTrendBarResult, ctx: IndicatorContext) -> float:
        # Default priority: SwiftTrend Margin Line
        if bar_result.margin_line is not None:
            return bar_result.margin_line

        # Secondary: ATR Trailing Distance
        if ctx.atr is not None and ctx.atr > 0:
            dist = ctx.atr * self.config.atr_sl_multiplier
            return (bar_result.close - dist) if bar_result.is_uptrend else (bar_result.close + dist)

        # Tertiary fallback: 1% conservative distance
        pct_dist = bar_result.close * 0.01
        return (bar_result.close - pct_dist) if bar_result.is_uptrend else (bar_result.close + pct_dist)

    def _build_explanation(
        self,
        signal_type: SignalType,
        signal_state: SignalState,
        score: float,
        is_actionable: bool,
        confirmations: List[IndicatorConfirmationDetail]
    ) -> str:
        confirmed_count = sum(1 for c in confirmations if c.status == "CONFIRMED")
        total_filters = len(confirmations)
        status_tag = f"[{signal_state.value}]"

        if signal_type == SignalType.HOLD:
            return f"{status_tag} Neutral hold. Strategy score {score:.1f}/100. Trend continuation without fresh transition."

        action_desc = "Qualifies for automated paper execution" if is_actionable else "Filtered: Score or multi-timeframe consensus below threshold"
        return (
            f"{status_tag} {signal_type.value} signal detected. Strategy Confidence Score: {score:.1f}/100 "
            f"({confirmed_count}/{total_filters} filters confirming). {action_desc}."
        )
