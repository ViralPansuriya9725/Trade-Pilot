"""High-volume opening-range break (HV_ORB) option buys."""

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

import pytz

import app.main as m
from app.core.config import settings
from app.strategies.hv_orb import HVOpeningRangeBreak, opening_range

IST = pytz.timezone("Asia/Kolkata")
DAY = date(2026, 11, 20)


def at(hh, mm, ss=0):
    return IST.localize(datetime(2026, 11, 20, hh, mm, ss))


def test_opening_range_needs_the_three_first_bars():
    bars = [NS(timestamp=at(9, 15) + timedelta(minutes=5 * i), high=100 + i, low=90 - i) for i in range(5)]
    assert opening_range(bars, DAY) == (102, 88)          # 09:15, 09:20, 09:25 only
    assert opening_range(bars[:2], DAY) is None


def test_checks_once_per_bar_close_from_0935_to_1500():
    s = HVOpeningRangeBreak()
    assert s.due(at(9, 30, 5)) is None                      # range bar, not a signal bar
    assert s.due(at(9, 35, 5)) == at(9, 35)
    assert s.due(at(9, 35, 30)) is None                     # same bar: once only
    assert s.due(at(9, 39, 0)) is None                      # too long after the close
    assert s.due(at(9, 40, 2)) == at(9, 40)
    assert s.due(at(15, 5, 2)) is None


def test_signal_rules_and_one_trade_per_day():
    s = HVOpeningRangeBreak()
    s.set_range("AXISBANK", DAY, 1400.0, 1380.0)
    sig = lambda ltp, chg, rv, nifty: s.signal("AXISBANK", DAY, ltp, chg, rv, nifty, 3.0)
    assert sig(1405, 2.0, 3.5, +1) == "CE"
    assert sig(1405, 2.0, 2.9, +1) is None                  # volume below 3x
    assert sig(1405, 2.0, 3.5, -1) is None                  # NIFTY the other way
    assert sig(1395, 2.0, 3.5, +1) is None                  # inside the range
    assert sig(1375, -1.0, 3.5, -1) == "PE"
    assert sig(1375, 0.5, 3.5, -1) is None                  # below range but up on the day
    s.mark_traded("AXISBANK", DAY)
    assert sig(1405, 2.0, 3.5, +1) is None


def test_nifty_rule_per_side():
    s = HVOpeningRangeBreak()
    s.set_range("AXISBANK", DAY, 1400.0, 1380.0)
    calls_only = lambda ltp, chg, nifty: s.signal("AXISBANK", DAY, ltp, chg, 3.5, nifty, 3.0, True, False)
    assert calls_only(1405, 2.0, -1) is None                # call still needs NIFTY above its open
    assert calls_only(1405, 2.0, +1) == "CE"
    assert calls_only(1375, -1.0, +1) == "PE"               # put taken whatever NIFTY does
    assert calls_only(1375, -1.0, 0) == "PE"
    off = lambda ltp, chg, nifty: s.signal("AXISBANK", DAY, ltp, chg, 3.5, nifty, 3.0, False, False)
    assert off(1405, 2.0, -1) == "CE"


class Prov:
    def __init__(self):
        self.bought = []

    async def get_quotes(self, symbols):
        return {"NIFTY": NS(ltp=24100.0, open=24000.0, is_demo=False, freshness="LIVE")}

    async def get_option(self, symbol, option_type="CE", otm_steps=0):
        return {"premium": 25.0, "name": f"{symbol} 25NOV 1400 {option_type}", "lot_size": 100,
                "instrument_key": f"NSE_FO|{symbol}1400{option_type}", "moneyness": "ATM", "expiry": "2099-11-25"}


def test_live_check_buys_call_with_20_40_exits_and_no_trailing(monkeypatch):
    from app.strategies import hv_orb as mod
    s = HVOpeningRangeBreak()
    monkeypatch.setattr(m, "hv_orb", s)
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(m.volume_leaders, "rvol", lambda sym, now: 3.4)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)
    m.hv_engine.positions.clear()
    m.hv_engine.risk_manager._active_symbols.clear()
    s.set_range("HVX", DAY, 1400.0, 1380.0)
    quotes = {"HVX": NS(ltp=1408.0, change_pct=2.1, is_demo=False, freshness="LIVE", high=1410, low=1379)}
    asyncio.run(m._hv_orb_check(Prov(), at(9, 40, 3), quotes))
    pos = [p for p in m.hv_engine.positions.values() if p["symbol"].startswith("HVX")]
    assert len(pos) == 1 and pos[0]["strategy"] == "HV_ORB"
    assert pos[0]["stop_loss"] == 20.0 and pos[0]["target_1"] == 35.0       # premium 25: -20% / +40%
    assert not pos[0].get("trail_pct")
    assert not any(p["symbol"].startswith("HVX") for p in m.paper_engine.positions.values())   # not in the terminal
    assert m.hv_engine is not m.paper_engine and m.hv_engine.half_book
    asyncio.run(m._hv_orb_check(Prov(), at(9, 45, 3), quotes))              # same stock, later bar: no 2nd buy
    assert len([p for p in m.hv_engine.positions.values() if p["symbol"].startswith("HVX")]) == 1


def test_one_buy_per_candle_highest_volume_first(monkeypatch):
    s = HVOpeningRangeBreak()
    monkeypatch.setattr(m, "hv_orb", s)
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    rv = {"AAA": 3.2, "BBB": 5.0, "CCC": 4.0}
    monkeypatch.setattr(m.volume_leaders, "rvol", lambda sym, now: rv.get(sym))
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)
    skipped = []
    monkeypatch.setattr(m, "_skip", lambda strat, sym, reason, side=None: skipped.append((sym, reason)))
    m.hv_engine.positions.clear()
    m.hv_engine.risk_manager._active_symbols.clear()
    quotes = {}
    for sym in rv:
        s.set_range(sym, DAY, 1400.0, 1380.0)
        quotes[sym] = NS(ltp=1408.0, change_pct=2.1, is_demo=False, freshness="LIVE", high=1410, low=1379)
    asyncio.run(m._hv_orb_check(Prov(), at(9, 40, 3), quotes))
    held = sorted(p["symbol"].split(" ")[0] for p in m.hv_engine.positions.values() if p.get("strategy") == "HV_ORB")
    assert held == ["BBB"]                                                    # 5x volume beats 4x and 3.2x
    assert [x[0] for x in skipped] == ["CCC", "AAA"] and all("this candle" in x[1] for x in skipped)
    from app.paper_trading.skip_replay import reason_group
    assert reason_group(skipped[0][1]) == "one per candle"
    asyncio.run(m._hv_orb_check(Prov(), at(9, 45, 3), quotes))              # skipped ones stay done for the day
    assert len([p for p in m.hv_engine.positions.values() if p.get("strategy") == "HV_ORB"]) == 1
    monkeypatch.setattr(settings, "HV_ORB_MAX_PER_BAR", 0)                   # 0 = no limit
    m.hv_engine.positions.clear(); m.hv_engine.risk_manager._active_symbols.clear()
    s2 = HVOpeningRangeBreak(); monkeypatch.setattr(m, "hv_orb", s2)
    for sym in rv:
        s2.set_range(sym, DAY, 1400.0, 1380.0)
    asyncio.run(m._hv_orb_check(Prov(), at(9, 40, 3), quotes))
    assert len([p for p in m.hv_engine.positions.values() if p.get("strategy") == "HV_ORB"]) == 3
