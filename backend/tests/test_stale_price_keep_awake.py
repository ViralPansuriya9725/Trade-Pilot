"""Auto buys skip options with an old price; the Mac is kept awake only in market hours."""

import asyncio
from datetime import date, datetime
from types import SimpleNamespace as NS

import pytest
import pytz

import app.main as m
from app.core.config import settings
from app.core.keep_awake import KeepAwake, in_window
from app.paper_trading import mcx
from app.paper_trading.engine import PaperTradingEngine
from app.paper_trading.skip_log import skip_log
from app.strategies.hv_orb import HVOpeningRangeBreak

IST = pytz.timezone("Asia/Kolkata")
DAY = date(2026, 11, 20)


def at(hh, mm, ss=0, day=20):
    return IST.localize(datetime(2026, 11, day, hh, mm, ss))


class Prov:
    last = (25.0, 10.0)

    async def get_quotes(self, symbols):
        return {"NIFTY": NS(ltp=24100.0, open=24000.0, is_demo=False, freshness="LIVE")}

    async def get_option(self, symbol, option_type="CE", otm_steps=0):
        return {"premium": 38.8, "name": f"{symbol} 25NOV 1400 {option_type}", "lot_size": 100,
                "instrument_key": f"NSE_FO|{symbol}", "moneyness": "ATM", "expiry": "2099-11-25"}

    async def get_last_trade(self, key):
        return self.last


@pytest.fixture
def hv(monkeypatch):
    s = HVOpeningRangeBreak()
    monkeypatch.setattr(m, "hv_orb", s)
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(m.volume_leaders, "rvol", lambda sym, now: 3.4)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)
    monkeypatch.setattr(settings, "OPTION_MAX_PRICE_AGE", 180)
    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    s.set_range("STLX", DAY, 1400.0, 1380.0)
    return s


def check(prov, now):
    q = {"STLX": NS(ltp=1408.0, change_pct=2.1, is_demo=False, freshness="LIVE", high=1410, low=1379)}
    asyncio.run(m._hv_orb_check(prov, now, q))
    return [p for p in m.paper_engine.positions.values() if p["symbol"].startswith("STLX")]


def test_old_price_is_skipped_then_bought_when_it_trades_again(hv, monkeypatch):
    skips = []
    monkeypatch.setattr(skip_log, "record", lambda *a, **k: skips.append(a))
    p = Prov()
    p.last = (38.8, 64800.0)                                    # last traded yesterday
    assert check(p, at(9, 35, 3)) == [] and not hv.traded_today("STLX", DAY)
    assert "old price" in skips[0][2]
    p.last = (110.0, 20.0)
    pos = check(p, at(9, 40, 3))
    assert len(pos) == 1 and hv.traded_today("STLX", DAY)
    assert pos[0]["entry_price"] == pytest.approx(110.0, rel=0.001)   # fresh price, not the chain's 38.8


def test_unknown_trade_time_is_skipped_and_zero_turns_the_check_off(hv, monkeypatch):
    p = Prov()
    p.last = (None, None)
    assert check(p, at(9, 35, 3)) == []
    monkeypatch.setattr(settings, "OPTION_MAX_PRICE_AGE", 0)
    assert len(check(p, at(9, 40, 3))) == 1


def test_mcx_auto_buy_needs_a_fresh_price_but_manual_does_not(monkeypatch):
    async def ready():
        return None

    async def quotes(token, keys):
        return {}
    row = {"type": "CE", "strike": 100.0, "key": "MCX_FO|1", "underlying_key": "F", "units": 10}
    monkeypatch.setattr(mcx.mcx_master, "ensure", ready)
    monkeypatch.setattr(mcx.mcx_master, "options", {"GOLDM": {"2099-12-29": [row]}})
    monkeypatch.setattr(mcx, "fetch_quotes", quotes)
    monkeypatch.setattr(mcx, "market_open", lambda now: True)
    cfg = NS(MCX_MAX_PRICE_AGE=300, CARRY_FORWARD=True, OPTION_TRAIL_SL_PCT=0)

    class P:
        auth = NS(get_token=lambda: None)

        class ws:
            @staticmethod
            async def subscribe(keys, mode="full"):
                return True

        async def get_ltp_by_key(self, key):
            return 50.0

        async def get_last_trade(self, key):
            return 50.0, 3000.0

    def buy(strategy):
        eng = PaperTradingEngine(initial_capital=1e6, history_path=None)
        eng.open_path = None
        return asyncio.run(mcx.buy_option(P(), eng, "GOLDM", "2099-12-29", 100.0, "CE", 1, 20, None, False, cfg,
                                          strategy=strategy))
    with pytest.raises(ValueError, match="old price"):
        buy("MCX_CE")
    assert buy("MANUAL")["lots"] == 1


