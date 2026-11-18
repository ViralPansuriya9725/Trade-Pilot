"""Previous-day-high breakout rules and option-lot paper trading."""

from datetime import date, datetime, time

import pytz

from app.paper_trading.engine import PaperTradingEngine
from app.strategies.pdh_breakout import PDHBreakoutDetector

IST = pytz.timezone("Asia/Kolkata")
DAY = date(2026, 11, 17)


def at(h, m):
    return IST.localize(datetime(2026, 11, 17, h, m))


def detector(**kw):
    d = PDHBreakoutDetector(**kw)
    d.set_levels("RELIANCE", DAY, prev_high=1347.30, prev_low=1333.80)
    return d


def test_fires_once_when_price_crosses_above_previous_high():
    d = detector()
    assert d.check("RELIANCE", 1340.0, at(10, 0)) is None   # first price: just recorded
    assert d.check("RELIANCE", 1347.30, at(10, 1)) is None  # touching the high is not a break
    assert d.check("RELIANCE", 1347.35, at(10, 2)) == "PDH_BREAKOUT"
    # dips back and re-breaks the same day: no second trade
    assert d.check("RELIANCE", 1345.0, at(10, 5)) is None
    assert d.check("RELIANCE", 1349.0, at(10, 6)) is None


def test_gap_up_or_late_start_above_the_high_does_not_chase():
    d = detector()
    assert d.check("RELIANCE", 1360.0, at(9, 15)) is None
    assert d.check("RELIANCE", 1365.0, at(9, 16)) is None
    # comes back under, then breaks again -> that counts
    assert d.check("RELIANCE", 1346.0, at(11, 0)) is None
    assert d.check("RELIANCE", 1348.0, at(11, 1)) == "PDH_BREAKOUT"


def test_no_entries_after_cutoff_or_with_old_levels():
    d = detector(entry_cutoff=time(15, 0))
    d.check("RELIANCE", 1340.0, at(15, 1))
    assert d.check("RELIANCE", 1350.0, at(15, 2)) is None
    stale = PDHBreakoutDetector()
    stale.set_levels("RELIANCE", date(2026, 11, 16), 1347.3, 1333.8)
    stale.check("RELIANCE", 1340.0, at(10, 0))
    assert stale.check("RELIANCE", 1350.0, at(10, 1)) is None


def test_previous_low_breakdown_only_when_enabled():
    off = detector()
    off.check("RELIANCE", 1335.0, at(10, 0))
    assert off.check("RELIANCE", 1333.0, at(10, 1)) is None
    on = detector(trade_pdl_breakdown=True)
    on.check("RELIANCE", 1335.0, at(10, 0))
    assert on.check("RELIANCE", 1333.0, at(10, 1)) == "PDL_BREAKDOWN"


def test_option_entry_is_whole_lots_full_premium_and_books_by_lot():
    eng = PaperTradingEngine(initial_capital=1_000_000.0)
    # premium 20, SL 14 (30%) -> risk 6/unit; lot 500 -> 3,000 per lot; 1% budget 10,000 -> 3 lots
    ok, msg, pid = eng.execute_signal_entry(
        symbol="RELIANCE 25NOV 1370 CE", side="BUY", price=20.0, stop_loss=14.0,
        target_1=26.0, target_2=32.0, target_3=38.0,
        lot_size=500, is_option=True, strategy="PDH_BREAKOUT", instrument_key="NSE_FO|X",
    )
    assert ok, msg
    pos = eng.positions[pid]
    assert pos["quantity"] == 1500 and pos["quantity"] % 500 == 0
    assert pos["is_option"] and pos["strategy"] == "PDH_BREAKOUT"

    eng.update_price_tick("RELIANCE 25NOV 1370 CE", 26.5, 26.5, 26.5)   # T1: book 1 lot
    assert pos["quantity"] == 1000 and pos["stop_loss"] == pos["entry_price"]
    eng.update_price_tick("RELIANCE 25NOV 1370 CE", 32.5, 32.5, 32.5)   # T2: book 1 more lot
    assert pos["quantity"] == 500
    assert eng.close_positions_where(lambda p: p["strategy"] == "PDH_BREAKOUT", "EOD_CLOSE") == 1
    assert pos["status"] == "CLOSED"


def test_single_lot_closes_fully_at_first_target_and_oversized_lot_rejected():
    eng = PaperTradingEngine(initial_capital=1_000_000.0)
    ok, _, pid = eng.execute_signal_entry(
        symbol="TCS 25NOV 3100 CE", side="BUY", price=50.0, stop_loss=35.0,
        target_1=65.0, target_2=80.0, target_3=95.0, lot_size=600, is_option=True,
    )
    assert ok and eng.positions[pid]["quantity"] == 600  # 15*600 = 9,000 risk: exactly 1 lot fits
    eng.update_price_tick("TCS 25NOV 3100 CE", 66.0, 66.0, 66.0)
    assert eng.positions[pid]["status"] == "CLOSED"

    ok2, msg2, _ = eng.execute_signal_entry(
        symbol="MARUTI 25NOV 12000 CE", side="BUY", price=300.0, stop_loss=210.0,
        target_1=390.0, target_2=480.0, target_3=570.0, lot_size=150, is_option=True,
    )
    assert not ok2 and "1 lot" in msg2  # 90*150 = 13,500 > 10,000 budget


