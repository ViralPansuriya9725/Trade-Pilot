"""Own stop loss / target on one open trade of a strategy account (MCX Chandelier, MCX Range Break, NIFTY Break)."""

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import paper_trading as api
from app.main import app

ACCOUNTS = [("mcx-chandelier", "mcx_ce_engine"), ("mcx-range", "mcx_rb_engine"), ("nifty-break", "nifty_bk_engine")]


@pytest.fixture(params=ACCOUNTS, ids=[a for a, _ in ACCOUNTS])
def trade(request, monkeypatch):
    path, name = request.param
    e = getattr(api, name)
    for attr, val in (("positions", {}), ("closed_trades", []), ("audit_log", []), ("live_hook", None)):
        if hasattr(e, attr):
            monkeypatch.setattr(e, attr, val)
    monkeypatch.setattr(e, "initial_capital", 1_000_000.0)
    monkeypatch.setattr(e, "current_balance", 1_000_000.0)
    e.positions["p1"] = {
        "id": "p1", "symbol": "X CE", "underlying": "X", "expiry": "2026-12-29", "side": "LONG", "status": "OPEN",
        "is_option": True, "quantity": 10, "initial_quantity": 10, "lot_size": 10, "entry_price": 100.0,
        "current_price": 110.0, "stop_loss": 80.0, "target_1": e.NO_TARGET, "target_2": e.NO_TARGET,
        "target_3": e.NO_TARGET, "book_full_at_target": True, "unrealized_pnl": 100.0, "opened_at": None}
    # no `with`: the app's background loops must not start
    return e, f"/api/v1/paper/{path}", TestClient(app)


def row(client, path):
    return client.get(path).json()["positions"][0]


def test_set_both_then_remove_the_target(trade):
    e, path, client = trade
    assert (row(client, path)["target"], row(client, path)["own_levels"]) == (None, False)
    r = client.post(f"{path}/positions/p1/levels", json={"target": 130, "stop_loss": 104.5})
    assert r.status_code == 200
    got = row(client, path)
    assert (got["stop_loss"], got["target"], got["own_levels"]) == (104.5, 130, True)
    assert client.post(f"{path}/positions/p1/levels", json={"no_target": True}).status_code == 200
    got = row(client, path)
    assert (got["stop_loss"], got["target"]) == (104.5, None)


def test_levels_already_passed_or_unknown_trade_are_refused(trade):
    e, path, client = trade
    for body in ({"target": 105}, {"stop_loss": 111}, {}):
        assert client.post(f"{path}/positions/p1/levels", json=body).status_code == 400
    assert client.post(f"{path}/positions/nope/levels", json={"target": 200}).status_code == 400
    assert (e.positions["p1"]["stop_loss"], e.positions["p1"]["target_1"]) == (80.0, e.NO_TARGET)


@pytest.mark.parametrize("price,reason", [(131.0, "TARGET"), (104.0, "STOP_LOSS")])
def test_the_new_levels_close_the_trade(trade, price, reason, monkeypatch):
    e, path, client = trade
    client.post(f"{path}/positions/p1/levels", json={"target": 130, "stop_loss": 104.5})
    closed = []
    monkeypatch.setattr(e, "_close_position", lambda pid, p, exit_reason: closed.append((pid, p, exit_reason)))
    e.update_price_tick("X CE", price, price, price)
    assert closed == [("p1", 130 if reason == "TARGET" else 104.5, reason)]
