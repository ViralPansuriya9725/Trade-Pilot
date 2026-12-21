"""Capital Test: the terminal's signals in two Rs 1.5 lakh accounts, 25K max 4 against 75K max 2."""

import asyncio
from datetime import date, datetime, timedelta

import app.main as m
from app.api.v1.paper_trading import cap_test, capital_test_status, paper_engine
from app.core.config import settings
from app.paper_trading.capital_test import IST, CapitalTest, first_session, month_later
from tests.test_options_only import _provider


def opt(name="AAA 29DEC 100 CE", lot=500):
    return {"name": name, "lot_size": lot, "instrument_key": f"NSE_FO|{name}", "expiry": "2099-12-29"}


def offer(t, name="AAA 29DEC 100 CE", premium=20.0, lot=500, strategy="PDH_BREAKOUT", now=None):
    return t.offer(strategy=strategy, underlying=name.split()[0], opt=opt(name, lot), premium=premium,
                   stop_loss=premium * 0.9, target=premium * 1.2, now=now,
                   fields={"expiry": "2099-12-29", "underlying": name.split()[0], "trail_pct": 10.0, "trail_start_pct": 10.0})


def test_each_version_uses_its_own_size_limit_and_cash():
    for i in range(5):
        offer(cap_test, f"S{i} 29DEC 100 CE")                     # Rs 10,000 a lot
    small, big = cap_test.versions
    assert [p["quantity"] // 500 for p in small.engine.positions.values()] == [2, 2, 2, 2]      # Rs 25,000 -> 2 lots, 4 open
    assert [p["quantity"] // 500 for p in big.engine.positions.values()] == [7, 7]              # Rs 75,000 -> 7 lots, 2 open
    assert cap_test.signals[2]["results"]["75k"]["skipped"] == "max open"
    assert cap_test.signals[4]["results"]["25k"]["skipped"] == "max open"
    assert small.engine.initial_capital == big.engine.initial_capital == 150_000
    p = next(iter(small.engine.positions.values()))
    assert p["label"] == "25K Max 4" and p["paper_only"] and p["peak_price"] == p["entry_price"]


def test_costly_lot_is_skipped_by_the_small_version_only():
    r = offer(cap_test, premium=60.0)["results"]                    # Rs 30,000 a lot
    assert r["25k"]["skipped"] == "lot too costly" and r["75k"]["lots"] == 2


def test_only_breakout_signals_and_never_live():
    assert offer(cap_test, strategy="SWIFTTREND") is None and offer(cap_test, strategy="HV_ORB") is None
    for v in cap_test.versions:
        assert v.engine.on_open is None and v.engine.on_exit is None      # not attached to Live Trading


def test_terminal_signal_reaches_both_even_when_the_terminal_itself_refuses(monkeypatch):
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(paper_engine, "entries_blocked", "closed")
    n = len(paper_engine.positions)
    assert asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {})) == 0
    assert len(paper_engine.positions) == n
    a, b = (next(iter(v.engine.positions.values())) for v in cap_test.versions)
    assert a["symbol"] == b["symbol"] and a["entry_price"] == b["entry_price"] and a["stop_loss"] == b["stop_loss"]
    assert (a["quantity"], b["quantity"]) == (1000, 3500)            # Rs 20 x 500: 2 and 7 lots
    # another account's buy is not a terminal signal
    from app.api.v1.paper_trading import hv_engine
    asyncio.run(m._enter_options(_provider(), "RELIANCE", "PE", "HV_ORB", {}, engine=hv_engine))
    assert len(cap_test.signals) == 1
    for p in list(hv_engine.positions):
        hv_engine.positions.pop(p)
    hv_engine.risk_manager._active_symbols.clear()


def test_same_exits_as_the_terminal():
    offer(cap_test)
    for v in cap_test.versions:
        for px in (22.5, 24.0, 21.0):                                # +10% books half; the rest trails 10% below 24
            v.engine.update_price_tick("AAA 29DEC 100 CE", px, px, px)
        t = v.engine.closed_trades[0]
        assert [x["reason"] for x in t["exits"]] == ["HALF_BOOKED", "TRAIL_STOP"] and t["label"] == v.name


def test_comparison_and_signal_table():
    offer(cap_test)
    offer(cap_test, "BBB 29DEC 100 PE", strategy="PDL_BREAKDOWN")
    for v in cap_test.versions:
        v.engine.update_price_tick("AAA 29DEC 100 CE", 17.0, 17.0, 17.0)      # stopped at 18
    d = cap_test.compare()
    every = {p["key"]: p for p in d["periods"]}
    s, b = every["today"]["versions"]["25k"], every["today"]["versions"]["75k"]
    assert (s["trades"], s["open_count"], s["signals"], s["taken"]) == (1, 1, 2, 2)
    assert b["net_pnl"] < s["net_pnl"] < 0 and s["max_drop"] == -s["net_pnl"] == -s["worst_day"]
    assert s["net_worse_fills"] < s["net_pnl"]
    rows = cap_test.signal_rows()
    assert rows[0]["symbol"].startswith("BBB") and rows[0]["results"]["25k"]["open"] is True
    assert rows[1]["results"]["75k"]["pnl"] == b["net_pnl"] and rows[1]["results"]["75k"]["open"] is False
    api = asyncio.run(capital_test_status())
    assert [v["name"] for v in api["versions"]] == ["25K Max 4", "75K Max 2"]
    assert api["versions"][0]["positions"][0]["label"] == "25K Max 4"


def test_week_and_month_dates():
    assert first_session(IST.localize(datetime(2026, 12, 21, 15, 55)), "15:00") == date(2026, 12, 22)
    assert first_session(IST.localize(datetime(2026, 12, 21, 9, 0)), "15:00") == date(2026, 12, 21)
    assert first_session(IST.localize(datetime(2026, 12, 25, 16, 0)), "15:00") == date(2026, 12, 28)      # Friday -> Monday
    assert month_later(date(2026, 12, 22)) == date(2027, 1, 22) and month_later(date(2027, 1, 31)) == date(2027, 2, 28)


def test_restart_keeps_accounts_signals_and_start(tmp_path):
    at = IST.localize(datetime(2026, 12, 21, 15, 55))
    t = CapitalTest(tmp_path, settings)
    assert t.start_day(at) == date(2026, 12, 22)
    offer(t)
    t.versions[1].engine.update_price_tick("AAA 29DEC 100 CE", 17.0, 17.0, 17.0)
    again = CapitalTest(tmp_path, settings)
    assert again.start_day(at + timedelta(days=9)) == date(2026, 12, 22)
    assert len(again.signals) == 1 and len(again.versions[0].engine.positions) == 1
    assert len(again.versions[1].engine.closed_trades) == 1 and not again.versions[1].engine.positions
    assert again.versions[1].engine.current_balance == t.versions[1].engine.current_balance
    assert again.traded_today(datetime.now(IST).date()) == {"AAA"}
    week = {p["key"]: p for p in again.compare(IST.localize(datetime(2026, 12, 28, 16, 0)))["periods"]}
    assert (week["week"]["to"], week["week"]["status"]) == ("2026-12-28", "complete")
    assert (week["month"]["to"], week["month"]["status"]) == ("2027-01-21", "running")
