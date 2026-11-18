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
