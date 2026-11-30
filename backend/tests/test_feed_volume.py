"""High Volume trades need volume and a real opening range while the live feed is up."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytz

import app.main as m
from app.core.config import settings
from app.providers.upstox import MarketDataFeedV3_pb2 as pb
from app.providers.upstox.client import UpstoxProvider
from app.providers.upstox.protobuf_decoder import UpstoxProtobufDecoder
from app.strategies.hv_orb import HVOpeningRangeBreak

IST = pytz.timezone("Asia/Kolkata")
KEY = "NSE_EQ|TEST"


def at(day, hh, mm, ss=0):
    return IST.localize(datetime(2026, 11, day, hh, mm, ss))


def frame(when, ltp, volume=0, high=0.0):
    fr = pb.FeedResponse()
    ff = fr.feeds[KEY].fullFeed.marketFF
    ff.ltpc.ltp, ff.ltpc.cp, ff.ltpc.ltt = ltp, 100.0, int(when.timestamp() * 1000)
    if volume:
        ff.vtt = volume
    if high:
        d = ff.marketOHLC.ohlc.add()
        d.interval, d.open, d.high, d.low = "1d", 101.0, high, 99.0
    return UpstoxProtobufDecoder.decode_feed(fr.SerializeToString())


def test_fno_universe_is_subscribed_with_volume(monkeypatch):
    p = UpstoxProvider()

    async def instruments():
        return [NS(id="W")]

    async def fno():
        return [NS(id=KEY)]
    monkeypatch.setattr(p.instruments, "sync_instruments", instruments)
    monkeypatch.setattr(p.instruments, "fno_stocks", fno)
    monkeypatch.setattr(p.ws, "start", lambda: None)
    monkeypatch.setattr(settings, "PDH_UNIVERSE", "FNO")
    asyncio.run(p.connect())
    assert p.ws._modes[KEY] == "full"


def test_full_tick_gives_volume_and_day_high():
    p = UpstoxProvider()
    p._on_feed(frame(at(30, 9, 40), 110.0, 5000, 112.0))
    q = p._quote_from_tick("TEST", KEY)
    assert (q.volume, q.high, q.low) == (5000, 112.0, 99.0)


def test_yesterdays_volume_does_not_carry_into_a_new_day():
    p = UpstoxProvider()
    p._on_feed(frame(at(27, 15, 29), 110.0, 900000, 112.0))
    p._on_feed(frame(at(27, 15, 30), 111.0))                    # same day: kept
    assert p._quote_from_tick("TEST", KEY).volume == 900000
    p._on_feed(frame(at(30, 9, 15, 1), 105.0))                  # new day, no volume in the tick yet
    q = p._quote_from_tick("TEST", KEY)
    assert (q.volume, q.high) == (0, 105.0)


def test_opening_range_comes_from_candles_not_the_quote(monkeypatch):
    hv = HVOpeningRangeBreak()
    monkeypatch.setattr(m, "hv_orb", hv)
    monkeypatch.setattr(m, "_hv_range_tried", {})
    monkeypatch.setattr(m, "_hv_range_loader", None)
    monkeypatch.setattr(m, "PDH_LOAD_PAUSE_SECONDS", 0)
    monkeypatch.setattr(m.volume_leaders, "rvol", lambda s, now: {"HOT": 25.0, "NEAR": 2.2, "CALM": 1.0}[s])
    monkeypatch.setattr(settings, "HV_ORB_MIN_RVOL", 3.0)
    asked = []

    class Prov:
        async def get_historical_candles(self, sym, timeframe, limit):
            asked.append(sym)
            return [NS(timestamp=at(30, 9, 15) + timedelta(minutes=5 * i), high=1870.0 + i, low=1830.0 + i) for i in range(4)]

    flat = NS(ltp=1926.0, high=1926.0, low=1926.0, is_demo=False, freshness="LIVE")   # a price-only quote
    quotes = {"HOT": flat, "NEAR": flat, "CALM": flat}

    async def go(now):
        m._hv_ensure_ranges(Prov(), now, quotes)
        if m._hv_range_loader:
            await m._hv_range_loader
    asyncio.run(go(at(30, 9, 30, 5)))
    assert asked == []                                          # 09:25 bar may not be final yet
    asyncio.run(go(at(30, 9, 30, 40)))
    assert asked == ["HOT", "NEAR"]
    assert hv.range_for("HOT", at(30, 9, 30).date()) == (1872.0, 1830.0) and not hv.range_for("CALM", at(30, 9, 30).date())
