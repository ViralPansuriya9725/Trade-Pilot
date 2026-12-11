"""US Dollar Index (DXY) EMA 9 / EMA 18 cross: crosses, long / short reversal, stops, hours, USD account."""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.strategies import usd_index as mod

CFG = Settings(_env_file=None).model_copy(update={"ENABLE_AUTO_PAPER_TRADING": True})
T0 = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)                      # a Tuesday
# 30m closes: flat, a rise (cross up), then a fall (cross down)
CLOSES = [100.0] * 30 + [100.0 + 0.2 * i for i in range(1, 6)] + [101.0 - 0.3 * i for i in range(1, 8)]


def bars(closes):
    return [mod.Bar(T0 + timedelta(minutes=30 * i), c, c, c, c) for i, c in enumerate(closes)]


def bar_close(i):
    return T0 + timedelta(minutes=30 * (i + 1))


def test_crosses_up_then_down():
    ev = mod.evaluate(bars(CLOSES), "30m")
    assert [x["side"] for x in ev["crosses"]] == ["LONG", "SHORT"]
    assert ev["crosses"][0]["at"] == bar_close(30) and ev["trend"] == "DOWN"
    assert mod.evaluate(bars(CLOSES[:18]), "30m") is None


def test_market_hours_new_york():
    ny = mod.NY
    assert mod.market_open(ny.localize(datetime(2026, 12, 8, 10, 0)))          # Tue 10:00
    assert not mod.market_open(ny.localize(datetime(2026, 12, 8, 17, 30)))     # daily break
    assert not mod.market_open(ny.localize(datetime(2026, 12, 11, 17, 5)))     # Fri after the close
    assert not mod.market_open(ny.localize(datetime(2026, 12, 12, 12, 0)))     # Saturday
    assert not mod.market_open(ny.localize(datetime(2026, 12, 13, 17, 0)))     # Sunday before the open
    assert mod.market_open(ny.localize(datetime(2026, 12, 13, 18, 0)))


def setup(tmp_path, cfg=CFG):
    u = mod.UsdIndex(data_dir=tmp_path)
    u.load(cfg)
    feed = SimpleNamespace(n=0)

    async def fetcher(tf):
        upto = CLOSES[:feed.n]
        return {"bars": bars(upto), "price": upto[-1], "data_time": bar_close(feed.n - 1)}

    def at_bar(n):                     # two reads of the candle that closed with CLOSES[n - 1]
        feed.n = n
        for extra in (30, 60):
            u.last_fetch = float("-inf")
            asyncio.run(u.tick(cfg, bar_close(n - 1) + timedelta(seconds=extra), fetcher))
    return u, at_bar


def test_goes_long_then_reverses_short(tmp_path):
    u, at_bar = setup(tmp_path)
    u.set_prefs(sl_points=0)
    at_bar(30)
    assert u.positions == []
    at_bar(31)                                                             # cross up
    assert [p["side"] for p in u.positions] == ["LONG"]
    at_bar(40)                                                             # cross down
    assert [p["side"] for p in u.positions] == ["SHORT"]
    assert [t["exit_reason"] for t in u.history] == ["CROSS"]
    acts = [x["action"] for x in u.snapshot(CFG, bar_close(40))["crosses"]]
    assert acts[0].startswith("BUY 1") and acts[1].startswith("closed the BUY, SELL 1")


def test_stop_loss_in_points_and_pnl_in_dollars(tmp_path):
    u, at_bar = setup(tmp_path)
    at_bar(31)
    entry = u.positions[0]["entry_price"]
    u.check_exits(entry - 0.5, bar_close(32))
    t = u.history[-1]
    assert t["exit_reason"] == "STOP_LOSS" and t["pnl"] == pytest.approx(-0.5 * 1000 - 2 * mod.FEE)
    assert u.balance == pytest.approx(10_000 + t["pnl"])


