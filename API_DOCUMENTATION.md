# TradePilot – REST & WebSocket API Documentation

Base URL: `http://localhost:8000/api/v1`
WebSocket URL: `ws://localhost:8000/ws`

---

## 1. REST Endpoints Overview

### 1.1 Market Reference & Quotes
- `GET /api/v1/market/status`: Returns current exchange session state, IST time, holiday status, and Upstox connection health.
- `GET /api/v1/market/instruments`: Returns all active NSE F&O underlyings and indices.
- `GET /api/v1/market/quotes/{symbol}`: Returns latest quote, LTP, change %, volume, VWAP, high, low, bid/ask.

### 1.2 SwiftTrend & Technical Analysis
- `GET /api/v1/swifttrend/scanner`: Returns SwiftTrend direction, avgLine, tolerance, marginLine, score, entry, SL, targets for all F&O stocks.
- `GET /api/v1/swifttrend/matrix`: Returns full multi-timeframe grid across 1m, 3m, 5m, 15m, 30m, 1h, 4h, 1d, 1w.
- `GET /api/v1/swifttrend/history/{symbol}`: Returns auditable historical trend flips and signals.
- `GET /api/v1/charts/candles/{symbol}?timeframe={tf}&limit={limit}`: Returns OHLCV candles formatted for TradingView Lightweight Charts with SwiftTrend indicators.

### 1.3 Options Analysis (NIFTY & BANKNIFTY)
- `GET /api/v1/options/chain/{symbol}`: Returns live option chain with CE/PE strikes, LTP, OI, Chg OI, IV, Delta, Gamma, Theta, Vega, Intrinsic & Time Value.
- `GET /api/v1/options/analytics/{symbol}`: Returns PCR (volume & OI), Max Pain point, ATM strike, IV skew, and dominant call/put strikes.

### 1.4 Paper Trading & Portfolio
- `GET /api/v1/paper/account`: Returns virtual balance, used margin, unrealized P&L, realized P&L, win rate.
- `GET /api/v1/paper/positions`: Returns list of active open paper positions.
- `GET /api/v1/paper/orders`: Returns pending and executed orders.
- `GET /api/v1/paper/trades`: Complete trade history with entry/exit reasons, slippage, and brokerage charges.
- `POST /api/v1/paper/orders`: Create manual or signal-triggered simulated order.
- `POST /api/v1/paper/pause`: Global toggle to pause/resume auto paper trading execution.
- `POST /api/v1/paper/close-all`: Emergency liquidator to close all open paper positions at prevailing market prices.

### 1.5 Backtesting Lab
- `POST /api/v1/backtest/run`: Submit backtest configuration (symbol, timeframe, date range, SwiftTrend parameters, confirmation filters, SL/TP rules).
- `GET /api/v1/backtest/results/{backtest_id}`: Returns equity curve, win rate, profit factor, max drawdown, Sharpe ratio, and trade log.

### 1.6 System & Providers
- `GET /api/v1/system/health`: Checks status of database, Redis, scheduler, market feed, and memory.
- `POST /api/v1/system/upstox/auth`: Initiate Upstox OAuth2 flow or submit authorization code.

---

## 2. WebSocket Real-Time Feed

Connect to `ws://localhost:8000/ws`

### Subscription Channels:
- `{"action": "subscribe", "channel": "ticks", "symbols": ["RELIANCE", "NIFTY"]}`
- `{"action": "subscribe", "channel": "signals"}`
- `{"action": "subscribe", "channel": "paper_trades"}`
- `{"action": "subscribe", "channel": "market_status"}`

### Message Payloads:
```json
{
  "type": "TICK",
  "symbol": "RELIANCE",
  "ltp": 2980.50,
  "change_pct": 1.24,
  "volume": 3201450,
  "vwap": 2965.20,
  "timestamp": "2026-11-16T15:14:00+05:30"
}
```

```json
{
  "type": "SIGNAL",
  "symbol": "NIFTY",
  "timeframe": "5m",
  "signal": "BUY",
  "state": "CONFIRMED",
  "score": 85.0,
  "entry": 24350.0,
  "stop_loss": 24290.0,
  "target_1": 24410.0,
  "target_2": 24470.0,
  "target_3": 24530.0,
  "swifttrend": {
    "direction": "BULLISH",
    "avg_line": 24310.0,
    "margin_line": 24290.0
  }
}
```
