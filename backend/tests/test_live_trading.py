"""Live trading is tested only against a fake Zerodha: no real order is ever sent."""
import asyncio
from datetime import datetime, timedelta

import pytest

from app.brokers.base import IST
from app.brokers.hub import broker_hub
from app.brokers.live import LiveTrader, round_tick
from app.paper_trading.engine import PaperTradingEngine


class FakeOrders:
    """Stands in for Zerodha (Kite) or Upstox: records orders, never sends anything."""

    def __init__(self, name="zerodha", mcx_per_lot=1):
        self.name, self.connected, self.mcx_per_lot = name, True, mcx_per_lot
        self.placed, self.cancelled = [], []
        self.fills = {}                   # order number -> (status, filled)

    async def find(self, pos):
        from app.paper_trading.position_chart import parse_option_symbol
        und, strike, kind = parse_option_symbol(pos["symbol"])
        mcx = pos.get("exchange") == "MCX"
        return {"symbol": f"{und}{pos['expiry']}{int(strike)}{kind}", "exchange": "MCX" if mcx else "NFO",
                "tick": 0.05, "per_lot": self.mcx_per_lot if mcx else None}

    async def place(self, ts, exchange, side, qty, price, intraday=False):
        self.placed.append((ts, exchange, side, qty, price))
        self.products = getattr(self, "products", []) + [intraday]
        return str(len(self.placed))

    async def status(self, oid):
        status, filled = self.fills.get(oid, ("COMPLETE", self.placed[int(oid) - 1][3]))
        return {"status": status, "filled": filled, "avg_price": 10.0, "message": ""}

    async def cancel(self, oid):
        self.cancelled.append(oid)
        self.fills[oid] = ("CANCELLED", self.fills.get(oid, ("", 0))[1])


@pytest.fixture
def setup(monkeypatch):
    broker_hub.store.save_session("zerodha", "AT", datetime.now(IST) + timedelta(hours=2))
    for k in ("live_enabled", "live_max_order_value", "live_manual", "live_auto", "live_broker", "live_brokers"):
        broker_hub.store._apps.get("_settings", {}).pop(k, None)
    eng = PaperTradingEngine(initial_capital=1_000_000, history_path=None)
    eng.open_path = None
    lt = LiveTrader(store=broker_hub.store, log_path=None)
    fake = FakeOrders()
    lt.executor = lambda broker=None: fake

    async def no_sleep(_):
        return None
    lt._sleep = no_sleep
    lt.attach(eng)
    yield eng, lt, fake
    broker_hub.store.clear_session("zerodha")


def buy(eng, sym="HDFCBANK 25NOV 850 CE", price=20.0, lots=2, lot=550, strategy="MANUAL", **extra):
    ok, msg, pid = eng.execute_signal_entry(symbol=sym, side="BUY", price=price, stop_loss=price * 0.8,
                                            target_1=price * 2, target_2=price * 2, target_3=price * 2,
                                            lot_size=lot, is_option=True, strategy=strategy, fixed_lots=lots)
    assert ok, msg
    eng.set_position_fields(pid, expiry="2026-11-25", underlying=sym.split()[0], **extra)
    return pid


async def settle():
    for _ in range(5):
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if not pending:
            return
        await asyncio.gather(*pending)


def run(coro):
    return asyncio.run(coro)


def test_round_tick():
    assert round_tick(20.411, 0.05, up=True) == 20.45 and round_tick(20.411, 0.05, up=False) == 20.4


def test_off_by_default_sends_nothing(setup):
    eng, lt, fake = setup

    async def go():
        buy(eng)
        await settle()
    run(go())
    assert fake.placed == [] and lt.settings()["enabled"] is False


def test_buy_then_exit_mirrors_real_orders(setup):
    eng, lt, fake = setup
    lt.update(enabled=True, max_order_value=50000)

    async def go():
        pid = buy(eng)                                     # 2 x 550 = 1100 qty @ ~20 = ~22k
        await settle()
        pos = eng.positions[pid]
        assert pos["live"]["status"] == "FILLED" and pos["live"]["filled"] == 1100
        ts, ex, side, qty, price = fake.placed[0]
        assert (ts, ex, side, qty) == ("HDFCBANK2026-11-25850CE", "NFO", "BUY", 1100)
        assert price == round_tick(pos["entry_price"] * 1.02, 0.05, up=True)
        eng.update_price_tick(pos["symbol"], 25.0, 25.0, 25.0)
        eng.manual_exit(pid)
        await settle()
    run(go())
    side, qty, price = fake.placed[1][2], fake.placed[1][3], fake.placed[1][4]
    assert side == "SELL" and qty == 1100 and price == round_tick(25.0 * 0.98, 0.05, up=False)
    assert [r["status"] for r in lt.recent() if r["event"] in ("BUY", "SELL")][:2] == ["FILLED", "FILLED"]


