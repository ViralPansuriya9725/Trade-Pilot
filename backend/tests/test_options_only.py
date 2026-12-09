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

    async def sub(_keys, mode="full"):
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


def test_signal_buys_atm_and_otm_with_risk_split_and_no_shares(monkeypatch):
    import app.main as m
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)   # run as if during market hours
    import app.main as m

    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM,OTM1")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)   # this test checks the 2-strike split
    monkeypatch.setattr(settings, "OPTION_SL_PCT", 30.0)       # sizing below assumes a 30% stop
    m.paper_engine.current_balance = 1_000_000.0               # independent of the real account
    opened = asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {}))
    assert opened == 2
    legs = sorted(m.paper_engine.positions.values(), key=lambda p: p["symbol"])
    assert [p["symbol"] for p in legs] == ["RELIANCE 23NOV 1370 CE", "RELIANCE 23NOV 1380 CE"]
    assert all(p["is_option"] and p["quantity"] % 500 == 0 for p in legs)
    # premium 20, SL 30% -> 6/unit, 3,000/lot; each leg gets half of the ₹10,000 budget -> 1 lot each
    assert [p["quantity"] for p in legs] == [1000, 1000]   # ₹25,000 each leg -> 2 lots
    assert not any(p["symbol"] == "RELIANCE" for p in m.paper_engine.positions.values())
    assert settings.OPTIONS_ONLY is True



def test_defaults_buy_atm_only_for_calls_and_puts():
    from app.core.config import Settings

    fresh = Settings(_env_file=None)
    assert fresh.strike_steps_for("CE") == [0]
    assert fresh.strike_steps_for("PE") == [0]


def test_invested_amount_full_premium_and_free_cash_limit():
    from app.paper_trading.engine import PaperTradingEngine

    eng = PaperTradingEngine(initial_capital=1_000_000.0)
    ok, _, pid = eng.execute_signal_entry(
        symbol="RELIANCE 23NOV 1370 CE", side="BUY", price=20.0, stop_loss=14.0,
        target_1=26.0, target_2=32.0, target_3=38.0, lot_size=500, is_option=True,
    )
    assert ok
    pos = eng.positions[pid]
    fill = pos["entry_price"]                         # 20 + 5 bps slippage
    summary = eng.get_summary()
    assert summary.total_invested == round(fill * pos["quantity"], 2)   # full premium x qty
    assert summary.used_margin == summary.total_invested               # options: no /5 leverage
    assert summary.available_balance == round(eng.current_balance - summary.used_margin, 2)

    # free cash, not total balance, limits new trades
    eng.book = lambda which: {"free_cash": 1_000.0}   # almost all cash tied up in trades
    ok2, msg2, _ = eng.execute_signal_entry(
        symbol="SBIN 23NOV 1110 CE", side="BUY", price=15.0, stop_loss=10.5,
        target_1=19.5, target_2=24.0, target_3=28.5, lot_size=750, is_option=True,
    )
    assert not ok2 and "free cash" in msg2


def test_no_option_entries_outside_the_entry_window(monkeypatch):
    import app.main as m
    from datetime import datetime as real_datetime

    class LateClock(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return m.IST.localize(real_datetime(2026, 11, 17, 15, 7))   # after the 15:00 cutoff

    monkeypatch.setattr(m, "datetime", LateClock)
    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    assert asyncio.run(m._enter_options(_provider(), "LT", "PE", "SWIFTTREND", {})) == 0
    assert m.paper_engine.positions == {}

    class OpenClock(LateClock):
        @classmethod
        def now(cls, tz=None):
            return m.IST.localize(real_datetime(2026, 11, 17, 11, 0))

    monkeypatch.setattr(m, "datetime", OpenClock)
    assert m.entry_window_open(OpenClock.now()) is True
    assert m.entry_window_open(LateClock.now()) is False


def test_calls_atm_only_puts_atm_and_otm(monkeypatch):
    import app.main as m

    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM,OTM1")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", "ATM")
    monkeypatch.setattr(settings, "OPTION_STRIKES_PE", "ATM,OTM1")
    monkeypatch.setattr(settings, "OPTION_SL_PCT", 30.0)       # sizing below assumes a 30% stop
    m.paper_engine.current_balance = 1_000_000.0
    assert settings.strike_steps_for("CE") == [0]
    assert settings.strike_steps_for("PE") == [0, 1]

    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    assert asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {})) == 1
    calls = list(m.paper_engine.positions.values())
    assert [p["symbol"] for p in calls] == ["RELIANCE 23NOV 1370 CE"]
    # the single ATM call gets the whole 1% budget: 6/unit risk x 500 = 3,000/lot -> 3 lots
    assert calls[0]["quantity"] == 2000   # ₹50,000 fixed -> 4 lots of 500 @ 20

    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    assert asyncio.run(m._enter_options(_provider(), "RELIANCE", "PE", "SWIFTTREND", {})) == 2


