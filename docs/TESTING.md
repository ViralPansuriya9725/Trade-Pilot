# TradePilot – Testing & Quality Assurance Plan

This document details the automated test strategy for validating indicator precision, Upstox connectivity, paper trading, and risk controls.

---

## 1. Test Categories & Scope

### 1.1 SwiftTrend Precision Tests
- **Pine Script v6 Ground-Truth Comparison:** Verify that Python `SwiftTrend` matches Pine Script on identical OHLC synthetic and real bar sequences.
- **Boundary Precision:** Test floating point tolerances, NaN warm-up periods, and exact bar-to-bar state transitions.
- **Provisional vs. Confirmed Signals:** Confirm that provisional calculations on open bars never produce premature paper orders.

### 1.2 Quantitative Indicator Tests
- Exponential Moving Averages (EMA 9, 20, 50, 200) and Simple Moving Averages (SMA 20, 50).
- Relative Strength Index (RSI 14) with Wilder's smoothing.
- Moving Average Convergence Divergence (MACD 12, 26, 9).
- Average True Range (ATR 14) and Average Directional Index (ADX 14).
- Intraday Volume-Weighted Average Price (VWAP) reset across session boundaries.
- Bollinger Bands (20 period, 2 std dev).

### 1.3 Options Intelligence & Greeks
- Black-Scholes call and put pricing formulas.
- Greeks verification: Delta, Gamma, Theta, Vega against benchmark values.
- Implied Volatility root-finding solver (Newton-Raphson & Bisection).
- Put-Call Ratio (PCR) and Max Pain strike computation.

### 1.4 Paper Trading & Risk Controls
- Stop Loss & Multiple Target order progression (1R, 2R, 3R).
- Slippage application and Indian statutory tax deductions (STT, Stamp Duty, GST, Exchange fees).
- Risk limit enforcement: Max daily loss breach, maximum concurrent open positions, duplicate entry suppression.
- Emergency controls: `PAUSE TRADING` and `CLOSE ALL POSITIONS`.

### 1.5 Upstox Data & Scheduler
- Protobuf decoding of Upstox V3 Market Feed.
- Asia/Kolkata market phase transitions: 8:45 AM pre-init, 9:00 AM pre-market, 9:15 AM market open, 3:30 PM market close.
- Stale quote detection and automatic reconnection after feed drop.

---

## 2. Running Automated Tests

Run all unit and integration tests:
```bash
pytest backend/tests -v
```

Run SwiftTrend-specific validation suite:
```bash
pytest backend/app/strategies/swifttrend/tests -v
```
