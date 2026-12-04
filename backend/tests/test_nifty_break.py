"""NIFTY break: the candle rules, when it acts, the OI log, and that it can never go live."""

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytz

from app.core.config import Settings
from app.paper_trading.engine import PaperTradingEngine
from app.strategies import nifty_break as mod

IST = pytz.timezone("Asia/Kolkata")
CFG = Settings(_env_file=None)
DAY = datetime(2026, 12, 2)


def at(h, m, s=0):
    return IST.localize(DAY.replace(hour=h, minute=m, second=s))


def bar(t, c, hi=None, lo=None, oi=0):
    return SimpleNamespace(timestamp=t, open=c, high=c if hi is None else hi, low=c if lo is None else lo, close=c,
                           volume=1, open_interest=oi)


def day_bars(rest, pd=(26100.0, 25900.0), orr=(26050.0, 25950.0)):
    """Yesterday's range `pd`, today's four opening bars with range `orr` closing 26000, then `rest` closes."""
    t = at(9, 15)
    prev = [bar(t - timedelta(days=1) + timedelta(minutes=15 * i), 26000.0, *pd) for i in range(25)]
    return (prev + [bar(t + timedelta(minutes=15 * i), 26000.0, *orr) for i in range(4)]
            + [bar(t + timedelta(minutes=60 + 15 * i), c) for i, c in enumerate(rest)])


def test_both_levels_must_break():
    ev = mod.evaluate(day_bars([26060, 26090, 26110]), CFG)          # above the opening range, then yesterday's high too
    assert (ev["upper"], ev["lower"]) == (26100, 25900)
    assert [(b["side"], b["at"]) for b in ev["breaks"]] == [("CE", at(11, 0))]
    ev = mod.evaluate(day_bars([26110], orr=(26200, 25950)), CFG)    # opening range is the higher one
    assert ev["upper"] == 26200 and ev["breaks"] == []


def test_each_side_once_a_day():
    ev = mod.evaluate(day_bars([26110, 26000, 26120, 25890, 26000, 25880]), CFG)
    assert [b["side"] for b in ev["breaks"]] == ["CE", "PE"]


def test_last_entry_and_missing_candles():
    quiet = [26000.0] * 17                                           # closes 10:30 ... 14:30
    assert mod.evaluate(day_bars(quiet + [26110]), CFG)["breaks"][0]["at"] == at(14, 45)
    assert mod.evaluate(day_bars(quiet + [26000, 26110]), CFG)["breaks"] == []
    bars = day_bars([26110])
    del bars[26]
    assert not mod.evaluate(bars, CFG)["complete"] and mod.evaluate(bars, CFG)["breaks"] == []
    assert mod.evaluate(day_bars([26110])[25:], CFG) is None         # no previous day


def test_expiry_is_at_least_three_days_away():
    e = ["2026-12-01", "2026-12-08", "2026-12-15"]
    pick = lambda d, n=3, m="AUTO": mod.pick_expiry(e, IST.localize(datetime(2026, 12, d, 11)), n, m)
    assert pick(2) == "2026-12-08" and pick(5) == "2026-12-08" and pick(6) == "2026-12-15"
    assert pick(7, m="NEAREST") == "2026-12-08" and pick(7, m="NEXT") == "2026-12-15"


def chain():
    leg = lambda k, t, oi: {"instrument_key": f"{t}{k}", "market_data": {"oi": oi, "ltp": 200.0}}
    return [{"strike_price": k, "underlying_spot_price": 26112.0,
             "call_options": leg(k, "CE", 9e6 if k == 26200 else 1e6), "put_options": leg(k, "PE", 8e6 if k == 25900 else 2e6)}
            for k in range(25800, 26401, 50)]


def setup(monkeypatch, tmp_path, rest, reads=None, oi=(5e6, 4e6), real_buy=False):
    clock, acted = [1000.0], []
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "trade_history.jsonl")

    class Hist:
        n = 0

        async def get_candles(self, key, timeframe, limit):
            if key != mod.KEY:                                       # an option: OI and premium of the last candles
                end = at(9, 15) + timedelta(minutes=60 + 15 * len(rest))
                return [bar(end - timedelta(minutes=45), 100, oi=oi[0]), bar(end - timedelta(minutes=30), 110, oi=oi[0]),
                        bar(end - timedelta(minutes=15), 130, oi=oi[1])]
            b = day_bars(rest)
            if reads:
                b[-1] = bar(b[-1].timestamp, reads[min(self.n, len(reads) - 1)])
            self.n += 1
            return b

    class Opt:
        async def get_expiries(self, key):
            return ["2026-12-08", "2026-12-15"]

        async def get_option_chain(self, key, exp):
            return chain()

    async def buy(provider, engine, sym, exp, strike, side, lots, sl, tgt, trail, settings, now=None, strategy="",
                  capital_per_trade=None):
        acted.append((sym, exp, strike, side, lots, sl, tgt, trail, strategy))
        ok, msg, pid = engine.execute_signal_entry(symbol=f"{sym} 08DEC {strike:g} {side}", side="BUY", price=200.0,
                                                   stop_loss=160.0, target_1=engine.NO_TARGET, target_2=engine.NO_TARGET,
                                                   target_3=engine.NO_TARGET, lot_size=65, is_option=True,
                                                   strategy=strategy, fixed_lots=lots)
        assert ok, msg
        engine.positions[pid].update(opened_at=now, underlying=sym, expiry=exp)
        return {"symbol": f"{sym} {strike:g} {side}", "lots": lots, "fill_price": 200.0, "position_id": pid}
    if not real_buy:
        monkeypatch.setattr(mod, "buy_option", buy)
    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    cfg = CFG.model_copy(update={"ENABLE_AUTO_PAPER_TRADING": True, "NIFTY_BK_ENABLED": True})

    async def sub(keys, mode=""):
        return None
    provider = SimpleNamespace(historical=Hist(), options=Opt(), ws=SimpleNamespace(subscribe=sub),
                               instruments=SimpleNamespace(_lots={"NIFTY": 65}))
    box = SimpleNamespace(trader=mod.NiftyBreak(), eng=eng, acted=acted, cfg=cfg, provider=provider)
    box.trader.log_path = tmp_path / "oi_log.jsonl"

    def run(when):
        clock[0] = when.timestamp()
        asyncio.run(box.trader.tick(provider, eng, cfg, when))
    box.run = run
    return box


