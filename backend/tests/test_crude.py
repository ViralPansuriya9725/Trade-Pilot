"""MCX crude oil evening breakout: signal rules and the paper trading loop."""

import asyncio
from datetime import datetime, timedelta

import pytz

import app.main as m
from app.paper_trading.engine import PaperTradingEngine
from app.strategies.crude_evening import atr, evening_signal
from app.strategies.swifttrend.models import CandleBar

IST = pytz.timezone("Asia/Kolkata")
DAY = datetime.combine(datetime.now(IST).date(), datetime.min.time())   # trades are stamped with real time
CONTRACT = {"instrument_key": "MCX_FO|576265", "symbol": "CRUDEOILM FUT 18 DEC 26", "lot_size": 10,
            "expiry": "2026-12-18"}


def _bars(closes_after_18=(), base=5500.0):
    """Today 09:00-17:45 flat around base (range base-20 .. base+20), then the given evening closes."""
    start = IST.localize(DAY.replace(hour=9))
    bars = []
    for i in range(36):                      # 09:00 .. 17:45
        bars.append(CandleBar(start + timedelta(minutes=15 * i), base, base + 20, base - 20, base))
    t = IST.localize(DAY.replace(hour=18))
    for i, c in enumerate(closes_after_18):
        bars.append(CandleBar(t + timedelta(minutes=15 * i), c, max(c, base) + 2, min(c, base) - 2, c))
    return bars


def _at(h, mnt):
    return IST.localize(DAY.replace(hour=h, minute=mnt))


def test_atr_matches_constant_range():
    assert abs(atr(_bars()) - 40.0) < 1e-6


def test_long_and_short_breakouts_on_completed_bar():
    sig = evening_signal(_bars([5510, 5530]), _at(18, 31))
    assert sig and sig.side == "BUY" and sig.range_high == 5520 and sig.range_low == 5480
    sig = evening_signal(_bars([5470]), _at(18, 16))
    assert sig and sig.side == "SELL"


def test_no_signal_inside_range_forming_bar_or_stale_breakout():
    assert evening_signal(_bars([5510, 5500]), _at(18, 31)) is None       # never closed outside
    assert evening_signal(_bars([5530]), _at(18, 10)) is None              # 18:00 bar still forming
    assert evening_signal(_bars([5530, 5540]), _at(18, 31)) is None        # breakout was the earlier bar
    assert evening_signal(_bars([5530]), _at(17, 50)) is None              # before the evening


class FakeProvider:
    def __init__(self, candles, ltp):
        self.candles, self.ltp = candles, ltp
        self.historical = self

    async def get_candles(self, key, timeframe="15m", limit=200, to_date=None):
        return self.candles

    async def get_ltp_by_key(self, key):
        return self.ltp


def _setup(monkeypatch):
    e = PaperTradingEngine(initial_capital=1_000_000)
    e.open_path = None
    e.history.path = None
    monkeypatch.setattr(m, "paper_engine", e)

    async def fake_future(*a, **k):
        return CONTRACT
    monkeypatch.setattr(m, "current_future", fake_future)
    return e


def test_short_entry_stop_and_one_trade_per_day(monkeypatch):
    e = _setup(monkeypatch)
    prov = FakeProvider(_bars([5470]), 5468.0)
    asyncio.run(m._crude_step(prov, _at(18, 16)))
    pos = [p for p in e.positions.values() if p["status"] == "OPEN"]
    assert len(pos) == 1
    p = pos[0]
    assert p["side"] == "SHORT" and p["quantity"] == 10 and p["strategy"] == "CRUDE_EVENING"
    assert p["stop_loss"] > 5468 and p["instrument_key"] == CONTRACT["instrument_key"]
    # price runs up through the stop -> stopped out
    e.update_price_tick(p["symbol"], p["stop_loss"] + 1, p["stop_loss"] + 1, p["stop_loss"] + 1)
    assert p["status"] != "OPEN" and e.closed_trades[-1]["exit_reason"] == "STOP_LOSS"
    # a second breakout later the same evening is ignored
    asyncio.run(m._crude_step(FakeProvider(_bars([5470, 5490, 5460]), 5460.0), _at(18, 46)))
    assert not [p for p in e.positions.values() if p["status"] == "OPEN"]


def test_square_off_at_exit_time(monkeypatch):
    e = _setup(monkeypatch)
    asyncio.run(m._crude_step(FakeProvider(_bars([5530]), 5532.0), _at(18, 16)))
    assert [p for p in e.positions.values() if p["status"] == "OPEN"][0]["side"] == "LONG"
    asyncio.run(m._crude_step(FakeProvider(_bars([5530]), 5550.0), _at(23, 21)))
    assert not [p for p in e.positions.values() if p["status"] == "OPEN"]
    assert e.closed_trades[-1]["exit_reason"] == "EOD_CLOSE"


def test_no_entry_before_range_end_or_after_last_entry(monkeypatch):
    e = _setup(monkeypatch)
    asyncio.run(m._crude_step(FakeProvider(_bars([5530]), 5532.0), _at(17, 0)))
    asyncio.run(m._crude_step(FakeProvider(_bars([5530]), 5532.0), _at(22, 45)))
    assert not e.positions


def test_missed_breakout_is_not_chased(monkeypatch):
    e = _setup(monkeypatch)
    asyncio.run(m._crude_step(FakeProvider(_bars([5530, 5540, 5550]), 5552.0), _at(18, 46)))
    assert not e.positions
    assert "missed" in m.crude_state.data["status"]
