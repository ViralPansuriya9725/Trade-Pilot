# TradePilot – Database Schema & Entity Documentation

This document describes the complete relational and time-series data model for TradePilot.

---

## 1. Database Architecture & Technologies
- **Primary Engine:** PostgreSQL 15+ / TimescaleDB for time-series candles and ticks.
- **Development & Offline Engine:** SQLite (via `aiosqlite`) with WAL mode (`PRAGMA journal_mode=WAL`) for single-command zero-dependency local execution.
- **ORM / Migrations:** SQLAlchemy 2.0 (asyncio-native).

---

## 2. Entity Relational Diagram

```mermaid
erDiagram
    Users ||--o{ Watchlists : owns
    Users ||--o{ PaperOrders : places
    Users ||--o{ PaperPositions : holds
    Exchanges ||--o{ MarketInstruments : lists
    MarketInstruments ||--o{ InstrumentContracts : has_derivatives
    MarketInstruments ||--o{ Candles : generates
    MarketInstruments ||--o{ TradingSignals : triggers
    TradingSignals ||--o{ SignalConfirmations : confirmed_by
    TradingSignals ||--o{ PaperOrders : executes
    PaperOrders ||--o{ PaperTrades : fills
    PaperPositions ||--o{ PaperTrades : records
    Strategies ||--o{ StrategyConfigurations : versions
    Strategies ||--o{ TradingSignals : produces
    Strategies ||--o{ BacktestRuns : tests
    BacktestRuns ||--o{ BacktestResults : compiles
```

---

## 3. Detailed Table Specifications

### 3.1 Core Market Reference Tables
- **`exchanges`**
  - `id`: VARCHAR(10) PRIMARY KEY ('NSE', 'BSE', 'MCX')
  - `name`: VARCHAR(100) NOT NULL
  - `timezone`: VARCHAR(50) DEFAULT 'Asia/Kolkata'
  - `trading_start_time`: TIME (09:15:00)
  - `trading_end_time`: TIME (15:30:00)
  - `is_active`: BOOLEAN DEFAULT TRUE

- **`market_instruments`**
  - `id`: VARCHAR(50) PRIMARY KEY (e.g. `NSE_EQ|INE002A01018`, `NSE_INDEX|Nifty 50`)
  - `exchange_id`: VARCHAR(10) REFERENCES exchanges(id)
  - `symbol`: VARCHAR(50) NOT NULL (e.g. 'RELIANCE', 'NIFTY')
  - `name`: VARCHAR(150)
  - `segment`: VARCHAR(20) ('EQUITY', 'INDEX', 'FUTURES', 'OPTIONS')
  - `isin`: VARCHAR(20)
  - `lot_size`: INTEGER DEFAULT 1
  - `tick_size`: NUMERIC(10, 4) DEFAULT 0.05
  - `is_fno_eligible`: BOOLEAN DEFAULT FALSE
  - `is_active`: BOOLEAN DEFAULT TRUE
  - `last_synced_at`: TIMESTAMP WITH TIME ZONE

- **`instrument_contracts` (F&O Options & Futures)**
  - `id`: VARCHAR(80) PRIMARY KEY (e.g. `NSE_FO|NIFTY26NOV24000CE`)
  - `underlying_instrument_id`: VARCHAR(50) REFERENCES market_instruments(id)
  - `contract_type`: VARCHAR(10) ('FUT', 'CE', 'PE')
  - `strike_price`: NUMERIC(12, 2)
  - `expiry_date`: DATE NOT NULL
  - `lot_size`: INTEGER NOT NULL
  - `is_active`: BOOLEAN DEFAULT TRUE

---

