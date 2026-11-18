"""Trade size from the dashboard: fixed amount or fixed lots."""

import asyncio

from fastapi.testclient import TestClient

import app.main as m
from app.core.config import settings
from app.main import app
from app.paper_trading.engine import PaperTradingEngine
from app.paper_trading.sizing import SizingStore, sizing


def test_fixed_lots_ignores_amount():
    e = PaperTradingEngine(initial_capital=1_000_000)
    e.open_path = None
    ok, msg, pid = e.execute_signal_entry("X 100 CE", "BUY", 20.0, 0.0, 28, 28, 28, lot_size=500,
                                          is_option=True, book_full_at_target=True, fixed_lots=3)
    assert ok, msg
    assert e.positions[pid]["quantity"] == 1500


def test_fixed_lots_still_needs_free_cash():
    e = PaperTradingEngine(initial_capital=10_000)
    e.open_path = None
    ok, msg, _ = e.execute_signal_entry("X 100 CE", "BUY", 20.0, 0.0, 28, 28, 28, lot_size=500,
                                        is_option=True, fixed_lots=2)
    assert not ok and "free cash" in msg


def test_store_validates_and_persists(tmp_path):
    p = tmp_path / "s.json"
    s = SizingStore(p)
    s.update("LOTS", lots=4)
    assert SizingStore(p).as_dict()["mode"] == "LOTS" and SizingStore(p).lots == 4
    s.update("AMOUNT", amount=25000)
    assert SizingStore(p).amount == 25000.0
    for bad in ({"mode": "X"}, {"amount": 10}, {"lots": 0}, {"lots": 500}):
        try:
            s.update(**bad)
            assert False, bad
        except ValueError:
            pass


def test_api_and_entry_use_saved_size(monkeypatch):
    from tests.test_options_only import _provider
    client = TestClient(app)
    r = client.post("/api/v1/paper/sizing", json={"mode": "LOTS", "lots": 2})
    assert r.status_code == 200 and "2 lot" in r.json()["message"]
    assert client.get("/api/v1/paper/account").json()["sizing_mode"] == "LOTS"
    assert client.post("/api/v1/paper/sizing", json={"lots": 0}).status_code == 400

    monkeypatch.setattr(m, "entry_window_open", lambda _now: True)
    monkeypatch.setattr(settings, "OPTION_STRIKES", "ATM")
    monkeypatch.setattr(settings, "OPTION_STRIKES_CE", None)
    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    assert asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {})) == 1
    pos = [p for p in m.paper_engine.positions.values() if p["status"] == "OPEN"][0]
    assert pos["quantity"] == 2 * 500                       # 2 lots of 500

    sizing.update("AMOUNT", amount=25000)
    m.paper_engine.positions.clear()
    m.paper_engine.risk_manager._active_symbols.clear()
    assert asyncio.run(m._enter_options(_provider(), "RELIANCE", "CE", "PDH_BREAKOUT", {})) == 1
    pos = [p for p in m.paper_engine.positions.values() if p["status"] == "OPEN"][0]
    assert pos["quantity"] == 1000                          # Rs25k / (20 x 500) -> 2 lots