def test_paused_or_off_no_entry_and_account_survives_restart(tmp_path):
    off = CFG.model_copy(update={"USD_IX_ENABLED": False})
    u, at_bar = setup(tmp_path / "off", off)
    at_bar(31)
    assert u.positions == [] and "strategy is off" in list(u.actions.values())[0]
    v, at_bar = setup(tmp_path / "on")
    at_bar(31)
    again = mod.UsdIndex(data_dir=tmp_path / "on")
    again.load(CFG)
    assert [p["side"] for p in again.positions] == ["LONG"] and again.balance == v.balance


def test_missed_cross_closes_the_wrong_side(tmp_path):
    u, at_bar = setup(tmp_path)
    u.set_prefs(sl_points=0)
    at_bar(31)
    at_bar(42)                                                             # asleep through the cross down at 40
    assert u.history[-1]["exit_reason"] == "CROSS"
    assert "late" in u.snapshot(CFG, bar_close(42))["crosses"][-1]["action"]
    assert [p["side"] for p in u.positions] == ["SHORT"]                   # then joins the down trend


def test_joins_the_current_trend_without_waiting_for_a_cross(tmp_path):
    u, at_bar = setup(tmp_path)
    u.set_prefs(sl_points=0)
    at_bar(33)                                                             # started after the cross up at 31
    assert [p["side"] for p in u.positions] == ["LONG"] and "joined the up trend" in u.snapshot(CFG)["last_join"]["action"]
    off = CFG.model_copy(update={"ENABLE_AUTO_PAPER_TRADING": False})
    v, at_bar2 = setup(tmp_path / "paused", off)
    at_bar2(33)
    assert v.positions == []


def test_no_rejoin_after_a_stop_loss_until_the_trend_turns(tmp_path):
    u, at_bar = setup(tmp_path)
    u.set_prefs(sl_points=0)
    at_bar(33)
    u.check_exits(u.positions[0]["entry_price"], bar_close(33))           # nothing hit
    u.close(u.positions[0]["id"], 100.5, bar_close(33), "STOP_LOSS")
    at_bar(34)
    assert u.positions == [] and u.sat_out == "LONG"                      # still an up trend: sits out
    at_bar(40)                                                             # trend turned down: short on the cross
    assert [p["side"] for p in u.positions] == ["SHORT"] and u.sat_out is None


def test_stop_loss_hit_on_the_way_down(tmp_path):
    u, at_bar = setup(tmp_path)                                            # 0.5 pt stop: long from 100.2
    u.set_prefs(trail_points=0)                                            # the plain stop (trailing has its own test)
    at_bar(31)
    for n in range(32, 41):
        at_bar(n)
    assert u.history[0]["exit_reason"] == "STOP_LOSS" and u.history[0]["exit_price"] == 99.5


def test_settings_are_checked(tmp_path):
    u = mod.UsdIndex(data_dir=tmp_path)
    u.load(CFG)
    with pytest.raises(ValueError):
        u.set_prefs(timeframe="3m")
    with pytest.raises(ValueError):
        u.set_prefs(contracts=0)
    u.set_prefs(timeframe="1h", contracts=2, capital=20_000)
    assert u.balance == 20_000 and mod.UsdIndex(data_dir=tmp_path).prefs == {}


def test_paper_only():
    from app.brokers.live import PAPER_ONLY
    assert {"USD_IX", "USD_NQ", "USD_BTC", "USD_ETH", "USD_XAU"} <= set(PAPER_ONLY)