### 3.2 Time-Series & Market Data Tables
- **`candles`**
  - `id`: BIGSERIAL PRIMARY KEY
  - `instrument_id`: VARCHAR(50) REFERENCES market_instruments(id)
  - `timeframe`: VARCHAR(10) NOT NULL ('1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d', '1w')
  - `timestamp`: TIMESTAMP WITH TIME ZONE NOT NULL
  - `open`: NUMERIC(14, 4) NOT NULL
  - `high`: NUMERIC(14, 4) NOT NULL
  - `low`: NUMERIC(14, 4) NOT NULL
  - `close`: NUMERIC(14, 4) NOT NULL
  - `volume`: BIGINT NOT NULL
  - `open_interest`: BIGINT DEFAULT 0
  - `vwap`: NUMERIC(14, 4)
  - `is_provisional`: BOOLEAN DEFAULT FALSE
  - Index: `(instrument_id, timeframe, timestamp DESC)`

- **`indicator_snapshots`**
  - `id`: BIGSERIAL PRIMARY KEY
  - `instrument_id`: VARCHAR(50) REFERENCES market_instruments(id)
  - `timeframe`: VARCHAR(10) NOT NULL
  - `timestamp`: TIMESTAMP WITH TIME ZONE NOT NULL
  - `swifttrend_direction`: VARCHAR(10) ('BULLISH', 'BEARISH')
  - `swifttrend_avg_line`: NUMERIC(14, 4)
  - `swifttrend_tolerance`: NUMERIC(14, 4)
  - `swifttrend_margin_line`: NUMERIC(14, 4)
  - `rsi_14`: NUMERIC(10, 4)
  - `macd_line`: NUMERIC(10, 4)
  - `macd_signal`: NUMERIC(10, 4)
  - `macd_histogram`: NUMERIC(10, 4)
  - `ema_9`: NUMERIC(14, 4)
  - `ema_20`: NUMERIC(14, 4)
  - `ema_50`: NUMERIC(14, 4)
  - `ema_200`: NUMERIC(14, 4)
  - `supertrend_direction`: VARCHAR(10)
  - `supertrend_value`: NUMERIC(14, 4)
  - `adx_14`: NUMERIC(10, 4)
  - `atr_14`: NUMERIC(14, 4)
  - `relative_volume`: NUMERIC(10, 4)

---

### 3.3 Strategy, Signals & Confirmations
- **`strategies`**
  - `id`: VARCHAR(50) PRIMARY KEY (e.g. 'swifttrend_core', 'swifttrend_mtf')
  - `name`: VARCHAR(100) NOT NULL
  - `version`: VARCHAR(20) NOT NULL
  - `description`: TEXT
  - `is_active`: BOOLEAN DEFAULT TRUE

- **`trading_signals`**
  - `id`: BIGSERIAL PRIMARY KEY
  - `strategy_id`: VARCHAR(50) REFERENCES strategies(id)
  - `instrument_id`: VARCHAR(50) REFERENCES market_instruments(id)
  - `timeframe`: VARCHAR(10) NOT NULL
  - `signal_type`: VARCHAR(10) NOT NULL ('BUY', 'SELL', 'HOLD')
  - `signal_state`: VARCHAR(15) NOT NULL ('PROVISIONAL', 'CONFIRMED')
  - `signal_score`: NUMERIC(5, 2) NOT NULL (0 to 100)
  - `price_at_signal`: NUMERIC(14, 4) NOT NULL
  - `suggested_entry`: NUMERIC(14, 4) NOT NULL
  - `stop_loss`: NUMERIC(14, 4) NOT NULL
  - `target_1`: NUMERIC(14, 4) NOT NULL
  - `target_2`: NUMERIC(14, 4) NOT NULL
  - `target_3`: NUMERIC(14, 4) NOT NULL
  - `risk_per_unit`: NUMERIC(14, 4) NOT NULL
  - `reward_risk_ratio`: NUMERIC(6, 2) NOT NULL
  - `bar_timestamp`: TIMESTAMP WITH TIME ZONE NOT NULL
  - `created_at`: TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP

