"""High Volume BTST: book half at the target, trail the rest, carry only runners for one session."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import app.main as m
from app.brokers.base import IST
from app.core.config import settings
from app.paper_trading import runner
from app.paper_trading.engine import PaperTradingEngine

SYM = "ABC 29DEC 100 CE"
NOW = datetime.now(IST)
TODAY = NOW.date()


def at(h, mi, day=None):
    d = day or TODAY
    return IST.localize(datetime(d.year, d.month, d.day, h, mi))


def engine(path=None):
    e = PaperTradingEngine(initial_capital=1_000_000, history_path=path)
    if path is None:
        e.open_path = None
    return e


def buy(e, lots=2, lot=100, price=100.0, expiry_days=20, strategy="HV_ORB", plan=True, **extra):
    ok, msg, pid = e.execute_signal_entry(symbol=SYM, side="BUY", price=price, stop_loss=price * .8, target_1=price * 1.4,
                                          target_2=price * 1.4, target_3=price * 1.4, lot_size=lot, is_option=True,
                                          strategy=strategy, instrument_key="K", fixed_lots=lots, book_full_at_target=True)
    assert ok, msg
    exp = (TODAY + timedelta(days=expiry_days)).isoformat()
    if plan:
        extra = dict(runner.entry_fields(lots * lot, lot, exp, TODAY.isoformat(), settings), **extra)
    e.set_position_fields(pid, expiry=exp, underlying="ABC", **extra)
    return e.positions[pid]


def tick(e, px):
    e.update_price_tick(SYM, px, px, px)


class Provider:
    def __init__(self, px=150.0, status="OPEN"):
        self.px, self.status = px, status

    async def get_ltp_by_key(self, key):
        return self.px

    async def get_market_status(self):
        return SimpleNamespace(status=self.status)


def manage(e, now, px=150.0, status="OPEN"):
    m._nse_session["day"] = None
    asyncio.run(m._manage_option_positions(Provider(px, status), now, e))


def weekday():
    d = TODAY
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def opened_days_ago(p, n):
    p["opened_at"] = datetime.now(timezone.utc) - timedelta(days=n)


def test_books_half_and_moves_stop():
    e = engine(); p = buy(e, lots=4)
    tick(e, 139); assert p["quantity"] == 400
    tick(e, 141)
    assert p["quantity"] == 200 and p["runner_active"] and p["status"] == "OPEN"
    assert p["stop_loss"] == pytest.approx(p["entry_price"] * 1.2, abs=.01) and p["target_1"] == e.NO_TARGET
    assert p["partial_exits"][0]["quantity"] == 200 and p["partial_exits"][0]["price"] == pytest.approx(140)


def test_trail_ladder_only_moves_up():
    e = engine(); p = buy(e); floor = None
    tick(e, 140); floor = p["stop_loss"]
    for px, want in ((160, floor), (180, 135), (200, 150), (190, 150), (250, 187.5)):
        tick(e, px); assert p["stop_loss"] == pytest.approx(want, abs=.01), px
    tick(e, 187)
    assert p["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "TRAIL_STOP"


def test_stop_before_target_sells_everything():
    e = engine(); p = buy(e); tick(e, 79)
    assert p["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "STOP_LOSS"


def test_three_lots_book_one_and_one_lot_sells_all():
    e = engine(); p = buy(e, lots=3); tick(e, 141); assert p["quantity"] == 200
    e = engine(); p = buy(e, lots=1); assert "runner" not in p
    tick(e, 141); assert p["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "TARGET"


def test_reduced_to_one_lot_by_hand_sells_all_at_target():
    e = engine(); p = buy(e); e.manual_exit(p["id"], "HALF"); tick(e, 141)
    assert p["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "TARGET"


def test_own_target_replaces_plan():
    e = engine(); p = buy(e); e.set_exit_levels(p["id"], target=130); tick(e, 131)
    assert p["status"] == "CLOSED"


def test_other_strategies_and_off_switch(monkeypatch):
    e = engine(); p = buy(e, plan=False, strategy="PDH_BREAKOUT"); tick(e, 141); assert p["status"] == "CLOSED"
    monkeypatch.setattr(settings, "HV_RUNNER_ENABLED", False)
    e = engine(); p = buy(e); tick(e, 141); assert p["status"] == "CLOSED"


def test_square_off_keeps_only_runners():
    e = engine(); p = buy(e); tick(e, 150); manage(e, at(15, 16)); assert p["status"] == "OPEN"
    e = engine(); p = buy(e); manage(e, at(15, 16), px=130); assert p["status"] == "CLOSED"       # target not hit
    e = engine(); p = buy(e, plan=False, strategy="PDH_BREAKOUT"); manage(e, at(15, 16), px=130); assert p["status"] == "CLOSED"


@pytest.mark.parametrize("days,kept", [(1, False), (2, False), (3, True)])
def test_no_carry_near_expiry(days, kept):
    e = engine(); p = buy(e, expiry_days=days); tick(e, 150); manage(e, at(15, 16))
    assert (p["status"] == "OPEN") is kept


def test_carry_switch_off_squares_off(monkeypatch):
    e = engine(); p = buy(e); tick(e, 150)
    monkeypatch.setattr(settings, "HV_CARRY_RUNNERS", False)
    manage(e, at(15, 16)); assert p["status"] == "CLOSED"


def test_next_session_holds_then_closes_at_1515():
    d = weekday(); e = engine(); p = buy(e); tick(e, 150); opened_days_ago(p, (TODAY - d).days + 1 if d == TODAY else 1)
    manage(e, at(9, 0, d)); assert p["status"] == "OPEN" and not p.get("runner_exit_day")
    manage(e, at(9, 16, d)); assert p["status"] == "OPEN" and p["runner_exit_day"] == d.isoformat()
    manage(e, at(14, 0, d)); assert p["status"] == "OPEN"
    manage(e, at(15, 15, d)); assert p["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "EOD_CLOSE"


def test_holiday_does_not_count():
    d = weekday(); e = engine(); p = buy(e); tick(e, 150); opened_days_ago(p, 1)
    for h, mi in ((10, 0), (15, 16)):
        manage(e, at(h, mi, d), status="CLOSED"); assert p["status"] == "OPEN" and not p.get("runner_exit_day")


def test_overdue_runner_closes_at_next_open():
    d = weekday(); e = engine(); p = buy(e); tick(e, 150); opened_days_ago(p, 3)
    p["runner_exit_day"] = (d - timedelta(days=1)).isoformat()
    manage(e, at(9, 16, d)); assert p["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "NOT_CARRIED"


def test_overnight_gap_fills_at_market_not_stop():
    e = engine(); p = buy(e); tick(e, 141); opened_days_ago(p, 1); tick(e, 70)
    assert e.closed_trades[-1]["exits"][-1]["price"] == 70


def test_restart_keeps_the_booked_half_in_the_record(tmp_path):
    path = tmp_path / "h.jsonl"; e = engine(path); p = buy(e); tick(e, 141)
    e2 = engine(path); q = e2.positions[p["id"]]
    assert q["runner_active"] and q["quantity"] == 100
    tick(e2, 200); tick(e2, 149)
    t = e2.closed_trades[-1]
    assert [x["quantity"] for x in t["exits"]] == [100, 100] and t["quantity"] == 200
    assert t["net_pnl"] == pytest.approx(e2.current_balance - 1_000_000, abs=.05)


def test_half_booked_yesterday_not_counted_again_today():
    e = engine(); p = buy(e); tick(e, 141)
    y = (TODAY - timedelta(days=1)).isoformat()
    p["realized_by_day"] = {y: p["realized_by_day"][TODAY.isoformat()]}
    tick(e, 200); tick(e, 149)
    t = e.closed_trades[-1]
    assert e.today_pnl()["today_booked"] == pytest.approx(t["net_pnl"] - t["booked_by_day"][y], abs=.02)


def test_live_orders_use_overnight_product_only_for_possible_runners(setup):
    from tests.test_live_trading import buy as live_buy, run, settle
    eng, lt, fake = setup
    lt.update(enabled=True, max_order_value=50000)

    async def go():
        a = live_buy(eng, strategy="HV_ORB", carry_ok=True, runner={"book_pct": 50, "sl_pct": 20, "trail_pct": 25})
        await settle()
        eng.update_price_tick(eng.positions[a]["symbol"], 41, 41, 41)        # half booked
        await settle()
        eng.manual_exit(a); await settle()
        b = live_buy(eng, sym="XYZ 25NOV 850 CE", strategy="PDH_BREAKOUT"); await settle()
        eng.manual_exit(b); await settle()
    run(go())
    assert fake.products == [False, False, False, True, True]
    assert [(p[2], p[3]) for p in fake.placed[:3]] == [("BUY", 1100), ("SELL", 550), ("SELL", 550)]


def test_settings_validate_save_and_reload(tmp_path):
    from app.paper_trading.runner_settings import RunnerSettings
    path = tmp_path / "hv.json"; s = RunnerSettings(path)
    for bad in ({"runner_sl_pct": 40}, {"book_pct": 95}, {"trail_pct": 0}, {"min_days": 0}):
        with pytest.raises(ValueError):
            s.update(bad)
    s.update({"trail_pct": 30, "carry": False})
    assert settings.HV_RUNNER_TRAIL_PCT == 30 and json.loads(path.read_text())["carry"] is False
    settings.HV_RUNNER_TRAIL_PCT = 25
    RunnerSettings(path); assert settings.HV_RUNNER_TRAIL_PCT == 30


def test_panel_endpoint_shows_stages(monkeypatch):
    import app.api.v1.paper_trading as api
    e = engine(); monkeypatch.setattr(api, "paper_engine", e)
    p = buy(e)
    out = asyncio.run(api.get_hv_btst()); assert out["positions"][0]["stage"] == "FULL" and out["positions"][0]["book_lots"] == 1
    tick(e, 150); r = asyncio.run(api.get_hv_btst())["positions"][0]
    assert r["stage"] == "RUNNER" and r["carry_tonight"] and r["target"] is None and r["booked"] > 0
    opened_days_ago(p, 1); assert asyncio.run(api.get_hv_btst())["positions"][0]["stage"] == "CARRIED"


from tests.test_live_trading import setup  # noqa: E402,F401  (fixture)
