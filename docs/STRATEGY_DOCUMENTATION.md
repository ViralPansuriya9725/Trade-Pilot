# TradePilot – Strategy & Indicator Documentation
**Focus: SWIFTTREND Indicator by J_K_ & Multi-Timeframe Confirmation System**

---

## 1. Original Pine Script v6 Preservation & MPL 2.0 License

```pinescript
// This Pine Script® code is subject to the terms of the Mozilla Public License 2.0 at https://mozilla.org/MPL/2.0/
// © Uncle_the_shooter

//@version=6
indicator('SwiftTrend', overlay = true, max_lines_count = 500, max_labels_count = 500)

// INPUTS
period = input.int(100, 'Average Body Periods', minval = 1)
bandMultiplier = input.float(2.5, 'Band Multiplier', step = 0.1)
toleranceMultiplier = input.float(2.5, 'Tolerance Multiplier', step = 0.1)
upColor = input.color(color.rgb(6, 162, 47), 'Uptrend Color')
downColor = input.color(color.rgb(207, 23, 23), 'Downtrend Color')
showLine = input.bool(true, 'Show Trend Line')
fillShade = input.bool(true, 'Fill Shade')
colorBars = input.bool(true, 'Color Bars')

// CALCULATIONS
body = math.abs(open - close)
avgBody = ta.sma(body, period)
bodyMid = (open + close) / 2
basicUpper = bodyMid[1] + bandMultiplier * avgBody[1]
basicLower = bodyMid[1] - bandMultiplier * avgBody[1]
tolerance = toleranceMultiplier * avgBody

var bool isUptrend = true
var float avgLine = na

if na(avgLine[1])
    avgLine := basicLower
    isUptrend := true
    isUptrend
else
    avgLine := isUptrend ? math.max(basicLower, nz(avgLine[1])) : math.min(basicUpper, nz(avgLine[1]))
    avgLine

marginLineBase = isUptrend ? avgLine - tolerance : avgLine + tolerance

var bool trendChanged = false
trendChanged := false

if isUptrend and close < marginLineBase
    isUptrend := false
    trendChanged := true
    trendChanged
else if not isUptrend and close > marginLineBase
    isUptrend := true
    trendChanged := true
    trendChanged

// LINE BREAK 
plotLine = trendChanged ? na : marginLineBase

// TREND LINE 
pLine = plot(plotLine, color = showLine ? color.new(isUptrend ? upColor : downColor, 40) : na, linewidth = 2, style = plot.style_linebr, title = 'Trend Line')

pCenter = plot(hl2, display = display.none)

// SOFT GRADIENT 
fill(pLine, pCenter, plotLine, hl2, fillShade ? color.new(isUptrend ? upColor : downColor, 80) : na, fillShade ? color.new(isUptrend ? upColor : downColor, 100) : na)

// LABELS
if trendChanged
    label.new(bar_index, isUptrend ? low - tolerance * 0.5 : high + tolerance * 0.5, isUptrend ? 'Buy' : 'Sell', color = color.new(isUptrend ? upColor : downColor, 40), style = isUptrend ? label.style_label_up : label.style_label_down, textcolor = color.white, size = size.small)

// COLORING BARS BASED ON TREND
barcolor(colorBars ? isUptrend ? upColor : downColor : na)

// ALERTS
alertcondition(ta.crossover(close, marginLineBase), 'Buy', '')
alertcondition(ta.crossunder(close, marginLineBase), 'Sell', '')
```

---

## 2. Python Mathematical Translation Specification

In TradePilot, `SwiftTrendEngine` replicates this exact sequential logic:

