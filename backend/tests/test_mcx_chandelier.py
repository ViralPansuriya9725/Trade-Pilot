"""Chandelier Exit port and the MCX auto-trader's decisions (no network, fake engine)."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytz

from app.strategies import mcx_chandelier as mod
from app.strategies.chandelier import _rma_atr, chandelier

IST = pytz.timezone("Asia/Kolkata")


def _series(closes):
    return [c + 1 for c in closes], [c - 1 for c in closes], closes


def test_atr_is_wilder_rma_seeded_with_sma():
    h, l, c = _series([10.0] * 5)
    atr = _rma_atr(h, l, c, 3)
    assert atr[:2] == [None, None] and atr[2] == 2.0 and atr[4] == 2.0


def test_flat_then_crash_gives_one_sell_then_rally_gives_buy():
    closes = [100.0] * 30 + [100 - 3 * i for i in range(1, 15)] + [58 + 4 * i for i in range(1, 25)]
    pts = chandelier(*_series(closes), length=22, mult=3.0)
    sells = [i for i, p in enumerate(pts) if p.sell]
    buys = [i for i, p in enumerate(pts) if p.buy]
    assert len(sells) == 1 and 30 <= sells[0] < 44
    assert len(buys) == 1 and buys[0] > sells[0]
    assert all(p.long_stop is None for p in pts[:21])      # warm-up: no stops before `length` bars


def test_long_stop_only_ratchets_up_while_long():
    closes = [100 + i for i in range(60)]
    pts = chandelier(*_series(closes), length=10, mult=2.0)
    stops = [p.long_stop for p in pts[11:]]
    assert all(b >= a for a, b in zip(stops, stops[1:])) and all(p.dir == 1 for p in pts)


def test_bar_close_aligned_to_clock():
    now = IST.localize(datetime(2026, 11, 26, 14, 37, 12))
    assert mod.bar_close_now(now, 15).strftime("%H:%M") == "14:30"
    assert mod.bar_close_now(now, 60).strftime("%H:%M") == "14:00"


class FakeEngine:
    def __init__(self, positions):
        self.positions = {p["id"]: p for p in positions}
        self.closed = []
        self.risk_manager = SimpleNamespace(is_trading_allowed=True)

    def close_positions_where(self, pred, reason):
        n = 0
        for p in self.positions.values():
            if p["status"] == "OPEN" and pred(p):
                p["status"] = "CLOSED"; self.closed.append((p["symbol"], reason)); n += 1
        return n


def _settings(**kw):
    base = dict(MCX_CE_SL_PCT=30.0, MCX_CE_LOTS=1, MCX_CE_MIN_DAYS_TO_EXPIRY=2, ENABLE_AUTO_PAPER_TRADING=True,
                MCX_CE_CAPITAL=1_000_000.0)
    base.update(kw)
    return SimpleNamespace(**base)


def test_buy_signal_exits_the_put_and_buys_atm_call(monkeypatch):
    eng = FakeEngine([{"id": "1", "status": "OPEN", "strategy": "MCX_CE", "underlying": "GOLDM", "symbol": "GOLDM 27NOV 122500 PE"},
                      {"id": "2", "status": "OPEN", "strategy": "MANUAL", "underlying": "GOLDM", "symbol": "GOLDM 27NOV 122000 PE"}])
    now = IST.localize(datetime(2026, 11, 26, 14, 30, 5))
    monkeypatch.setattr(mod, "pick_expiry", lambda s, n, d, m="AUTO": "2026-12-24")
    rows = [{"strike": k, "type": t, "underlying_key": "MCX_FO|FUT"} for k in (122000.0, 122500.0, 123000.0) for t in ("CE", "PE")]
    monkeypatch.setattr(mod.mcx_master, "options", {"GOLDM": {"2026-12-24": rows}})

    async def fq(tok, keys):
        return {"MCX_FO|FUT": {"ltp": 122610.0}}
    bought = {}

    async def fake_buy(provider, engine, sym, exp, strike, side, lots, sl, tgt, trail, settings, now=None, strategy="",
                       capital_per_trade=None):
        bought.update(sym=sym, exp=exp, strike=strike, side=side, lots=lots, sl=sl, tgt=tgt, strategy=strategy)
        bought["amount"] = capital_per_trade
        return {"symbol": f"{sym} {strike} {side}", "lots": lots, "fill_price": 900.0}
    monkeypatch.setattr(mod, "fetch_quotes", fq)
    monkeypatch.setattr(mod, "buy_option", fake_buy)
    provider = SimpleNamespace(auth=SimpleNamespace(get_token=lambda: "t"))
    msg = asyncio.run(mod.McxChandelier()._act(provider, eng, _settings(), "GOLDM", "CE", now))
    assert eng.closed == [("GOLDM 27NOV 122500 PE", "CE_FLIP")]        # the manual put is left alone
    assert bought == dict(sym="GOLDM", exp="2026-12-24", strike=122500.0, side="CE", lots=1, sl=30.0, tgt=None,
                          strategy="MCX_CE", amount=None)
    assert "bought" in msg


def test_no_new_buy_when_auto_paused_but_still_exits():
    eng = FakeEngine([{"id": "1", "status": "OPEN", "strategy": "MCX_CE", "underlying": "CRUDEOIL", "symbol": "CRUDEOIL 16DEC 7900 CE"}])
    eng.risk_manager.is_trading_allowed = False
    now = IST.localize(datetime(2026, 11, 26, 14, 30, 5))
    msg = asyncio.run(mod.McxChandelier()._act(None, eng, _settings(), "CRUDEOIL", "PE", now))
    assert eng.closed == [("CRUDEOIL 16DEC 7900 CE", "CE_FLIP")] and "paused" in msg


def test_mcx_account_is_separate_from_main(tmp_path):
    from app.paper_trading.engine import PaperTradingEngine
    main = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "trade_history.jsonl")
    mcx = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "mcx_chandelier" / "trade_history.jsonl")
    ok, _, pid = mcx.execute_signal_entry(symbol="GOLDM 24DEC 122500 CE", side="BUY", price=1200.0, stop_loss=840.0,
                                         target_1=mcx.NO_TARGET, target_2=mcx.NO_TARGET, target_3=mcx.NO_TARGET,
                                         lot_size=10, is_option=True, strategy="MCX_CE", fixed_lots=1)
    assert ok
    mcx.manual_exit(pid, "all")
    assert len(mcx.closed_trades) == 1 and main.closed_trades == [] and main.positions == {}
    assert (tmp_path / "mcx_chandelier" / "trade_history.jsonl").exists()
    assert not (tmp_path / "trade_history.jsonl").exists()
    again = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "mcx_chandelier" / "trade_history.jsonl")
    assert len(again.closed_trades) == 1                       # its record survives a restart


def test_live_trader_finds_positions_in_either_account():
    from app.brokers.live import LiveTrader
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: d), log_path=None)
    a, b = SimpleNamespace(positions={"x": {"id": "x"}}), SimpleNamespace(positions={"y": {"id": "y"}})
    lt.attach(a); lt.attach(b)
    assert lt._pos("x") is a.positions["x"] and lt._pos("y") is b.positions["y"] and lt._pos("z") is None


def test_settings_saved_validated_and_capital_moves_cash(tmp_path):
    from app.paper_trading.engine import PaperTradingEngine
    path = tmp_path / "mcx_chandelier" / "settings.json"
    cfg = mod.McxSettings(path, _settings())
    eng = PaperTradingEngine(initial_capital=cfg.capital, history_path=tmp_path / "mcx_chandelier" / "trade_history.jsonl")
    eng.current_balance += 5_000                    # some profit already booked
    cfg.update(eng, mode="AMOUNT", amount=75_000, capital=2_000_000, sl_pct=25, target_pct=60)
    assert eng.initial_capital == 2_000_000 and eng.current_balance == 2_005_000
    again = mod.McxSettings(path, _settings())
    assert again.as_dict() == {"mode": "AMOUNT", "lots": 1, "amount": 75_000.0, "capital": 2_000_000.0,
                               "sl_pct": 25.0, "target_pct": 60.0, "expiry_mode": "AUTO", "min_days": 2}
    for bad in ({"lots": 0}, {"sl_pct": 0}, {"capital": 500}, {"mode": "X"}, {"expiry_mode": "LAST"}, {"min_days": 99}):
        try:
            cfg.update(eng, **bad)
            raise AssertionError(f"{bad} accepted")
        except ValueError:
            pass


def test_amount_mode_buys_with_capital_per_trade(monkeypatch):
    eng = FakeEngine([])
    now = IST.localize(datetime(2026, 11, 26, 14, 30, 5))
    monkeypatch.setattr(mod, "pick_expiry", lambda s, n, d, m="AUTO": "2026-12-16")
    rows = [{"strike": 7900.0, "type": "CE", "underlying_key": "F"}]
    monkeypatch.setattr(mod.mcx_master, "options", {"CRUDEOIL": {"2026-12-16": rows}})

    async def fq(tok, keys):
        return {"F": {"ltp": 7890.0}}
    got = {}

    async def fake_buy(*a, capital_per_trade=None, **kw):
        got["amount"], got["tgt"] = capital_per_trade, a[8]
        return {"symbol": "CRUDEOIL 7900 CE", "lots": 2, "fill_price": 350.0}
    monkeypatch.setattr(mod, "fetch_quotes", fq)
    monkeypatch.setattr(mod, "buy_option", fake_buy)
    trader = mod.McxChandelier()
    trader.cfg = mod.McxSettings(None, _settings())
    trader.cfg.mode, trader.cfg.amount, trader.cfg.target_pct = "AMOUNT", 80_000.0, 50.0
    provider = SimpleNamespace(auth=SimpleNamespace(get_token=lambda: "t"))
    msg = asyncio.run(trader._act(provider, eng, _settings(), "CRUDEOIL", "CE", now))
    assert got == {"amount": 80_000.0, "tgt": 50.0} and "x2 lot" in msg


def test_live_choice_is_per_panel():
    from app.brokers.live import LiveTrader
    store = {"live_enabled": True, "live_manual": False, "live_auto": True}
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: store.get(k, d)), log_path=None)
    assert lt.wanted({"strategy": "HV_ORB"}) and not lt.wanted({"strategy": "MANUAL"})
    assert not lt.wanted({"strategy": "MCX_CE"})                 # MCX Chandelier is off until picked
    store["live_mcx"] = True
    assert lt.wanted({"strategy": "MCX_CE"})
    store["live_enabled"] = False
    assert not any(lt.wanted({"strategy": s}) for s in ("MCX_CE", "HV_ORB", "MANUAL"))


def test_pick_expiry_modes(monkeypatch):
    from datetime import timedelta
    now = IST.localize(datetime(2026, 11, 26, 14, 0))
    exps = {"2026-11-27": now + timedelta(days=1, hours=9), "2026-12-24": now + timedelta(days=28),
            "2027-01-27": now + timedelta(days=62)}
    monkeypatch.setattr(mod.mcx_master, "options", {"GOLDM": {e: [{"expiry_at": at}] for e, at in exps.items()}})
    monkeypatch.setattr(mod.mcx_master, "expiries", lambda s, n: sorted(exps))
    assert mod.pick_expiry("GOLDM", now, 2, "AUTO") == "2026-12-24"        # tomorrow's is skipped
    assert mod.pick_expiry("GOLDM", now, 0, "AUTO") == "2026-11-27"
    assert mod.pick_expiry("GOLDM", now, 2, "NEAREST") == "2026-11-27"
    assert mod.pick_expiry("GOLDM", now, 2, "NEXT") == "2026-12-24"


def _live_setup(monkeypatch, reads, now):
    """One commodity whose last bar is taken from `reads`, one per download. Returns (trader, run, acted)."""
    from datetime import timedelta
    close = mod.bar_close_now(now, 15)
    base = [100.0] * 40
    acted, clock = [], [1000.0]

    class Hist:
        n = 0

        async def get_candles(self, key, timeframe, limit):
            closes = base + [reads[min(self.n, len(reads) - 1)]]
            self.n += 1
            t0 = close - timedelta(minutes=15 * len(closes))
            return [SimpleNamespace(timestamp=t0 + timedelta(minutes=15 * i), high=c + 1, low=c - 1, close=c)
                    for i, c in enumerate(closes)]

    async def ensure():
        return None

    async def act(provider, engine, settings, sym, side, when):
        acted.append(side)
        return "ok"
    monkeypatch.setattr(mod.mcx_master, "ensure", ensure)
    monkeypatch.setattr(mod.mcx_master, "near_future", lambda s, n: {"key": "F", "expiry": "2026-12-18"})
    monkeypatch.setattr(mod.mcx_master, "options", {})
    monkeypatch.setattr(mod.mcx_master, "expiries", lambda s, n: [])
    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    trader = mod.McxChandelier()
    monkeypatch.setattr(trader, "_act", act)
    hist = Hist()
    st = _settings(MCX_CE_ENABLED=True, MCX_CE_TIMEFRAME="15m", MCX_CE_SYMBOLS="CRUDEOIL", MCX_CE_ATR_LENGTH=22,
                   MCX_CE_ATR_MULT=3.0, MCX_CE_USE_CLOSE=True)

    def run(seconds):
        clock[0] = 1000.0 + seconds
        asyncio.run(trader.tick(SimpleNamespace(historical=hist), FakeEngine([]), st, close + timedelta(seconds=seconds)))
    return trader, run, acted, hist


NOW = IST.localize(datetime(2026, 12, 1, 13, 30))


def test_bar_is_not_read_until_it_has_settled_and_two_reads_agree(monkeypatch):
    _, run, acted, hist = _live_setup(monkeypatch, [80.0], NOW)
    run(2); run(24)
    assert hist.n == 0                               # its last trades are still arriving
    run(26)
    assert hist.n == 1 and acted == []               # one read is not enough
    run(40)
    assert hist.n == 1                               # too soon: would only be the cached candles
    run(52)
    assert acted == ["PE"]
    run(80); run(200)
    assert acted == ["PE"] and hist.n == 2           # handled once


def test_signal_in_an_uncorrected_bar_is_not_traded(monkeypatch):
    # 30 Nov 13:30: the first read crossed the line, the final bar did not
    _, run, acted, _ = _live_setup(monkeypatch, [80.0, 99.0, 99.0], NOW)
    for sec in (26, 52, 78, 104):
        run(sec)
    assert acted == []


def test_signal_that_appears_only_in_the_corrected_bar_is_traded(monkeypatch):
    _, run, acted, _ = _live_setup(monkeypatch, [99.0, 80.0, 80.0], NOW)
    for sec in (26, 52, 78):
        run(sec)
    assert acted == ["PE"]


def test_a_confirmed_signal_after_the_fresh_window_is_not_traded(monkeypatch):
    trader, run, acted, _ = _live_setup(monkeypatch, [80.0], NOW)
    run(290); run(320)
    assert acted == [] and "too old" in trader.state["CRUDEOIL"].signals[0]["action"]


def test_signals_follow_the_options_own_future(monkeypatch):
    from datetime import timedelta
    now = IST.localize(datetime(2026, 12, 1, 14, 0))
    fut = {k: {"key": k, "expiry_at": now + timedelta(days=d)} for k, d in (("DEC", 3), ("JAN", 35), ("FEB", 66))}
    opts = {e: [{"expiry_at": now + timedelta(days=d), "underlying_key": k}]
            for e, d, k in (("2026-12-29", 28, "JAN"), ("2027-01-29", 59, "FEB"))}
    monkeypatch.setattr(mod.mcx_master, "by_key", fut)
    monkeypatch.setattr(mod.mcx_master, "options", {"GOLDM": opts})
    monkeypatch.setattr(mod.mcx_master, "expiries", lambda s, n: sorted(opts))
    monkeypatch.setattr(mod.mcx_master, "near_future", lambda s, n: fut["DEC"])
    cfg = mod.McxSettings(None, _settings())
    pick = lambda eng: mod.McxChandelier.signal_future("GOLDM", eng, now, cfg)["key"]
    assert pick(FakeEngine([])) == "JAN"             # what the 29 Dec option settles into, not the 4 Dec future
    held = {"id": "1", "status": "OPEN", "strategy": "MCX_CE", "underlying": "GOLDM", "symbol": "GOLDM 29JAN 125000 CE",
            "expiry": "2027-01-29"}
    assert pick(FakeEngine([held])) == "FEB"         # the open trade's own future
    assert pick(FakeEngine([dict(held, strategy="MANUAL")])) == "JAN"
    monkeypatch.setattr(mod.mcx_master, "by_key", {})
    assert pick(FakeEngine([])) == "DEC"             # unknown underlying: nearest future
