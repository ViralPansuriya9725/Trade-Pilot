"""Skipped-trade replay: exits with the live rules, refusals the bot would make, and the report."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytz

from app.core.config import Settings
from app.paper_trading import skip_replay as mod

IST = pytz.timezone("Asia/Kolkata")
CFG = Settings(_env_file=None)
PDH = mod.SkipReplay().rules("PDH_BREAKOUT", CFG)
HV = mod.SkipReplay().rules("HV_ORB", CFG)
FREE = lambda side, price, qty: 0.0


def b(hm, o, h=None, l=None, c=None, v=10):
    return (hm, o, o if h is None else h, o if l is None else l, o if c is None else c, v)


def test_target_stop_trail_and_open():
    pre = [b("10:00", 100), b("10:01", 100)]
    hit = mod.simulate(pre + [b("10:02", 100), b("10:03", 110, 121)], "10:01", 50, PDH, 50000, FREE)
    assert (hit["exit_reason"], hit["exit"], hit["lots"]) == ("TARGET", 120.0, 10) and hit["net_pnl"] == 10000.0
    sl = mod.simulate(pre + [b("10:02", 100), b("10:03", 95, 96, 85)], "10:01", 50, PDH, 50000, FREE)
    assert (sl["exit_reason"], sl["exit"]) == ("SL", 90.0)
    trail = mod.simulate(pre + [b("10:02", 100), b("10:03", 105, 115, 104), b("10:04", 110, 111, 100)], "10:01", 50, PDH, 50000, FREE)
    assert (trail["exit_reason"], trail["exit"]) == ("TRAIL", 103.5)          # 10% below the 115 high
    run = mod.simulate(pre + [b("10:02", 100), b("10:03", 104)], "10:01", 50, PDH, 50000, FREE)
    assert run["status"] == "OPEN" and run["exit"] == 104
    eod = mod.simulate(pre + [b("10:02", 100), b("15:15", 103)], "10:01", 50, PDH, 50000, FREE)
    assert eod["exit_reason"] == "EOD"


def test_high_volume_uses_its_own_stop_and_target():
    pre = [b("10:00", 100)]
    x = mod.simulate(pre + [b("10:01", 100), b("10:02", 110, 121, 95)], "10:00", 50, HV, 50000, FREE)
    assert x["status"] == "OPEN"                                              # +21% is not the 40% target, −5% not the 20% stop
    y = mod.simulate(pre + [b("10:01", 100), b("10:02", 110, 141)], "10:00", 50, HV, 50000, FREE)
    assert (y["exit_reason"], y["exit"]) == ("TARGET", 140.0)


def test_refusals_like_the_bot():
    assert mod.simulate([b("10:01", 100)], "10:01", 50, PDH, 50000, FREE)["status"] == "NOT_TRADED"
    old = mod.simulate([b("09:50", 100), b("10:02", 100)], "10:01", 50, PDH, 50000, FREE)
    assert old["status"] == "REFUSED" and "old" in old["note"]
    cheap = mod.simulate([b("10:00", 8), b("10:02", 8)], "10:01", 50, PDH, 50000, FREE)
    assert cheap["status"] == "REFUSED" and "premium" in cheap["note"]
    big = mod.simulate([b("10:00", 2000), b("10:02", 2000)], "10:01", 50, PDH, 50000, FREE)
    assert big["status"] == "REFUSED" and "lot" in big["note"]


def test_reason_groups_and_held_stock_left_out():
    assert mod.reason_group("NIFTY 25779 not above open 25800") == "NIFTY rule"
    assert mod.reason_group("volume 1.4x normal < 2x") == "low volume"
    assert mod.reason_group("opening break faded: back below PDH") == "opening break faded"
    assert not mod.wanted({"strategy": "HV_ORB", "reason": "CUB PE: Duplicate entry rejected: Position open"})
    assert not mod.wanted({"strategy": "MANUAL", "reason": "volume 1x"})


def test_refresh_and_report_with_a_fake_provider():
    def candle(hm, o, h=None, l=None):
        return SimpleNamespace(timestamp=IST.localize(datetime(2026, 12, 4, int(hm[:2]), int(hm[3:]))), open=o,
                               high=o if h is None else h, low=o if l is None else l, close=o, volume=10)

    class Hist:
        calls = []

        async def get_candles(self, key, timeframe, limit):
            self.calls.append((key, timeframe, limit))
            if key == "EQ|AXIS":
                return [candle("10:00", 1402), candle("10:01", 1404)]
            if key == "CE1400":
                return [candle("10:00", 50), candle("10:01", 50), candle("10:02", 50), candle("10:03", 55, 61)]
            return [candle("10:00", 50), candle("10:01", 50), candle("10:02", 50), candle("10:03", 44, 46, 40)]

    class Opt:
        async def get_expiries(self, key):
            return ["2026-12-04", "2026-12-29"]

        async def get_option_chain(self, key, exp):
            assert exp == "2026-12-29"                                        # never the expiring one
            return [{"strike_price": k, "call_options": {"instrument_key": f"CE{k}"}, "put_options": {"instrument_key": f"PE{k}"}}
                    for k in (1380, 1400, 1420)]

    async def find(sym):
        return SimpleNamespace(id="EQ|AXIS", lot_size=625)

    prov = SimpleNamespace(instruments=SimpleNamespace(find=find), historical=Hist(), options=Opt())
    rows = [{"key": "a", "strategy": "PDH_BREAKOUT", "symbol": "AXISBANK", "side": "CALL", "reason": "volume 1.5x normal < 1.75x",
             "first": "10:01:20", "last": "10:01:20", "count": 1},
            {"key": "b", "strategy": "PDL_BREAKDOWN", "symbol": "AXISBANK", "side": "PUT", "reason": "volume 1.2x normal < 2x",
             "first": "10:01:40", "last": "10:01:40", "count": 1},
            {"key": "c", "strategy": "HV_ORB", "symbol": "AXISBANK", "side": "PUT", "reason": "Duplicate entry rejected",
             "first": "10:02:00", "last": "10:02:00", "count": 1}]
    r = mod.SkipReplay()
    now = IST.localize(datetime(2026, 12, 4, 10, 30))
    asyncio.run(r.refresh(prov, rows, CFG, FREE, now))
    rep = r.report(rows)
    a, bb = rep["rows"]
    assert a["replay"]["option"] == "AXISBANK 2026-12-29 1400 CE" and a["replay"]["exit_reason"] == "TARGET"
    assert bb["replay"]["exit_reason"] == "SL" and bb["replay"]["net_pnl"] < 0
    assert rep["total"]["signals"] == 2 and rep["total"]["priced"] == 2 and rep["total"]["wins"] == 1
    assert {g["group"] for g in rep["groups"]} == {"PDH call · low volume", "PDL put · low volume"}
    # reversal: the skipped call is also replayed as the put (lost), the skipped put as the call (won)
    assert a["replay"]["reverse"]["option"] == "AXISBANK 2026-12-29 1400 PE" and a["replay"]["reverse"]["exit_reason"] == "SL"
    assert bb["replay"]["reverse"]["option"] == "AXISBANK 2026-12-29 1400 CE" and bb["replay"]["reverse"]["exit_reason"] == "TARGET"
    assert rep["reverse"]["priced"] == 2 and rep["reverse"]["wins"] == 1
    assert rep["reverse"]["net_pnl"] == rep["total"]["net_pnl"]                # same two premiums, swapped
    assert sum(g["rev_trades"] for g in rep["groups"]) == 2
    assert a["replay"]["invested"] == a["replay"]["entry"] * a["replay"]["quantity"]
    assert rep["total"]["invested"] == a["replay"]["invested"] + bb["replay"]["invested"] == rep["reverse"]["invested"]
    assert all(c[2] == 75 for c in Hist.calls)                                # today's minutes only (09:15 -> 10:30)
    n = len(Hist.calls)
    asyncio.run(r.refresh(prov, rows, CFG, FREE, now))                       # finished replays are kept
    assert len(Hist.calls) == n and not r.due(now)