```python
# For bar index i:
body = abs(open[i] - close[i])
# avg_body is the rolling 100-period Simple Moving Average of candle bodies
avg_body = sma(body, period=100)
body_mid = (open[i] + close[i]) / 2.0

# Critical: Basic bands use bodyMid and avgBody from previous bar [i-1]
basic_upper = prev_body_mid + band_multiplier * prev_avg_body
basic_lower = prev_body_mid - band_multiplier * prev_avg_body
tolerance = tolerance_multiplier * avg_body

# AvgLine calculated using the trend state entering bar i:
if prev_avg_line is None:
    avg_line = basic_lower
    is_uptrend = True
else:
    if prev_is_uptrend:
        avg_line = max(basic_lower, prev_avg_line)
    else:
        avg_line = min(basic_upper, prev_avg_line)

# Margin boundary entering bar i
margin_line_base = (avg_line - tolerance) if prev_is_uptrend else (avg_line + tolerance)

# Trend transition logic
trend_changed = False
current_is_uptrend = prev_is_uptrend

if prev_is_uptrend and close[i] < margin_line_base:
    current_is_uptrend = False
    trend_changed = True
elif (not prev_is_uptrend) and close[i] > margin_line_base:
    current_is_uptrend = True
    trend_changed = True

# Recalculated margin line with final bar trend
margin_line = (avg_line - tolerance) if current_is_uptrend else (avg_line + tolerance)

# Canonical Events
is_buy = trend_changed and current_is_uptrend
is_sell = trend_changed and (not current_is_uptrend)
```

### Determinism & Non-Repainting:
- **Provisional Bar:** On an incomplete, forming bar, `current_is_uptrend` and `margin_line` are calculated in real time using the latest tick `close`. The status is flagged as `PROVISIONAL`.
- **Confirmed Bar:** Once the candle period finishes, the bar is locked. Only completed bars produce `CONFIRMED` signals that trigger automated paper trade creation.

---

## 3. Signal Confirmation Modes

### Mode 1: SwiftTrend Pure
- Direct trade trigger on `trend_changed == True`.
- Ideal for trend-following strategies on 15m, 1h, and Daily timeframes.

### Mode 2: SwiftTrend + Indicator Confluence
A candidate BUY or SELL signal from SwiftTrend is scored against 6 technical pillars:
1. **Trend Hierarchy (25 pts):** EMA 9 > EMA 20 > EMA 50 > EMA 200.
2. **Momentum (20 pts):** RSI in bullish zone (50-70 for BUY, 30-50 for SELL), MACD histogram positive/accelerating.
3. **Volume Confirmation (15 pts):** Relative Volume (RVOL) > 1.2x of 20-period average volume.
4. **VWAP Positioning (10 pts):** Price above intraday VWAP for BUY; price below VWAP for SELL.
5. **Multi-Timeframe Alignment (20 pts):** Higher timeframe (e.g. 15m & 1h) agree with the lower timeframe (e.g. 5m) signal.
6. **Market Context & Volatility (10 pts):** ADX > 20 (trending state), Supertrend concordant.

Total Score: 0 to 100.
- **80 – 100:** Strong Candidate (Auto-execution enabled).
- **65 – 79:** Moderate Candidate (Requires user confirmation or tight risk budget).
- **50 – 64:** Weak Candidate (Logged as candidate; no trade).
- **< 50:** Discarded / Neutral.

### Mode 3: Multi-Timeframe SwiftTrend Matrix
SwiftTrend state is computed independently across 9 timeframes:
`1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `4h`, `Daily`, `Weekly`.
The terminal displays a live heat matrix highlighting consensus, transitions, and conflicting higher-timeframe headwinds.

---

## 4. Entry, Stop Loss & Profit Target Engine

For every confirmed signal:
- **Suggested Entry:** Closed candle close price or immediate next bar tick price.
- **Stop Loss:**
  - *Option A (Default):* SwiftTrend `margin_line` level.
  - *Option B:* ATR Trailing Stop (1.5x ATR 14).
  - *Option C:* Recent swing high/low (5-bar lookback).
- **Targets:**
  - $R = |Entry - StopLoss|$
  - **Target 1:** $Entry \pm (1.0 \times R)$ (Move Stop Loss to Break-Even).
  - **Target 2:** $Entry \pm (2.0 \times R)$ (Book 50% position).
  - **Target 3:** $Entry \pm (3.0 \times R)$ (Runner trailing on SwiftTrend margin line).