def test_chart_bars_fold_the_trailing_bar_and_lines_mark_crosses():
    import asyncio
    from app.strategies import usd_index as ux
    ux._chart_cache.clear()
    base = 1_765_000_800 - 1_765_000_800 % 1800                       # aligned 30m
    n = 40
    closes = [100 + (i if i < 25 else 50 - i) * 0.1 for i in range(n)]   # up then down: one cross down
    ts = [base + i * 1800 for i in range(n)] + [base + (n - 1) * 1800 + 600]   # trailing unaligned "latest" bar
    cl = closes + [closes[-1] - 0.05]

    async def get(interval, rng):
        assert interval == "30m"
        return {"meta": {"regularMarketPrice": cl[-1], "regularMarketTime": ts[-1]},
                "timestamp": ts, "indicators": {"quote": [{"open": cl, "high": [c + .02 for c in cl],
                                                           "low": [c - .1 for c in cl], "close": cl}]}}
    data = asyncio.run(ux.chart_bars("30m", client_get=get))
    assert len(data["bars"]) == n                                       # the trailing bar joined the last candle
    assert data["bars"][-1].close == cl[-1] and data["bars"][-1].low == min(closes[-1] - .1, cl[-1] - .1)
    lines = ux.chart_lines(data["bars"], "30m", 9, 18)
    assert [c["side"] for c in lines["crosses"]] == ["SHORT"]
    assert len(lines["fast"]) == len(lines["slow"]) == n - 18
    assert asyncio.run(ux.chart_bars("30m", client_get=None)) is data   # cached: no second request


def test_bitcoin_and_gold_have_their_own_accounts_and_contracts(tmp_path):
    btc = mod.UsdIndex(tmp_path / "btc", mod.BTC)
    xau = mod.UsdIndex(tmp_path / "xau", mod.XAU)
    btc.load(CFG), xau.load(CFG)
    assert (btc.prefs["timeframe"], xau.prefs["timeframe"]) == ("30m", "1h")
    pos = btc.open("LONG", 50_000.0, T0, "test")
    assert pos["symbol"] == "BTC" and pos["strategy"] == "USD_BTC" and pos["stop_loss"] == 49_000.0
    t = btc.close(pos["id"], 51_000.0, T0, "MANUAL_EXIT")
    assert t["pnl"] == 1000 * 0.1 - 5.0                                  # 0.1 BTC a contract, $2.50 a side
    g = xau.open("SHORT", 3800.0, T0, "test")
    assert xau._pnl(g, 3790.0) == 100.0 and xau.free_cash() == 10_000 - 2000 - 2.5
    assert xau.history == [] and len(btc.history) == 1
    with pytest.raises(ValueError):
        xau.set_prefs(sl_points=600)
    btc.set_prefs(sl_points=5000)                                      # a BTC stop is in dollars of price


def test_bitcoin_trades_round_the_clock_gold_keeps_futures_hours():
    sat = mod.NY.localize(datetime(2026, 12, 12, 12, 0))
    assert mod.market_open(sat, "24x7") and not mod.market_open(sat, mod.XAU.hours)


def test_api_picks_the_market():
    from app.api.v1.usd_index import _market
    assert _market("btc").inst.symbol == "BTC" and _market("XAU").inst.symbol == "XAUUSD"
    assert _market("nq") is mod.nq_usd and _market("eth") is mod.eth_usd and _market("") is mod.nq_usd
    with pytest.raises(Exception):
        _market("dxy")                                                 # DXY was replaced by Nasdaq
    with pytest.raises(Exception):
        _market("sol")


def test_ether_is_one_eth_a_contract_round_the_clock(tmp_path):
    eth = mod.UsdIndex(tmp_path / "eth", mod.ETH)
    eth.load(CFG)
    assert eth.prefs["timeframe"] == "30m" and mod.ETH.hours == "24x7"
    pos = eth.open("SHORT", 1500.0, T0, "test")
    assert pos["symbol"] == "ETH" and pos["strategy"] == "USD_ETH" and pos["stop_loss"] == 1550.0
    assert eth.close(pos["id"], 1480.0, T0, "MANUAL_EXIT")["pnl"] == 20.0 - 5.0


