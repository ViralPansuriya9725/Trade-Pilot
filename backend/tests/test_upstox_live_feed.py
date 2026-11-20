"""
Offline tests for the Upstox V3 live path: protobuf decoding, tick -> quote
conversion, and forming-bar detection. Frames are built with the official
protobuf bindings, so they are byte-identical to what Upstox sends.
"""

import time
from datetime import datetime, timedelta

import pytz

from app.providers.upstox import MarketDataFeedV3_pb2 as pb
from app.providers.upstox.client import UpstoxProvider
from app.providers.upstox.historical_data import UpstoxHistoricalData
from app.providers.upstox.protobuf_decoder import UpstoxProtobufDecoder

IST = pytz.timezone("Asia/Kolkata")
RELIANCE = "NSE_EQ|INE002A01018"
NIFTY = "NSE_INDEX|Nifty 50"


def _frame() -> bytes:
    fr = pb.FeedResponse()
    fr.type = pb.Type.Value("live_feed")
    fr.currentTs = 1763368426000

    eq = fr.feeds[RELIANCE].fullFeed.marketFF
    eq.ltpc.ltp = 1520.4
    eq.ltpc.ltt = 1763368425000
    eq.ltpc.ltq = 10
    eq.ltpc.cp = 1500.0
    eq.vtt = 2_345_678
    eq.atp = 1512.25
    q = eq.marketLevel.bidAskQuote.add()
    q.bidP, q.askP, q.bidQ, q.askQ = 1520.3, 1520.5, 100, 120
    day = eq.marketOHLC.ohlc.add()
    day.interval, day.open, day.high, day.low, day.close = "1d", 1505.0, 1525.0, 1498.0, 1520.4
    minute = eq.marketOHLC.ohlc.add()
    minute.interval, minute.open, minute.high, minute.low = "I1", 1519.0, 1521.0, 1518.0

    idx = fr.feeds[NIFTY].fullFeed.indexFF
    idx.ltpc.ltp = 25910.55
    idx.ltpc.cp = 25800.0
    iday = idx.marketOHLC.ohlc.add()
    iday.interval, iday.open, iday.high, iday.low = "1d", 25820.0, 25950.0, 25790.0
    return fr.SerializeToString()


def test_decoder_extracts_equity_and_index_ticks():
    decoded = UpstoxProtobufDecoder.decode_feed(_frame())
    assert decoded["type"] == "live_feed"
    assert decoded["current_ts"] == 1763368426000

    eq = decoded["ticks"][RELIANCE]
    assert eq["ltp"] == 1520.4
    assert eq["cp"] == 1500.0
    assert eq["volume"] == 2_345_678
    assert eq["atp"] == 1512.25
    assert eq["bid"] == 1520.3 and eq["ask"] == 1520.5
    # session OHLC comes from the "1d" bar, not the 1-minute bar
    assert (eq["open"], eq["high"], eq["low"]) == (1505.0, 1525.0, 1498.0)

    ix = decoded["ticks"][NIFTY]
    assert ix["ltp"] == 25910.55
    assert ix["high"] == 25950.0


def test_decoder_ignores_garbage_and_empty():
    assert UpstoxProtobufDecoder.decode_feed(b"") is None
    assert UpstoxProtobufDecoder.decode_feed(b"\xff\xff\xff\xff") is None


def test_market_info_frame():
    fr = pb.FeedResponse()
    fr.type = pb.Type.Value("market_info")
    fr.marketInfo.segmentStatus["NSE_EQ"] = pb.MarketStatus.Value("NORMAL_OPEN")
    decoded = UpstoxProtobufDecoder.decode_feed(fr.SerializeToString())
    assert decoded["market_info"] == {"NSE_EQ": "NORMAL_OPEN"}
    assert decoded["ticks"] == {}


def test_provider_turns_ticks_into_live_quotes():
    provider = UpstoxProvider()
    provider.ws.is_connected = True
    provider._on_feed(UpstoxProtobufDecoder.decode_feed(_frame()))

    q = provider._quote_from_tick("RELIANCE", RELIANCE)
    assert q.ltp == 1520.4
    assert q.change_pct == round((1520.4 - 1500.0) / 1500.0 * 100, 2)
    assert q.vwap == 1512.25
    assert q.volume == 2_345_678
    assert q.is_demo is False and q.data_source == "UPSTOX"
    assert q.freshness == "LIVE"

    # partial ltpc-only update keeps the other fields
    fr = pb.FeedResponse()
    fr.feeds[RELIANCE].ltpc.ltp = 1522.0
    provider._on_feed(UpstoxProtobufDecoder.decode_feed(fr.SerializeToString()))
    q2 = provider._quote_from_tick("RELIANCE", RELIANCE)
    assert q2.ltp == 1522.0 and q2.vwap == 1512.25

    # feed down -> marked stale
    provider.ws.is_connected = False
    assert provider._quote_from_tick("RELIANCE", RELIANCE).freshness == "STALE"


def test_forming_bar_detection():
    now = datetime.now(IST)
    closed = UpstoxHistoricalData._bar_is_closed(now - timedelta(minutes=40), "minutes", 15)
    # a bar whose 15-minute window has not ended yet (tomorrow 10:00, so it works at any clock time)
    forming_start = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    forming = UpstoxHistoricalData._bar_is_closed(forming_start, "minutes", 15)
    assert closed is True
    assert forming is False
    yesterday = (now - timedelta(days=1)).replace(hour=9, minute=15)
    assert UpstoxHistoricalData._bar_is_closed(yesterday, "days", 1440) is True


def test_candle_requests_pause_after_rate_limit(monkeypatch):
    import asyncio
    import httpx
    from app.providers.upstox.historical_data import UpstoxHistoricalData

    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(429, text="rate limited")

    hd = UpstoxHistoricalData(lambda: "test-token")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            first = await hd._fetch(client, "https://api.upstox.com/v3/historical-candle/x", {})
            second = await hd._fetch(client, "https://api.upstox.com/v3/historical-candle/y", {})
        return first, second

    first, second = asyncio.run(run())
    assert first == [] and second == []
    assert len(calls) == 1          # the second request was never sent
    assert hd.rate_limited
