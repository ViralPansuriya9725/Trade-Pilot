"""Every F&O stock is scanned for previous-day-high breakouts."""

import asyncio
import time
from datetime import datetime, timedelta

import pytz

from app.providers.upstox.instruments import UpstoxInstruments
from app.providers.upstox.websocket import UpstoxWebSocketClient
from app.schemas.market import InstrumentSchema

IST = pytz.timezone("Asia/Kolkata")


def _instruments_with_master():
    ins = UpstoxInstruments(watchlist=["NIFTY", "RELIANCE"])
    ins._meta = {
        "RELIANCE": {"instrument_key": "NSE_EQ|R", "name": "Reliance", "tick_size": 0.1},
        "DIXON": {"instrument_key": "NSE_EQ|D", "name": "Dixon", "tick_size": 0.5},
        "NOTFNO": {"instrument_key": "NSE_EQ|X", "name": "Cash only"},
    }
    ins._lots = {"RELIANCE": 500, "DIXON": 50, "NIFTY": 65}   # NIFTY future: index, no EQ row
    ins._loaded_at = time.monotonic()
    for s, it in ins._meta.items():
        ins._symbol_map[s] = it["instrument_key"]
        ins._key_to_symbol[it["instrument_key"]] = s
    return ins


def test_fno_universe_is_every_stock_with_futures():
    ins = _instruments_with_master()
    uni = asyncio.run(ins.fno_stocks())
    assert [(i.symbol, i.lot_size) for i in uni] == [("DIXON", 50), ("RELIANCE", 500)]
    assert all(i.is_fno_eligible and i.segment == "EQUITY" for i in uni)
    found = asyncio.run(ins.find("dixon"))          # outside the watchlist, still tradable
    assert found and found.id == "NSE_EQ|D"


def test_feed_streams_universe_in_ltpc_and_upgrades_to_full():
    ws = UpstoxWebSocketClient(lambda: None)
    asyncio.run(ws.subscribe(["A", "B"]))                     # watchlist: full
    asyncio.run(ws.subscribe(["B", "C", "D"], mode="ltpc"))   # universe: B stays full
    assert ws._modes == {"A": "full", "B": "full", "C": "ltpc", "D": "ltpc"}
    asyncio.run(ws.subscribe(["C"], mode="full"))             # bought C's option chain? upgrade
    assert ws._modes["C"] == "full" and len(ws.active_subscriptions) == 4
    asyncio.run(ws.unsubscribe(["D"]))
    assert "D" not in ws._modes


def test_worker_scans_stocks_outside_the_watchlist(monkeypatch):
    import app.main as m
    from app.schemas.market import QuoteSchema
    from app.core.config import settings

    monkeypatch.setattr(settings, "PDH_UNIVERSE", "FNO")
    today = datetime.now(IST).date()
    dixon = InstrumentSchema(id="NSE_EQ|D", symbol="DIXON", name="Dixon", exchange="NSE", segment="EQUITY",
                             lot_size=50, tick_size=0.5, is_fno_eligible=True)

    class Bar:
        def __init__(self, day, high, low):
            self.timestamp = IST.localize(datetime.combine(day, datetime.min.time()))
            self.high, self.low = high, low

    class P:
        async def get_fno_universe(self):
            return [dixon]

        async def get_historical_candles(self, sym, timeframe, limit):
            return [Bar(today - timedelta(days=1), 15000.0, 14800.0), Bar(today, 15100.0, 14900.0)]

    p = P()
    uni = asyncio.run(m._pdh_universe(p, []))
    assert [i.symbol for i in uni] == ["DIXON"]
    asyncio.run(m._refresh_pdh_levels(p, uni, today))
    assert m.pdh_detector.has_levels_for("DIXON", today)
    assert m.pdh_detector.levels("DIXON").prev_high == 15000.0     # yesterday's, not today's candle
