"""
SQLAlchemy ORM Entities for TradePilot.
Defines all market reference, time-series, strategy, paper execution, and audit models.
"""

from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    Integer,
    Float,
    Boolean,
    DateTime,
    Date,
    Time,
    Text,
    BigInteger,
    ForeignKey,
    Index,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class Exchange(Base):
    __tablename__ = "exchanges"

    id = Column(String(10), primary_key=True)  # 'NSE', 'BSE'
    name = Column(String(100), nullable=False)
    timezone = Column(String(50), default="Asia/Kolkata")
    trading_start_time = Column(Time, default="09:15:00")
    trading_end_time = Column(Time, default="15:30:00")
    is_active = Column(Boolean, default=True)

    instruments = relationship("MarketInstrument", back_populates="exchange")


class MarketInstrument(Base):
    __tablename__ = "market_instruments"

    id = Column(String(80), primary_key=True)  # e.g., 'NSE_EQ|INE002A01018'
    exchange_id = Column(String(10), ForeignKey("exchanges.id"), nullable=False)
    symbol = Column(String(50), nullable=False, index=True)
    name = Column(String(150))
    segment = Column(String(20), default="EQUITY")  # 'EQUITY', 'INDEX', 'FUTURES', 'OPTIONS'
    isin = Column(String(20))
    lot_size = Column(Integer, default=1)
    tick_size = Column(Float, default=0.05)
    is_fno_eligible = Column(Boolean, default=False, index=True)
    is_active = Column(Boolean, default=True)
    last_synced_at = Column(DateTime, default=datetime.utcnow)

    exchange = relationship("Exchange", back_populates="instruments")
    contracts = relationship("InstrumentContract", back_populates="underlying")
    candles = relationship("Candle", back_populates="instrument")
    signals = relationship("TradingSignal", back_populates="instrument")


class InstrumentContract(Base):
    __tablename__ = "instrument_contracts"

    id = Column(String(100), primary_key=True)  # e.g., 'NSE_FO|NIFTY26NOV24000CE'
    underlying_id = Column(String(80), ForeignKey("market_instruments.id"), nullable=False)
    contract_type = Column(String(10), nullable=False)  # 'FUT', 'CE', 'PE'
    strike_price = Column(Float, nullable=True)
    expiry_date = Column(Date, nullable=False, index=True)
    lot_size = Column(Integer, nullable=False)
    is_active = Column(Boolean, default=True)

    underlying = relationship("MarketInstrument", back_populates="contracts")


class MarketSession(Base):
    __tablename__ = "market_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exchange_id = Column(String(10), ForeignKey("exchanges.id"))
    session_date = Column(Date, nullable=False, index=True)
    status = Column(String(20), default="CLOSED")  # PRE_INIT, PRE_MARKET, OPEN, CLOSED, HOLIDAY
    pre_open_time = Column(DateTime)
    market_open_time = Column(DateTime)
    market_close_time = Column(DateTime)
    is_trading_holiday = Column(Boolean, default=False)
    holiday_reason = Column(String(100))


class Candle(Base):
    __tablename__ = "candles"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id = Column(String(80), ForeignKey("market_instruments.id"), nullable=False)
    timeframe = Column(String(10), nullable=False)  # '1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d', '1w'
    timestamp = Column(DateTime, nullable=False)
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(BigInteger, default=0)
    open_interest = Column(BigInteger, default=0)
    vwap = Column(Float, nullable=True)
    is_provisional = Column(Boolean, default=False)

    instrument = relationship("MarketInstrument", back_populates="candles")

    __table_args__ = (
        Index("idx_candle_lookup", "instrument_id", "timeframe", "timestamp"),
    )


class IndicatorSnapshot(Base):
    __tablename__ = "indicator_snapshots"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    instrument_id = Column(String(80), ForeignKey("market_instruments.id"), nullable=False)
    timeframe = Column(String(10), nullable=False)
    timestamp = Column(DateTime, nullable=False)

    swifttrend_direction = Column(String(10))
    swifttrend_avg_line = Column(Float)
    swifttrend_tolerance = Column(Float)
    swifttrend_margin_line = Column(Float)

    rsi_14 = Column(Float)
    macd_line = Column(Float)
    macd_signal = Column(Float)
    macd_hist = Column(Float)
    ema_9 = Column(Float)
    ema_20 = Column(Float)
    ema_50 = Column(Float)
    ema_200 = Column(Float)
    supertrend_direction = Column(String(10))
    supertrend_value = Column(Float)
    adx_14 = Column(Float)
    atr_14 = Column(Float)
    relative_volume = Column(Float)

    __table_args__ = (
        Index("idx_snapshot_lookup", "instrument_id", "timeframe", "timestamp"),
    )


class Strategy(Base):
    __tablename__ = "strategies"

    id = Column(String(50), primary_key=True)  # 'swifttrend_core'
    name = Column(String(100), nullable=False)
    version = Column(String(20), default="1.0.0")
    description = Column(Text)
    is_active = Column(Boolean, default=True)


