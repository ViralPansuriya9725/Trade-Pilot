"""
Labelled DEMO Market Data Provider.
Provides dynamic, mathematically consistent market structure, historical candles,
and option chains when live credentials are not present.
Every field is explicitly tagged with is_demo=True and data_source="DEMO".
"""

from typing import List, Dict, Optional, Any
from datetime import datetime, timedelta
import math
import random
import pytz

from app.providers.base import MarketDataProvider
from app.schemas.market import (
    QuoteSchema,
    InstrumentSchema,
    MarketStatusSchema,
    OptionChainResponse,
    OptionStrikeData,
)
from app.strategies.swifttrend.models import CandleBar
from app.options.greeks import BlackScholesGreeks
from app.options.option_chain_engine import OptionChainEngine

IST = pytz.timezone("Asia/Kolkata")

DEMO_EQUITIES = [
    {"symbol": "NIFTY", "name": "Nifty 50 Index", "base_price": 24350.0, "segment": "INDEX", "lot": 50},
    {"symbol": "BANKNIFTY", "name": "Nifty Bank Index", "base_price": 52100.0, "segment": "INDEX", "lot": 15},
    {"symbol": "RELIANCE", "name": "Reliance Industries Ltd", "base_price": 2985.0, "segment": "EQUITY", "lot": 250},
    {"symbol": "TCS", "name": "Tata Consultancy Services Ltd", "base_price": 3840.0, "segment": "EQUITY", "lot": 175},
    {"symbol": "INFY", "name": "Infosys Ltd", "base_price": 1820.0, "segment": "EQUITY", "lot": 400},
    {"symbol": "HDFCBANK", "name": "HDFC Bank Ltd", "base_price": 1680.0, "segment": "EQUITY", "lot": 550},
    {"symbol": "ICICIBANK", "name": "ICICI Bank Ltd", "base_price": 1245.0, "segment": "EQUITY", "lot": 700},
    {"symbol": "SBIN", "name": "State Bank of India", "base_price": 815.0, "segment": "EQUITY", "lot": 750},
    {"symbol": "BHARTIARTL", "name": "Bharti Airtel Ltd", "base_price": 1560.0, "segment": "EQUITY", "lot": 475},
    {"symbol": "ITC", "name": "ITC Ltd", "base_price": 475.0, "segment": "EQUITY", "lot": 1600},
    {"symbol": "LT", "name": "Larsen & Toubro Ltd", "base_price": 3520.0, "segment": "EQUITY", "lot": 150},
    {"symbol": "AXISBANK", "name": "Axis Bank Ltd", "base_price": 1180.0, "segment": "EQUITY", "lot": 625},
    {"symbol": "TATAMOTORS", "name": "Tata Motors Ltd", "base_price": 940.0, "segment": "EQUITY", "lot": 700},
    {"symbol": "MARUTI", "name": "Maruti Suzuki India Ltd", "base_price": 11200.0, "segment": "EQUITY", "lot": 50},
    {"symbol": "SUNPHARMA", "name": "Sun Pharmaceutical Industries Ltd", "base_price": 1760.0, "segment": "EQUITY", "lot": 350},
    {"symbol": "BAJFINANCE", "name": "Bajaj Finance Ltd", "base_price": 6850.0, "segment": "EQUITY", "lot": 125},
    {"symbol": "TITAN", "name": "Titan Company Ltd", "base_price": 3320.0, "segment": "EQUITY", "lot": 175},
]


