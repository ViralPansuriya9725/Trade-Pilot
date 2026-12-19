"""
Pydantic Schemas for Paper Trading, Orders, Positions, and Backtests.
"""

from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class PaperAccountSummary(BaseModel):
    initial_capital: float
    current_equity: float
    available_balance: float
    used_margin: float
    total_invested: float = 0.0     # entry value of open positions (options: premium x qty)
    current_value: float = 0.0      # what those open positions are worth now
    capital_per_trade: float = 0.0  # fixed ₹ per option buy (0 = sized by 1% risk)
    sizing_mode: str = "AMOUNT"     # AMOUNT (₹ per trade) or LOTS (fixed lots per trade)
    lots_per_trade: int = 1
    carried_count: int = 0          # open positions bought on an earlier day
    carried_invested: float = 0.0
    unrealized_pnl: float
    realized_pnl: float
    total_charges_paid: float
    open_positions_count: int
    win_rate_pct: float
    profit_factor: float
    total_trades_count: int
    is_auto_trading_active: bool
    is_circuit_tripped: bool
    today_pnl: float = 0.0          # booked today + today's move on open trades
    today_booked: float = 0.0       # net P&L of exits made today
    today_open_mtm: float = 0.0     # today's move on still-open trades
    today_closed_count: int = 0
    today_wins: int = 0
    today_losses: int = 0


class PaperOrderCreate(BaseModel):
    instrument_id: str
    symbol: str
    side: str  # "BUY", "SELL"
    order_type: str = "MARKET"  # "MARKET", "LIMIT"
    quantity: int
    price: Optional[float] = None
    stop_loss: Optional[float] = None
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    target_3: Optional[float] = None


class PaperPositionSchema(BaseModel):
    id: str
    symbol: str
    side: str  # "LONG", "SHORT"
    quantity: int
    entry_price: float
    current_price: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float
    unrealized_pnl: float
    realized_pnl: float
    total_charges: float
    status: str
    opened_at: datetime
    pnl_pct: float
    invested_amount: float = 0.0
    current_value: float = 0.0
    lot_size: int = 1
    lots: Optional[int] = None
    is_option: bool = False
    strategy: Optional[str] = None
    label: Optional[str] = None        # e.g. "Telegram · my trade"
    expiry: Optional[str] = None          # option expiry, YYYY-MM-DD
    opened_on: Optional[str] = None       # IST trading date the buy was made
    days_held: int = 0                    # calendar days since opened_on
    carried_forward: bool = False         # bought on an earlier day and held overnight
    has_target: bool = True               # False after you remove the target
    manual_levels: bool = False           # target / stop loss changed by you
    spot_stop: Optional[float] = None     # exit when the stock falls to this price
    underlying: Optional[str] = None
    trail_pct: Optional[float] = None     # trailing stop distance below the peak premium
    trail_start_pct: Optional[float] = None
    trailing_active: bool = False         # stop has started trailing
    peak_price: Optional[float] = None
    runner: bool = False                  # High Volume: books part at the target, trails the rest
    runner_active: bool = False           # part already booked; the rest may be carried overnight
    half_booked: bool = False             # half booked at +10%; the stop on the rest is at the entry price
    entry_no: int = 1                     # 2, 3... = re-entry after a stop loss today
    live_status: Optional[str] = None      # LIVE TRADING: FILLED / PARTIAL / BLOCKED / FAILED ... (None = paper only)
    live_filled: int = 0                   # quantity actually held, all live accounts together
    live_detail: Optional[str] = None      # per account, e.g. "Upstox: FILLED 1100 held · Upstox 2: FILLED 1100 held"


class PaperTradeAuditSchema(BaseModel):
    id: int
    position_id: str
    symbol: str
    side: str
    price: float
    quantity: int
    brokerage: float
    stt: float
    exchange_charges: float
    gst: float
    sebi_charges: float
    stamp_duty: float
    total_charges: float
    net_realized_pnl: float
    exit_reason: Optional[str]
    executed_at: datetime


class BacktestRequest(BaseModel):
    symbol: str = "RELIANCE"
    timeframe: str = "1d"
    days_back: int = 1095  # 3 full years by default
    initial_capital: float = 1_000_000.0
    swifttrend_period: int = 100
    swifttrend_band_mult: float = 2.5
    swifttrend_tol_mult: float = 2.5
    confirmation_mode: str = "SWIFTTREND_ONLY"  # "SWIFTTREND_ONLY" or "INDICATOR_CONFIRMATION"
    target_1_r: float = 1.0
    target_2_r: float = 2.0
    target_3_r: float = 3.0


class BacktestSummary(BaseModel):
    id: str
    symbol: str
    timeframe: str
    start_date: datetime
    end_date: datetime
    initial_capital: float
    ending_capital: float
    net_profit: float
    net_profit_pct: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    profit_factor: float
    max_drawdown_pct: float
    average_rr: float
    sharpe_ratio: float = 0.0
    annual_breakdown: Optional[dict] = None
    largest_win: float = 0.0
    largest_loss: float = 0.0
    equity_curve: List[dict]
    trade_logs: List[dict]
