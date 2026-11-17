# TradePilot – Technical Architecture Documentation
**Automated Indian Stock Market Intelligence & Paper Trading Platform**
**Primary Market Data Provider: Upstox API V3 | Primary Strategy: SwiftTrend**

---

## 1. Executive Summary & Design Principles

TradePilot is an institutional-grade, automated trading intelligence and simulated paper execution platform tailored specifically for the Indian equity and derivative markets (NSE/BSE).

### Core Architectural Principles:
1. **Explainable Rule-Based Signal Generation:** No black-box or non-deterministic signals. Every trade signal has clear mathematical derivation, entry, stop loss, targets (1R, 2R, 3R), and confirmation scoring (0–100).
2. **Deterministic Indicator Calculation:** The primary indicator **SwiftTrend** strictly reproduces TradingView Pine Script v6 calculations without look-ahead bias, repainting, or approximation.
3. **Data Integrity & Labelled Operation:** Real verified Upstox API V3 feeds when configured; crystal-clear, labelled **DEMO MODE** fallback when credentials are not active. Never fabricate live market data.
4. **Timezone & Session Compliance:** All timing strictly adheres to `Asia/Kolkata` (IST), managing 8:45 AM pre-init, 9:00 AM pre-market, 9:15 AM regular session opening, and 3:30 PM session close.
5. **Fail-Safe Paper Trading:** Independent virtual capital accounting, realistic slippage, STT/brokerage/exchange cost deductions, risk limit barriers, and emergency controls (`PAUSE TRADING`, `CLOSE ALL POSITIONS`).
6. **Separation of Concerns:** Loose coupling between Market Data Providers, Analysis Engines, Paper Execution, and Presentation Layers.

---

## 2. High-Level System Architecture

```mermaid
graph TD
    subgraph Market_Data_Layer["Market Data Layer"]
        UPSTOX[Upstox API V3 Client]
        PROTOBUF[Protobuf Stream Decoder]
        DEMO[Labelled Demo Provider]
        SUB_MGR[Subscription Manager]
        UPSTOX --> PROTOBUF
        PROTOBUF --> SUB_MGR
        DEMO --> SUB_MGR
    end

    subgraph Core_Engine["Core Intelligence Engine"]
        SCHED[Market Session Scheduler<br/>Asia/Kolkata]
        AGG[Candle Aggregator<br/>1m, 3m, 5m, 15m, 30m, 1h, 4h, 1D, 1W]
        SWIFT[SwiftTrend Indicator Engine<br/>Exact Pine Script v6]
        MTF[Multi-Timeframe Engine]
        SCORER[Signal Scorer 0-100 & Confirmation]
        OPT[Options Analysis Engine<br/>Greeks, PCR, Max Pain]
        
        SUB_MGR --> AGG
        AGG --> SWIFT
        AGG --> MTF
        SWIFT --> SCORER
        MTF --> SCORER
        SUB_MGR --> OPT
    end

    subgraph Execution_Layer["Paper Trading & Backtesting"]
        PAPER[Paper Trading Engine]
        RISK[Risk Manager & Safeguards]
        PORT[Virtual Portfolio & P&L]
        BACKTEST[Backtesting Engine]
        
        SCORER --> RISK
        RISK --> PAPER
        PAPER --> PORT
        SWIFT --> BACKTEST
    end

    subgraph State_Storage["State & Storage"]
        DB[(PostgreSQL / SQLite Storage)]
        REDIS[(Redis / Memory Cache)]
        WS_HUB[FastAPI WebSocket Hub]
        
        PORT --> DB
        SCORER --> DB
        AGG --> REDIS
        SUB_MGR --> WS_HUB
        SCORER --> WS_HUB
        PAPER --> WS_HUB
    end

    subgraph Frontend_Terminal["TradingView Styled Frontend"]
        DASH[Next.js 14 App Router Terminal]
        CHART[TradingView Lightweight Charts]
        SCANNER[Live & SwiftTrend Scanners]
        CHAIN[NIFTY / BANKNIFTY Option Chain]
        PT_UI[Paper Trading Management]
        
        WS_HUB <--> DASH
        DASH --> CHART
        DASH --> SCANNER
        DASH --> CHAIN
        DASH --> PT_UI
    end
```

---

## 3. Component Breakdown