class DemoMarketDataProvider(MarketDataProvider):
    def __init__(self):
        self._connected: bool = True
        self._prices: Dict[str, float] = {item["symbol"]: item["base_price"] for item in DEMO_EQUITIES}
        self._day_opens: Dict[str, float] = {
            item["symbol"]: round(item["base_price"] * (1.0 + random.uniform(-0.005, 0.005)), 2)
            for item in DEMO_EQUITIES
        }

    async def connect(self) -> bool:
        self._connected = True
        return True

    async def disconnect(self) -> None:
        self._connected = False

    async def authenticate(self) -> bool:
        return True

    async def get_instruments(self) -> List[InstrumentSchema]:
        return [
            InstrumentSchema(
                id=f"NSE_EQ|{item['symbol']}",
                symbol=item["symbol"],
                name=item["name"],
                exchange="NSE",
                segment=item["segment"],
                lot_size=item["lot"],
                tick_size=0.05,
                is_fno_eligible=True,
            )
            for item in DEMO_EQUITIES
        ]

    async def get_quotes(self, symbols: List[str]) -> Dict[str, QuoteSchema]:
        now = datetime.now(IST)
        quotes: Dict[str, QuoteSchema] = {}

        for sym in symbols:
            base = self._prices.get(sym, 1000.0)
            # Add micro oscillation simulating live ticks
            oscillation = random.uniform(-0.002, 0.002) * base
            ltp = round(base + oscillation, 2)
            open_p = self._day_opens.get(sym, ltp)
            change_pct = round(((ltp - open_p) / open_p) * 100.0, 2)

            high_p = round(max(open_p, ltp) * 1.008, 2)
            low_p = round(min(open_p, ltp) * 0.992, 2)
            vol = random.randint(250000, 1500000)
            vwap = round((open_p + high_p + low_p + ltp) / 4.0, 2)

            quotes[sym] = QuoteSchema(
                symbol=sym,
                exchange="NSE",
                ltp=ltp,
                open=open_p,
                high=high_p,
                low=low_p,
                close=ltp,
                volume=vol,
                vwap=vwap,
                change_pct=change_pct,
                bid=round(ltp - 0.05, 2),
                ask=round(ltp + 0.05, 2),
                timestamp=now,
                data_source="DEMO",
                is_demo=True,
                freshness="LIVE",
            )

        return quotes

    async def subscribe_ticks(self, symbols: List[str]) -> bool:
        return True

    async def unsubscribe_ticks(self, symbols: List[str]) -> bool:
        return True

    async def get_historical_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        to_date: Optional[datetime] = None
    ) -> List[CandleBar]:
        base_price = self._prices.get(symbol, 2000.0)
        end_time = to_date or datetime.now(IST)
        candles: List[CandleBar] = []

        if timeframe in ("1d", "1w"):
            # Multi-year daily candles aligned to actual exchange business days (skipping weekends)
            curr_dt = end_time.replace(hour=9, minute=15, second=0, microsecond=0)
            business_dates: List[datetime] = []
            check_date = curr_dt
            while len(business_dates) < limit:
                # 0 = Monday, 4 = Friday, 5 = Saturday, 6 = Sunday
                if check_date.weekday() < 5:
                    business_dates.append(check_date)
                check_date -= timedelta(days=1)
            business_dates.reverse()

            # Starting price 3 years ago (e.g. 70% of current price reflecting long-term macro trend)
            curr_p = base_price * 0.72

            for i, dt in enumerate(business_dates):
                # 3-Year Macro Market Cycles:
                # Cycle 1 (Bars 0-250 / Year 1): Bullish expansion
                # Cycle 2 (Bars 250-450 / Year 2): Volatility, dip, and breakout
                # Cycle 3 (Bars 450-750 / Year 3): Two-way consolidation and trend legs
                cycle_drift = math.sin(i / 35.0) * (base_price * 0.0035) + (base_price * 0.00038)
                noise = random.uniform(-0.012, 0.012) * base_price
                open_p = curr_p
                close_p = open_p + cycle_drift + noise
                high_p = max(open_p, close_p) + abs(random.uniform(0.003, 0.015) * base_price)
                low_p = min(open_p, close_p) - abs(random.uniform(0.003, 0.015) * base_price)
                vol = random.randint(500000, 3500000)

                candles.append(CandleBar(
                    timestamp=dt,
                    open=round(open_p, 2),
                    high=round(high_p, 2),
                    low=round(low_p, 2),
                    close=round(close_p, 2),
                    volume=vol,
                    is_closed=True
                ))
                curr_p = close_p

            if candles:
                candles[-1].close = self._prices.get(symbol, base_price)
            return candles

        # Intraday intervals (1m, 3m, 5m, 15m, 30m, 1h, 4h)
        minutes_map = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
        step_min = minutes_map.get(timeframe, 5)
        curr_p = base_price * 0.94

        for i in range(limit):
            t = end_time - timedelta(minutes=step_min * (limit - i))
            drift = math.sin(i / 15.0) * (base_price * 0.003)
            noise = random.uniform(-0.002, 0.002) * base_price
            open_p = curr_p
            close_p = open_p + drift + noise
            high_p = max(open_p, close_p) + abs(random.uniform(0.001, 0.004) * base_price)
            low_p = min(open_p, close_p) - abs(random.uniform(0.001, 0.004) * base_price)
            vol = random.randint(5000, 50000)

            candles.append(CandleBar(
                timestamp=t,
                open=round(open_p, 2),
                high=round(high_p, 2),
                low=round(low_p, 2),
                close=round(close_p, 2),
                volume=vol,
                is_closed=True
            ))
            curr_p = close_p

        if candles:
            candles[-1].close = self._prices.get(symbol, base_price)
        return candles

    async def get_option_chain(
        self,
        underlying_symbol: str,
        expiry_date: Optional[str] = None
    ) -> OptionChainResponse:
        spot = self._prices.get(underlying_symbol, 24350.0 if underlying_symbol == "NIFTY" else 52100.0)
        strike_step = 50.0 if underlying_symbol == "NIFTY" else (100.0 if underlying_symbol == "BANKNIFTY" else 20.0)

        atm_strike = round(spot / strike_step) * strike_step
        expiry_str = expiry_date or (datetime.now(IST) + timedelta(days=4)).strftime("%Y-%m-%d")

        strikes_list: List[OptionStrikeData] = []
        # Generate 15 strikes above and 15 strikes below ATM
        for idx in range(-15, 16):
            strike = atm_strike + (idx * strike_step)
            tte_years = 4.0 / 365.0  # 4 days to expiry
            iv = 0.13 + abs(idx) * 0.003  # Realistic volatility smile

            ce_ltp = BlackScholesGreeks.calculate_price("CE", spot, strike, tte_years, 0.07, iv)
            pe_ltp = BlackScholesGreeks.calculate_price("PE", spot, strike, tte_years, 0.07, iv)

            ce_delta, ce_gamma, ce_theta, ce_vega = BlackScholesGreeks.calculate_greeks("CE", spot, strike, tte_years, 0.07, iv)
            pe_delta, pe_gamma, pe_theta, pe_vega = BlackScholesGreeks.calculate_greeks("PE", spot, strike, tte_years, 0.07, iv)

            # Realistic OI concentration near ATM
            dist = abs(idx)
            base_oi = max(5000, int(150000 / (1.0 + dist * 0.4)))
            ce_oi = int(base_oi * (1.1 if idx > 0 else 0.9))
            pe_oi = int(base_oi * (1.1 if idx < 0 else 0.9))

            strikes_list.append(OptionStrikeData(
                strike_price=strike,
                ce_ltp=round(max(0.05, ce_ltp), 2),
                ce_change_pct=round(random.uniform(-15.0, 15.0), 2),
                ce_volume=int(ce_oi * 0.6),
                ce_oi=ce_oi,
                ce_oi_change=int(ce_oi * random.uniform(-0.1, 0.15)),
                ce_iv=round(iv * 100.0, 2),
                ce_delta=ce_delta,
                ce_gamma=ce_gamma,
                ce_theta=ce_theta,
                ce_vega=ce_vega,
                ce_intrinsic=round(max(0.0, spot - strike), 2),
                ce_time_value=round(max(0.0, ce_ltp - max(0.0, spot - strike)), 2),
                pe_ltp=round(max(0.05, pe_ltp), 2),
                pe_change_pct=round(random.uniform(-15.0, 15.0), 2),
                pe_volume=int(pe_oi * 0.6),
                pe_oi=pe_oi,
                pe_oi_change=int(pe_oi * random.uniform(-0.1, 0.15)),
                pe_iv=round(iv * 100.0, 2),
                pe_delta=pe_delta,
                pe_gamma=pe_gamma,
                pe_theta=pe_theta,
                pe_vega=pe_vega,
                pe_intrinsic=round(max(0.0, strike - spot), 2),
                pe_time_value=round(max(0.0, pe_ltp - max(0.0, strike - spot)), 2),
            ))

        pcr_oi, pcr_vol = OptionChainEngine.calculate_pcr(strikes_list)
        max_pain = OptionChainEngine.calculate_max_pain(strikes_list)

        expiries = [
            (datetime.now(IST) + timedelta(days=4)).strftime("%Y-%m-%d"),
            (datetime.now(IST) + timedelta(days=11)).strftime("%Y-%m-%d"),
            (datetime.now(IST) + timedelta(days=18)).strftime("%Y-%m-%d"),
            (datetime.now(IST) + timedelta(days=25)).strftime("%Y-%m-%d"),
        ]

        return OptionChainResponse(
            underlying_symbol=underlying_symbol,
            underlying_price=spot,
            expiry_date=expiry_str,
            available_expiries=expiries,
            atm_strike=atm_strike,
            pcr_oi=pcr_oi,
            pcr_volume=pcr_vol,
            max_pain=max_pain,
            strikes=strikes_list,
            data_source="DEMO",
            is_demo=True,
        )

    async def get_market_status(self) -> MarketStatusSchema:
        now = datetime.now(IST)
        # Determine status by IST hour
        if now.weekday() >= 5:
            status = "CLOSED"
            is_holiday = True
        elif now.hour == 9 and 0 <= now.minute < 15:
            status = "PRE_MARKET"
            is_holiday = False
        elif (now.hour == 9 and now.minute >= 15) or (10 <= now.hour < 15) or (now.hour == 15 and now.minute <= 30):
            status = "OPEN"
            is_holiday = False
        else:
            status = "CLOSED"
            is_holiday = False

        return MarketStatusSchema(
            exchange="NSE",
            status=status,
            current_time_ist=now.strftime("%Y-%m-%d %H:%M:%S IST"),
            session_date=now.strftime("%Y-%m-%d"),
            is_trading_holiday=is_holiday,
            data_provider="DEMO_ADAPTER",
            provider_connected=True,
            is_demo_mode=True,
            active_subscriptions_count=len(DEMO_EQUITIES),
        )

    async def health_check(self) -> Dict[str, Any]:
        return {
            "provider": "DEMO_ADAPTER",
            "connected": True,
            "latency_ms": 1.2,
            "mode": "DEMO_MODE (Credentials not configured)",
            "status": "HEALTHY",
        }
