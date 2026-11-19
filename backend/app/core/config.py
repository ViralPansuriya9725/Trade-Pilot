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
    MAX_RISK_PER_TRADE_PCT: float = 1.0  # 1% per trade
    MAX_CONCURRENT_POSITIONS: int = 5
    MAX_DAILY_LOSS_PCT: float = 3.0  # 3% daily circuit breaker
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
    CARRY_FORWARD: bool = True              # hold buys overnight; only expiring options are closed at OPTION_EOD_EXIT
    OPTION_EOD_EXIT: str = "15:15"          # square off all option positions at this IST time
    ENTRY_START: str = "09:15"              # no automatic entries before this IST time
    ENTRY_CUTOFF: str = "15:00"             # no automatic entries (any strategy) after this IST time

    # Previous-Day-High breakout: buys calls (and puts on a previous-day-low break if enabled)
    PDH_BREAKOUT_ENABLED: bool = True
    PDH_UNIVERSE: str = "FNO"               # "FNO" = scan every F&O stock; "WATCHLIST" = dashboard list only
    PDH_TRADE_PDL_BREAKDOWN: bool = False
    PDH_BUY_STOCK: bool = False             # shares too (ignored while OPTIONS_ONLY=true)
    PDH_STOCK_SL_PCT: float = 0.5
    # Entry filters + exit for PDH option buys (from the Nov 2026 no-look-ahead backtest)
    PDH_MIN_RVOL: float = 1.75              # volume so far today >= this x normal for the time of day (0 = off)
    PDH_MIN_PREMIUM: float = 10.0           # skip options cheaper than this (0 = off)
    PDH_REQUIRE_NIFTY_UP: bool = True       # only buy calls while NIFTY is above its day open
    PDH_STOP_MODE: str = "PREMIUM"             # "SPOT": exit when the stock falls back below PDH; "PREMIUM": OPTION_SL_PCT
    PDH_SPOT_STOP_PCT: float = 0.2          # SPOT stop: stock below previous-day high minus this %
    PDH_TARGET_PCT: float = 20.0            # book the whole option at +this % (PDH trades only)
    PDH_REENTER_AFTER_SL: bool = True       # after a stop-loss exit, buy again on a fresh break of the PDH
    PDH_MAX_ENTRIES_PER_DAY: int = 3        # most buys of one stock per day (first + re-entries)

    # MCX crude oil evening breakout (paper only; best setup in crude_backtest.py, Jul-Nov 2026)
    CRUDE_ENABLED: bool = True
    CRUDE_UNDERLYING: str = "CRUDEOILM"     # mini future, 10 barrels per lot (CRUDEOIL = 100)
    CRUDE_LOTS: int = 1
    CRUDE_RANGE_END: str = "18:00"          # range = today's high/low before this IST time
    CRUDE_LAST_ENTRY: str = "22:30"         # no new crude entries after this
    CRUDE_EXIT: str = "23:20"               # square off before the MCX close (23:30 Nov-Mar, 23:55 Mar-Nov)
    CRUDE_ATR_MULT: float = 1.5             # stop = entry -/+ this x ATR(14) of 15-min bars
    CRUDE_ROLL_DAYS: int = 2                # switch to the next month's future this many days before expiry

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