def test_over_max_stays_paper_only(setup):
    eng, lt, fake = setup
    lt.update(enabled=True, max_order_value=10000)

    async def go():
        pid = buy(eng)                                     # ~22k > 10k
        await settle()
        assert eng.positions[pid]["live"]["status"] == "BLOCKED"
        eng.manual_exit(pid)
        await settle()
    run(go())
    assert fake.placed == []                               # no buy, and nothing to sell


def test_auto_trades_follow_their_own_switch(setup):
    eng, lt, fake = setup
    lt.update(enabled=True, auto=False)

    async def go():
        buy(eng, strategy="HV_ORB")
        buy(eng, sym="SBIN 25NOV 800 CE")
        await settle()
    run(go())
    assert [p[0] for p in fake.placed] == ["SBIN2026-11-25800CE"]


def test_mcx_orders_are_in_lots(setup):
    eng, lt, fake = setup
    lt.update(enabled=True, max_order_value=100000)

    async def go():
        buy(eng, sym="CRUDEOIL 16DEC 7650 CE", price=300.0, lots=2, lot=100, exchange="MCX")
        await settle()
    run(go())
    assert fake.placed[0][1:4] == ("MCX", "BUY", 2)          # 2 lots, not 200 barrels


def test_unfilled_sell_is_retried(setup):
    eng, lt, fake = setup
    lt.update(enabled=True)

    async def go():
        pid = buy(eng)
        await settle()
        fake.fills["2"] = ("OPEN", 0)                       # first sell doesn't fill -> cancelled, retried
        eng.manual_exit(pid)
        await settle()
    run(go())
    assert [p[2] for p in fake.placed] == ["BUY", "SELL", "SELL"] and fake.cancelled == ["2"]
    assert [r for r in lt.recent() if r["event"] == "SELL"][0]["status"] == "FILLED"


def test_cannot_switch_on_without_zerodha_login(setup):
    eng, lt, fake = setup
    fake.connected = False                               # broker not logged in
    with pytest.raises(ValueError, match="Log in to Zerodha"):
        lt.update(enabled=True)


def test_upstox_mcx_quantity_uses_its_lot_unit(setup):
    eng, lt, _ = setup
    up = FakeOrders(name="upstox", mcx_per_lot=100)      # Upstox CRUDEOIL lot_size 100
    lt.executor = lambda broker=None: up
    lt.update(broker="upstox", enabled=True, max_order_value=100000)

    async def go():
        pid = buy(eng, sym="CRUDEOIL 16DEC 7650 CE", price=300.0, lots=2, lot=100, exchange="MCX")
        await settle()
        assert eng.positions[pid]["live"]["filled"] == 200 and list(eng.positions[pid]["live"]["accounts"]) == ["upstox"]
        eng.manual_exit(pid)
        await settle()
    run(go())
    assert [(p[2], p[3]) for p in up.placed] == [("BUY", 200), ("SELL", 200)]


def test_broker_choice_and_lock_while_live(setup):
    eng, lt, fake = setup
    assert lt.settings()["broker"] == "zerodha"
    lt.update(broker="upstox")
    assert lt.settings()["broker"] == "upstox"
    lt.update(enabled=True)
    with pytest.raises(ValueError, match="Switch Live Trading off before changing the accounts"):
        lt.update(broker="zerodha")
    with pytest.raises(ValueError):
        lt.update(enabled=False, broker="angel")


def test_upstox2_is_a_live_broker_with_its_own_login(setup):
    from app.brokers.upstox_orders import upstox_orders
    eng, lt, fake = setup
    lt.update(broker="upstox2")
    assert lt.settings()["broker"] == "upstox2"
    o = upstox_orders("upstox2")
    assert o.name == "upstox2" and o.connected is False            # 2nd account not logged in yet
    broker_hub.store.save_session("upstox2", "T2", datetime.now(IST) + timedelta(hours=1))
    assert upstox_orders("upstox2").connected is True
    broker_hub.store.clear_session("upstox2")


