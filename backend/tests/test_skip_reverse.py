"""Reverse Skips: a skipped call buys the ATM put (and the other way round), paper only, once a day."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytz

from app.core.config import Settings
from app.paper_trading.engine import PaperTradingEngine
from app.paper_trading.skip_log import SkipLog
from app.strategies import skip_reverse as mod

IST = pytz.timezone("Asia/Kolkata")
CFG = Settings(_env_file=None).model_copy(update={"ENABLE_AUTO_PAPER_TRADING": True, "SKIP_REV_ENABLED": True})   # off by default


def at(h, m, s=0):
    return IST.localize(datetime(2026, 12, 9, h, m, s))      # a Wednesday


def setup(monkeypatch, tmp_path, ltp=20.0):
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "h.jsonl")
    bought = []

    async def find(sym):
        return SimpleNamespace(id=f"EQ|{sym}", lot_size=500)

    class Opt:
        async def get_expiries(self, key):
            return ["2026-12-09", "2026-12-29"]

        async def get_option_chain(self, key, exp):
            assert exp == "2026-12-29"                         # never the one expiring today
            return [{"strike_price": k, "underlying_spot_price": 1402.0,
                     "call_options": {"instrument_key": f"CE{k}", "market_data": {"ltp": ltp}},
                     "put_options": {"instrument_key": f"PE{k}", "market_data": {"ltp": ltp}}} for k in (1380, 1400, 1420)]

    async def buy(provider, engine, sym, exp, strike, side, lots, sl, tgt, trail, settings, now=None, strategy="",
                  capital_per_trade=None):
        bought.append((sym, exp, strike, side, sl, tgt, trail, strategy, capital_per_trade))
        ok, msg, pid = engine.execute_signal_entry(symbol=f"{sym} 29DEC {strike:g} {side}", side="BUY", price=ltp,
                                                   stop_loss=ltp * 0.9, target_1=ltp * 1.2, target_2=ltp * 1.2,
                                                   target_3=ltp * 1.2, lot_size=500, is_option=True, strategy=strategy,
                                                   fixed_lots=1)
        assert ok, msg
        return {"symbol": f"{sym} {strike:g} {side}", "lots": 1, "fill_price": ltp, "position_id": pid}

    monkeypatch.setattr(mod, "buy_option", buy)
    prov = SimpleNamespace(instruments=SimpleNamespace(find=find), options=Opt())
    rev = mod.SkipReverse(tmp_path / "state.json")
    log = SkipLog(None)
    log.listeners.append(rev.on_skip)
    return SimpleNamespace(eng=eng, bought=bought, prov=prov, rev=rev, log=log,
                           tick=lambda now, cfg=CFG: asyncio.run(rev.tick(prov, eng, cfg, now)))


def test_skipped_call_buys_the_put_with_its_rules(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.log.record("PDH_BREAKOUT", "AXISBANK", "volume 1.2x normal < 1.75x", now=at(10, 0))
    b.log.record("PDH_BREAKOUT", "AXISBANK", "volume 1.2x normal < 1.75x", now=at(10, 0, 5))   # repeat: no new row
    b.log.record("PDL_BREAKDOWN", "SBIN", "volume 1.1x normal < 2x", now=at(10, 0, 10))
    b.tick(at(10, 0, 15))
    assert b.bought == [
        ("AXISBANK", "2026-12-29", 1400.0, "PE", CFG.OPTION_SL_PCT, CFG.OPTION_TARGET_PCT, True, "SKIP_REV", CFG.OPTION_CAPITAL_PER_TRADE),
        ("SBIN", "2026-12-29", 1400.0, "CE", CFG.OPTION_SL_PCT, CFG.OPTION_TARGET_PCT, True, "SKIP_REV", CFG.OPTION_CAPITAL_PER_TRADE)]
    p = next(p for p in b.eng.positions.values() if p["symbol"].startswith("AXISBANK"))
    assert p["reversed_from"] == "PDH_BREAKOUT" and p["strategy"] == "SKIP_REV"
    snap = b.rev.snapshot(CFG, at(10, 1))
    assert snap["bought_today"] == 2 and snap["actions"][0]["skipped"] == "PE" and snap["actions"][0]["side"] == "CE"
    # another skip of the same stock and direction (a different reason) is not bought again
    b.log.record("PDH_BREAKOUT", "AXISBANK", "Only one trade per stock per candle", now=at(10, 5))
    b.tick(at(10, 5, 2))
    assert len(b.bought) == 2
    # survives a restart: today's done list is kept
    again = mod.SkipReverse(tmp_path / "state.json")
    assert "AXISBANK|PE" in again.done and len(again.actions) == 2


def test_high_volume_uses_its_own_stop_and_target(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path)
    b.log.record("HV_ORB", "TCS", "one per candle: this candle already traded", side="PUT", now=at(9, 40))
    b.tick(at(9, 40, 3))
    assert b.bought[0][3:7] == ("CE", CFG.HV_ORB_SL_PCT, CFG.HV_ORB_TARGET_PCT, False)


def test_refusals(monkeypatch, tmp_path):
    b = setup(monkeypatch, tmp_path, ltp=3.0)
    b.log.record("PDH_BREAKOUT", "IDEA", "volume 0.5x normal < 1.75x", now=at(10, 0))
    b.tick(at(10, 0, 2))
    assert b.bought == [] and "premium 3.00 below" in b.rev.actions[-1]["action"]

    b = setup(monkeypatch, tmp_path / "late")
    b.log.record("PDH_BREAKOUT", "AXISBANK", "volume 1.2x normal < 1.75x", now=at(15, 10))
    b.tick(at(15, 10, 2))                                                       # after ENTRY_CUTOFF
    b.log.record("PDL_BREAKDOWN", "SBIN", "volume 1.1x normal < 2x", now=at(10, 0))
    b.tick(at(10, 5))                                                           # skip seen 5 minutes ago
    b.log.record("PDL_BREAKDOWN", "ITC", "volume 1.1x normal < 2x", now=at(11, 0))
    b.tick(at(11, 0, 2), CFG.model_copy(update={"ENABLE_AUTO_PAPER_TRADING": False}))
    b.log.record("PDL_BREAKDOWN", "LT", "volume 1.1x normal < 2x", now=at(11, 1))
    b.tick(at(11, 1, 2), CFG.model_copy(update={"SKIP_REV_ENABLED": False}))
    b.log.record("PDH_BREAKOUT", "INFY", "Duplicate entry rejected", now=at(11, 2))   # already holding: no missed trade
    b.log.record("PDH_BREAKOUT", "WIPRO", "auto trading paused", now=at(11, 2))       # main account paused: no signal filter
    b.log.record("PDL_BREAKDOWN", "TCS", "daily loss limit reached", now=at(11, 2))
    b.tick(at(11, 2, 2))
    assert b.bought == []
    assert [a["action"] for a in b.rev.actions] == [
        "not bought: outside 09:15-15:00", "not bought: skip too old (TradePilot was busy)",
        "not bought: auto trading is paused", "not bought: Reverse Skips is switched off"]


def test_paper_only_and_own_account():
    from app.api.v1 import paper_trading as api
    from app.brokers.live import PAPER_ONLY
    assert "SKIP_REV" in PAPER_ONLY
    assert api.skip_rev_engine is not api.paper_engine and not api.skip_rev_engine.half_book
    assert api._skip_rev.on_skip in api._skip_log.listeners
