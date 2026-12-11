"""MCX EMA 9 / EMA 18 cross in a price range: the cross rules, the range, carry, and that it can never go live."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import pytz

from app.core.config import Settings
from app.paper_trading.engine import PaperTradingEngine
from app.strategies import mcx_cross as mod

IST = pytz.timezone("Asia/Kolkata")
CFG = Settings(_env_file=None, MCX_XO_SLOW=18, MCX_XO_SLOW_KIND="ema")   # the mechanics, on the old EMA 9 / 18
DAY = datetime(2026, 12, 1)
# Today's 1h closes from the 09:00 candle: flat, a rise from the 12:00 candle (fast EMA crosses above the slow
# one on its 13:00 close), then a fall from the 16:00 candle (crosses back below on the 19:00 close).
TODAY = [100.0] * 3 + [100.0 + i for i in range(1, 5)] + [104.0 - 3 * i for i in range(1, 6)] + [89.0] * 3


def at(h, m, s=0, days=0):
    return IST.localize(DAY.replace(hour=h, minute=m, second=s)) + timedelta(days=days)


def bar(t, c):
    return SimpleNamespace(timestamp=t, open=c, high=c, low=c, close=c, volume=1)


def bars(today=TODAY):
    t = at(9, 0)
    prev = [bar(t - timedelta(hours=30 - i), 100.0) for i in range(30)]
    return prev + [bar(t + timedelta(hours=i), c) for i, c in enumerate(today)]


def test_crosses_on_the_ema_9_and_ema_18():
    ev = mod.evaluate(bars(), CFG)
    assert [(x["side"], x["at"]) for x in ev["crosses"]] == [("CE", at(13, 0)), ("PE", at(19, 0))]
    assert ev["trend"] == "DOWN" and ev["fast"] < ev["slow"]
    assert mod.evaluate(bars()[:18], CFG) is None


def test_price_range():
    assert mod.in_range(101, None) and mod.in_range(101, {"low": None, "high": None})
    assert mod.in_range(101, {"low": 100, "high": 102}) and not mod.in_range(103, {"low": 100, "high": 102})
    assert mod.in_range(5000, {"low": 100, "high": None}) and not mod.in_range(99, {"low": 100, "high": None})


def setup(monkeypatch, tmp_path, today=TODAY):
    clock, acted = [1000.0], []
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "trade_history.jsonl")

    class Hist:
        async def get_candles(self, key, timeframe, limit):
            assert timeframe == "1h"
            return bars(today)

    async def ensure():
        return None

    async def fq(tok, keys):
        return {"F": {"ltp": 101.6}}

    async def buy(provider, engine, sym, exp, strike, side, lots, sl, tgt, trail, settings, now=None, strategy="",
                  capital_per_trade=None):
        acted.append((sym, strike, side, lots, sl, strategy))
        ok, msg, pid = engine.execute_signal_entry(symbol=f"{sym} 16DEC {strike:g} {side}", side="BUY", price=300.0,
                                                   stop_loss=210.0, target_1=engine.NO_TARGET, target_2=engine.NO_TARGET,
                                                   target_3=engine.NO_TARGET, lot_size=10, is_option=True,
                                                   strategy=strategy, fixed_lots=lots)
        assert ok, msg
        engine.positions[pid].update(opened_at=now, underlying=sym, exchange="MCX", expiry=exp)
        return {"symbol": f"{sym} {strike:g} {side}", "lots": lots, "fill_price": 300.0}
    rows = [{"strike": k, "type": t, "underlying_key": "F", "expiry_at": at(23, 30, days=15)}
            for k in (100.0, 102.0, 104.0) for t in ("CE", "PE")]
    monkeypatch.setattr(mod.mcx_master, "ensure", ensure)
    monkeypatch.setattr(mod.mcx_master, "options", {"GOLDM": {"2026-12-16": rows}})
    monkeypatch.setattr(mod.mcx_master, "by_key", {"F": {"key": "F", "expiry": "2026-12-18", "expiry_at": at(23, 30, days=17)}})
    monkeypatch.setattr(mod, "fetch_quotes", fq)
    monkeypatch.setattr(mod, "buy_option", buy)
    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    cfg = CFG.model_copy(update={"MCX_XO_SYMBOLS": "GOLDM", "ENABLE_AUTO_PAPER_TRADING": True})
    trader = mod.McxCross()
    trader.prefs_path = tmp_path / "prefs.json"
    provider = SimpleNamespace(historical=Hist(), auth=SimpleNamespace(get_token=lambda: "t"))
    box = SimpleNamespace(trader=trader, eng=eng, acted=acted, cfg=cfg)

    def run(when):
        clock[0] = when.timestamp()
        asyncio.run(box.trader.tick(provider, eng, cfg, when))

    def bar_close(h, m):
        run(at(h, m, 26)); run(at(h, m, 52))
    box.run, box.bar_close = run, bar_close
    box.open = lambda: [p for p in eng.positions.values() if p["status"] == "OPEN"]
    return box


def test_buys_call_on_cross_up_then_reverses_to_put(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.run(at(13, 0, 26))
    assert b.acted == []                                             # not confirmed yet
    b.run(at(13, 0, 52))
    assert b.acted == [("GOLDM", 102.0, "CE", 1, 30.0, "MCX_XO")]
    b.bar_close(14, 0)
    assert len(b.acted) == 1
    b.bar_close(19, 0)
    assert [a[2] for a in b.acted] == ["CE", "PE"]
    assert b.eng.closed_trades[-1]["exit_reason"] == "CROSS"
    assert [p["symbol"][-2:] for p in b.open()] == ["PE"]


def test_missed_cross_closes_the_wrong_side_trade_on_wake(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.bar_close(13, 0)                                               # call bought
    b.bar_close(20, 0)                                               # asleep through the 19:00 cross down
    assert [a[2] for a in b.acted] == ["CE"] and not b.open()       # call closed late, no late put
    assert b.eng.closed_trades[-1]["exit_reason"] == "CROSS"
    snap = b.trader.snapshot(b.cfg, b.eng, at(20, 5))["symbols"][0]
    assert "closed the CE late" in snap["crosses"][-1]["action"]


def test_outside_the_price_range_no_buy_but_the_opposite_trade_still_closes(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.bar_close(13, 0)                                               # call bought (no range yet)
    b.trader.set_range(b.cfg, "GOLDM", 100, 102)                    # the 19:00 cross closes at 95: outside
    b.bar_close(19, 0)
    assert [a[2] for a in b.acted] == ["CE"] and not b.open()
    snap = b.trader.snapshot(b.cfg, b.eng, at(19, 5))["symbols"][0]
    assert "outside your range 100.0-102.0" in snap["crosses"][-1]["action"]
    assert snap["range"] == {"low": 100.0, "high": 102.0} and snap["in_range"] is False


def test_inside_the_price_range_buys(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.trader.set_range(b.cfg, "GOLDM", 100, 102)                    # the 13:00 cross closes at 101
    b.bar_close(13, 0)
    assert [a[2] for a in b.acted] == ["CE"]


def test_carried_overnight_unless_carry_is_off(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.bar_close(13, 0)
    b.run(at(23, 0))
    assert len(b.open()) == 1 and mod.McxCross.carried(b.open()[0], b.cfg)
    c = setup(monkeypatch, tmp_path / "c")
    c.cfg.MCX_XO_CARRY = False
    c.bar_close(13, 0)
    c.run(at(22, 50))
    assert not c.open() and c.eng.closed_trades[-1]["exit_reason"] == "EOD_CLOSE"


def test_paused_or_off_never_buys(monkeypatch, tmp_path):
    p = setup(monkeypatch, tmp_path / "p"); p.cfg.ENABLE_AUTO_PAPER_TRADING = False
    p.bar_close(13, 0)
    o = setup(monkeypatch, tmp_path / "o"); o.cfg.MCX_XO_ENABLED = False
    o.bar_close(13, 0)
    assert p.acted == o.acted == []


def test_timeframe_and_ranges_are_saved_and_checked(tmp_path):
    cfg, t = CFG.model_copy(), mod.McxCross()
    t.prefs_path = tmp_path / "x" / "prefs.json"
    t.set_timeframe(cfg, "30m")
    t.set_range(cfg, "silverm", 0, 250000)
    with pytest.raises(ValueError):
        t.set_timeframe(cfg, "2h")
    with pytest.raises(ValueError):
        t.set_range(cfg, "GOLDM", 200, 100)
    with pytest.raises(ValueError):
        t.set_range(cfg, "NATURALGAS", 1, 2)                        # not traded
    fresh, t2 = CFG.model_copy(), mod.McxCross()
    t2.load_prefs(fresh, t.prefs_path)
    assert fresh.MCX_XO_TIMEFRAME == "30m" and t2.ranges == {"SILVERM": {"low": None, "high": 250000.0}}
    t2.set_range(fresh, "SILVERM", None, None)                      # blank both: no range
    assert t2.ranges == {}


def test_can_never_go_live_and_has_its_own_account():
    import app.main  # noqa: F401
    from app.api.v1 import paper_trading as api
    from app.brokers.live import PAPER_ONLY, LiveTrader, live_trader
    assert "MCX_XO" in PAPER_ONLY and api.mcx_xo_engine not in live_trader.engines
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: True), log_path=None)
    assert not lt.wanted({"strategy": "MCX_XO"})
    out = asyncio.run(api.get_mcx_cross())
    assert (out["fast"], out["slow"], out["slow_kind"]) == (9, 50, "sma") and out["carry"] is True
    assert [s["symbol"] for s in out["symbols"]] == ["GOLDM", "SILVERM", "CRUDEOIL"]
    assert api.MCX_XO_HISTORY_FILE.parent.name == "mcx_cross"


def test_what_each_cross_did_survives_a_restart(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.trader.load_prefs(b.cfg, tmp_path / "prefs.json")
    b.bar_close(13, 0)
    b.bar_close(19, 0)
    again = mod.McxCross()                                           # TradePilot restarted
    again.load_prefs(b.cfg, tmp_path / "prefs.json")
    b.trader = again
    b.run(at(19, 5))                                                 # reads the candles again
    acts = [x["action"] for x in again.snapshot(b.cfg, b.eng, at(19, 5))["symbols"][0]["crosses"]]
    assert acts[0].startswith("bought GOLDM") and acts[1].startswith("closed the CE, bought GOLDM")


def test_crosses_from_before_saving_are_read_from_the_trade_record(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.bar_close(13, 0)
    b.trader.state = {}                                              # memory lost, nothing saved
    b.trader.state["GOLDM"] = mod.SymState(status=mod.evaluate(bars(), b.cfg))
    acts = [x["action"] for x in b.trader.snapshot(b.cfg, b.eng, at(23, 5))["symbols"][0]["crosses"]]
    assert acts[0] == "bought GOLDM 16DEC 102 CE (from the trade record)"
    assert acts[1].startswith("came while")                          # nothing traded at 19:00


def test_five_minute_candles_can_be_picked():
    from app.strategies.mcx_chandelier import bar_close_now
    cfg, t = CFG.model_copy(), mod.McxCross()
    t.set_timeframe(cfg, "5m")
    assert cfg.MCX_XO_TIMEFRAME == "5m" and mod.minutes(cfg) == 5
    assert bar_close_now(at(9, 7, 30), 5) == at(9, 5) and bar_close_now(at(22, 59), 5) == at(22, 55)


def test_every_timeframe_and_4h_candles_count_from_the_open():
    from datetime import datetime
    assert list(mod.TIMEFRAMES) == ["1m", "3m", "5m", "15m", "30m", "1h", "4h"]
    at = lambda h, m: mod.IST.localize(datetime(2026, 12, 9, h, m)) if hasattr(mod.IST, "localize") else datetime(2026, 12, 9, h, m, tzinfo=mod.IST)
    hm = lambda d: d.strftime("%H:%M")
    assert hm(mod.bar_close(at(12, 59), 240)) == "09:00" and hm(mod.bar_close(at(13, 0), 240)) == "13:00"
    assert hm(mod.bar_close(at(23, 10), 240)) == "21:00" and hm(mod.bar_close(at(17, 30), 240)) == "17:00"
    assert hm(mod.bar_close(at(14, 7), 3)) == "14:06" and hm(mod.bar_close(at(14, 7), 1)) == "14:07"


def test_close_from_the_panel_exits_and_stops_new_buys(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.bar_close(13, 0)
    assert len(b.open()) == 1
    msg = b.trader.halt(b.cfg, b.eng)
    assert "1 open trade(s) closed" in msg and b.open() == []
    assert b.eng.closed_trades[-1]["exit_reason"] == "PANEL_CLOSED"
    b.bar_close(19, 0)                                               # the cross down: no put while closed
    assert len(b.acted) == 1 and b.open() == []
    again = mod.McxCross()
    again.load_prefs(b.cfg, tmp_path / "prefs.json")
    assert again.active is False and again.snapshot(b.cfg, b.eng, at(19, 5))["active"] is False
    again.resume(b.cfg)
    fresh = mod.McxCross()
    fresh.load_prefs(b.cfg, tmp_path / "prefs.json")
    assert fresh.active is True


def test_live_default_is_ema_9_against_sma_50():
    cfg = Settings(_env_file=None)
    assert (cfg.MCX_XO_FAST, cfg.MCX_XO_SLOW, cfg.MCX_XO_SLOW_KIND) == (9, 50, "sma")
    t = at(9, 0)
    prev = [bar(t - timedelta(hours=60 - i), 100.0) for i in range(60)]
    rise = [bar(t + timedelta(hours=i), 100.0 + i + 1) for i in range(5)]
    ev = mod.evaluate(prev + rise, cfg)
    closes = [b.close for b in prev + rise]
    assert abs(ev["slow"] - sum(closes[-50:]) / 50) < 1e-9 and ev["trend"] == "UP"
    assert [x["side"] for x in ev["crosses"]] == ["CE"]
    assert mod.evaluate(prev[:50], cfg) is None
