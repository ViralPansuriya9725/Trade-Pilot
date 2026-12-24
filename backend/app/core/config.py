"""
Application Configuration Settings.
Loaded from environment variables and .env file.
"""

import os
from pathlib import Path
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


_BACKEND_DIR = Path(__file__).resolve().parents[2]
_PROJECT_DIR = _BACKEND_DIR.parent


class Settings(BaseSettings):
    # Project-root .env first, backend/.env overrides; works no matter which folder uvicorn starts from.
    model_config = SettingsConfigDict(
        env_file=(str(_PROJECT_DIR / ".env"), str(_BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App Identity
    APP_NAME: str = "TradePilot"
    APP_ENV: str = "development"
    DEBUG: bool = True
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://127.0.0.1:3000", "*"]
    TIMEZONE: str = "Asia/Kolkata"

    # Market Data Mode
    DATA_PROVIDER: str = "upstox"  # "upstox" or "demo"
    DEMO_MODE: bool = False  # Force demo even when a token is present. Demo is used anyway if no token.

    # Upstox API V3 Credentials
    UPSTOX_CLIENT_ID: Optional[str] = None
    UPSTOX_CLIENT_SECRET: Optional[str] = None
    UPSTOX_REDIRECT_URI: str = "http://127.0.0.1:3000/callback"
    # Optional manual override; normally left blank and filled by the "Connect Upstox" login.
    UPSTOX_ACCESS_TOKEN: Optional[str] = None
    # Optional: another .env holding UPSTOX_API_KEY / UPSTOX_API_SECRET / UPSTOX_REDIRECT_URI
    # (your Upstox developer app), so the keys live in one place.
    UPSTOX_APP_ENV_FILE: Optional[str] = None

    # Where the browser lands after the Upstox login
    FRONTEND_URL: str = "http://localhost:3000"

    # Database & Cache
    DATABASE_URL: str = "sqlite+aiosqlite:///./tradepilot.db"
    REDIS_URL: str = "redis://localhost:6379/0"

    # Paper Trading Controls
    INITIAL_VIRTUAL_CAPITAL: float = 1_000_000.0  # 10 Lakhs INR
    MANUAL_CAPITAL: float = 1_000_000.0           # separate virtual capital for your manual trades (10 Lakhs)
    MAX_RISK_PER_TRADE_PCT: float = 1.0  # 1% per trade
    MAX_CONCURRENT_POSITIONS: int = 5
    MAX_DAILY_LOSS_PCT: float = 0.0  # daily loss stop as % of equity; 0 = off (no daily stop)
    ENABLE_AUTO_PAPER_TRADING: bool = True
    SWIFTTREND_AUTO_TRADE: bool = False  # SwiftTrend flips only show as signals; they don't open trades
    CONSERVATIVE_SLIPPAGE_BPS: float = 5.0  # 5 bps slippage

    # Statutory Charges (Indian Equity/F&O Defaults)
    BROKERAGE_FLAT_INR: float = 20.0
    STT_EQUITY_INTRA_SELL_PCT: float = 0.025  # 0.025% on sell side for intraday equity
    STT_OPTIONS_SELL_PCT: float = 0.125  # 0.125% on premium
    EXCHANGE_TURNOVER_PCT: float = 0.00325
    GST_PCT: float = 18.0  # 18% on (brokerage + exchange charges)
    SEBI_CHARGES_PCT: float = 0.0001
    STAMP_DUTY_BUY_PCT: float = 0.003

    # Auto paper trades go into options only (no shares). Each signal buys these strikes,
    # splitting the per-trade risk budget equally: ATM = at the money, OTM1 = one strike out.
    OPTIONS_ONLY: bool = True
    OPTION_STRIKES: str = "ATM"                     # buy at the money only
    OPTION_STRIKES_CE: Optional[str] = None         # calls override (blank -> OPTION_STRIKES)
    OPTION_STRIKES_PE: Optional[str] = None         # puts override (blank -> OPTION_STRIKES)
    OPTION_SL_PCT: float = 10.0             # stop loss: exit all if price falls this % below entry
    OPTION_TARGET_PCT: float = 20.0         # profit booking: exit all when price rises this % above entry
    OPTION_TRAIL_START_PCT: float = 10.0    # trailing stop starts once the premium is up this % (0 = off)
    OPTION_TRAIL_SL_PCT: float = 10.0       # trailing stop sits this % below the highest premium (0 = off)
    OPTION_CAPITAL_PER_TRADE: float = 50000.0   # fixed ₹ invested per option buy (0 = size by 1% risk)
    CARRY_FORWARD: bool = False             # False = intraday only: every trade squares off the same day
                                            # (True = hold overnight; only expiring options close at OPTION_EOD_EXIT)
    OPTION_EOD_EXIT: str = "15:15"          # NSE: square off (and stop manual buys) at this IST time
    MCX_EOD_EXIT: str = "22:50"             # MCX, intraday only: square off all MCX trades at this IST time
                                            # (before brokers' own MCX intraday square-off, ~23:00)
    MCX_EXPIRY_EXIT: str = "23:00"          # MCX options expiring today are squared off at this IST time
    OPTION_MAX_PRICE_AGE: int = 180         # auto buys: skip an option not traded in the last N seconds (0 = off)
    MCX_MAX_PRICE_AGE: int = 300            # same for the MCX Chandelier's auto buys
    KEEP_MAC_AWAKE: bool = True             # no idle sleep on weekdays between these IST times (lid must stay open)
    KEEP_AWAKE_START: str = "08:55"
    KEEP_AWAKE_END: str = "23:35"
    KEEP_AWAKE_LID_CLOSED: bool = True      # also no sleep with the lid closed in that window (needs setup_lid_awake.sh once)
    KEEP_AWAKE_MIN_BATTERY: int = 20        # off the charger below this %, a closed lid may sleep the Mac again
    ENTRY_START: str = "09:15"              # no automatic entries before this IST time
    ENTRY_CUTOFF: str = "15:00"             # no automatic entries (any strategy) after this IST time

    # Previous-Day-High breakout: buys calls (and puts on a previous-day-low break if enabled)
    PDH_BREAKOUT_ENABLED: bool = True
    PDH_UNIVERSE: str = "FNO"               # "FNO" = scan every F&O stock; "WATCHLIST" = dashboard list only
    PDH_TRADE_PDL_BREAKDOWN: bool = True    # also buy ATM puts when a stock breaks below its previous-day low
    PDH_BUY_STOCK: bool = False             # shares too (ignored while OPTIONS_ONLY=true)
    PDH_STOCK_SL_PCT: float = 0.5
    # Entry filters + exit for PDH option buys (from the Nov 2026 no-look-ahead backtest)
    PDH_MIN_RVOL: float = 1.75              # volume so far today >= this x normal for the time of day (0 = off)
    PDH_MIN_PREMIUM: float = 10.0           # PDH calls and PDL puts: skip options cheaper than this (0 = off)
    PDH_REQUIRE_NIFTY_UP: bool = True       # only buy calls while NIFTY is above its day open
    PDH_STOP_MODE: str = "PREMIUM"             # "SPOT": exit when the stock falls back below PDH; "PREMIUM": OPTION_SL_PCT
    PDH_SPOT_STOP_PCT: float = 0.2          # SPOT stop: stock below previous-day high minus this %
    PDH_TARGET_PCT: float = 20.0            # book the whole option at +this % (PDH trades only)
    PDH_REENTER_AFTER_SL: bool = False      # after a stop-loss exit, buy again on a fresh break of the PDH (off: one buy per stock per day)
    PDH_MAX_ENTRIES_PER_DAY: int = 3        # most buys of one stock per day (first + re-entries)
    # PDL breakdown put buys (Nov 2026 backtest: NIFTY filter hurt puts, 2x volume was steadiest)
    PDL_MIN_RVOL: float = 2.0               # volume filter for PDL puts (0 = off)
    PDL_REQUIRE_NIFTY_DOWN: bool = False    # only buy puts while NIFTY is below its day open

    # Live news panel (NSE filings + market headlines), display only
    NEWS_ENABLED: bool = True
    # Telegram bot (app/notify/telegram.py): updates out, paper trades in. Token from @BotFather, kept in .env only.
    TELEGRAM_ENABLED: bool = True
    TELEGRAM_BOT_TOKEN: str = ""

    # Daily copy of backend/data (trade history, positions, settings) to OneDrive after the close
    ONEDRIVE_BACKUP_ENABLED: bool = True
    ONEDRIVE_BACKUP_DIR: str = ""           # empty: the OneDrive app's folder on this Mac
    BACKUP_TIME: str = "15:45"              # IST, weekdays
    BACKUP_KEEP_DAYS: int = 60              # daily copies older than this are removed
    BLOCK_DEAL_DESKTOP_ALERTS: bool = False  # Mac notification banner for every new block deal (off: listed only)

    # High-volume list on the dashboard (display only, no trades)
    HIGH_VOLUME_MIN_RVOL: float = 1.5       # list stocks trading at least this x their normal volume for the time of day
    HIGH_VOLUME_LIST_SIZE: int = 20         # most stocks shown on each side (calls / puts)

    # High-volume opening-range break: auto option buys (Nov 2026 backtest: +Rs 19.6L/yr, PF 1.20)
    HV_ORB_ENABLED: bool = True             # buy ATM call/put when a 3x-volume stock breaks its 09:15-09:30 range
    HV_ORB_MIN_RVOL: float = 3.0            # volume so far today >= this x normal for the time of day
    # NIFTY rule per side (Oct 2025 - Oct 2026 backtest: calls only +Rs 22.8L, both +Rs 19.3L, off +Rs 18.7L)
    HV_ORB_NIFTY_CALLS: bool = True         # calls only while NIFTY is above its open
    HV_ORB_NIFTY_PUTS: bool = False         # puts only while NIFTY is below its open
    HV_ORB_MIN_PREMIUM: float = 5.0         # skip options cheaper than this (0 = off)
    # New High Volume buys per 5-min candle (0 = no limit); the highest-volume stock goes first and the
    # rest of that candle's signals are skipped for the day. Year backtest: 1 a candle +19.7L, drawdown
    # -2.1L vs no limit +22.8L, -3.4L (7 Dec 2026: four IT calls bought at 09:40, three stopped out).
    HV_ORB_MAX_PER_BAR: int = 1
    HV_BTST_CAPITAL: float = 1_000_000.0    # High Volume trades have their own paper account (data/hv_btst/),
                                            # kept apart from the Paper Trading Terminal since 9 Dec 2026
    HV_ORB_SL_PCT: float = 20.0             # stop loss on the option premium
    HV_ORB_TARGET_PCT: float = 40.0         # target on the option premium: books HV_RUNNER_BOOK_PCT of the lots
    # After the target the rest is a "runner" (Dec 2026 backtest, see paper_trading/runner.py)
    HV_RUNNER_ENABLED: bool = True          # False = sell everything at the target
    HV_RUNNER_BOOK_PCT: float = 50.0        # share of the lots sold at the target (a 1-lot trade sells everything)
    HV_RUNNER_SL_PCT: float = 20.0          # stop loss on the rest moves to this % above the buy price...
    HV_RUNNER_TRAIL_PCT: float = 25.0       # ...then trails this % below the highest premium
    HV_CARRY_RUNNERS: bool = True           # carry runners (only runners) overnight; closed by 15:15 next session
    HV_CARRY_MIN_DAYS: int = 2              # no carry with this many calendar days or fewer to expiry

    # ---- MCX Chandelier Exit (ATR 22 x 3.0 on close, like the TradingView script) on the near-month
    # future of each commodity: Buy -> ATM call, Sell -> ATM put; the opposite signal exits (and
    # reverses). Intraday: squared off at MCX_EOD_EXIT. Paper unless Live Trading is ON with "auto".
    MCX_CE_ENABLED: bool = True
    MCX_CE_CAPITAL: float = 1_000_000.0     # its own paper account (separate from the main auto trades)
    MCX_CE_SYMBOLS: str = "GOLDM,SILVERM,CRUDEOIL"   # GOLD / SILVER lots cost Rs 70k-1.5L+ at ATM
    MCX_CE_TIMEFRAME: str = "15m"           # 5m / 15m / 1h tested: 15m was the only one near profit
    MCX_CE_ATR_LENGTH: int = 22
    MCX_CE_ATR_MULT: float = 3.0
    MCX_CE_USE_CLOSE: bool = True
    MCX_CE_LOTS: int = 1
    MCX_CE_SL_PCT: float = 30.0             # safety stop on the option premium; the opposite signal is the main exit
    MCX_CE_MIN_DAYS_TO_EXPIRY: int = 2      # skip option expiries closer than this (theta)

    # ---- Paper Trading Terminal (main paper account): when a bought position is up HALF_BOOK_GAIN_PCT,
    # book HALF_BOOK_PCT of its lots there and move the stop on the rest to the entry price (break-even).
    # A single lot can't be split: only its stop moves to break-even.
    HALF_BOOK_ENABLED: bool = True
    HALF_BOOK_GAIN_PCT: float = 10.0
    HALF_BOOK_PCT: float = 50.0
    # Terminal only: after the half is booked the rest has no target; it trails OPTION_TRAIL_SL_PCT below
    # its highest price, never below the entry price (or squares off at OPTION_EOD_EXIT)

    # ---- MCX evening range break (PAPER ONLY, its own account): after the 15:00-18:00 range, a 15m
    # close above it and above the EMA buys the ATM call, below both the ATM put; one trade a day each.
    MCX_RB_ENABLED: bool = False            # switched off 8 Dec 2026 (tab removed from the dashboard)
    MCX_RB_CAPITAL: float = 1_000_000.0
    MCX_RB_SYMBOLS: str = "GOLDM,SILVERM,CRUDEOIL"
    MCX_RB_RANGE_START: str = "15:00"
    MCX_RB_RANGE_END: str = "18:00"
    MCX_RB_LAST_ENTRY: str = "21:30"        # last candle close that may buy
    MCX_RB_EXIT: str = "22:30"              # intraday square-off (commodities not in MCX_RB_CARRY_SYMBOLS)
    # Carried overnight instead, until the stop loss (or target, if set) or the option's expiry day
    # (MCX_EXPIRY_EXIT); a later opposite signal buys that side alongside, never closes the carried trade.
    # Dec 2026 backtest, metals: hold until SL +6.98L vs close on opposite signal +6.45L vs intraday +44k;
    # CRUDEOIL better intraday (+28k vs +4k). Empty = every commodity intraday.
    MCX_RB_CARRY_SYMBOLS: str = "GOLDM,SILVERM"
    MCX_RB_EMA: int = 200                   # on 15m candles
    MCX_RB_LOTS: int = 1
    MCX_RB_SL_PCT: float = 20.0             # on the premium; no target
    MCX_RB_MIN_DAYS_TO_EXPIRY: int = 2

    # ---- US Dollar Index (DXY) EMA cross (PAPER ONLY, its own US-dollar account, prices from Yahoo Finance)
    USD_IX_ENABLED: bool = True
    USD_IX_CAPITAL: float = 10_000.0        # $; each contract sets aside $2,500 while open
    USD_IX_TIMEFRAME: str = "30m"           # 5m / 15m / 30m / 1h; 30m was best in the Dec 2026 backtest
    USD_IX_FAST: int = 9                    # EMA
    USD_IX_SLOW: int = 18                   # EMA
    USD_IX_CONTRACTS: int = 1               # $1,000 a point each
    USD_IX_SL_POINTS: float = 0.5           # index points; 0 = none
    USD_IX_TARGET_POINTS: float = 0.0       # index points; 0 = none

    # ---- NIFTY break (PAPER ONLY, its own account): a 15m close beyond both the opening range
    # (09:15-10:15) and the previous day's high / low buys the ATM call / put; each side once a day.
    NIFTY_BK_ENABLED: bool = False          # switched off 4 Dec 2026 (tab removed from the dashboard)
    NIFTY_BK_CAPITAL: float = 1_000_000.0
    NIFTY_BK_RANGE_END: str = "10:15"
    NIFTY_BK_LAST_ENTRY: str = "14:45"      # last candle close that may buy
    NIFTY_BK_EXIT: str = "15:15"
    NIFTY_BK_LOTS: int = 1
    NIFTY_BK_SL_PCT: float = 20.0           # on the premium; no target
    NIFTY_BK_MIN_DAYS_TO_EXPIRY: int = 3

    # ---- NIFTY EMA / SMA crossover (PAPER ONLY, its own account): EMA 9 crossing above the SMA 18
    # on NIFTY candles buys the ATM call (closing a put), crossing below buys the ATM put (closing a call).
    # Oct 2025 - Oct 2026 backtest: 15m +Rs 88k, PF 1.41; 5m and 3m lost money (whipsaws).
    NIFTY_XO_ENABLED: bool = True
    NIFTY_XO_CAPITAL: float = 1_000_000.0
    NIFTY_XO_TIMEFRAME: str = "15m"         # 3m, 5m, 15m, 30m or 1h (the panel choice wins)
    NIFTY_XO_FAST: int = 9                  # EMA length
    NIFTY_XO_SLOW: int = 50                 # SMA length (18 before 11 Dec 2026; 50 won the backtest on 5m)
    NIFTY_XO_FIRST_ENTRY: str = "10:00"     # first candle close that may buy (a cross still closes a trade before it)
    NIFTY_XO_LAST_ENTRY: str = "15:00"      # last candle close that may buy
    NIFTY_XO_EXIT: str = "15:15"            # intraday square-off
    NIFTY_XO_LOTS: int = 1
    NIFTY_XO_SL_PCT: float = 30.0           # safety stop on the premium; the opposite cross is the main exit
    NIFTY_XO_MIN_DAYS_TO_EXPIRY: int = 3

    # Reverse Skips (PAPER ONLY, its own account, data/skip_reverse/): each new skipped PDH call, PDL put or
    # High Volume signal buys the opposite ATM option with that strategy's stop loss and target.
    # 9 Dec 2026 replay: the day's skips taken -Rs 1.25L, reversed +Rs 1.41L (one day only).
    SKIP_REV_ENABLED: bool = False          # off since 25 Dec 2026 (its tab is removed); True trades skips again
    SKIP_REV_CAPITAL: float = 2_500_000.0     # 9 Dec replay needed up to Rs 21.7L at once (09:35)

    # Capital Test (PAPER ONLY, data/capital_test/): the terminal's PDH/PDL signals in two Rs 1.5L accounts,
    # Rs 25,000 a trade max 4 open against Rs 75,000 a trade max 2 open (see paper_trading/capital_test.py)
    CAPITAL_TEST_ENABLED: bool = True
    CAPITAL_TEST_CAPITAL: float = 150_000.0

    # MCX EMA 9 / EMA 18 crossover inside a price range (paper only, its own account, data/mcx_cross/).
    # Dec 2026 backtest, GOLDM + SILVERM held overnight: 1h +5.2L, 30m +3.9L, 15m +3.3L; squared off each
    # night every timeframe lost; CRUDEOIL lost every way. Timeframe and price ranges are picked on the panel.
    MCX_XO_ENABLED: bool = True
    MCX_XO_CAPITAL: float = 1_000_000.0
    MCX_XO_SYMBOLS: str = "GOLDM,SILVERM,CRUDEOIL"   # CRUDEOIL lost in the backtest; added by choice
    MCX_XO_TIMEFRAME: str = "1h"            # 1m, 3m, 5m, 15m, 30m, 1h or 4h (the panel choice wins)
    MCX_XO_FAST: int = 9                    # fast EMA
    MCX_XO_SLOW: int = 50                   # slow line: SMA 50 since 11 Dec 2026 (backtest beat EMA 18 on 1h)
    MCX_XO_SLOW_KIND: str = "sma"           # "sma" or "ema"
    MCX_XO_FIRST_ENTRY: str = "09:30"       # first candle close that may buy (a cross still closes a trade before it)
    MCX_XO_LAST_ENTRY: str = "22:00"        # last candle close that may buy
    MCX_XO_CARRY: bool = True               # hold overnight until the opposite cross, stop loss or expiry day
    MCX_XO_EXIT: str = "22:50"              # same-night square-off when MCX_XO_CARRY is off
    MCX_XO_LOTS: int = 1
    MCX_XO_SL_PCT: float = 30.0             # safety stop on the premium; the opposite cross is the main exit
    MCX_XO_MIN_DAYS_TO_EXPIRY: int = 2

    # SwiftTrend Parameters
    SWIFTTREND_PERIOD: int = 100
    SWIFTTREND_BAND_MULTIPLIER: float = 2.5
    SWIFTTREND_TOLERANCE_MULTIPLIER: float = 2.5

    @property
    def option_strike_steps(self) -> list:
        """OPTION_STRIKES as OTM step counts, e.g. "ATM,OTM1" -> [0, 1]."""
        return self.strike_steps_for(None)

    def strike_steps_for(self, option_type: Optional[str]) -> list:
        """Strikes to buy for "CE"/"PE": OPTION_STRIKES_CE/_PE if set, else OPTION_STRIKES."""
        spec = {"CE": self.OPTION_STRIKES_CE, "PE": self.OPTION_STRIKES_PE}.get(option_type or "") or self.OPTION_STRIKES
        steps = []
        for part in spec.replace(" ", "").upper().split(","):
            if part == "ATM":
                steps.append(0)
            elif part.startswith("OTM") and part[3:].isdigit():
                steps.append(int(part[3:]))
        return sorted(set(steps)) or [0]

    def _read_app_env(self) -> dict:
        values: dict = {}
        if not self.UPSTOX_APP_ENV_FILE:
            return values
        try:
            with open(os.path.expanduser(self.UPSTOX_APP_ENV_FILE), encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        values[k.strip()] = v.strip().strip("'\"")
        except OSError:
            pass
        return values

    def get_upstox_app_credentials(self) -> tuple:
        """(client_id, client_secret, redirect_uri) of your Upstox developer app."""
        ext = self._read_app_env()
        client_id = self.UPSTOX_CLIENT_ID or ext.get("UPSTOX_CLIENT_ID") or ext.get("UPSTOX_API_KEY")
        secret = self.UPSTOX_CLIENT_SECRET or ext.get("UPSTOX_CLIENT_SECRET") or ext.get("UPSTOX_API_SECRET")
        redirect = ext.get("UPSTOX_REDIRECT_URI") or self.UPSTOX_REDIRECT_URI
        return client_id or None, secret or None, redirect

    def get_upstox_token(self) -> Optional[str]:
        """Token from today's "Connect Upstox" login, else the optional manual override."""
        from app.providers.upstox import session_store  # local import: avoids a cycle
        token = session_store.get_token()
        if token:
            return token
        manual = (self.UPSTOX_ACCESS_TOKEN or "").strip().strip("'\"")
        return manual or None

    @property
    def is_upstox_login_configured(self) -> bool:
        client_id, secret, _ = self.get_upstox_app_credentials()
        return bool(client_id and secret)

    @property
    def is_upstox_configured(self) -> bool:
        return self.is_upstox_login_configured or bool(self.get_upstox_token())

    @property
    def use_live_data(self) -> bool:
        return self.is_upstox_configured and not self.DEMO_MODE


settings = Settings()