### 3.1 Market Data Ingestion & Provider Independence
- **`MarketDataProvider` Interface:** Defines `connect()`, `disconnect()`, `authenticate()`, `get_instruments()`, `get_quotes()`, `subscribe_ticks()`, `unsubscribe_ticks()`, `get_historical_candles()`, `get_option_chain()`, `get_market_status()`, `health_check()`.
- **`UpstoxProvider`:** Handles OAuth2 token exchange, automatic token refresh, WebSocket market data feed v3 with binary Protobuf decoding (`MarketFullFeed`, `LTPFeed`), and REST candle endpoints.
- **`DemoProvider`:** Provides fully functional offline market simulation when API credentials are absent. Automatically flags all responses as `is_demo: True`.
- **`SubscriptionManager`:** Prioritizes active NSE F&O underlyings, index underlyings (NIFTY 50, NIFTY BANK), and nearby liquid ATM/OTM options to stay within API rate/instrument caps.

### 3.2 SwiftTrend & Analytical Engines
- **SwiftTrend Mathematical Formulation:**
  - $Body = |Open - Close|$
  - $AvgBody = \text{SMA}(Body, \text{period})$
  - $BodyMid = \frac{Open + Close}{2}$
  - $BasicUpper = PreviousBodyMid + (\text{bandMultiplier} \times PreviousAvgBody)$
  - $BasicLower = PreviousBodyMid - (\text{bandMultiplier} \times PreviousAvgBody)$
  - $Tolerance = \text{toleranceMultiplier} \times AvgBody$
  - State tracking:
    - If current trend is bullish: $AvgLine = \max(BasicLower, PreviousAvgLine)$
    - If current trend is bearish: $AvgLine = \min(BasicUpper, PreviousAvgLine)$
  - Boundary:
    - Bullish: $MarginLineBase = AvgLine - Tolerance$
    - Bearish: $MarginLineBase = AvgLine + Tolerance$
  - Transition:
    - Bullish flip when bearish & $Close > MarginLineBase$ $\rightarrow$ BUY signal
    - Bearish flip when bullish & $Close < MarginLineBase$ $\rightarrow$ SELL signal
- **Multi-Timeframe Engine:** Aggregates candles across 9 timeframes (1m, 3m, 5m, 15m, 30m, 1h, 4h, Daily, Weekly) and provides instant matrix correlation.
- **Signal Confirmation Engine:** 
  - Mode 1: SwiftTrend Pure
  - Mode 2: SwiftTrend + Indicator confluence (RSI, MACD, EMA 9/20/50/200, Supertrend, VWAP, ADX, Relative Volume)
  - Mode 3: Multi-Timeframe SwiftTrend alignment scoring (0 to 100)
- **Provisional vs Confirmed Signals:**
  - `PROVISIONAL`: Evaluated during real-time tick on the open bar (clearly tagged; cannot execute auto-paper trade).
  - `CONFIRMED`: Evaluated strictly on bar completion (triggers rule validation and paper execution).

### 3.3 Options Intelligence (NIFTY & BANKNIFTY)
- **Greeks Computation:** Black-Scholes analytical formulation for European options (Call/Put Price, Delta $\Delta$, Gamma $\Gamma$, Theta $\Theta$, Vega $\nu$, Rho $\rho$).
- **Implied Volatility (IV):** Solved via Newton-Raphson with bisection fallback.
- **Analytics:** PCR (Put-Call Ratio by Volume and OI), Max Pain point calculator, OI concentration zones, and strike-level call/put buyer/seller buildup.

### 3.4 Automated Paper Trading Engine
- **Virtual Ledger:** Multi-account virtual balance tracking, available capital, margin utilization, and real-time P&L.
- **Execution Simulator:** Conservative execution model with configurable bid/ask spread, market slippage, and statutory Indian market charges (STT, Exchange turnover charges, GST, SEBI turnover fees, Stamp duty).
- **Risk Management:**
  - Max risk per trade (% of equity)
  - Max open positions & max underlying concentration
  - Daily loss circuit breaker
  - Consecutive loss cooldown
  - Duplicate signal deduplication
  - Global `PAUSE TRADING` and `CLOSE ALL POSITIONS` controls

### 3.5 Storage & Delivery Layer
- **PostgreSQL / SQLite Database:** Relational and time-series records for instruments, candles, signals, paper orders, positions, and backtest results.
- **FastAPI Backend:** Asynchronous REST API + High-throughput WebSocket broadcasting to connected dashboard clients.
- **Next.js 14 Frontend:** Institutional dark graphite trading UI (`#0f1117`), TradingView Lightweight Charts, real-time matrix, and sound/browser alerts.
