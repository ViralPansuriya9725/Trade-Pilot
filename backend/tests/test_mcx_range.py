"""MCX evening range break: the candle rules, when it acts, and that it can never go live."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytz

from app.core.config import Settings
from app.paper_trading.engine import PaperTradingEngine
from app.strategies import mcx_range as mod

IST = pytz.timezone("Asia/Kolkata")
CFG = Settings(_env_file=None)
DAY = datetime(2026, 12, 1)


def bar(t, c, hi=None, lo=None):
    return SimpleNamespace(timestamp=t, open=c, high=c if hi is None else hi, low=c if lo is None else lo, close=c, volume=1)


def day_bars(evening, base=100.0, drift=0.0, upto=None):
    """300 earlier bars ending at `base` (rising by `drift` a bar), the 15:00-18:00 range 99-101, then `evening` closes."""
    t = IST.localize(DAY.replace(hour=15))
    prev = [bar(t - timedelta(days=1) - timedelta(minutes=15 * (300 - i)), base - drift * (300 - i)) for i in range(300)]
    rng = [bar(t + timedelta(minutes=15 * i), base, base + 1, base - 1) for i in range(12)]
    eve = [bar(t + timedelta(hours=3, minutes=15 * i), c) for i, c in enumerate(evening)]
    return prev + rng + eve


def at(h, m, s=0):
    return IST.localize(DAY.replace(hour=h, minute=m, second=s))


def test_range_is_1500_to_1800_and_first_close_above_it_is_a_call():
    ev = mod.evaluate(day_bars([100.5, 101.5, 103]), CFG)
    assert (ev["high"], ev["low"], ev["complete"]) == (101, 99, True)
    assert ev["signal"]["side"] == "CE" and ev["signal"]["at"] == at(18, 30) and ev["signal"]["price"] == 101.5


def test_close_below_the_range_is_a_put_and_a_touch_is_not():
    bars = day_bars([100, 98.5])
    bars[-2].low = 98.0                                   # a wick below the range, closed inside
    ev = mod.evaluate(bars, CFG)
    assert ev["signal"]["side"] == "PE" and ev["signal"]["at"] == at(18, 30)


def test_a_break_against_the_ema_uses_that_side_up():
    # falling into the range: EMA well above it, so the break up fails and later closes above do not count
    down = day_bars([101.5, 102, 101.5], drift=-0.2)
    ev = mod.evaluate(down, CFG)
    assert ev["signal"] is None and [(b["side"], b["agrees"]) for b in ev["breaks"]] == [("CE", False)]
    # the other side is still open
    ev = mod.evaluate(day_bars([101.5, 98.5], drift=-0.2), CFG)
    assert ev["signal"]["side"] == "PE"


def test_one_signal_a_day_and_none_after_the_last_entry_time():
    ev = mod.evaluate(day_bars([102, 98]), CFG)
    assert len(ev["breaks"]) == 1 and ev["signal"]["side"] == "CE"
    quiet = [100.0] * 13                                  # closes 18:15 ... 21:15
    assert mod.evaluate(day_bars(quiet + [102]), CFG)["signal"]["at"] == at(21, 30)
    assert mod.evaluate(day_bars(quiet + [100, 102]), CFG)["signal"] is None      # closes 21:45


def test_no_signal_when_range_candles_are_missing():
    bars = day_bars([105])
    del bars[302]
    ev = mod.evaluate(bars, CFG)
    assert not ev["complete"] and ev["signal"] is None


def setup(monkeypatch, tmp_path, evening, reads=None):
    """reads: closes of the last bar, one per download."""
    clock, acted = [1000.0], []
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "trade_history.jsonl")

    class Hist:
        n = 0

        async def get_candles(self, key, timeframe, limit):
            b = day_bars(evening)
            if reads:
                b[-1] = bar(b[-1].timestamp, reads[min(self.n, len(reads) - 1)])
            self.n += 1
            return b

    async def ensure():
        return None

    async def fq(tok, keys):
        return {"F": {"ltp": 101.6}}

    async def buy(provider, engine, sym, exp, strike, side, lots, sl, tgt, trail, settings, now=None, strategy="",
                  capital_per_trade=None):
        acted.append((sym, exp, strike, side, lots, sl, tgt, trail, strategy))
        ok, msg, pid = engine.execute_signal_entry(symbol=f"{sym} 16DEC {strike:g} {side}", side="BUY", price=300.0,
                                                   stop_loss=240.0, target_1=engine.NO_TARGET, target_2=engine.NO_TARGET,
                                                   target_3=engine.NO_TARGET, lot_size=100, is_option=True,
                                                   strategy=strategy, fixed_lots=lots)
        assert ok, msg
        engine.positions[pid].update(opened_at=now, underlying=sym, exchange="MCX", expiry=exp)
        return {"symbol": f"{sym} {strike:g} {side}", "lots": lots, "fill_price": 300.0}
    rows = [{"strike": k, "type": t, "underlying_key": "F", "expiry_at": at(23, 30) + timedelta(days=15)}
            for k in (100.0, 102.0, 104.0) for t in ("CE", "PE")]
    monkeypatch.setattr(mod.mcx_master, "ensure", ensure)
    monkeypatch.setattr(mod.mcx_master, "options", {"CRUDEOIL": {"2026-12-16": rows}})
    monkeypatch.setattr(mod.mcx_master, "by_key", {"F": {"key": "F", "expiry": "2026-12-18", "expiry_at": at(23, 30) + timedelta(days=17)}})
    monkeypatch.setattr(mod, "fetch_quotes", fq)
    monkeypatch.setattr(mod, "buy_option", buy)
    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    cfg = CFG.model_copy(update={"MCX_RB_SYMBOLS": "CRUDEOIL", "ENABLE_AUTO_PAPER_TRADING": True, "MCX_RB_ENABLED": True})
    provider = SimpleNamespace(historical=Hist(), auth=SimpleNamespace(get_token=lambda: "t"))
    box = SimpleNamespace(trader=mod.McxRange(), eng=eng, acted=acted, cfg=cfg)

    def run(when):
        clock[0] = when.timestamp()
        asyncio.run(box.trader.tick(provider, eng, cfg, when))
    box.run = run
    return box


def test_buys_one_lot_atm_after_the_close_is_confirmed_and_only_once(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.run(at(18, 30, 10)); b.run(at(18, 30, 26))
    assert b.acted == []
    b.run(at(18, 30, 52)); b.run(at(18, 31, 30))
    assert b.acted == [("CRUDEOIL", "2026-12-16", 102.0, "CE", 1, 20.0, None, False, "MCX_RB")]
    b.trader = mod.McxRange()                              # restart within the fresh window
    b.run(at(18, 32)); b.run(at(18, 33))
    assert len(b.acted) == 1
    assert b.trader.snapshot(b.cfg, b.eng, at(18, 34))["symbols"][0]["phase"] == "TRADED"


def test_unconfirmed_break_is_not_traded(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 100], reads=[101.5, 100.8, 100.8])
    for s in (26, 52, 59):
        b.run(at(18, 30, s))
    b.run(at(18, 31, 30)); b.run(at(18, 32))
    assert b.acted == []


def test_old_signal_after_a_restart_is_not_traded(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.run(at(18, 36)); b.run(at(18, 37))
    assert b.acted == []
    s = b.trader.snapshot(b.cfg, b.eng, at(18, 38))["symbols"][0]
    assert s["phase"] == "SIGNAL" and "too old" in s["breaks"][0]["action"]


def test_paused_or_switched_off_never_buys(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.cfg.ENABLE_AUTO_PAPER_TRADING = False
    b.run(at(18, 30, 26)); b.run(at(18, 30, 52))
    assert b.acted == []
    c = setup(monkeypatch, tmp_path, [100, 101.5])
    c.cfg.MCX_RB_ENABLED = False
    c.run(at(18, 30, 26)); c.run(at(18, 30, 52))
    assert c.acted == []


def test_squared_off_at_2230_even_when_switched_off(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.run(at(18, 30, 26)); b.run(at(18, 30, 52))
    b.cfg.MCX_RB_ENABLED = False
    b.run(at(22, 29, 59))
    assert len([p for p in b.eng.positions.values() if p["status"] == "OPEN"]) == 1
    b.run(at(22, 30))
    assert not [p for p in b.eng.positions.values() if p["status"] == "OPEN"]
    assert b.eng.closed_trades[-1]["exit_reason"] == "EOD_CLOSE"


def test_carry_forward_holds_overnight(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.cfg.MCX_RB_CARRY_SYMBOLS = "GOLDM,CRUDEOIL"
    b.run(at(18, 30, 26)); b.run(at(18, 30, 52))
    for t in (at(22, 30), at(23, 0), at(23, 29)):
        b.run(t)
    b.run(at(9, 5) + timedelta(days=1))                    # next morning: still held
    assert len([p for p in b.eng.positions.values() if p["status"] == "OPEN"]) == 1
    assert b.trader.snapshot(b.cfg, b.eng, at(18, 34))["carry_symbols"] == ["GOLDM", "CRUDEOIL"]


def test_default_carries_metals_only():
    assert CFG.MCX_RB_CARRY_SYMBOLS == "GOLDM,SILVERM"
    pos = lambda s: {"strategy": "MCX_RB", "symbol": f"{s} 16DEC 100 CE"}
    assert mod.McxRange.carried(pos("SILVERM"), CFG) and mod.McxRange.carried(pos("GOLDM"), CFG)
    assert not mod.McxRange.carried(pos("CRUDEOIL"), CFG)
    assert not mod.McxRange.carried({"strategy": "MCX_CE", "symbol": "GOLDM 29DEC 100 CE"}, CFG)


def _next_day_signal(b, side):
    from app.strategies.mcx_chandelier import McxSettings
    cfg = McxSettings(None, mod.default_settings(b.cfg))
    prov = SimpleNamespace(auth=SimpleNamespace(get_token=lambda: "t"))
    return asyncio.run(b.trader._act(prov, b.eng, b.cfg, cfg, "CRUDEOIL", side, at(18, 30) + timedelta(days=1)))


def test_carried_trade_kept_on_same_side_signal(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.cfg.MCX_RB_CARRY_SYMBOLS = "CRUDEOIL"
    b.run(at(18, 30, 26)); b.run(at(18, 30, 52))
    msg = _next_day_signal(b, "CE")
    assert "holding the CE" in msg and len(b.acted) == 1
    assert len([p for p in b.eng.positions.values() if p["status"] == "OPEN"]) == 1


def test_carried_trade_kept_until_stop_on_opposite_signal(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100, 101.5])
    b.cfg.MCX_RB_CARRY_SYMBOLS = "CRUDEOIL"
    b.run(at(18, 30, 26)); b.run(at(18, 30, 52))
    msg = _next_day_signal(b, "PE")
    assert msg.startswith("kept the carried CE until its stop loss, bought")
    assert not b.eng.closed_trades
    open_ = [p for p in b.eng.positions.values() if p["status"] == "OPEN"]
    assert sorted(p["symbol"][-2:] for p in open_) == ["CE", "PE"]


def test_phases(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, [100])
    phase = lambda h, m: b.trader.snapshot(b.cfg, b.eng, at(h, m))["symbols"][0]["phase"]
    assert [phase(10, 0), phase(16, 0), phase(18, 30), phase(21, 33), phase(21, 40)] == \
        ["WAITING", "FORMING", "WATCHING", "WATCHING", "DONE"]


def test_can_never_go_live():
    import app.main  # noqa: F401  (attaches the accounts)
    from app.api.v1.paper_trading import mcx_rb_engine
    from app.brokers.live import LiveTrader, live_trader
    assert mcx_rb_engine not in live_trader.engines
    assert getattr(mcx_rb_engine, "on_open", None) is None
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: True), log_path=None)
    assert lt.wanted({"strategy": "MCX_CE"}) and not lt.wanted({"strategy": "MCX_RB"})


def test_api_has_its_own_account_and_settings():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.api.v1.paper_trading import mcx_ce_settings, mcx_rb_settings
    c = TestClient(app)
    d = c.get("/api/v1/paper/mcx-range").json()
    assert d["range_start"] == "15:00" and "account" in d and len(d["symbols"]) == 3
    before, lots = mcx_ce_settings.lots, mcx_rb_settings.lots
    try:
        assert c.post("/api/v1/paper/mcx-range/settings", json={"lots": 2}).status_code == 200
        assert mcx_rb_settings.lots == 2 and mcx_ce_settings.lots == before
        assert c.post("/api/v1/paper/mcx-range/settings", json={"lots": 0}).status_code == 400
    finally:
        mcx_rb_settings.lots = lots
