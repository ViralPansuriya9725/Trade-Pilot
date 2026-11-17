"""Options-only auto trading: ATM + OTM strike selection and risk split."""

import asyncio

from app.core.config import settings
from app.providers.upstox.client import UpstoxProvider
from app.schemas.market import InstrumentSchema

STRIKES = [1340, 1350, 1360, 1370, 1380, 1390, 1400]


def _row(strike):
    def leg(kind):
        return {"instrument_key": f"NSE_FO|RELIANCE{strike}{kind}",
                "market_data": {"ltp": 20.0 if kind == "CE" else 18.0}}
    return {"strike_price": strike, "underlying_spot_price": 1371.0,
            "call_options": leg("CE"), "put_options": leg("PE")}


def _provider():
    p = UpstoxProvider()
    inst = InstrumentSchema(id="NSE_EQ|INE002A01018", symbol="RELIANCE", name="Reliance", exchange="NSE",
                            segment="EQUITY", lot_size=500, tick_size=0.05, is_fno_eligible=True)

    async def sync():
        return [inst]

    async def expiries(_key):
        return ["2020-01-01", "2099-11-23", "2099-12-28"]

    async def chain(_key, _exp):
        return [_row(s) for s in STRIKES]

    async def sub(_keys):
        return True

    p.instruments.sync_instruments = sync
    p.options.get_expiries = expiries
    p.options.get_option_chain = chain
    p.ws.subscribe = sub
    return p


def test_atm_and_otm_strikes_for_calls_and_puts():
    p = _provider()
    run = asyncio.run
    assert run(p.get_option("RELIANCE", "CE", 0))["strike"] == 1370   # spot 1371 -> ATM 1370
    assert run(p.get_option("RELIANCE", "CE", 1))["strike"] == 1380   # OTM call = higher strike
    assert run(p.get_option("RELIANCE", "PE", 1))["strike"] == 1360   # OTM put = lower strike
    opt = run(p.get_option("RELIANCE", "CE", 1))
    assert opt["moneyness"] == "OTM1" and opt["expiry"] == "2099-11-23" and opt["lot_size"] == 500
    assert run(p.get_option("RELIANCE", "CE", 10)) is None             # off the end of the chain


def test_strike_setting_parsing():
    old = settings.OPTION_STRIKES
    try:
        settings.OPTION_STRIKES = "ATM, OTM1"
        assert settings.option_strike_steps == [0, 1]
        settings.OPTION_STRIKES = "otm2,ATM"
        assert settings.option_strike_steps == [0, 2]
        settings.OPTION_STRIKES = "nonsense"
        assert settings.option_strike_steps == [0]
    finally:
        settings.OPTION_STRIKES = old


def test_signal_buys_atm_and_otm_with_risk_split_and_no_shares():
    import app.main as m

    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    old = settings.OPTION_STRIKES
    settings.OPTION_STRIKES = "ATM,OTM1"
    try:
        opened = asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {}))
    finally:
        settings.OPTION_STRIKES = old
    assert opened == 2
    legs = sorted(m.paper_engine.positions.values(), key=lambda p: p["symbol"])
    assert [p["symbol"] for p in legs] == ["RELIANCE 23NOV 1370 CE", "RELIANCE 23NOV 1380 CE"]
    assert all(p["is_option"] and p["quantity"] % 500 == 0 for p in legs)
    # premium 20, SL 30% -> 6/unit, 3,000/lot; each leg gets half of the ₹10,000 budget -> 1 lot each
    assert [p["quantity"] for p in legs] == [500, 500]
    assert not any(p["symbol"] == "RELIANCE" for p in m.paper_engine.positions.values())
    assert settings.OPTIONS_ONLY is True
