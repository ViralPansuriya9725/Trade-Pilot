"""
End-to-End Test Suite for Technical Indicators, Options Engine,
Paper Trading Simulator, and REST API Endpoints.
"""

import pytest
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.analysis.indicators import TechnicalIndicators
from app.options.greeks import BlackScholesGreeks
from app.options.option_chain_engine import OptionChainEngine
from app.paper_trading.engine import PaperTradingEngine
from app.schemas.market import OptionStrikeData


def test_technical_indicators_calculations():
    closes = [100.0 + i * 2.0 for i in range(50)]
    highs = [c + 1.5 for c in closes]
    lows = [c - 1.5 for c in closes]
    volumes = [1000 + i * 50 for i in range(50)]

    # EMA
    ema_9 = TechnicalIndicators.calculate_ema(closes, 9)
    assert len(ema_9) == 50
    assert ema_9[-1] is not None
    assert ema_9[-1] > 100.0

    # RSI
    rsi = TechnicalIndicators.calculate_rsi(closes, 14)
    assert len(rsi) == 50
    # Consistently rising closes -> High RSI
    assert rsi[-1] is not None
    assert rsi[-1] > 70.0

    # MACD
    macd, sig, hist = TechnicalIndicators.calculate_macd(closes)
    assert len(macd) == 50
    assert macd[-1] is not None

    # Supertrend
    st, direction = TechnicalIndicators.calculate_supertrend(highs, lows, closes)
    assert len(st) == 50
    assert direction[-1] == "BULLISH"

    # VWAP
    vwap = TechnicalIndicators.calculate_vwap(highs, lows, closes, volumes)
    assert len(vwap) == 50
    assert vwap[-1] > 100.0


def test_options_black_scholes_and_greeks():
    spot = 24000.0
    strike = 24000.0  # ATM
    tte = 30.0 / 365.0  # 30 days
    r = 0.07
    vol = 0.15

    # ATM Call & Put Prices
    ce_price = BlackScholesGreeks.calculate_price("CE", spot, strike, tte, r, vol)
    pe_price = BlackScholesGreeks.calculate_price("PE", spot, strike, tte, r, vol)
    assert ce_price > 0
    assert pe_price > 0

    # Greeks
    delta_ce, gamma_ce, theta_ce, vega_ce = BlackScholesGreeks.calculate_greeks("CE", spot, strike, tte, r, vol)
    delta_pe, gamma_pe, theta_pe, vega_pe = BlackScholesGreeks.calculate_greeks("PE", spot, strike, tte, r, vol)

    # ATM Call delta ~ 0.55, Put delta ~ -0.45 (with positive interest rate drift)
    assert 0.45 <= delta_ce <= 0.65
    assert -0.60 <= delta_pe <= -0.35
    # Gamma positive and identical for call/put
    assert gamma_ce > 0
    assert gamma_ce == gamma_pe
    # Theta negative (decay)
    assert theta_ce < 0
    # Vega positive
    assert vega_ce > 0

    # Implied Volatility Solver
    solved_iv = BlackScholesGreeks.calculate_implied_volatility("CE", ce_price, spot, strike, tte, r)
    assert abs(solved_iv - vol) < 0.01


def test_option_chain_pcr_and_max_pain():
    strikes = [
        OptionStrikeData(
            strike_price=24000.0,
            ce_ltp=150.0, ce_change_pct=0.0, ce_volume=5000, ce_oi=100000, ce_oi_change=0, ce_iv=14.0, ce_delta=0.5, ce_gamma=0.001, ce_theta=-5.0, ce_vega=12.0, ce_intrinsic=0.0, ce_time_value=150.0,
            pe_ltp=140.0, pe_change_pct=0.0, pe_volume=6000, pe_oi=120000, pe_oi_change=0, pe_iv=14.0, pe_delta=-0.5, pe_gamma=0.001, pe_theta=-5.0, pe_vega=12.0, pe_intrinsic=0.0, pe_time_value=140.0,
        ),
        OptionStrikeData(
            strike_price=24100.0,
            ce_ltp=90.0, ce_change_pct=0.0, ce_volume=3000, ce_oi=80000, ce_oi_change=0, ce_iv=14.0, ce_delta=0.4, ce_gamma=0.001, ce_theta=-4.0, ce_vega=11.0, ce_intrinsic=0.0, ce_time_value=90.0,
            pe_ltp=200.0, pe_change_pct=0.0, pe_volume=2000, pe_oi=50000, pe_oi_change=0, pe_iv=14.0, pe_delta=-0.6, pe_gamma=0.001, pe_theta=-6.0, pe_vega=11.0, pe_intrinsic=100.0, pe_time_value=100.0,
        ),
    ]

    pcr_oi, pcr_vol = OptionChainEngine.calculate_pcr(strikes)
    # Total PE OI = 170000, CE OI = 180000 -> PCR ~ 0.94
    assert pcr_oi > 0.8
    assert pcr_vol > 0.8

    max_pain = OptionChainEngine.calculate_max_pain(strikes)
    assert max_pain in [24000.0, 24100.0]


def test_paper_trading_execution_and_risk():
    engine = PaperTradingEngine(initial_capital=100_000.0)

    # 1. Successful simulated order
    success, msg, pos_id = engine.execute_signal_entry(
        symbol="RELIANCE",
        side="BUY",
        price=3000.0,
        stop_loss=2950.0,  # 50 points risk
        target_1=3050.0,
        target_2=3100.0,
        target_3=3150.0,
    )
    assert success is True
    assert pos_id is not None
    assert pos_id in engine.positions

    # 2. Duplicate order prevention
    dup_success, dup_msg, _ = engine.execute_signal_entry(
        symbol="RELIANCE",
        side="BUY",
        price=3000.0,
        stop_loss=2950.0,
        target_1=3050.0,
        target_2=3100.0,
        target_3=3150.0,
    )
    assert dup_success is False
    assert "Duplicate entry rejected" in dup_msg

    # 3. Target hit check
    engine.update_price_tick("RELIANCE", current_price=3060.0, high=3065.0, low=2990.0)
    pos = engine.positions[pos_id]
    assert pos["target_1_hit"] is True
    # Stop loss moved to breakeven
    assert pos["stop_loss"] >= 3000.0

    # 4. Emergency liquidator
    closed_count = engine.close_all_positions()
    assert closed_count == 1
    assert engine.positions[pos_id]["status"] == "CLOSED"


@pytest.mark.asyncio
async def test_rest_api_endpoints():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # Market Status
        resp = await ac.get("/api/v1/market/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "exchange" in data
        assert data["exchange"] == "NSE"

        # SwiftTrend Scanner
        resp = await ac.get("/api/v1/swifttrend/scanner")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

        # Multi-timeframe Matrix
        resp = await ac.get("/api/v1/swifttrend/matrix")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

        # Options Chain
        resp = await ac.get("/api/v1/options/chain/NIFTY")
        assert resp.status_code == 200
        chain = resp.json()
        assert chain["underlying_symbol"] == "NIFTY"
        assert len(chain["strikes"]) > 0

        # Paper Account
        resp = await ac.get("/api/v1/paper/account")
        assert resp.status_code == 200
        acct = resp.json()
        assert acct["initial_capital"] > 0

        # System Health
        resp = await ac.get("/api/v1/system/health")
        assert resp.status_code == 200
        health = resp.json()
        assert health["status"] == "HEALTHY"
