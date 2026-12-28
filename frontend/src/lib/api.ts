import {
  MarketStatus,
  Quote,
  SwiftTrendScannerItem,
  MTFMatrixRow,
  OptionChainResponse,
  CandleResponse,
  PaperAccountSummary,
  PaperPosition,
  PaperTradeAudit,
} from "@/types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export async function fetchMarketStatus(): Promise<MarketStatus> {
  const res = await fetch(`${API_BASE}/market/status`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch market status");
  return res.json();
}

export async function fetchMarketQuotes(): Promise<Quote[]> {
  const res = await fetch(`${API_BASE}/market/scanner`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch market quotes");
  return res.json();
}

export async function fetchSwiftTrendScanner(
  timeframe: string = "15m",
  signal?: string
): Promise<SwiftTrendScannerItem[]> {
  let url = `${API_BASE}/swifttrend/scanner?timeframe=${timeframe}`;
  if (signal) url += `&filter_signal=${signal}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch SwiftTrend scanner");
  return res.json();
}

export async function fetchSwiftTrendMatrix(): Promise<MTFMatrixRow[]> {
  const res = await fetch(`${API_BASE}/swifttrend/matrix`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch SwiftTrend matrix");
  return res.json();
}

export async function fetchOptionChain(
  symbol: string = "NIFTY",
  expiry?: string
): Promise<OptionChainResponse> {
  let url = `${API_BASE}/options/chain/${symbol}`;
  if (expiry) url += `?expiry_date=${expiry}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch option chain");
  return res.json();
}

export async function fetchChartCandles(
  symbol: string,
  timeframe: string = "15m",
  limit: number = 150
): Promise<CandleResponse[]> {
  const res = await fetch(
    `${API_BASE}/charts/candles/${symbol}?timeframe=${timeframe}&limit=${limit}`,
    { cache: "no-store" }
  );
  if (!res.ok) throw new Error("Failed to fetch chart candles");
  return res.json();
}

/** TradePilot's automatic trades only: manual trades are shown on the Manual Trading tab. */
export async function fetchPaperAccount(): Promise<PaperAccountSummary> {
  const res = await fetch(`${API_BASE}/paper/account?source=auto`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch paper account");
  return res.json();
}

export async function fetchPaperPositions(account: "main" | "manual" = "main"): Promise<PaperPosition[]> {
  const res = await fetch(`${API_BASE}/paper/positions?account=${account}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch paper positions");
  return res.json();
}

export async function fetchPaperTrades(): Promise<PaperTradeAudit[]> {
  const res = await fetch(`${API_BASE}/paper/trades`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch paper trades");
  return res.json();
}

export async function togglePaperPause(): Promise<{ is_paused: boolean; message: string }> {
  const res = await fetch(`${API_BASE}/paper/pause`, { method: "POST" });
  if (!res.ok) throw new Error("Failed to toggle pause");
  return res.json();
}

export async function emergencyCloseAll(): Promise<{ status: string; closed_positions_count: number }> {
  const res = await fetch(`${API_BASE}/paper/close-all`, { method: "POST" });
  if (!res.ok) throw new Error("Failed to close all positions");
  return res.json();
}

export async function exitPosition(
  id: string,
  portion: "all" | "half",
  account: "main" | "manual" = "main"
): Promise<{ status: string; message: string }> {
  const res = await fetch(`${API_BASE}/paper/positions/${encodeURIComponent(id)}/exit?portion=${portion}&account=${account}`, { method: "POST" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || "Exit failed");
  return body;
}

export async function setPositionLevels(
  id: string,
  levels: { target?: number | null; stop_loss?: number | null; no_target?: boolean }
): Promise<{ status: string; message: string }> {
  const res = await fetch(`${API_BASE}/paper/positions/${encodeURIComponent(id)}/levels`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(levels),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || "Could not update levels");
  return body;
}

export interface PdhFilters {
  min_rvol: number;
  min_premium: number;
  require_nifty_up: boolean;
  stop_mode: string;
  spot_stop_pct: number;
  target_pct: number;
  sl_pct: number;
  trail_pct: number;
  trail_start_pct: number;
  reenter_after_sl: boolean;
  max_entries_per_day: number;
  pdl_enabled: boolean;
  pdl_min_rvol: number;
  pdl_require_nifty_down: boolean;
  skipped_today: { time: string; symbol: string; reason: string }[];
}

export async function fetchPdhFilters(): Promise<PdhFilters> {
  const res = await fetch(`${API_BASE}/paper/pdh-filters`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch PDH filters");
  return res.json();
}

export interface HighVolumeRow {
  symbol: string;
  since: string; // IST time it first turned high-volume today
  ltp: number;
  change_pct: number;
  rvol: number;
  volume: number;
  pdh: number | null;
  pdl: number | null;
  level: "Above PDH" | "Below PDL" | "Inside range" | "Levels loading";
  // When it first broke the level today; exact = seen live, otherwise the 5-min bar it happened in
  breakout: { time: string; exact: boolean } | null;
  traded?: boolean; // bought today by the high-volume opening-range-break rule
}

export interface HighVolume {
  min_rvol: number;
  updated: string;
  stocks_tracked: number;
  calls: HighVolumeRow[];
  puts: HighVolumeRow[];
  auto_trade?: { enabled: boolean; min_rvol: number; require_nifty: boolean; nifty_calls?: boolean; nifty_puts?: boolean; sl_pct: number; target_pct: number; min_premium: number; runner?: { book_pct: number; sl_pct: number; trail_pct: number; carry: boolean } | null };
}

export async function fetchHighVolume(): Promise<HighVolume> {
  const res = await fetch(`${API_BASE}/paper/high-volume`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch high-volume list");
  return res.json();
}

export interface McxCeTrade {
  id: string;
  symbol: string;
  expiry?: string | null;
  quantity: number;
  lots: number | null;
  entry_price: number;
  exit_price: number;
  invested: number;
  charges: number;
  net_pnl: number;
  pnl_pct: number;
  exit_reason: string | null;
  opened_at: string;
  closed_at: string;
}

export interface McxCePosition {
  id: string;
  symbol: string;
  expiry?: string | null;
  underlying?: string;
  quantity: number;
  lots: number;
  entry: number;
  ltp: number;
  stop_loss: number;
  target: number | null;
  own_levels: boolean;
  half_booked?: boolean;
  invested: number;
  pnl: number;
  opened_at: string;
  live?: string | null;
}

export interface McxCeSettings {
  mode: "LOTS" | "AMOUNT";
  lots: number;
  amount: number;
  capital: number;
  sl_pct: number;
  target_pct: number;
  expiry_mode: "AUTO" | "NEAREST" | "NEXT";
  min_days: number;
}

/** Set one open trade's own target / stop loss in a strategy account. */
export async function setStrategyLevels(
  account: "mcx-chandelier" | "mcx-range" | "nifty-break" | "nifty-cross" | "mcx-cross" | "skip-reverse" | "capital-test/25k" | "capital-test/75k",
  id: string,
  levels: { target?: number; stop_loss?: number; no_target?: boolean }
): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/${account}/positions/${encodeURIComponent(id)}/levels`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(levels),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not update levels");
  return data;
}

export interface McxAccountData {
  account: {
    capital: number;
    cash: number;
    invested: number;
    open_pnl: number;
    equity: number;
    today_pnl: number;
    today_trades: number;
    total_pnl: number;
    summary: { trades: number; wins: number; losses: number; win_rate_pct: number; net_pnl: number; charges: number;
      best_trade: number; worst_trade: number; profit_factor: number | null };
  };
  positions: McxCePosition[];
  history: McxCeTrade[];
}

export interface McxRangeSymbol {
  symbol: string;
  phase: "WAITING" | "FORMING" | "WATCHING" | "SIGNAL" | "TRADED" | "DONE" | "NO_RANGE" | "ERROR";
  error: string | null;
  future?: string | null;
  price: number | null;
  bar_close: string | null;
  high: number | null;
  low: number | null;
  ema: number | null;
  breaks: { at: string; side: "CE" | "PE"; price: number; agrees: boolean; action: string }[];
  option_expiry?: string | null;
  option_expiries?: string[];
}

/** MCX evening range break: paper only, its own account. */
export interface McxRange extends McxAccountData {
  settings: McxCeSettings;
  enabled: boolean;
  market_open: boolean;
  range_start: string;
  range_end: string;
  last_entry: string;
  exit: string;
  carry_symbols?: string[];
  ema: number;
  symbols: McxRangeSymbol[];
}

export async function fetchMcxRange(): Promise<McxRange> {
  const res = await fetch(`${API_BASE}/paper/mcx-range`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch MCX Range Break");
  return res.json();
}

export async function setMcxRangeSettings(body: Partial<McxCeSettings>): Promise<McxCeSettings & { message: string }> {
  const res = await fetch(`${API_BASE}/paper/mcx-range/settings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not save settings");
  return data;
}

export async function exitMcxRange(id: string): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/mcx-range/positions/${encodeURIComponent(id)}/exit`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

export interface McxCrossSymbol {
  symbol: string;
  error: string | null;
  future: string | null;
  price: number | null;
  fast: number | null;
  slow: number | null;
  trend: "UP" | "DOWN" | null;
  bar_close: string | null;
  range: { low: number | null; high: number | null };
  in_range: boolean | null;
  crosses: { at: string; side: "CE" | "PE"; price: number; fast: number; slow: number; action: string }[];
  option_expiry: string | null;
  option_expiries: string[];
}

export interface McxCross extends McxAccountData {
  settings: McxCeSettings;
  enabled: boolean;
  active: boolean;
  market_open: boolean;
  timeframe: string;
  timeframes: { value: string; backtest: string }[];
  fast: number;
  slow: number;
  slow_kind?: "ema" | "sma";
  carry: boolean;
  first_entry: string;
  last_entry: string;
  exit: string;
  symbols: McxCrossSymbol[];
}

async function postJson<T>(path: string, body: unknown, fail: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || fail);
  return data;
}

export async function fetchMcxCross(): Promise<McxCross> {
  const res = await fetch(`${API_BASE}/paper/mcx-cross`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch MCX EMA Cross");
  return res.json();
}

export const setMcxCrossSettings = (body: Partial<McxCeSettings>) =>
  postJson<McxCeSettings & { message: string }>("/paper/mcx-cross/settings", body, "Could not save settings");
export const setMcxCrossTimeframe = (timeframe: string) =>
  postJson<{ message: string }>("/paper/mcx-cross/timeframe", { timeframe }, "Could not change the timeframe");
export const setMcxCrossRange = (symbol: string, low: number | null, high: number | null) =>
  postJson<{ message: string }>("/paper/mcx-cross/range", { symbol, low, high }, "Could not save the range");
/** The MCX cross panel's Close (exit its trades, no new ones) or Resume. */
export const setMcxCrossActive = (active: boolean) =>
  postJson<{ message: string }>(`/paper/mcx-cross/${active ? "resume" : "close"}`, undefined, "Could not change MCX cross");
export const exitMcxCross = (id: string) =>
  postJson<{ message: string }>(`/paper/mcx-cross/positions/${encodeURIComponent(id)}/exit`, undefined, "Exit failed");

export interface NiftyOiRow {
  at: string;
  side: "CE" | "PE";
  price: number;
  level: number;
  action: string;
  expiry?: string | null;
  level_strike?: number | null;
  oi_now?: number | null;
  oi_30m_ago?: number | null;
  oi_falling?: boolean | null;
  premium_rising?: boolean | null;
  call_wall?: number | null;
  put_wall?: number | null;
  pcr?: number | null;
  oi_error?: string;
  net_pnl: number | null;
  pnl_pct: number | null;
}

/** NIFTY break of the opening range and the previous day: paper only, its own account. */
export interface NiftyBreak extends McxAccountData {
  settings: McxCeSettings;
  enabled: boolean;
  market_open: boolean;
  range_end: string;
  last_entry: string;
  exit: string;
  phase: "CLOSED" | "FORMING" | "WATCHING" | "DONE" | "NO_RANGE" | "ERROR";
  error: string | null;
  price: number | null;
  bar_close: string | null;
  pdh: number | null;
  pdl: number | null;
  orh: number | null;
  orl: number | null;
  upper: number | null;
  lower: number | null;
  breaks: { at: string; side: "CE" | "PE"; price: number; level: number; action: string }[];
  option_expiry?: string | null;
  oi_log: NiftyOiRow[];
}

export async function fetchNiftyBreak(): Promise<NiftyBreak> {
  const res = await fetch(`${API_BASE}/paper/nifty-break`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch NIFTY Break");
  return res.json();
}

export async function setNiftyBreakSettings(body: Partial<McxCeSettings>): Promise<McxCeSettings & { message: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-break/settings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not save settings");
  return data;
}

export async function exitNiftyBreak(id: string): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-break/positions/${encodeURIComponent(id)}/exit`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

/** NIFTY EMA / SMA crossover: paper only, its own account. */
export interface NiftyCrossRuleValues {
  fast: number;
  slow: number;
  first_entry: string;
  last_entry: string;
  exit: string;
}

export interface NiftyCross extends McxAccountData, NiftyCrossRuleValues {
  backtested: NiftyCrossRuleValues;
  is_backtested: boolean;
  settings: McxCeSettings;
  enabled: boolean;
  active: boolean;
  market_open: boolean;
  timeframe: string;
  timeframes?: { value: string; backtest: string }[];
  phase: "CLOSED" | "WATCHING" | "DONE" | "ERROR";
  error: string | null;
  price: number | null;
  ema: number | null;
  sma: number | null;
  trend: "UP" | "DOWN" | null;
  bar_close: string | null;
  crosses: { at: string; side: "CE" | "PE"; price: number; ema: number; sma: number; action: string }[];
  option_expiry?: string | null;
}

export async function fetchNiftyCross(): Promise<NiftyCross> {
  const res = await fetch(`${API_BASE}/paper/nifty-cross`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch NIFTY EMA/SMA Cross");
  return res.json();
}

export async function setNiftyCrossTimeframe(timeframe: string): Promise<{ message: string; timeframe: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-cross/timeframe`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ timeframe }),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? "Could not change the timeframe");
  return res.json();
}

/** EMA / SMA lengths, buying times and square-off of the NIFTY cross. */
export async function setNiftyCrossRules(body: Partial<NiftyCrossRuleValues>): Promise<NiftyCrossRuleValues & { message: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-cross/rules`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the EMA, SMA and times");
  return data;
}

export async function setNiftyCrossSettings(body: Partial<McxCeSettings>): Promise<McxCeSettings & { message: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-cross/settings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not save settings");
  return data;
}

export interface SkipReverseAction {
  at: string;
  symbol: string;
  strategy: "PDH_BREAKOUT" | "PDL_BREAKDOWN" | "HV_ORB";
  skipped: "CE" | "PE";       // what the main account would have bought
  side: "CE" | "PE";          // what this account bought instead
  reason: string;
  group: string;
  option: string | null;
  action: string;
}

export interface SkipReverseRule { sl: number; tgt: number; trail: boolean; min_premium: number }

export interface SkipReverse extends McxAccountData {
  enabled: boolean;
  market_open: boolean;
  entry_start: string;
  entry_cutoff: string;
  exit: string;
  amount: number;
  rules: Record<string, SkipReverseRule>;
  trail: { start: number; sl: number };
  bought_today: number;
  actions: SkipReverseAction[];
  waiting: number;
}

export async function fetchSkipReverse(): Promise<SkipReverse> {
  const res = await fetch(`${API_BASE}/paper/skip-reverse`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch Reverse Skips");
  return res.json();
}

export async function exitSkipReverse(id: string): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/skip-reverse/positions/${encodeURIComponent(id)}/exit`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

/** Capital Test: the terminal's signals in two ₹1.5 lakh paper accounts with different trade sizes. */
export interface CapitalTestStats {
  trades: number; wins: number; losses: number; win_rate_pct: number; net_pnl: number; charges: number;
  best_trade: number; worst_trade: number; profit_factor: number | null; return_pct: number;
  open_count: number; open_pnl: number; total_pnl: number; total_pct: number; avg_win: number; avg_loss: number;
  max_drop: number; max_drop_pct: number; best_day: number; worst_day: number; green_days: number; days: number;
  net_worse_fills: number; signals: number; taken: number; skipped: Record<string, number>; manual_exits: number;
}

export interface CapitalTestResult {
  id?: string; lots?: number; invested?: number; pnl?: number; open?: boolean; skipped?: string; why?: string;
}

export interface CapitalTest {
  enabled: boolean;
  market_open: boolean;
  paused: boolean;
  capital: number;
  exit: string;
  sl_pct: number;
  start: string;
  periods: { key: string; label: string; from: string; to: string; status: string; versions: Record<string, CapitalTestStats> }[];
  signals: { at: string; symbol: string; underlying: string; strategy: string; premium: number; lot_size: number;
    results: Record<string, CapitalTestResult> }[];
  versions: (McxAccountData & { key: "25k" | "75k"; name: string; amount: number; max_open: number })[];
}

export async function fetchCapitalTest(): Promise<CapitalTest> {
  const res = await fetch(`${API_BASE}/paper/capital-test`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch the Capital Test");
  return res.json();
}

export async function exitCapitalTest(version: string, id: string): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/capital-test/${version}/positions/${encodeURIComponent(id)}/exit`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

/** The NIFTY cross panel's Close (exit its trades, no new ones) or Resume. */
export async function setNiftyCrossActive(active: boolean): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-cross/${active ? "resume" : "close"}`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not change NIFTY cross");
  return data;
}

export async function exitNiftyCross(id: string): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/nifty-cross/positions/${encodeURIComponent(id)}/exit`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

export interface SkippedTrade {
  strategy: string;
  symbol: string;
  side: "CALL" | "PUT" | null;
  reason: string;
  first: string;
  last: string;
  count: number;
}

export async function fetchSkippedTrades(): Promise<{ day: string; total: number; by_strategy: Record<string, number>; rows: SkippedTrade[] }> {
  const res = await fetch(`${API_BASE}/paper/skipped`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch skipped trades");
  return res.json();
}

/** One skipped signal replayed on the real option prices it would have bought. */
export interface SkipReplay {
  status: "DONE" | "OPEN" | "REFUSED" | "NOT_TRADED" | "NO_DATA" | "ERROR";
  note?: string;
  option?: string;
  spot?: number;
  entry?: number;
  exit?: number;
  exit_reason?: string;
  exit_time?: string;
  lots?: number;
  quantity?: number;
  invested?: number;          // premium paid x quantity
  net_pnl?: number;
  pnl_pct?: number;
  reverse?: SkipReplay;       // the same skip replayed as the opposite option
}

export interface SkippedReplayRow extends SkippedTrade {
  key: string;
  group: string;
  replay: SkipReplay | null;
}

export interface SkippedReplay {
  day: string;
  updated: string | null;
  running: boolean;
  total: { signals: number; priced: number; wins: number; net_pnl: number; open: number; not_priced: number; invested?: number };
  reverse?: { priced: number; wins: number; net_pnl: number; open: number; invested?: number };
  groups: {
    group: string; trades: number; wins: number; net_pnl: number; open: number;
    rev_trades?: number; rev_wins?: number; rev_net_pnl?: number; rev_open?: number;
  }[];
  rows: SkippedReplayRow[];
}

export async function fetchSkippedReplay(refresh = false): Promise<SkippedReplay> {
  const res = await fetch(`${API_BASE}/paper/skipped/replay${refresh ? "?refresh=true" : ""}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch skipped trade results");
  return res.json();
}

export interface NewsItem {
  id: string;
  source: string;
  kind: "EXCHANGE" | "NEWS" | "BLOCK";
  title: string;
  subject: string;
  summary: string;
  link: string;
  symbols: string[];
  important: boolean;
  routine: boolean;
  block_deal?: boolean;
  time_known?: boolean;
  deal?: { symbol: string; client: string; side: "BUY" | "SELL"; quantity: number; price: number; value_cr: number; date: string };
  published: string;
  seen: string;
  held: string[];
  high_volume: string[];
}

export interface NewsResponse {
  items: NewsItem[];
  sources: Record<string, { source: string; ok: boolean; at?: string; error?: string }>;
  now: string;
}

export async function fetchNews(limit: number = 300): Promise<NewsResponse> {
  const res = await fetch(`${API_BASE}/news?limit=${limit}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch news");
  return res.json();
}

export interface PositionChartLevel {
  kind: "entry" | "sl" | "target" | "ltp";
  label: string;
  price: number;
  pct: number | null;
  approx: boolean;
}

export interface PositionChart {
  view: "option" | "stock";
  title: string;
  symbol: string;
  underlying: string;
  timeframe: string;
  entry_time: number | null;
  candles: { time: number; open: number; high: number; low: number; close: number; volume: number }[];
  levels: PositionChartLevel[];
  note: string;
}

export async function fetchPositionChart(
  id: string,
  view: "option" | "stock",
  timeframe: string,
  account: "main" | "mcx" | "mcxrb" | "nifty" | "niftyxo" | "mcxxo" | "skiprev" | "hvbtst" | "manual" | "cap25k" | "cap75k" = "main"
): Promise<PositionChart> {
  const res = await fetch(`${API_BASE}/paper/positions/${encodeURIComponent(id)}/chart?view=${view}&timeframe=${timeframe}&account=${account}`, {
    cache: "no-store",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not load chart");
  return data;
}

export interface BackupStatus {
  enabled: boolean;
  time: string;
  keep_days: number;
  onedrive: string | null;
  folder: string | null;
  last: { backed_up_at: string; day: string; files: number; folder: string } | null;
  error: string | null;
}

export async function fetchBackupStatus(): Promise<BackupStatus> {
  const res = await fetch(`${API_BASE}/system/backup`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch backup status");
  return res.json();
}

export async function runBackupNow(): Promise<{ files: number; folder: string; backed_up_at: string }> {
  const res = await fetch(`${API_BASE}/system/backup`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Backup failed");
  return data;
}

export interface BrokerAppField {
  key: string;
  label: string;
  secret: boolean;
  has_value: boolean;
}

export interface BrokerInfo {
  id: string;
  name: string;
  default_name?: string;
  login_kind: "oauth" | "token" | "credentials";
  configured: boolean;
  connected: boolean;
  user_name: string | null;
  user_id: string | null;
  expires_at: string | null;
  app_fields: BrokerAppField[];
  redirect_uri: string | null;
  docs_url: string;
  last_error: string | null;
}

export interface BrokersStatus {
  price_source: string;
  active_source: string;
  sources: string[];
  last_used: string | null;
  brokers: BrokerInfo[];
  upstox: { id: string; name: string; default_name?: string; connected: boolean; feed_connected: boolean; user_name: string | null; expires_at: string | null; login_path: string };
}

async function brokerCall<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}/brokers${path}`, {
    cache: "no-store",
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

export const fetchBrokers = () => brokerCall<BrokersStatus>("");
export const saveBrokerApp = (id: string, fields: Record<string, string>) =>
  brokerCall<BrokerInfo>(`/${id}/app`, { method: "POST", body: JSON.stringify({ fields }) });
export const removeBroker = (id: string) => brokerCall<{ removed: string }>(`/${id}/app`, { method: "DELETE" });
export const brokerFormLogin = (id: string, body: { access_token?: string; mpin?: string; totp?: string }) =>
  brokerCall<BrokerInfo & { message: string }>(`/${id}/login`, { method: "POST", body: JSON.stringify(body) });
export const brokerLogout = (id: string) => brokerCall<{ logged_out: string }>(`/${id}/logout`, { method: "POST" });
export const testBrokerQuotes = (id: string) =>
  brokerCall<{ broker: string; quotes: { symbol: string; ltp: number; change_pct: number }[] }>(`/${id}/test`);
export const setPriceSource = (source: string) =>
  brokerCall<BrokersStatus>("/price-source", { method: "POST", body: JSON.stringify({ source }) });
export const brokerLoginUrl = (id: string) => `${API_BASE}/brokers/${id}/login`;
export const renameBroker = (id: string, name: string) =>
  brokerCall<{ id: string; name: string }>(`/${id}/name`, { method: "POST", body: JSON.stringify({ name }) });

export interface SearchHit {
  symbol: string;
  name: string;
  kind: "INDEX" | "STOCK" | "MCX";
  lot_size?: number;
  ltp: number | null;
  change_pct: number | null;
}

export interface OptionLeg {
  ltp: number;
  change_pct: number | null;
  oi: number;
  volume: number;
  iv: number;
  delta: number;
  key: string | null;
}

export interface OptionBoard {
  symbol: string;
  exchange?: "NSE" | "MCX";
  unit?: string;
  spot: number | null;
  atm: number | null;
  expiry: string;
  expiries: string[];
  lot_size: number;
  strikes: { strike: number; ce: OptionLeg; pe: OptionLeg }[];
  defaults: { sl_pct: number; target_pct: number; trail_pct: number };
}

export async function searchSymbols(q: string): Promise<SearchHit[]> {
  const res = await fetch(`${API_BASE}/paper/manual/search?q=${encodeURIComponent(q)}`, { cache: "no-store" });
  if (!res.ok) return [];
  return (await res.json()).results;
}

export async function fetchOptionBoard(symbol: string, expiry?: string, around?: number): Promise<OptionBoard> {
  const params = new URLSearchParams();
  if (expiry) params.set("expiry", expiry);
  if (around) params.set("around", String(around));
  const qs = params.toString() ? `?${params}` : "";
  const res = await fetch(`${API_BASE}/paper/manual/options/${encodeURIComponent(symbol)}${qs}`, { cache: "no-store" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not load options");
  return data;
}

export async function manualOptionBuy(body: {
  symbol: string;
  expiry: string;
  strike: number;
  option_type: "CE" | "PE";
  lots: number;
  sl_pct: number;
  target_pct: number;
  trail: boolean;
}): Promise<{ position_id: string; symbol: string; quantity: number; lots: number; fill_price: number; stop_loss: number; target: number | null }> {
  const res = await fetch(`${API_BASE}/paper/manual/buy`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Paper buy failed");
  return data;
}

export interface LiveIndex {
  symbol: string;
  ltp: number | null;
  prev_close?: number;
  change?: number;
  change_pct?: number;
  time: number;
  freshness?: string;
}

export async function fetchLiveIndices(): Promise<LiveIndex[]> {
  const res = await fetch(`${API_BASE}/market/indices/live`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch indices");
  return (await res.json()).indices;
}

export interface ManualOverviewData {
  capital: number;
  equity: number;
  free_cash: number;
  used: number;
  today: { today_pnl: number; today_booked: number; today_open_mtm: number; today_closed_count: number; today_wins: number; today_losses: number };
  booked_total: number;
  open_pnl: number;
  total_pnl: number;
  open_count: number;
  invested_now: number;
  worth_now: number;
  summary: TradeHistorySummary;
}

export async function fetchManualOverview(): Promise<ManualOverviewData> {
  const res = await fetch(`${API_BASE}/paper/manual/overview`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch manual overview");
  return res.json();
}

export interface LiveOrder {
  event: string;
  at: string;
  symbol?: string;
  strategy?: string;
  qty?: number;
  status?: string;
  note?: string;
  reason?: string;
  avg_price?: number;
  limit_price?: number;
  value?: number;
  tradingsymbol?: string;
  broker?: string;
  brokers?: string[];
}

export type LiveBroker = "zerodha" | "zerodha2" | "upstox" | "upstox2";

export interface LiveAccount {
  id: LiveBroker;
  name: string;
  connected: boolean;
  user: string | null;
}

export interface LiveState {
  settings: { enabled: boolean; broker: LiveBroker; brokers: LiveBroker[]; max_order_value: number; manual: boolean; auto: boolean; mcx: boolean; niftyxo: boolean };
  accounts?: LiveAccount[];
  zerodha_connected: boolean;
  zerodha_user: string | null;
  upstox_connected: boolean;
  upstox_user: string | null;
  upstox2_connected: boolean;
  upstox2_user: string | null;
  names?: Record<string, string>;
  orders: LiveOrder[];
  carry_forward?: boolean;
  carry_runners?: boolean;
  eod_exit?: string;
  mcx_eod_exit?: string;
}

export async function fetchLive(): Promise<LiveState> {
  const res = await fetch(`${API_BASE}/brokers/live`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch live trading status");
  return res.json();
}

export async function setLive(body: {
  enabled?: boolean;
  max_order_value?: number;
  manual?: boolean;
  auto?: boolean;
  mcx?: boolean;
  niftyxo?: boolean;
  broker?: LiveBroker;
  brokers?: LiveBroker[];
}): Promise<LiveState> {
  const res = await fetch(`${API_BASE}/brokers/live`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not change live trading");
  return data;
}

export interface TradeSizing {
  mode: "AMOUNT" | "LOTS";
  amount: number;
  lots: number;
}

export async function setTradeSizing(body: Partial<TradeSizing>): Promise<TradeSizing & { message: string }> {
  const res = await fetch(`${API_BASE}/paper/sizing`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not save trade size");
  return data;
}

export type ExitGroup = "all" | "profit" | "loss" | "carried" | "today";

export async function exitGroup(which: ExitGroup): Promise<{ status: string; closed_positions_count: number }> {
  const res = await fetch(`${API_BASE}/paper/exit-group?which=${which}`, { method: "POST" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || "Exit failed");
  return body;
}

export async function placeManualOrder(order: {
  symbol: string;
  side: string;
  price?: number;
  quantity: number;
}): Promise<any> {
  const res = await fetch(`${API_BASE}/paper/orders`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      instrument_id: `NSE_EQ|${order.symbol}`,
      symbol: order.symbol,
      side: order.side,
      quantity: order.quantity,
      price: order.price,
    }),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || "Failed to place order");
  }
  return res.json();
}

export async function fetchSystemHealth(): Promise<any> {
  const res = await fetch(`${API_BASE}/system/health`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch health");
  return res.json();
}

export interface UpstoxStatus {
  live_mode: boolean;
  login_configured: boolean;
  connected: boolean;
  needs_login: boolean;
  feed_connected: boolean;
  user_name: string | null;
  expires_at: string | null;
  login_path: string;
}

export const UPSTOX_LOGIN_URL = `${API_BASE}/system/upstox/login`;

export async function fetchUpstoxStatus(): Promise<UpstoxStatus> {
  const res = await fetch(`${API_BASE}/system/upstox/status`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch Upstox status");
  return res.json();
}

export interface ClosedTrade {
  id: string;
  symbol: string;
  strategy: string | null;
  label?: string | null;
  is_option: boolean;
  side: "LONG" | "SHORT";
  quantity: number;
  lot_size: number;
  lots: number | null;
  entry_price: number;
  exit_price: number;
  invested: number;
  gross_pnl: number;
  charges: number;
  net_pnl: number;
  pnl_pct: number;
  exit_reason: string | null;
  exits: { reason: string; quantity: number; price: number }[];
  opened_at: string;
  closed_at: string | null;
}

export interface TradeHistorySummary {
  trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  net_pnl: number;
  total_invested: number;
  charges: number;
  best_trade: number;
  worst_trade: number;
  profit_factor: number | null;
}

export interface DailyPnl {
  date: string;
  trades: number;
  wins: number;
  losses: number;
  net_pnl: number;
  charges: number;
  invested: number;
  cumulative: number;
}

export interface HistoryAccountPnl {
  open_pnl: number;
  open_count: number;
  account_pnl: number;
  initial_capital: number;
  today_pnl: number;
  today_booked: number;
  today_open_mtm: number;
}

export type SourceSummary = TradeHistorySummary & { open_count: number; open_pnl: number };

export async function fetchTradeHistory(
  days: number = 0,
  source: "all" | "auto" | "manual" = "all",
  account: "main" | "manual" = "main"
): Promise<{
  summary: TradeHistorySummary;
  trades: ClosedTrade[];
  daily: DailyPnl[];
  account: HistoryAccountPnl;
  by_source?: { auto: SourceSummary; manual: SourceSummary };
  by_strategy?: StrategySideSummary[];
}> {
  const res = await fetch(`${API_BASE}/paper/history?days=${days}&source=${source}&account=${account}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch trade history");
  return res.json();
}

// ---- Most-active stock options (calls / puts traded the most, nearest expiry)
export interface ActiveOption {
  underlying: string;
  type: "CE" | "PE";
  strike: number;
  symbol: string;
  key: string;
  ltp: number;
  change_pct: number | null;
  volume: number;
  lots: number;
  lot_size: number;
  turnover: number;
  oi: number;
  oi_lots: number;
  buy_pct: number | null;
  spot: number | null;
  moneyness: "ITM" | "ATM" | "OTM" | null;
  live?: boolean;
}

export interface MostActive {
  sort: "volume" | "turnover" | "oi";
  expiry: string | null;
  scanned_at: string | null;
  contracts_traded: number;
  calls_lots: number;
  puts_lots: number;
  pcr_volume: number | null;
  calls: ActiveOption[];
  puts: ActiveOption[];
  error: string | null;
  streaming?: number;
  feed_connected?: boolean;
}

export async function fetchMostActive(sort: string, limit = 20, refresh = false): Promise<MostActive> {
  const res = await fetch(`${API_BASE}/options/most-active?sort=${sort}&limit=${limit}${refresh ? "&refresh=true" : ""}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed to fetch most-active options");
  return res.json();
}

// ---- High Volume BTST panel
export interface HvBtstSettings {
  runner: boolean;
  carry: boolean;
  sl_pct: number;
  target_pct: number;
  book_pct: number;
  runner_sl_pct: number;
  trail_pct: number;
  min_days: number;
}

export interface HvBtstRow {
  id: string;
  symbol: string;
  stage: "CARRIED" | "RUNNER" | "FULL" | "NO_SPLIT";
  quantity: number;
  initial_quantity: number;
  lots: number;
  book_lots: number;
  entry: number;
  ltp: number;
  change_pct: number;
  stop_loss: number;
  target: number | null;
  peak: number | null;
  trail_pct: number | null;
  expiry: string | null;
  days_to_expiry: number | null;
  carry_tonight: boolean;
  carry_ok: boolean;
  exit_day: string | null;
  opened_at: string;
  booked: number;
  open_pnl: number;
  live: string | null;
}

export interface HvBtst {
  enabled: boolean;
  active: boolean;
  min_rvol: number;
  require_nifty: boolean;
  nifty_calls?: boolean;
  nifty_puts?: boolean;
  eod_exit: string;
  market_open: boolean;
  settings: HvBtstSettings;
  today: { today_pnl: number; today_booked: number; today_open_mtm: number; today_closed_count: number };
  summary: TradeHistorySummary;
  invested: number;
  open_pnl: number;
  booked_open: number;
  positions: HvBtstRow[];
  history: ClosedTrade[];
  account?: McxAccountData["account"];   // its own paper account, apart from the Paper Trading Terminal
}

/** The Paper Trading Terminal's Close (exit every trade in the main account, no new ones) or Resume. */
export async function fetchTerminalPanel(): Promise<{ active: boolean; open: number }> {
  const res = await fetch(`${API_BASE}/paper/terminal/panel`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch terminal state");
  return res.json();
}

export async function setTerminalActive(active: boolean): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/terminal/${active ? "resume" : "close"}`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not change the Paper Trading Terminal");
  return data;
}

/** The High Volume BTST panel's Close (exit its trades, no new buys) or Resume. */
export async function setHvBtstActive(active: boolean): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/hv-btst/${active ? "resume" : "close"}`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not change High Volume BTST");
  return data;
}

export async function exitHvBtst(id: string, portion: "all" | "half" = "all"): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/paper/hv-btst/positions/${encodeURIComponent(id)}/exit?portion=${portion}`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

export async function fetchHvBtst(): Promise<HvBtst> {
  const res = await fetch(`${API_BASE}/paper/hv-btst`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch High Volume BTST");
  return res.json();
}

export async function setHvBtstSettings(body: Partial<HvBtstSettings>): Promise<HvBtstSettings & { message: string }> {
  const res = await fetch(`${API_BASE}/paper/hv-btst/settings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not save settings");
  return data;
}

export interface StrategySideSummary {
  strategy: string;
  side: string;
  label: string;
  trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  net_pnl: number;
  profit_factor: number | null;
}

// ---- USD EMA cross on DXY, Bitcoin and gold: each its own US-dollar paper account (paper only)
export type UsdMarket = "nq" | "btc" | "eth" | "xau";
const mk = (m?: UsdMarket) => `instrument=${m ?? "nq"}`;
export interface UsdIndexCross { at: string; side: "LONG" | "SHORT"; price: number; action: string }
export interface UsdIndexPosition {
  id: string; side: "LONG" | "SHORT"; contracts: number; entry_price: number; stop_loss: number | null; target: number | null;
  opened_at: string; fees: number; current_price: number | null; pnl: number | null;
  invested: number; entry_value: number; value: number | null;
  peak?: number; trailing?: boolean; trail_points?: number; trail_start_points?: number;
}
export interface UsdIndexTrade {
  id: string; side: "LONG" | "SHORT"; contracts: number; entry_price: number; exit_price: number; opened_at: string;
  closed_at: string; exit_reason: string; fees: number; pnl: number;
  invested: number; entry_value: number; return_pct: number | null;
}
export interface UsdIndexSettings {
  contracts: number; sl_points: number; target_points: number; trail_start_points: number; trail_points: number; capital: number;
}
export interface UsdIndex {
  enabled: boolean; active: boolean; market_open: boolean; instrument: UsdMarket; symbol: string; name: string; source: string; contract: string;
  hours: string; decimals: number; max_points: number; live: boolean; price: number | null; data_time: string | null;
  fast_len: number; slow_len: number; slow_kind?: "ema" | "sma"; fast: number | null; slow: number | null; trend: "UP" | "DOWN" | null;
  bar_close: string | null; error: string | null; timeframe: string; timeframes: { value: string; backtest: string }[];
  settings: UsdIndexSettings; point_value: number; fee: number; margin: number; crosses: UsdIndexCross[];
  sat_out: "LONG" | "SHORT" | null; last_join: { at: string; action: string; side?: "LONG" | "SHORT" } | null;
  account: { capital: number; balance: number; equity: number; free_cash: number; invested: number; exposure: number;
             realized: number; unrealized: number;
             today: number; trades: number; win_rate: number | null };
  positions: UsdIndexPosition[]; history: UsdIndexTrade[];
}

export interface UsdIndexChartData {
  tf: string;
  live: boolean;
  live_source: string | null;
  basis: number | null;
  fast_len: number;
  slow_len: number;
  slow_kind?: "ema" | "sma";
  price: number;
  data_time: string;
  bars: { time: number; open: number; high: number; low: number; close: number }[];
  fast: { time: number; value: number }[];
  slow: { time: number; value: number }[];
  crosses: { time: number; side: "LONG" | "SHORT"; price: number }[];
  positions: { side: "LONG" | "SHORT"; entry: number; stop_loss: number | null; target: number | null; contracts: number }[];
}

export async function fetchUsdIndexChart(tf?: string, market?: UsdMarket): Promise<UsdIndexChartData> {
  const res = await fetch(`${API_BASE}/usd-index/chart?${mk(market)}${tf ? `&tf=${encodeURIComponent(tf)}` : ""}`, { cache: "no-store" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Chart unavailable");
  return data;
}

export async function fetchUsdIndex(market?: UsdMarket): Promise<UsdIndex> {
  const res = await fetch(`${API_BASE}/usd-index?${mk(market)}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch USD Index");
  return res.json();
}

export async function setUsdIndexSettings(
  body: Partial<UsdIndexSettings & { timeframe: string }>,
  market?: UsdMarket,
): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/usd-index/settings?${mk(market)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not save settings");
  return data;
}

/** Close a USD market from its panel (exit its trades, take no new ones), or let it trade again. */
export async function setUsdMarketActive(market: UsdMarket, active: boolean): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/usd-index/${active ? "resume" : "close"}?${mk(market)}`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not change this market");
  return data;
}

export async function exitUsdIndex(id: string, market?: UsdMarket): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/usd-index/positions/${encodeURIComponent(id)}/exit?${mk(market)}`, { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Exit failed");
  return data;
}

// ---- Telegram bot
export interface TelegramStatus {
  configured: boolean; running: boolean; paired: boolean; pair_code: string | null; bot: string | null;
  alerts: { key: string; label: string; on: boolean }[]; sent: number; error: string | null;
  orders?: { no: number; text: string; expires: string }[];
  panels?: { key: string; label: string; on: boolean }[];
}
async function tgCall(path: string, init?: RequestInit) {
  const res = await fetch(`${API_BASE}/telegram${path}`, { cache: "no-store", ...init });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Telegram request failed");
  return data;
}
export const fetchTelegram = (): Promise<TelegramStatus> => tgCall("");
export const setTelegramAlert = (key: string, on: boolean): Promise<TelegramStatus> =>
  tgCall("/alerts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, on }) });
export const saveTelegramToken = (token: string): Promise<TelegramStatus> =>
  tgCall("/token", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
export const setTelegramPanel = (key: string, on: boolean): Promise<TelegramStatus> =>
  tgCall("/panels", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, on }) });
export const sendTelegramTest = () => tgCall("/test", { method: "POST" });
export const unpairTelegram = () => tgCall("/unpair", { method: "POST" });

/** Calls of a Telegram channel (Arjun Options) or WhatsApp group (Best in Business), followed as paper trades. */
export type CallSource = "arjun" | "bib";

export interface ArjunTrade {
  id: string;
  contract: string;
  called_at: string;
  call_price: number;
  stop_loss: number;
  target: number | null;
  status: "OPEN" | "WAITING" | "NO_PRICE" | "CLOSED" | "SKIPPED";
  reason: string;
  qty?: number;
  expiry?: string;
  buy_price?: number;
  bought_at?: string;
  sold_at?: string;
  price?: number;
  price_at?: string;
  price_source?: "live" | "minute";
  invested?: number;
  charges?: number;
  net?: number;
  net_pct?: number;
  exit_line?: number | null;
}

export interface ArjunData {
  as_of: string;
  auto_exit: boolean;
  open: ArjunTrade[];
  closed: ArjunTrade[];
  summary: {
    open_count: number; open_net: number; invested: number; today_net: number;
    closed_count: number; closed_net: number; wins: number; win_rate: number | null;
  };
}

export async function fetchArjun(source: CallSource): Promise<ArjunData> {
  const res = await fetch(`${API_BASE}/${source}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch the calls");
  return res.json();
}

export async function addArjunMessages(source: CallSource, text: string, at?: string):
  Promise<{ added: number; already_there: number; ignored: number; problems: string[] }> {
  const res = await fetch(`${API_BASE}/${source}/messages`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, at: at || null }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not add the message");
  return data;
}

export async function removeArjunCall(source: CallSource, id: string): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/${source}/calls/${encodeURIComponent(id)}`, { method: "DELETE" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Could not remove the call");
  return data;
}