- **`signal_confirmations`**
  - `id`: BIGSERIAL PRIMARY KEY
  - `signal_id`: BIGINT REFERENCES trading_signals(id)
  - `indicator_name`: VARCHAR(50) NOT NULL
  - `status`: VARCHAR(20) NOT NULL ('BULLISH', 'BEARISH', 'NEUTRAL')
  - `score_contribution`: NUMERIC(5, 2) NOT NULL
  - `details`: JSONB / TEXT

---

### 3.4 Paper Trading & Portfolio Management
- **`paper_orders`**
  - `id`: VARCHAR(50) PRIMARY KEY
  - `signal_id`: BIGINT REFERENCES trading_signals(id)
  - `instrument_id`: VARCHAR(50) REFERENCES market_instruments(id)
  - `side`: VARCHAR(10) NOT NULL ('BUY', 'SELL')
  - `order_type`: VARCHAR(10) NOT NULL ('MARKET', 'LIMIT', 'STOP')
  - `quantity`: INTEGER NOT NULL
  - `requested_price`: NUMERIC(14, 4) NOT NULL
  - `filled_price`: NUMERIC(14, 4)
  - `slippage`: NUMERIC(10, 4) DEFAULT 0
  - `status`: VARCHAR(20) NOT NULL ('PENDING', 'FILLED', 'REJECTED', 'CANCELLED')
  - `rejection_reason`: TEXT
  - `created_at`: TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
  - `filled_at`: TIMESTAMP WITH TIME ZONE

- **`paper_positions`**
  - `id`: VARCHAR(50) PRIMARY KEY
  - `instrument_id`: VARCHAR(50) REFERENCES market_instruments(id)
  - `side`: VARCHAR(10) NOT NULL ('LONG', 'SHORT')
  - `quantity`: INTEGER NOT NULL
  - `average_entry_price`: NUMERIC(14, 4) NOT NULL
  - `current_price`: NUMERIC(14, 4) NOT NULL
  - `stop_loss`: NUMERIC(14, 4) NOT NULL
  - `target_1`: NUMERIC(14, 4) NOT NULL
  - `target_2`: NUMERIC(14, 4) NOT NULL
  - `target_3`: NUMERIC(14, 4) NOT NULL
  - `unrealized_pnl`: NUMERIC(14, 4) DEFAULT 0
  - `realized_pnl`: NUMERIC(14, 4) DEFAULT 0
  - `total_charges`: NUMERIC(14, 4) DEFAULT 0
  - `status`: VARCHAR(15) DEFAULT 'OPEN' ('OPEN', 'CLOSED')
  - `opened_at`: TIMESTAMP WITH TIME ZONE NOT NULL
  - `closed_at`: TIMESTAMP WITH TIME ZONE

- **`paper_trades` (Audit of executed round-trips and fills)**
  - `id`: BIGSERIAL PRIMARY KEY
  - `position_id`: VARCHAR(50) REFERENCES paper_positions(id)
  - `order_id`: VARCHAR(50) REFERENCES paper_orders(id)
  - `instrument_id`: VARCHAR(50) NOT NULL
  - `side`: VARCHAR(10) NOT NULL
  - `price`: NUMERIC(14, 4) NOT NULL
  - `quantity`: INTEGER NOT NULL
  - `brokerage`: NUMERIC(10, 4) DEFAULT 20.00
  - `stt`: NUMERIC(10, 4) DEFAULT 0
  - `exchange_charges`: NUMERIC(10, 4) DEFAULT 0
  - `gst`: NUMERIC(10, 4) DEFAULT 0
  - `sebi_charges`: NUMERIC(10, 4) DEFAULT 0
  - `stamp_duty`: NUMERIC(10, 4) DEFAULT 0
  - `net_realized_pnl`: NUMERIC(14, 4) DEFAULT 0
  - `exit_reason`: VARCHAR(30) ('TARGET_1', 'TARGET_2', 'TARGET_3', 'STOP_LOSS', 'EOD_CLOSE', 'MANUAL_CLOSE', 'OPPOSITE_SIGNAL')
  - `executed_at`: TIMESTAMP WITH TIME ZONE NOT NULL