@pytest.fixture
def two(setup):
    """Two accounts of the same broker (main Upstox + Upstox 2), each a fake that records orders."""
    eng, lt, _ = setup
    fakes = {"upstox": FakeOrders(name="upstox"), "upstox2": FakeOrders(name="upstox2")}
    lt.executor = lambda broker=None: fakes[broker or lt.accounts()[0]]
    lt.update(brokers=["upstox", "upstox2"], max_order_value=50000)
    return eng, lt, fakes


def test_two_accounts_of_one_broker_both_buy_and_sell(two):
    eng, lt, fakes = two
    lt.update(enabled=True)
    assert lt.settings()["brokers"] == ["upstox", "upstox2"]

    async def go():
        pid = buy(eng)
        await settle()
        live = eng.positions[pid]["live"]
        assert live["status"] == "FILLED" and live["filled"] == 2200          # 1100 on each account
        assert {b: l["filled"] for b, l in live["accounts"].items()} == {"upstox": 1100, "upstox2": 1100}
        eng.update_price_tick(eng.positions[pid]["symbol"], 25.0, 25.0, 25.0)
        eng.manual_exit(pid)
        await settle()
    run(go())
    for f in fakes.values():
        assert [(p[2], p[3]) for p in f.placed] == [("BUY", 1100), ("SELL", 1100)]
    sells = [r for r in lt.recent() if r["event"] == "SELL"]
    assert sorted(r["broker"] for r in sells) == ["upstox", "upstox2"] and all(r["status"] == "FILLED" for r in sells)


def test_one_account_failing_does_not_stop_the_other(two):
    eng, lt, fakes = two
    lt.update(enabled=True)
    fakes["upstox2"].connected = False                     # 2nd account's login expired after switching on

    async def go():
        pid = buy(eng)
        await settle()
        live = eng.positions[pid]["live"]
        assert live["accounts"]["upstox"]["status"] == "FILLED" and live["accounts"]["upstox2"]["status"] == "FAILED"
        assert live["status"] == "PARTIAL" and live["filled"] == 1100
        eng.manual_exit(pid)
        await settle()
    run(go())
    assert [p[2] for p in fakes["upstox"].placed] == ["BUY", "SELL"] and fakes["upstox2"].placed == []


def test_partial_exit_sells_from_each_account(two):
    eng, lt, fakes = two
    lt.update(enabled=True)

    async def go():
        pid = buy(eng)
        await settle()
        assert eng.manual_exit(pid, "HALF")[0]               # 2 lots -> sell 1 lot (550) on each account
        await settle()
    run(go())
    for f in fakes.values():
        assert [(p[2], p[3]) for p in f.placed] == [("BUY", 1100), ("SELL", 550)]


def test_switching_on_needs_every_account_logged_in(two):
    eng, lt, fakes = two
    fakes["upstox2"].connected = False
    with pytest.raises(ValueError, match="Log in to Upstox"):
        lt.update(enabled=True)
    assert lt.settings()["enabled"] is False


def test_accounts_validation_and_old_single_setting():
    lt = LiveTrader(store=broker_hub.store, log_path=None)
    broker_hub.store.set_setting("live_broker", "upstox2")            # saved before multi-account
    assert lt.accounts() == ["upstox2"]
    with pytest.raises(ValueError):
        lt.update(brokers=[])
    with pytest.raises(ValueError):
        lt.update(brokers=["upstox", "fyers"])
    assert lt.update(brokers=["zerodha", "zerodha2", "zerodha"])["brokers"] == ["zerodha", "zerodha2"]


def test_legacy_single_account_position_still_sells(setup):
    eng, lt, fake = setup

    async def go():
        pid = buy(eng)
        pos = eng.positions[pid]
        pos["live"] = {"status": "FILLED", "filled": 1100, "orders": ["9"], "broker": "zerodha", "intraday": True,
                       "tradingsymbol": "HDFCX", "exchange": "NFO", "tick": 0.05, "per_lot": None}
        eng.manual_exit(pid)
        await settle()
    run(go())
    assert [(p[0], p[2], p[3]) for p in fake.placed] == [("HDFCX", "SELL", 1100)]