def test_nasdaq_is_one_micro_contract_at_2_dollars_a_point(tmp_path):
    nq = mod.UsdIndex(tmp_path / "nq", mod.NQ)
    nq.load(CFG)
    assert nq.prefs["timeframe"] == "30m" and nq.prefs["sl_points"] == 100.0
    pos = nq.open("LONG", 26_000.0, T0, "test")
    assert pos["symbol"] == "NASDAQ" and pos["strategy"] == "USD_NQ" and pos["stop_loss"] == 25_900.0
    assert nq.free_cash() == 10_000 - 3000 - 2.5
    assert nq.close(pos["id"], 26_050.0, T0, "MANUAL_EXIT")["pnl"] == 50 * 2.0 - 5.0
    assert set(mod.MARKETS) == {"nq", "btc", "eth", "xau"}


def test_invested_amount_is_the_margin_set_aside(tmp_path):
    nq = mod.UsdIndex(tmp_path / "nq", mod.NQ)
    nq.load(CFG)
    nq.prefs["contracts"] = 2
    nq.price = 26_100.0
    nq.open("LONG", 26_000.0, T0, "test")
    snap = nq.snapshot(CFG, now=T0)
    pos = snap["positions"][0]
    assert pos["invested"] == 6000 and pos["entry_value"] == 104_000 and pos["value"] == 104_400
    assert snap["account"]["invested"] == 6000 and snap["account"]["exposure"] == 104_400
    nq.close(pos["id"], 26_100.0, T0, "MANUAL_EXIT")
    t = nq.snapshot(CFG, now=T0)["history"][0]
    assert t["invested"] == 6000 and t["return_pct"] == round(100 * (200 * 2 - 10) / 6000, 2)
    assert nq.snapshot(CFG, now=T0)["account"]["invested"] == 0


def test_nasdaq_chart_fills_the_delayed_minutes_from_the_live_index():
    base = 1_796_929_200                                               # 30m aligned
    fut = [mod.Bar(datetime.fromtimestamp(base - 1800 * k, timezone.utc), 100, 101, 99, 100) for k in (1, 0)]
    fut_time = datetime.fromtimestamp(base + 600 + 20, timezone.utc)   # futures last quote 10:20 into the candle
    ts = [base + 60 * m for m in range(0, 45)]                         # index minutes, one candle past the futures'
    closes = [90.0 + 0.1 * m for m in range(45)]
    proxy = {"meta": {"regularMarketTime": ts[-1] + 30, "regularMarketPrice": 95.0,
                      "currentTradingPeriod": {"regular": {"start": base - 3600, "end": base + 7200}}},
             "timestamp": ts, "indicators": {"quote": [{"open": closes, "high": closes, "low": closes, "close": closes}]}}
    now = datetime.fromtimestamp(ts[-1] + 40, timezone.utc)
    out = mod.live_fill(fut, 100.0, fut_time, proxy, "30m", now)
    assert out["basis"] == round(100.0 - closes[10], 2)                 # premium at the futures' last quote
    assert len(out["bars"]) == 3 and out["price"] == round(95.0 + out["basis"], 2)
    assert out["bars"][-1].close == out["price"] and fut[-1].close == 100   # the cached bars are untouched
    assert mod.live_fill(fut, 100.0, fut_time, proxy, "30m", now + timedelta(minutes=5)) is None      # stale
    closed = {**proxy, "meta": {**proxy["meta"], "currentTradingPeriod": {"regular": {"start": 0, "end": 1}}}}
    assert mod.live_fill(fut, 100.0, fut_time, closed, "30m", now) is None                         # cash market shut