def test_closed_positions_do_not_block_new_trades():
    eng = PaperTradingEngine(initial_capital=1_000_000.0)
    for i in range(7):
        ok, msg, pid = eng.execute_signal_entry(
            symbol=f"SYM{i}", side="BUY", price=100.0, stop_loss=99.0,
            target_1=101.0, target_2=102.0, target_3=103.0,
        )
        assert ok, msg
        eng.close_positions_where(lambda p: True, "MANUAL")


def test_breakout_also_buys_shares_with_stop_below_previous_high(monkeypatch):
    import app.main as m
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)   # run as if during market hours
    import asyncio
    import app.main as m

    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    m.paper_engine.current_balance = 1_000_000.0   # independent of the real account
    m.pdh_detector.set_levels("SBIN", DAY, prev_high=1099.50, prev_low=1085.00)
    asyncio.run(m._enter_breakout_stock("SBIN", "PDH_BREAKOUT", 1100.50))

    pos = next(p for p in m.paper_engine.positions.values() if p["symbol"] == "SBIN")
    assert pos["side"] == "LONG" and pos["strategy"] == "PDH_BREAKOUT_STOCK"
    assert pos["stop_loss"] == round(1099.50 * 0.995, 2)          # 0.5% under yesterday's high
    risk = 1100.50 - pos["stop_loss"]
    assert pos["quantity"] == int(10_000 / risk)                    # 1% of ₹10L
    assert pos["target_1"] == round(1100.50 + risk, 2)


def test_stop_is_checked_on_live_price_not_the_days_low():
    eng = PaperTradingEngine(initial_capital=1_000_000.0)
    ok, _, pid = eng.execute_signal_entry(
        symbol="RELIANCE", side="BUY", price=1350.0, stop_loss=1340.0,
        target_1=1360.0, target_2=1370.0, target_3=1380.0,
    )
    # what the worker now passes: live price for all three (day low 1335 is ignored)
    eng.update_price_tick("RELIANCE", 1352.0, 1352.0, 1352.0)
    assert eng.positions[pid]["status"] == "OPEN"


def test_fixed_capital_per_trade_buys_whole_lots_within_amount():
    eng = PaperTradingEngine(initial_capital=1_000_000.0)
    # premium 20, lot 500 -> ~10,005 per lot; ₹50,000 fits 4 lots (5 would be 50,025)
    ok, msg, pid = eng.execute_signal_entry(
        symbol="RELIANCE 25NOV 1370 CE", side="BUY", price=20.0, stop_loss=18.0,
        target_1=24.0, target_2=24.0, target_3=24.0, lot_size=500, is_option=True,
        book_full_at_target=True, capital_per_trade=50_000.0,
    )
    assert ok, msg
    pos = eng.positions[pid]
    assert pos["quantity"] == 2000
    assert eng.invested_amount(pos) <= 50_000.0

    ok2, msg2, _ = eng.execute_signal_entry(
        symbol="MARUTI 25NOV 12000 CE", side="BUY", price=400.0, stop_loss=360.0,
        target_1=480.0, target_2=480.0, target_3=480.0, lot_size=150, is_option=True,
        capital_per_trade=50_000.0,
    )
    assert not ok2 and "fixed" in msg2   # 1 lot = ₹60,000 > ₹50,000


def test_fired_breakouts_survive_restart(tmp_path):
    from datetime import date as _d, datetime as _dt, time as _t
    from app.strategies.pdh_breakout import PDHBreakoutDetector
    path = tmp_path / "fired.json"
    day = _d(2026, 11, 18)
    d1 = PDHBreakoutDetector(state_path=path)
    d1.set_levels("DIVISLAB", day, prev_high=100.0, prev_low=90.0)
    assert d1.check("DIVISLAB", 99.0, _dt.combine(day, _t(10, 0))) is None
    assert d1.check("DIVISLAB", 101.0, _dt.combine(day, _t(10, 1))) == "PDH_BREAKOUT"
    # restart: a fresh detector reads the file and won't fire again today
    d2 = PDHBreakoutDetector(state_path=path)
    d2.set_levels("DIVISLAB", day, prev_high=100.0, prev_low=90.0)
    d2.check("DIVISLAB", 99.0, _dt.combine(day, _t(11, 0)))
    assert d2.check("DIVISLAB", 101.0, _dt.combine(day, _t(11, 1))) is None
    # next day it can fire again
    nxt = _d(2026, 11, 19)
    d2.set_levels("DIVISLAB", nxt, prev_high=100.0, prev_low=90.0)
    d2.check("DIVISLAB", 99.0, _dt.combine(nxt, _t(10, 0)))
    assert d2.check("DIVISLAB", 101.0, _dt.combine(nxt, _t(10, 1))) == "PDH_BREAKOUT"
