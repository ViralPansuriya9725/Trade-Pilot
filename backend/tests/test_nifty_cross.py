"""NIFTY EMA / SMA crossover: the cross rules, when it buys and reverses, and that it can never go live."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytz

from app.core.config import Settings
from app.paper_trading.engine import PaperTradingEngine
from app.strategies import nifty_cross as mod

IST = pytz.timezone("Asia/Kolkata")
CFG = Settings(_env_file=None, NIFTY_XO_SLOW=18)   # the mechanics, on the old SMA 18
DAY = datetime(2026, 12, 2)

# Today's 15m closes from 09:15: flat, a rise from the 10:15 bar (EMA 9 crosses above SMA 18 on the
# 10:30 close), then a fall from the 12:00 bar (crosses back below on the 13:00 close).
TODAY = [26000.0] * 4 + [26000.0 + 40 * i for i in range(1, 8)] + [26280.0 - 120 * i for i in range(1, 8)] + [25500.0] * 7


def at(h, m, s=0):
    return IST.localize(DAY.replace(hour=h, minute=m, second=s))


def bar(t, c):
    return SimpleNamespace(timestamp=t, open=c, high=c, low=c, close=c, volume=1, open_interest=0)


def bars(today=TODAY):
    t = at(9, 15)
    prev = [bar(t - timedelta(days=1) + timedelta(minutes=15 * i), 26000.0) for i in range(25)]
    return prev + [bar(t + timedelta(minutes=15 * i), c) for i, c in enumerate(today)]


def test_crosses_up_then_down():
    ev = mod.evaluate(bars(), CFG)
    assert [(x["side"], x["at"]) for x in ev["crosses"]] == [("CE", at(10, 30)), ("PE", at(13, 0))]
    assert ev["trend"] == "DOWN" and ev["ema"] < ev["sma"]
    up_only = mod.evaluate(bars(TODAY[:8]), CFG)
    assert [x["side"] for x in up_only["crosses"]] == ["CE"] and up_only["trend"] == "UP"
    assert mod.evaluate(bars()[:18], CFG) is None                   # too few candles for the SMA 18


def test_sma_and_ema():
    assert mod.sma([1, 2, 3, 4], 3) == [None, None, 2.0, 3.0]
    e = mod.ema([10, 10, 20], 3)
    assert e[:2] == [10, 10] and e[2] == 15.0


def chain():
    return [{"strike_price": k, "underlying_spot_price": 26160.0} for k in range(25800, 26401, 50)]


def setup(monkeypatch, tmp_path, today=TODAY):
    clock, acted = [1000.0], []
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "trade_history.jsonl")

    class Hist:
        async def get_candles(self, key, timeframe, limit):
            assert key == mod.KEY and timeframe == "15m"
            return bars(today)

    class Opt:
        async def get_expiries(self, key):
            return ["2026-12-08", "2026-12-15"]

        async def get_option_chain(self, key, exp):
            return chain()

    async def buy(provider, engine, sym, exp, strike, side, lots, sl, tgt, trail, settings, now=None, strategy="",
                  capital_per_trade=None):
        acted.append((sym, exp, strike, side, lots, sl, tgt, strategy))
        ok, msg, pid = engine.execute_signal_entry(symbol=f"{sym} 08DEC {strike:g} {side}", side="BUY", price=200.0,
                                                   stop_loss=140.0, target_1=engine.NO_TARGET, target_2=engine.NO_TARGET,
                                                   target_3=engine.NO_TARGET, lot_size=65, is_option=True,
                                                   strategy=strategy, fixed_lots=lots)
        assert ok, msg
        engine.positions[pid].update(opened_at=now, underlying=sym, expiry=exp)
        return {"symbol": f"{sym} {strike:g} {side}", "lots": lots, "fill_price": 200.0, "position_id": pid}
    monkeypatch.setattr(mod, "buy_option", buy)
    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    cfg = CFG.model_copy(update={"ENABLE_AUTO_PAPER_TRADING": True})
    provider = SimpleNamespace(historical=Hist(), options=Opt())
    box = SimpleNamespace(trader=mod.NiftyCross(), eng=eng, acted=acted, cfg=cfg)

    def run(when):
        clock[0] = when.timestamp()
        asyncio.run(box.trader.tick(provider, eng, cfg, when))

    def bar_close(h, m):                                             # first read, then the confirming read
        run(at(h, m, 26)); run(at(h, m, 52))
    box.run, box.bar_close = run, bar_close
    box.open = lambda: [p for p in eng.positions.values() if p["status"] == "OPEN"]
    return box


def test_buys_call_on_cross_up_then_reverses_to_put(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.run(at(10, 30, 26))
    assert b.acted == []                                             # not confirmed yet
    b.run(at(10, 30, 52))
    assert b.acted == [("NIFTY", "2026-12-08", 26150.0, "CE", 1, 30.0, None, "NIFTY_XO")]
    for h, m in ((10, 45), (11, 0), (12, 15)):
        b.bar_close(h, m)
    assert len(b.acted) == 1                                         # no new cross: the call is kept
    b.bar_close(13, 0)
    assert [a[3] for a in b.acted] == ["CE", "PE"]
    assert b.eng.closed_trades[-1]["exit_reason"] == "CROSS" and b.eng.closed_trades[-1]["symbol"].endswith("CE")
    assert [p["symbol"][-2:] for p in b.open()] == ["PE"]
    snap = b.trader.snapshot(b.cfg, b.eng, at(13, 5))
    assert [x["action"].split(" ")[0] for x in snap["crosses"]] == ["bought", "closed"]
    assert snap["phase"] == "WATCHING" and snap["trend"] == "DOWN"


def test_no_buy_before_first_entry_or_after_last(monkeypatch, tmp_path):
    early = [26000.0 + 40 * i for i in range(1, 6)]                  # cross up on the 09:30 close
    b = setup(monkeypatch, tmp_path / "a", early)
    b.bar_close(9, 30)
    assert b.acted == []
    assert "outside 10:00-15:00" in b.trader.snapshot(b.cfg, b.eng, at(9, 35))["crosses"][0]["action"]
    d = setup(monkeypatch, tmp_path / "c", [26000.0] * 22 + [26040.0])   # cross up on the 15:00 close
    d.cfg.NIFTY_XO_LAST_ENTRY = "14:45"
    d.bar_close(15, 0)
    assert d.acted == [] and "outside" in d.trader.snapshot(d.cfg, d.eng, at(15, 2))["crosses"][0]["action"]


def test_unconfirmed_old_paused_or_off_never_buys(monkeypatch, tmp_path):
    a = setup(monkeypatch, tmp_path / "a")
    a.run(at(10, 36)); a.run(at(10, 37))                             # the cross is too old by now
    assert "too old" in a.trader.snapshot(a.cfg, a.eng, at(10, 38))["crosses"][0]["action"]
    p = setup(monkeypatch, tmp_path / "p"); p.cfg.ENABLE_AUTO_PAPER_TRADING = False
    p.bar_close(10, 30)
    o = setup(monkeypatch, tmp_path / "o"); o.cfg.NIFTY_XO_ENABLED = False
    o.bar_close(10, 30)
    assert a.acted == p.acted == o.acted == []


def test_squared_off_at_1515_even_when_switched_off(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.bar_close(10, 30)
    b.cfg.NIFTY_XO_ENABLED = False
    b.run(at(15, 14, 59))
    assert len(b.open()) == 1
    b.run(at(15, 15))
    assert not b.open() and b.eng.closed_trades[-1]["exit_reason"] == "EOD_CLOSE"


def test_goes_live_only_with_its_own_switch():
    import app.main  # noqa: F401
    from app.api.v1.paper_trading import nifty_xo_engine
    from app.brokers.live import PAPER_ONLY, LiveTrader, live_trader
    assert "NIFTY_XO" not in PAPER_ONLY and nifty_xo_engine in live_trader.engines
    pos = {"strategy": "NIFTY_XO"}
    vals = {"live_enabled": True, "live_niftyxo": False}
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: vals.get(k, d)), log_path=None)
    assert LiveTrader.panel(pos) == "niftyxo" and lt.settings()["niftyxo"] is False
    assert not lt.wanted(pos)                                     # off by default
    vals["live_niftyxo"] = True
    assert lt.wanted(pos)
    vals["live_enabled"] = False
    assert not lt.wanted(pos)                                     # the main Live Trading switch still rules


def test_api_has_its_own_account_and_settings():
    import app.main  # noqa: F401
    from app.api.v1 import paper_trading as api
    out = asyncio.run(api.get_nifty_cross())
    assert out["timeframe"] in mod.TIMEFRAMES and (out["fast"], out["slow"]) == (api.settings.NIFTY_XO_FAST, api.settings.NIFTY_XO_SLOW)
    assert out["settings"]["sl_pct"] == 30.0 and out["account"]["capital"] == 1_000_000.0
    assert api.NIFTY_XO_HISTORY_FILE.parent.name == "nifty_cross"


def test_timeframe_choices_line_up_with_0915():
    assert mod.bar_close(at(10, 50, 30), 30) == at(10, 45)            # 09:15, 09:45, 10:15, 10:45
    assert mod.bar_close(at(11, 14), 60) == at(10, 15) and mod.bar_close(at(11, 15, 26), 60) == at(11, 15)
    assert mod.bar_close(at(10, 31), 15) == at(10, 30) and mod.bar_close(at(10, 34), 3) == at(10, 33)
    assert list(mod.TIMEFRAMES) == ["3m", "5m", "15m", "30m", "1h"] and set(mod.BACKTEST) == set(mod.TIMEFRAMES)


def test_switching_timeframe_is_saved_and_checked(tmp_path):
    cfg = CFG.model_copy()
    trader, path = mod.NiftyCross(), tmp_path / "nifty_cross" / "timeframe.json"
    trader.state.done_close = at(10, 30)
    trader.set_timeframe(cfg, "30m", path)
    assert cfg.NIFTY_XO_TIMEFRAME == "30m" and trader.state.done_close is None
    fresh = CFG.model_copy()
    mod.load_timeframe(fresh, path)
    assert fresh.NIFTY_XO_TIMEFRAME == "30m"
    mod.load_timeframe(fresh, tmp_path / "missing.json")              # nothing saved: unchanged
    assert fresh.NIFTY_XO_TIMEFRAME == "30m"
    import pytest
    with pytest.raises(ValueError):
        trader.set_timeframe(cfg, "2m", path)
    snap = trader.snapshot(cfg, PaperTradingEngine(initial_capital=1.0, history_path=tmp_path / "h.jsonl"), at(10, 0))
    assert snap["timeframe"] == "30m" and [t["value"] for t in snap["timeframes"]][-1] == "1h"


def test_close_from_the_panel_exits_and_stops_new_buys(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.trader.load_active(tmp_path / "panel.json")
    b.bar_close(10, 30)
    assert len(b.open()) == 1
    exits = []
    b.eng.on_exit = lambda pos, qty, reason: exits.append(reason)   # what Live Trading hooks into
    msg = b.trader.halt(b.eng)
    assert "1 open trade(s) closed" in msg and b.open() == [] and exits == ["PANEL_CLOSED"]
    assert b.eng.closed_trades[-1]["exit_reason"] == "PANEL_CLOSED"
    b.bar_close(13, 0)                                               # the cross down: no put while closed
    assert len(b.acted) == 1 and b.open() == []
    again = mod.NiftyCross()
    again.load_active(tmp_path / "panel.json")
    assert again.active is False and again.snapshot(b.cfg, b.eng, at(13, 5))["active"] is False
    again.resume()
    assert mod.NiftyCross().active and (again.load_active(tmp_path / "panel.json") or again.active)


def test_ema_and_times_change_from_the_panel_and_are_kept(tmp_path):
    cfg, path = Settings(_env_file=None), tmp_path / "nifty_cross" / "rules.json"
    trader = mod.NiftyCross()
    trader.state.done_close = at(10, 30)
    trader.set_rules(cfg, {"first_entry": "9:30", "last_entry": "14:00"}, path)
    assert (cfg.NIFTY_XO_FIRST_ENTRY, cfg.NIFTY_XO_LAST_ENTRY) == ("09:30", "14:00")
    assert trader.state.done_close == at(10, 30)                      # times alone keep today's lines and crosses
    trader.set_rules(cfg, {"fast": 20, "slow": 100}, path, now=at(11, 0))
    assert trader.state.done_close is None and mod.candles_needed(cfg) == 250
    fresh = Settings(_env_file=None)
    mod.load_rules(fresh, path)                                       # after a restart
    assert mod.rules(fresh) == {"fast": 20, "slow": 100, "first_entry": "09:30", "last_entry": "14:00", "exit": "15:15"}
    eng = PaperTradingEngine(initial_capital=1.0, history_path=tmp_path / "h.jsonl")
    snap = trader.snapshot(cfg, eng, at(11, 5))
    assert (snap["fast"], snap["slow"], snap["is_backtested"]) == (20, 100, False)
    assert trader._missed(cfg, {"at": at(10, 45)}) == mod.SETTINGS_CHANGED
    assert "asleep" in trader._missed(cfg, {"at": at(11, 30)})


def test_bad_ema_or_times_are_refused_and_change_nothing(tmp_path):
    import pytest
    cfg = Settings(_env_file=None)
    trader, path = mod.NiftyCross(), tmp_path / "rules.json"
    for bad in ({"fast": 50}, {"fast": 1}, {"slow": 500}, {"first_entry": "09:00"}, {"last_entry": "15:10"}, {"first_entry": "25:00"},
                {"first_entry": "abc"}, {"first_entry": "14:00", "last_entry": "13:00"}, {"exit": "14:30"}, {"exit": "15:25"}):
        with pytest.raises(ValueError):
            trader.set_rules(cfg, bad, path)
    assert mod.rules(cfg) == mod.BACKTESTED and not path.exists()
    path.write_text('{"fast": 90, "slow": 20}')                       # a damaged file is ignored as a whole
    mod.load_rules(cfg, path)
    assert mod.rules(cfg) == mod.BACKTESTED


def test_new_buying_window_is_used(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    first = mod.evaluate(bars(), b.cfg)["crosses"][0]["at"]            # the day's first cross
    b.trader.set_rules(b.cfg, {"first_entry": (first + timedelta(minutes=15)).strftime("%H:%M")})
    b.bar_close(first.hour, first.minute)
    assert not b.acted and "outside" in b.trader.state.actions[first.isoformat()]


def test_changing_the_lines_never_trades_an_old_cross(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    first = mod.evaluate(bars(), b.cfg)["crosses"][0]["at"]
    later = first + timedelta(minutes=30)
    b.trader.set_rules(b.cfg, {"fast": 8}, now=later)
    b.bar_close(later.hour, later.minute)
    assert not [a for a in b.acted if a[3] == "CE"]
