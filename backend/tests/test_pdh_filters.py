"""PDH entry filters (relative volume, NIFTY, min premium) and the stock-based stop."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytz

import app.main as m
from app.core.config import settings
from app.strategies.pdh_filters import relative_volume, todays_skips

IST = pytz.timezone("Asia/Kolkata")


def _bars(day, n_bars, vol):
    start = IST.localize(datetime.combine(day, datetime.min.time())).replace(hour=9, minute=15)
    return [NS(timestamp=start + timedelta(minutes=5 * i), volume=vol) for i in range(n_bars)]


def _history(now, today_vol, past_vol=1000, past_days=10):
    candles = []
    d = now.date()
    for k in range(past_days, 0, -1):
        candles += _bars(d - timedelta(days=k), 75, past_vol)
    candles += _bars(d, 75, today_vol)     # includes bars after "now": must be ignored
    return candles


def test_relative_volume_uses_completed_bars_only():
    now = IST.localize(datetime(2026, 11, 18, 10, 2))        # bars 09:15..09:55 complete (9 bars)
    assert abs(relative_volume(_history(now, 2000), now) - 2.0) < 1e-9
    assert relative_volume(_history(now, 2000), IST.localize(datetime(2026, 11, 18, 9, 17))) is None
    assert relative_volume(_history(now, 2000, past_days=3), now) is None   # not enough history


class FakeProvider:
    def __init__(self, nifty_ltp=24100.0, nifty_open=24000.0, today_vol=3000, premium=20.0, stock_ltp=1010.0):
        self.nifty = NS(ltp=nifty_ltp, open=nifty_open, is_demo=False, freshness="LIVE")
        self.stock_ltp = stock_ltp
        self.today_vol = today_vol
        self.premium = premium

    async def get_quotes(self, symbols):
        out = {}
        for s in symbols:
            out[s] = self.nifty if s == "NIFTY" else NS(ltp=self.stock_ltp, open=1000.0, is_demo=False, freshness="LIVE")
        return out

    async def get_historical_candles(self, symbol, timeframe="5m", limit=0):
        return _history(datetime.now(IST), self.today_vol)

    async def get_option(self, symbol, option_type="CE", otm_steps=0):
        return {"premium": self.premium, "name": f"{symbol} 24NOV 1000 CE", "lot_size": 100,
                "instrument_key": f"NSE_FO|{symbol}1000CE", "moneyness": "ATM", "expiry": "2099-11-24"}

    async def get_ltp_by_key(self, key):
        return self.premium

    def get_prev_close_by_key(self, key):
        return None


def _setup(monkeypatch, sym):
    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)
    monkeypatch.setattr(settings, "PDH_MIN_RVOL", 2.0)
    monkeypatch.setattr(settings, "PDH_MIN_PREMIUM", 10.0)
    monkeypatch.setattr(settings, "PDH_REQUIRE_NIFTY_UP", True)
    monkeypatch.setattr(settings, "PDH_STOP_MODE", "SPOT")
    monkeypatch.setattr(settings, "PDH_TARGET_PCT", 40.0)
    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    m.pdh_detector.set_levels(sym, datetime.now(IST).date(), prev_high=1000.0, prev_low=980.0)


def _opened(sym):
    return [p for p in m.paper_engine.positions.values() if p["status"] == "OPEN" and p["symbol"].startswith(sym)]


def _now_mid_session(monkeypatch):
    # make "now" mid-session so completed bars exist, whatever time the tests run
    fixed = IST.localize(datetime.combine(datetime.now(IST).date(), datetime.min.time())).replace(hour=11)
    import app.strategies.pdh_filters as f
    real = f.relative_volume
    monkeypatch.setattr(m, "relative_volume", lambda candles, _now: real(candles, fixed))


def test_breakout_passes_filters_and_uses_stock_stop(monkeypatch):
    _setup(monkeypatch, "AAA")
    _now_mid_session(monkeypatch)
    asyncio.run(m._enter_breakout_option(FakeProvider(), "AAA", "PDH_BREAKOUT", 1001.0))
    pos = _opened("AAA")
    assert len(pos) == 1
    p = pos[0]
    assert p["spot_stop"] == 998.0 and p["underlying"] == "AAA"   # 1000 - 0.2%
    assert p["stop_loss"] == 0.0
    assert abs(p["target_1"] - 28.0) < 0.01                        # 20 * 1.40


def test_each_filter_can_block(monkeypatch):
    _now_mid_session(monkeypatch)
    cases = {
        "NIF": FakeProvider(nifty_ltp=23900.0),          # NIFTY below open
        "VOL": FakeProvider(today_vol=1500),             # 1.5x < 2x
        "PRM": FakeProvider(premium=6.0),                # premium below Rs10
    }
    for sym, prov in cases.items():
        _setup(monkeypatch, sym)
        asyncio.run(m._enter_breakout_option(prov, sym, "PDH_BREAKOUT", 1001.0))
        assert _opened(sym) == [], sym
    reasons = " | ".join(x["reason"] for x in todays_skips())
    assert "NIFTY" in reasons and "volume 1.50x" in reasons and "premium" in reasons


def test_default_minimum_premium_is_10_for_pdh_pdl_and_5_for_high_volume(monkeypatch):
    defaults = type(settings).model_fields
    assert defaults["PDH_MIN_PREMIUM"].default == 10.0 and defaults["HV_ORB_MIN_PREMIUM"].default == 5.0
    _setup(monkeypatch, "CHP")
    _now_mid_session(monkeypatch)
    monkeypatch.setattr(settings, "PDH_MIN_PREMIUM", 10.0)
    asyncio.run(m._enter_breakout_option(FakeProvider(premium=9.95), "CHP", "PDH_BREAKOUT", 1001.0))
    assert _opened("CHP") == []
    asyncio.run(m._enter_breakout_option(FakeProvider(premium=10.0), "CHP", "PDH_BREAKOUT", 1001.0))
    assert len(_opened("CHP")) == 1


def test_stock_stop_closes_option(monkeypatch):
    _setup(monkeypatch, "BBB")
    _now_mid_session(monkeypatch)
    prov = FakeProvider()
    asyncio.run(m._enter_breakout_option(prov, "BBB", "PDH_BREAKOUT", 1001.0))
    assert len(_opened("BBB")) == 1
    now = IST.localize(datetime.combine(datetime.now(IST).date(), datetime.min.time())).replace(hour=11)
    prov.stock_ltp = 1005.0
    asyncio.run(m._manage_option_positions(prov, now))
    assert len(_opened("BBB")) == 1                     # still above the stop
    prov.stock_ltp = 997.5
    asyncio.run(m._manage_option_positions(prov, now))
    assert _opened("BBB") == []
    assert m.paper_engine.closed_trades[-1]["exit_reason"] == "SPOT_STOP"


def test_manual_stop_loss_replaces_stock_stop(monkeypatch):
    _setup(monkeypatch, "CCC")
    _now_mid_session(monkeypatch)
    asyncio.run(m._enter_breakout_option(FakeProvider(), "CCC", "PDH_BREAKOUT", 1001.0))
    pid = _opened("CCC")[0]["id"]
    ok, _ = m.paper_engine.set_exit_levels(pid, stop_loss=15.0)
    assert ok and "spot_stop" not in m.paper_engine.positions[pid]


def test_premium_stop_20_target_20_and_trailing(monkeypatch):
    _setup(monkeypatch, "TRL")
    _now_mid_session(monkeypatch)
    monkeypatch.setattr(settings, "PDH_STOP_MODE", "PREMIUM")
    monkeypatch.setattr(settings, "OPTION_SL_PCT", 20.0)
    monkeypatch.setattr(settings, "PDH_TARGET_PCT", 20.0)
    monkeypatch.setattr(settings, "OPTION_TRAIL_START_PCT", 10.0)
    monkeypatch.setattr(settings, "OPTION_TRAIL_SL_PCT", 10.0)
    asyncio.run(m._enter_breakout_option(FakeProvider(premium=20.0), "TRL", "PDH_BREAKOUT", 1001.0))
    p = _opened("TRL")[0]
    e = p["entry_price"]
    assert abs(p["stop_loss"] - round(20.0 * 0.8, 2)) < 0.01 and abs(p["target_1"] - 24.0) < 0.01
    assert "spot_stop" not in p
    tick = lambda px: m.paper_engine.update_price_tick(p["symbol"], px, px, px)
    tick(e * 1.05)                         # +5%: below the 10% start, stop unchanged
    assert abs(p["stop_loss"] - 16.0) < 0.01 and not p.get("trailing_active")
    tick(e * 1.15)                         # +15%: stop -> 10% under the peak
    assert p["trailing_active"] and abs(p["stop_loss"] - round(e * 1.15 * 0.9, 2)) < 0.01
    tick(e * 1.10)                         # pullback: stop never moves down
    assert abs(p["stop_loss"] - round(e * 1.15 * 0.9, 2)) < 0.01
    tick(e * 1.02)                         # falls through the trailed stop
    assert p["status"] == "CLOSED"
    assert m.paper_engine.closed_trades[-1]["exit_reason"] == "TRAIL_STOP"
    assert m.paper_engine.closed_trades[-1]["net_pnl"] > -500   # locked near breakeven, not -20%


def _cross(sym, below, above, hour=11, minute=0):
    day = datetime.now(IST).date()
    t = lambda mi: IST.localize(datetime.combine(day, datetime.min.time())).replace(hour=hour, minute=mi)
    m.pdh_detector.check(sym, below, t(minute))
    return m.pdh_detector.check(sym, above, t(minute + 1))


def test_reentry_after_stop_loss_needs_fresh_break_and_respects_cap(monkeypatch):
    _setup(monkeypatch, "REE")
    _now_mid_session(monkeypatch)
    monkeypatch.setattr(settings, "PDH_STOP_MODE", "PREMIUM")
    monkeypatch.setattr(settings, "OPTION_SL_PCT", 10.0)
    monkeypatch.setattr(settings, "PDH_REENTER_AFTER_SL", True)
    monkeypatch.setattr(settings, "PDH_MAX_ENTRIES_PER_DAY", 2)
    monkeypatch.setattr(m.pdh_detector, "entry_cutoff", datetime.max.time())
    day = datetime.now(IST).date()
    prov = FakeProvider(premium=20.0)

    # 1st break -> buy
    assert _cross("REE", 999.0, 1001.0, minute=0) == "PDH_BREAKOUT"
    asyncio.run(m._enter_breakout_option(prov, "REE", "PDH_BREAKOUT", 1001.0))
    p1 = _opened("REE")[0]
    assert p1["entry_no"] == 1
    # no new signal while it's open
    assert _cross("REE", 999.0, 1001.0, minute=5) is None
    # stop loss hit -> re-armed
    m.paper_engine.update_price_tick(p1["symbol"], 17.0, 17.0, 17.0)
    assert p1["status"] == "CLOSED" and not m.pdh_detector.fired_today("REE", day)
    # stock still above PDH: no buy until it dips back and breaks again
    assert m.pdh_detector.check("REE", 1003.0, IST.localize(datetime.combine(day, datetime.min.time())).replace(hour=11, minute=10)) is None
    assert _cross("REE", 999.0, 1002.0, minute=12) == "PDH_BREAKOUT"
    asyncio.run(m._enter_breakout_option(prov, "REE", "PDH_BREAKOUT", 1002.0))
    p2 = _opened("REE")[0]
    assert p2["entry_no"] == 2
    # 2nd stop loss: cap of 2 reached, not re-armed
    m.paper_engine.update_price_tick(p2["symbol"], 17.0, 17.0, 17.0)
    assert m.pdh_detector.fired_today("REE", day)
    assert _cross("REE", 999.0, 1002.0, minute=20) is None


def test_no_reentry_after_target(monkeypatch):
    _setup(monkeypatch, "TGX")
    _now_mid_session(monkeypatch)
    monkeypatch.setattr(settings, "PDH_STOP_MODE", "PREMIUM")
    monkeypatch.setattr(settings, "PDH_REENTER_AFTER_SL", True)
    day = datetime.now(IST).date()
    m.pdh_detector.mark_fired("TGX", day)
    asyncio.run(m._enter_breakout_option(FakeProvider(premium=20.0), "TGX", "PDH_BREAKOUT", 1001.0))
    p = _opened("TGX")[0]
    m.paper_engine.update_price_tick(p["symbol"], 30.0, 30.0, 30.0)     # +10%: half booked, the rest trails
    m.paper_engine.update_price_tick(p["symbol"], 25.0, 25.0, 25.0)     # the rest stopped out by its trail
    assert p["status"] == "CLOSED" and m.paper_engine.closed_trades[-1]["exit_reason"] == "TRAIL_STOP"
    assert m.pdh_detector.fired_today("TGX", day)                       # a half-booked winner: no re-entry
    m.paper_engine.positions.clear()
    m._seed_fired_from_todays_trades(datetime.now(IST))                  # and the same after a restart
    assert m.pdh_detector.fired_today("TGX", day)


def test_restart_rebuilds_rearmed_state(monkeypatch, tmp_path):
    from app.strategies.pdh_breakout import PDHBreakoutDetector
    day = datetime.now(IST).date()
    d = PDHBreakoutDetector(state_path=tmp_path / "s.json")
    monkeypatch.setattr(m, "pdh_detector", d)
    monkeypatch.setattr(settings, "PDH_REENTER_AFTER_SL", True)
    monkeypatch.setattr(settings, "PDH_MAX_ENTRIES_PER_DAY", 3)
    now_iso = datetime.now(IST).isoformat()
    monkeypatch.setattr(m.paper_engine, "closed_trades", [
        {"symbol": "XYZ 24NOV 100 CE", "strategy": "PDH_BREAKOUT", "opened_at": now_iso, "closed_at": now_iso,
         "exit_reason": "STOP_LOSS"},
        {"symbol": "QQQ 24NOV 100 CE", "strategy": "PDH_BREAKOUT", "opened_at": now_iso, "closed_at": now_iso,
         "exit_reason": "TARGET"},
    ])
    m.paper_engine.positions.clear()
    m._seed_fired_from_todays_trades(datetime.now(IST))
    assert not d.fired_today("XYZ", day) and d.entries_today("XYZ", day) == 1    # stopped out: may buy again
    assert d.fired_today("QQQ", day)                                             # hit target: done for today
    assert not PDHBreakoutDetector(state_path=tmp_path / "s.json").fired_today("XYZ", day)   # persisted


def _setup_pdl(monkeypatch, sym):
    _setup(monkeypatch, sym)
    monkeypatch.setattr(settings, "OPTION_STRIKES_PE", None)
    monkeypatch.setattr(settings, "PDL_MIN_RVOL", 2.0)
    monkeypatch.setattr(settings, "PDL_REQUIRE_NIFTY_DOWN", False)
    monkeypatch.setattr(settings, "PDH_TARGET_PCT", 20.0)


def test_pdl_breakdown_buys_put_with_premium_stop_even_when_nifty_up(monkeypatch):
    _setup_pdl(monkeypatch, "PDL1")
    _now_mid_session(monkeypatch)
    asyncio.run(m._enter_breakout_option(FakeProvider(nifty_ltp=24100.0), "PDL1", "PDL_BREAKDOWN", 979.0))
    pos = _opened("PDL1")
    assert len(pos) == 1
    p = pos[0]
    assert p["strategy"] == "PDL_BREAKDOWN" and p["side"] == "LONG" and not p.get("spot_stop")
    assert abs(p["stop_loss"] - 18.0) < 0.01 and abs(p["target_1"] - 24.0) < 0.01   # -10% / +20% on 20


def test_pdl_filters_block_low_volume_and_nifty_when_enabled(monkeypatch):
    _now_mid_session(monkeypatch)
    _setup_pdl(monkeypatch, "PDL2")
    asyncio.run(m._enter_breakout_option(FakeProvider(today_vol=1900), "PDL2", "PDL_BREAKDOWN", 979.0))
    assert _opened("PDL2") == []
    _setup_pdl(monkeypatch, "PDL3")
    monkeypatch.setattr(settings, "PDL_REQUIRE_NIFTY_DOWN", True)
    asyncio.run(m._enter_breakout_option(FakeProvider(nifty_ltp=24100.0), "PDL3", "PDL_BREAKDOWN", 979.0))
    assert _opened("PDL3") == []
    reasons = " | ".join(x["reason"] for x in todays_skips())
    assert "PDL: volume 1.90x" in reasons and "PDL: NIFTY" in reasons


def test_pdl_rearms_after_stop_loss(monkeypatch):
    _setup_pdl(monkeypatch, "PDL4")
    monkeypatch.setattr(settings, "PDH_REENTER_AFTER_SL", True)
    _now_mid_session(monkeypatch)
    today = datetime.now(IST).date()
    m.pdh_detector.mark_fired("PDL4", today)
    asyncio.run(m._enter_breakout_option(FakeProvider(), "PDL4", "PDL_BREAKDOWN", 979.0))
    p = _opened("PDL4")[0]
    m.paper_engine.update_price_tick(p["symbol"], 17.0, 17.0, 17.0)
    assert m.paper_engine.closed_trades[-1]["exit_reason"] == "STOP_LOSS"
    assert not m.pdh_detector.fired_today("PDL4", today)          # re-armed for a fresh break


def _clock(monkeypatch, hh, mm, ss=0):
    """Pretend it is hh:mm:ss today (for main.py's datetime.now)."""
    fixed = IST.localize(datetime.combine(datetime.now(IST).date(), datetime.min.time())).replace(
        hour=hh, minute=mm, second=ss)

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    monkeypatch.setattr(m, "datetime", FakeDT)
    return fixed


def test_opening_breakout_is_held_then_bought_after_first_bar(monkeypatch):
    _setup(monkeypatch, "OPN")
    _now_mid_session(monkeypatch)
    m._pending_open_breakouts.clear()
    _clock(monkeypatch, 9, 16)
    asyncio.run(m._enter_breakout_option(FakeProvider(), "OPN", "PDH_BREAKOUT", 1001.0))
    assert _opened("OPN") == [] and "OPN" in m._pending_open_breakouts
    assert not any(x["symbol"] == "OPN" for x in todays_skips())        # held, not skipped

    now = _clock(monkeypatch, 9, 20, 20)
    stock = NS(ltp=1012.0, is_demo=False, freshness="LIVE")
    asyncio.run(m._process_pending_breakouts(FakeProvider(), now, {"OPN": stock}))
    assert len(_opened("OPN")) == 1 and "OPN" not in m._pending_open_breakouts


def test_opening_breakout_that_faded_by_0920_is_skipped(monkeypatch):
    _setup(monkeypatch, "FAD")
    m._pending_open_breakouts.clear()
    _clock(monkeypatch, 9, 15, 30)
    asyncio.run(m._enter_breakout_option(FakeProvider(), "FAD", "PDH_BREAKOUT", 1001.0))
    now = _clock(monkeypatch, 9, 20, 20)
    back_below = NS(ltp=998.0, is_demo=False, freshness="LIVE")
    asyncio.run(m._process_pending_breakouts(FakeProvider(), now, {"FAD": back_below}))
    assert _opened("FAD") == []
    assert any(x["symbol"] == "FAD" and "faded" in x["reason"] for x in todays_skips())


def test_skips_survive_a_restart(tmp_path, monkeypatch):
    import app.strategies.pdh_filters as f
    path = tmp_path / "skips.json"
    monkeypatch.setattr(f, "_skips", [])
    f.load_skips(path)
    f.record_skip("YESBANK", "volume 0.98x normal < 1.75x")
    monkeypatch.setattr(f, "_skips", [])
    f.load_skips(path)
    assert [x["symbol"] for x in f.todays_skips()] == ["YESBANK"]