def test_keep_awake_window_is_weekday_market_hours():
    w = lambda now: in_window(now, "08:55", "23:35")
    assert w(at(9, 0)) and w(at(22, 50)) and not w(at(8, 54)) and not w(at(23, 35))
    assert not w(at(10, 0, day=21))                             # Saturday


def test_keep_awake_starts_once_and_ends_outside_the_window():
    class Proc:
        ended = False

        def poll(self):
            return 0 if self.ended else None

        def terminate(self):
            self.ended = True
    started = []
    k = KeepAwake()
    k._popen = lambda cmd: started.append(Proc()) or started[-1]
    k.apply(True)
    k.apply(True)
    assert len(started) == 1 and k.active
    started[0].ended = True                                     # caffeinate killed: started again
    k.apply(True)
    assert len(started) == 2
    k.apply(False)
    assert started[1].ended and not k.active


def test_a_long_gap_between_checks_is_reported_as_sleep():
    k = KeepAwake()
    assert k.note_gap(1000.0) is None and k.note_gap(1030.0) is None
    assert k.note_gap(2000.0) == 970.0


def test_closed_lid_sleep_is_switched_off_in_market_hours_and_back_on():
    from types import SimpleNamespace as NS
    ran, batt = [], ["Now drawing from 'AC Power'\n -InternalBattery-0\t81%; charging;"]

    def cmd(c):
        ran.append(c)
        return NS(returncode=0, stdout=batt[0] if c[-1] == "batt" else "")
    k = KeepAwake()
    k._cmd = cmd
    cfg = NS(KEEP_AWAKE_MIN_BATTERY=20)
    sets = lambda: [c[-1] for c in ran if c[0] == "sudo"]
    k.set_lid(True, cfg)
    k.set_lid(True, cfg)                                        # already off: nothing run again
    assert sets() == ["1"] and k.lid_awake is True
    batt[0] = "Now drawing from 'Battery Power'\n -InternalBattery-0\t15%; discharging;"
    k.set_lid(True, cfg)                                        # low battery off the charger: sleep allowed again
    assert sets() == ["1", "0"] and k.lid_awake is False
    batt[0] = "Now drawing from 'Battery Power'\n -InternalBattery-0\t60%; discharging;"
    k.set_lid(True, cfg)
    k.stop()                                                    # TradePilot stopping: sleep back on
    assert sets() == ["1", "0", "1", "0"]


def test_no_sudo_rule_warns_once_and_changes_nothing(caplog):
    from types import SimpleNamespace as NS
    k = KeepAwake()
    k._cmd = lambda c: NS(returncode=1, stdout="")
    for _ in range(3):
        k.set_lid(True)
    assert k.lid_awake is None
    assert sum("setup_lid_awake.sh" in r.message for r in caplog.records) == 1


def test_stopping_says_so_instead_of_outside_market_hours(caplog):
    from types import SimpleNamespace as NS
    caplog.set_level("INFO", logger="tradepilot")
    k = KeepAwake()
    k._popen = lambda cmd: NS(poll=lambda: None, terminate=lambda: None)
    k._cmd = lambda c: NS(returncode=0, stdout="")
    k.apply(True)
    k.set_lid(True)
    k.stop()
    msgs = [r.message for r in caplog.records]
    assert "Keep awake: OFF (TradePilot stopping)" in msgs
    assert "Keep awake: closed-lid sleep back ON (TradePilot stopping)" in msgs
    assert not any("outside market hours" in m for m in msgs)


def test_lid_setting_changed_by_another_tradepilot_is_put_back():
    from types import SimpleNamespace as NS
    mac, sets = ["0"], []

    def cmd(c):
        if c[0] == "sudo":
            sets.append(c[-1]); mac[0] = c[-1]
        return NS(returncode=0, stdout=f" SleepDisabled\t\t{mac[0]}\n" if c == ["/usr/bin/pmset", "-g"] else "")
    k = KeepAwake()
    k._cmd = cmd
    k.set_lid(True)
    mac[0] = "0"                                                # the old process, stopping during a restart
    k.set_lid(True)
    k.set_lid(True)
    assert sets == ["1", "1"] and mac[0] == "1"
