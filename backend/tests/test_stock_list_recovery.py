"""TradePilot started without internet: the stocks must stream once it returns, without a restart."""
import asyncio
import gzip
import json

import httpx

from app.core.config import settings
from app.providers.upstox import client as client_mod, instruments as ins_mod

ROWS = [{"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": s, "instrument_key": f"NSE_EQ|{s}", "name": s}
        for s in ("RELIANCE", "TCS", "DIXON")] + [
        {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_symbol": s, "lot_size": 50} for s in ("RELIANCE", "TCS", "DIXON")]
NET = {"up": False, "calls": 0}


class Net:
    def __init__(self, **kw): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def get(self, *a, **kw):
        NET["calls"] += 1
        await asyncio.sleep(0)
        if not NET["up"]:
            raise httpx.ConnectError("no internet")
        return httpx.Response(200, content=gzip.compress(json.dumps(ROWS).encode()))


def offline(monkeypatch):
    NET.update(up=False, calls=0)
    monkeypatch.setattr(ins_mod.httpx, "AsyncClient", Net)
    monkeypatch.setattr(settings, "PDH_UNIVERSE", "FNO")


def test_stocks_stream_by_themselves_once_the_internet_returns(monkeypatch):
    offline(monkeypatch)
    monkeypatch.setattr(ins_mod, "MASTER_RETRY_SECONDS", 0.0)
    monkeypatch.setattr(client_mod, "STOCK_LIST_RETRY_SECONDS", 0.01)
    sent = []

    class Socket:
        async def send(self, frame):
            sent.extend(json.loads(frame)["data"]["instrumentKeys"])

    async def go():
        p = client_mod.UpstoxProvider()
        monkeypatch.setattr(p.ws, "start", lambda: None)
        await p.connect()
        assert not any(k.startswith("NSE_EQ") for k in p.ws.active_subscriptions)
        p.ws._ws = Socket()                                   # logged in and connected before the list arrived
        await asyncio.sleep(0.05)
        assert not p._recovery.done()                         # still offline, still trying
        NET["up"] = True
        await asyncio.wait_for(p._recovery, 2)
        assert {"NSE_EQ|RELIANCE", "NSE_EQ|TCS", "NSE_EQ|DIXON"} <= set(sent)
        assert len(sent) == len(set(sent))                    # nothing asked for twice
        assert {"RELIANCE", "TCS"} <= {i.symbol for i in await p.get_instruments()}   # the half-empty list was not kept
        assert len(await p.get_fno_universe()) == 3
    asyncio.run(go())


def test_normal_start_needs_no_recovery(monkeypatch):
    offline(monkeypatch)
    NET["up"] = True

    async def go():
        p = client_mod.UpstoxProvider()
        monkeypatch.setattr(p.ws, "start", lambda: None)
        await p.connect()
        assert p._recovery is None and "NSE_EQ|DIXON" in p.ws.active_subscriptions and NET["calls"] == 1
    asyncio.run(go())


def test_no_internet_is_not_hammered(monkeypatch):
    offline(monkeypatch)

    async def go():
        ins = ins_mod.UpstoxInstruments()
        await asyncio.gather(*(ins.sync_instruments() for _ in range(10)))
        await ins.fno_stocks()
        assert NET["calls"] == 1 and not ins.loaded
    asyncio.run(go())
