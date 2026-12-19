export type TrendDirection = "BULLISH" | "BEARISH";
export type SignalType = "BUY" | "SELL" | "HOLD";
export type SignalState = "CONFIRMED" | "PROVISIONAL";

export interface MarketStatus {
  exchange: string;
  status: "PRE_MARKET" | "OPEN" | "CLOSED" | "HOLIDAY";
  current_time_ist: string;
  session_date: string;
  is_trading_holiday: boolean;
  data_provider: string;
  provider_connected: boolean;
  is_demo_mode: boolean;
  active_subscriptions_count: number;
}

export interface Quote {
  symbol: string;
  exchange: string;
  ltp: float;
  open: float;
  high: float;
  low: float;
  close: float;
  volume: number;
  vwap: number;
  change_pct: number;
  bid?: number;
  ask?: number;
  timestamp: string;
  data_source: string;
  is_demo: boolean;
  freshness: string;
}

type float = number;

export interface SwiftTrendScannerItem {
  symbol: string;
  exchange: string;
  ltp: number;
  change_pct: number;
  volume: number;
  relative_volume: number;
  swifttrend_direction: TrendDirection;
  swifttrend_avg_line?: number;
  swifttrend_tolerance?: number;
  swifttrend_margin_line?: number;
  latest_signal: SignalType;
  signal_timestamp?: string;
  signal_timeframe: string;
  candle_status: SignalState;
  signal_score: number;
  is_actionable: boolean;
  mtf_bullish_count: number;
  mtf_bearish_count: number;
  rsi?: number;
  macd_hist?: number;
  vwap?: number;
  suggested_entry: number;
  stop_loss: number;
  target_1: number;
  target_2: number;
  target_3: number;
  reward_risk_ratio: number;
}

export interface MTFMatrixRow {
  symbol: string;
  exchange: string;
  ltp: number;
  change_pct: number;
  timeframes: Record<string, string>;
  bullish_count: number;
  bearish_count: number;
  consensus: string;
  latest_flip_timeframe?: string;
}

export interface OptionStrikeData {
  strike_price: number;
  ce_ltp: number;
  ce_change_pct: number;
  ce_volume: number;
  ce_oi: number;
  ce_oi_change: number;
  ce_iv: number;
  ce_delta: number;
  ce_gamma: number;
  ce_theta: number;
  ce_vega: number;
  ce_intrinsic: number;
  ce_time_value: number;

  pe_ltp: number;
  pe_change_pct: number;
  pe_volume: number;
  pe_oi: number;
  pe_oi_change: number;
  pe_iv: number;
  pe_delta: number;
  pe_gamma: number;
  pe_theta: number;
  pe_vega: number;
  pe_intrinsic: number;
  pe_time_value: number;
}

export interface OptionChainResponse {
  underlying_symbol: string;
  underlying_price: number;
  expiry_date: string;
  available_expiries: string[];
  atm_strike: number;
  pcr_oi: number;
  pcr_volume: number;
  max_pain: number;
  strikes: OptionStrikeData[];
  data_source: string;
  is_demo: boolean;
}

export interface CandleResponse {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  avg_line?: number;
  margin_line?: number;
  is_uptrend?: boolean;
  signal?: string;
}

export interface PaperAccountSummary {
  sizing_mode?: string;
  lots_per_trade?: number;
  today_pnl?: number;
  today_booked?: number;
  today_open_mtm?: number;
  today_closed_count?: number;
  today_wins?: number;
  today_losses?: number;
  initial_capital: number;
  current_equity: number;
  available_balance: number;
  used_margin: number;
  total_invested: number;
  capital_per_trade?: number;
  carried_count?: number;
  carried_invested?: number;
  current_value: number;
  unrealized_pnl: number;
  realized_pnl: number;
  total_charges_paid: number;
  open_positions_count: number;
  win_rate_pct: number;
  profit_factor: number;
  total_trades_count: number;
  is_auto_trading_active: boolean;
  is_circuit_tripped: boolean;
}

export interface PaperPosition {
  id: string;
  symbol: string;
  side: "LONG" | "SHORT";
  quantity: number;
  entry_price: number;
  current_price: number;
  stop_loss: number;
  target_1: number;
  target_2: number;
  target_3: number;
  unrealized_pnl: number;
  realized_pnl: number;
  total_charges: number;
  status: string;
  opened_at: string;
  pnl_pct: number;
  invested_amount: number;
  current_value: number;
  lot_size: number;
  lots: number | null;
  is_option: boolean;
  strategy: string | null;
  label?: string | null;
  expiry?: string | null;
  opened_on?: string | null;
  days_held?: number;
  carried_forward?: boolean;
  has_target?: boolean;
  manual_levels?: boolean;
  spot_stop?: number | null;
  underlying?: string | null;
  trail_pct?: number | null;
  trail_start_pct?: number | null;
  trailing_active?: boolean;
  peak_price?: number | null;
  runner?: boolean;
  runner_active?: boolean;
  half_booked?: boolean;
  entry_no?: number;
  live_status?: string | null;
  live_filled?: number;
  live_detail?: string | null;
}

export interface PaperTradeAudit {
  id: number;
  position_id: string;
  symbol: string;
  side: string;
  price: number;
  quantity: number;
  brokerage: number;
  stt: number;
  exchange_charges: number;
  gst: number;
  sebi_charges: number;
  stamp_duty: number;
  total_charges: number;
  net_realized_pnl: number;
  exit_reason?: string;
  executed_at: string;
}

export interface BacktestSummary {
  id: string;
  symbol: string;
  timeframe: string;
  start_date: string;
  end_date: string;
  initial_capital: number;
  ending_capital: number;
  net_profit: number;
  net_profit_pct: number;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate_pct: number;
  profit_factor: number;
  max_drawdown_pct: number;
  average_rr: number;
  sharpe_ratio?: number;
  annual_breakdown?: Record<string, { trades: number; wins: number; win_rate_pct: number; net_pnl: number }>;
  largest_win?: number;
  largest_loss?: number;
  equity_curve: { time: string; equity: number; drawdown: number }[];
  trade_logs: any[];
}