class TradingSignal(Base):
    __tablename__ = "trading_signals"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    strategy_id = Column(String(50), ForeignKey("strategies.id"), nullable=False)
    instrument_id = Column(String(80), ForeignKey("market_instruments.id"), nullable=False)
    timeframe = Column(String(10), nullable=False)
    signal_type = Column(String(10), nullable=False)  # 'BUY', 'SELL', 'HOLD'
    signal_state = Column(String(15), nullable=False)  # 'PROVISIONAL', 'CONFIRMED'
    signal_score = Column(Float, nullable=False)
    price_at_signal = Column(Float, nullable=False)
    suggested_entry = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target_1 = Column(Float, nullable=False)
    target_2 = Column(Float, nullable=False)
    target_3 = Column(Float, nullable=False)
    risk_per_unit = Column(Float, nullable=False)
    reward_risk_ratio = Column(Float, nullable=False)
    bar_timestamp = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    instrument = relationship("MarketInstrument", back_populates="signals")
    confirmations = relationship("SignalConfirmation", back_populates="signal")


class SignalConfirmation(Base):
    __tablename__ = "signal_confirmations"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    signal_id = Column(BigInteger, ForeignKey("trading_signals.id"), nullable=False)
    indicator_name = Column(String(50), nullable=False)
    status = Column(String(20), nullable=False)  # 'CONFIRMED', 'CONFLICT', 'NEUTRAL'
    score_contribution = Column(Float, nullable=False)
    details = Column(Text)

    signal = relationship("TradingSignal", back_populates="confirmations")


class PaperOrder(Base):
    __tablename__ = "paper_orders"

    id = Column(String(50), primary_key=True)
    signal_id = Column(BigInteger, ForeignKey("trading_signals.id"), nullable=True)
    instrument_id = Column(String(80), ForeignKey("market_instruments.id"), nullable=False)
    side = Column(String(10), nullable=False)  # 'BUY', 'SELL'
    order_type = Column(String(10), default="MARKET")
    quantity = Column(Integer, nullable=False)
    requested_price = Column(Float, nullable=False)
    filled_price = Column(Float, nullable=True)
    slippage = Column(Float, default=0.0)
    status = Column(String(20), default="PENDING")  # 'PENDING', 'FILLED', 'CANCELLED', 'REJECTED'
    rejection_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    filled_at = Column(DateTime, nullable=True)


class PaperPosition(Base):
    __tablename__ = "paper_positions"

    id = Column(String(50), primary_key=True)
    instrument_id = Column(String(80), ForeignKey("market_instruments.id"), nullable=False)
    side = Column(String(10), nullable=False)  # 'LONG', 'SHORT'
    quantity = Column(Integer, nullable=False)
    entry_price = Column(Float, nullable=False)
    current_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target_1 = Column(Float, nullable=False)
    target_2 = Column(Float, nullable=False)
    target_3 = Column(Float, nullable=False)
    unrealized_pnl = Column(Float, default=0.0)
    realized_pnl = Column(Float, default=0.0)
    total_charges = Column(Float, default=0.0)
    status = Column(String(15), default="OPEN")  # 'OPEN', 'CLOSED'
    opened_at = Column(DateTime, default=datetime.utcnow)
    closed_at = Column(DateTime, nullable=True)


class PaperTrade(Base):
    __tablename__ = "paper_trades"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    position_id = Column(String(50), ForeignKey("paper_positions.id"), nullable=False)
    order_id = Column(String(50), ForeignKey("paper_orders.id"), nullable=False)
    instrument_id = Column(String(80), nullable=False)
    side = Column(String(10), nullable=False)
    price = Column(Float, nullable=False)
    quantity = Column(Integer, nullable=False)
    brokerage = Column(Float, default=20.0)
    stt = Column(Float, default=0.0)
    exchange_charges = Column(Float, default=0.0)
    gst = Column(Float, default=0.0)
    sebi_charges = Column(Float, default=0.0)
    stamp_duty = Column(Float, default=0.0)
    net_realized_pnl = Column(Float, default=0.0)
    exit_reason = Column(String(30), nullable=True)
    executed_at = Column(DateTime, default=datetime.utcnow)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id = Column(String(50), primary_key=True)
    strategy_id = Column(String(50), ForeignKey("strategies.id"), nullable=False)
    instrument_id = Column(String(80), nullable=False)
    timeframe = Column(String(10), nullable=False)
    start_date = Column(DateTime, nullable=False)
    end_date = Column(DateTime, nullable=False)
    initial_capital = Column(Float, default=1_000_000.0)
    parameters = Column(Text)  # JSON serialized
    created_at = Column(DateTime, default=datetime.utcnow)


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    run_id = Column(String(50), ForeignKey("backtest_runs.id"), nullable=False)
    total_trades = Column(Integer, default=0)
    winning_trades = Column(Integer, default=0)
    losing_trades = Column(Integer, default=0)
    win_rate_pct = Column(Float, default=0.0)
    net_pnl = Column(Float, default=0.0)
    profit_factor = Column(Float, default=0.0)
    max_drawdown_pct = Column(Float, default=0.0)
    average_rr = Column(Float, default=0.0)
    equity_curve = Column(Text)  # JSON serialized time-series
    trade_logs = Column(Text)  # JSON serialized trades


class Watchlist(Base):
    __tablename__ = "watchlists"

    id = Column(String(50), primary_key=True)
    name = Column(String(100), nullable=False)
    symbols = Column(Text, default="[]")  # JSON list of symbols
    is_default = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class SystemHealthLog(Base):
    __tablename__ = "system_health_logs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    service_name = Column(String(50), nullable=False)
    status = Column(String(20), nullable=False)  # 'HEALTHY', 'DEGRADED', 'DOWN'
    message = Column(Text)
    recorded_at = Column(DateTime, default=datetime.utcnow)