def test_close_from_the_panel_exits_and_stops_new_trades(tmp_path):
    nq = mod.UsdIndex(tmp_path / "nq", mod.NQ)
    nq.load(CFG)
    nq.price = 26_000.0
    nq.open("SHORT", 26_100.0, T0, "test")
    msg = nq.halt()
    assert "1 open trade(s) closed" in msg and not nq.positions and not nq.active
    assert nq.history[-1]["exit_reason"] == "PANEL_CLOSED" and nq.history[-1]["pnl"] == 200 - 5
    ev = {"trend": "UP", "crosses": []}
    nq._join(CFG, ev, T0)
    assert not nq.positions                                            # no new trade while closed
    assert "closed from its panel" in nq._act(CFG, {"side": "LONG"}, T0)
    assert mod.UsdIndex(tmp_path / "nq", mod.NQ).load(CFG) is None     # the stop is saved
    again = mod.UsdIndex(tmp_path / "nq", mod.NQ)
    again.load(CFG)
    assert not again.active and again.snapshot(CFG, now=T0)["active"] is False
    again.resume()
    again.price = 26_000.0
    again._join(CFG, ev, T0)
    assert again.active and again.positions[0]["side"] == "LONG"


def test_trailing_stop_follows_the_best_price_like_the_terminal(tmp_path):
    nq = mod.UsdIndex(tmp_path / "nq", mod.NQ)
    nq.load(CFG)
    assert nq.prefs["trail_start_points"] == nq.prefs["trail_points"] == 100.0
    pos = nq.open("LONG", 26_000.0, T0, "test")
    assert pos["stop_loss"] == 25_900.0
    nq.check_exits(26_060.0, T0)
    assert pos["stop_loss"] == 25_900.0 and not pos["trailing"]        # not 100 pts up yet
    nq.check_exits(26_100.0, T0)
    assert pos["stop_loss"] == 26_000.0 and pos["trailing"]            # break-even as trailing starts
    nq.check_exits(26_250.0, T0)
    assert pos["stop_loss"] == 26_150.0
    nq.check_exits(26_200.0, T0)
    assert pos["stop_loss"] == 26_150.0                                # never loosens
    nq.check_exits(26_140.0, T0)
    t = nq.history[-1]
    assert t["exit_reason"] == "TRAIL_STOP" and t["pnl"] == 140 * 2.0 - 5.0 and nq.sat_out == "LONG"


def test_trailing_stop_on_a_sell_and_switched_off(tmp_path):
    x = mod.UsdIndex(tmp_path / "xau", mod.XAU)
    x.load(CFG)
    x.set_prefs(trail_start_points=10, trail_points=5)
    pos = x.open("SHORT", 3800.0, T0, "test")
    x.check_exits(3785.0, T0)
    assert pos["stop_loss"] == 3790.0 and pos["peak"] == 3785.0
    x.check_exits(3791.0, T0)
    assert x.history[-1]["exit_reason"] == "TRAIL_STOP"
    x.set_prefs(trail_points=0)
    pos = x.open("SHORT", 3800.0, T0, "test")
    x.check_exits(3700.0, T0)
    assert pos["stop_loss"] == 3815.0 and not pos["trailing"]
    with pytest.raises(ValueError):
        x.set_prefs(trail_points=600)


def test_gold_trades_ema_9_against_sma_50():
    from types import SimpleNamespace
    s = SimpleNamespace(USD_IX_FAST=9, USD_IX_SLOW=18)
    assert mod.XAU.lines(s) == (9, 50, "sma") and mod.NQ.lines(s) == (9, 18, "ema")
    closes = [100.0] * 60 + [100.0 + k for k in range(1, 11)]          # flat, then a rise: EMA 9 crosses up through SMA 50
    ev = mod.evaluate(bars(closes), "30m", 9, 50, "sma")
    assert abs(ev["slow"] - sum(closes[-50:]) / 50) < 1e-9
    assert [c["side"] for c in ev["crosses"]] == ["LONG"]
    assert mod.evaluate(bars(closes[:50]), "30m", 9, 50, "sma") is None
    lines = mod.chart_lines(bars(closes), "30m", 9, 50, "sma")             # the chart: no empty SMA start
    assert len(lines["slow"]) == 20 and [c["side"] for c in lines["crosses"]] == ["LONG"]