def test_swifttrend_does_not_trade_by_default():
    from app.core.config import Settings

    assert Settings(_env_file=None).SWIFTTREND_AUTO_TRADE is False
    assert settings.PDH_BREAKOUT_ENABLED is True


def test_every_buy_gets_10pct_stop_and_20pct_full_target(monkeypatch):
    import app.main as m

    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(settings, "OPTION_SL_PCT", 10.0)
    monkeypatch.setattr(settings, "OPTION_TARGET_PCT", 20.0)
    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    m.paper_engine.history.path = None          # don't write the real history file
    m.paper_engine.current_balance = 1_000_000.0  # independent of the real account

    assert asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {})) == 1
    pos = next(iter(m.paper_engine.positions.values()))
    assert pos["stop_loss"] == 18.0               # premium 20 -> 10% below
    assert pos["target_1"] == 24.0                # 20% above
    # 1% budget ₹10,000 / (₹2 risk x 500) = 10 lots
    assert pos["quantity"] == 2000              # ₹50,000 fixed -> 4 lots

    m.paper_engine.update_price_tick(pos["symbol"], 21.5, 21.5, 21.5)   # below +10% and the target: still open
    assert pos["status"] == "OPEN" and pos["quantity"] == 2000
    m.paper_engine.update_price_tick(pos["symbol"], 23.0, 23.0, 23.0)   # +10%: half booked, the rest at cost
    assert pos["status"] == "OPEN" and pos["quantity"] == 1000 and pos["stop_loss"] >= pos["entry_price"]  # trail may be higher
    assert pos["target_1"] == m.paper_engine.NO_TARGET                   # the rest has no target...
    m.paper_engine.update_price_tick(pos["symbol"], 30.0, 30.0, 30.0)   # ...past the old +20%: still held
    assert pos["status"] == "OPEN"
    m.paper_engine.update_price_tick(pos["symbol"], 26.5, 26.5, 26.5)   # falls 10% below its high: trailing stop
    assert pos["status"] == "CLOSED" and m.paper_engine.closed_trades[-1]["exit_reason"] == "TRAIL_STOP"
    half = round(pos["entry_price"] * 1.1, 2)
    assert m.paper_engine.closed_trades[-1]["exits"] == [{"reason": "HALF_BOOKED", "quantity": 1000, "price": half},
                                                         {"reason": "TRAIL_STOP", "quantity": 1000, "price": 27.0}]


def test_stop_at_10pct_closes_everything():
    from app.paper_trading.engine import PaperTradingEngine

    eng = PaperTradingEngine(1_000_000.0)
    ok, _, pid = eng.execute_signal_entry(
        symbol="SBIN 23NOV 1110 CE", side="BUY", price=15.0, stop_loss=13.5,
        target_1=18.0, target_2=18.0, target_3=18.0, lot_size=750, is_option=True,
        book_full_at_target=True,
    )
    assert ok
    eng.update_price_tick("SBIN 23NOV 1110 CE", 13.4, 13.4, 13.4)
    assert eng.positions[pid]["status"] == "CLOSED"
    assert eng.closed_trades[-1]["exit_reason"] == "STOP_LOSS"