def test_buys_one_atm_lot_once_confirmed_and_logs_oi(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [26050, 26110])                 # breaks on the 10:45 close
    b.run(at(10, 45, 10)); b.run(at(10, 45, 26))
    assert b.acted == []
    b.run(at(10, 45, 52)); b.run(at(10, 46, 30))
    assert b.acted == [("NIFTY", "2026-12-08", 26100.0, "CE", 1, 20.0, None, False, "NIFTY_BK")]
    row = json.loads(b.trader.log_path.read_text())
    assert row["oi_falling"] is True and row["premium_rising"] is True and row["level_strike"] == 26100
    assert (row["call_wall"], row["put_wall"]) == (26200, 25900) and row["position_id"] in b.eng.positions
    old = b.trader
    b.trader = mod.NiftyBreak(); b.trader.log_path = old.log_path    # restart within the fresh window
    b.run(at(10, 47)); b.run(at(10, 48))
    assert len(b.acted) == 1


def test_oi_never_blocks_a_trade(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [26050, 26110], oi=(4e6, 6e6))  # writers adding
    b.run(at(10, 45, 26)); b.run(at(10, 45, 52))
    assert len(b.acted) == 1 and json.loads(b.trader.log_path.read_text())["oi_falling"] is False
    async def boom(*a, **k):
        raise RuntimeError("chain down")
    c = setup(monkeypatch, tmp_path / "c", [26050, 26110])
    monkeypatch.setattr(mod, "oi_snapshot", boom)
    c.run(at(10, 45, 26)); c.run(at(10, 45, 52))
    assert len(c.acted) == 1 and "chain down" in json.loads(c.trader.log_path.read_text())["oi_error"]


def test_unconfirmed_old_paused_or_off_never_buys(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path / "a", [26050, 26110], reads=[26110, 26095, 26095])
    for s in (26, 52):
        b.run(at(10, 45, s))
    b.run(at(10, 46, 30)); b.run(at(10, 47))
    c = setup(monkeypatch, tmp_path / "b", [26050, 26110])
    c.run(at(10, 51)); c.run(at(10, 52))
    assert "too old" in c.trader.snapshot(c.cfg, c.eng, at(10, 53))["breaks"][0]["action"]
    d = setup(monkeypatch, tmp_path / "d", [26050, 26110]); d.cfg.ENABLE_AUTO_PAPER_TRADING = False
    d.run(at(10, 45, 26)); d.run(at(10, 45, 52))
    e = setup(monkeypatch, tmp_path / "e", [26050, 26110]); e.cfg.NIFTY_BK_ENABLED = False
    e.run(at(10, 45, 26)); e.run(at(10, 45, 52))
    assert b.acted == c.acted == d.acted == e.acted == []


def test_squared_off_at_1515_even_when_switched_off(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [26050, 26110])
    b.run(at(10, 45, 26)); b.run(at(10, 45, 52))
    b.cfg.NIFTY_BK_ENABLED = False
    b.run(at(15, 14, 59))
    assert len(b.eng.closed_trades) == 0
    b.run(at(15, 15))
    assert b.eng.closed_trades[-1]["exit_reason"] == "EOD_CLOSE"
    assert b.trader.oi_log(b.eng)[0]["net_pnl"] == b.eng.closed_trades[-1]["net_pnl"]


def test_real_buy_uses_a_fresh_price_and_refuses_an_old_one(monkeypatch, tmp_path):
    for age, bought in ((5.0, 1), (900.0, 0)):
        b = setup(monkeypatch, tmp_path / str(age), [26050, 26110], real_buy=True)

        async def last(key, age=age):
            return 210.0, age
        b.provider.get_last_trade = last
        b.cfg.OPTION_MAX_PRICE_AGE = 180
        b.run(at(10, 45, 26)); b.run(at(10, 45, 52))
        pos = list(b.eng.positions.values())
        assert len(pos) == bought
        if bought:
            assert pos[0]["quantity"] == 65 and pos[0]["strategy"] == "NIFTY_BK" and pos[0]["stop_loss"] == 168.0
        else:
            assert "old price" in b.trader.snapshot(b.cfg, b.eng, at(10, 46))["breaks"][0]["action"]


def test_can_never_go_live():
    import app.main  # noqa: F401
    from app.api.v1.paper_trading import nifty_bk_engine
    from app.brokers.live import LiveTrader, live_trader
    assert nifty_bk_engine not in live_trader.engines and getattr(nifty_bk_engine, "on_open", None) is None
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: True), log_path=None)
    assert not lt.wanted({"strategy": "NIFTY_BK"})


def test_api():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.api.v1.paper_trading import nifty_bk_settings
    c = TestClient(app)
    d = c.get("/api/v1/paper/nifty-break").json()
    assert d["range_end"] == "10:15" and d["settings"]["min_days"] == nifty_bk_settings.min_days and d["oi_log"] == []
    assert c.post("/api/v1/paper/nifty-break/settings", json={"lots": 0}).status_code == 400
