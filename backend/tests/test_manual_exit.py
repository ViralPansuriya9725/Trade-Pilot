"""Manual exits: one position (full / half) and groups."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.api.v1.paper_trading import paper_engine
from app.main import app
from app.paper_trading.engine import PaperTradingEngine


def _engine():
    e = PaperTradingEngine(initial_capital=1_000_000)
    e.open_path = None
    return e


def _open(e, symbol, price=100.0, lots=4, lot_size=50):
    ok, msg, pid = e.execute_signal_entry(
        symbol=symbol, side="BUY", price=price, stop_loss=price * 0.9,
        target_1=price * 1.2, target_2=price * 1.3, target_3=price * 1.4,
        strategy="TEST", is_option=True, lot_size=lot_size, capital_per_trade=price * 1.01 * lot_size * lots,
    )
    assert ok, msg
    return pid


def _tick(e, symbol, price):
    e.update_price_tick(symbol, price, price, price)


def test_exit_full_and_half():
    e = _engine()
    pid = _open(e, "AAA")
    qty = e.positions[pid]["quantity"]
    ok, msg = e.manual_exit(pid, "half")
    assert ok, msg
    assert e.positions[pid]["quantity"] == qty // 2
    assert e.positions[pid]["status"] == "OPEN"
    ok, _ = e.manual_exit(pid, "all")
    assert ok and e.positions[pid]["status"] == "CLOSED"
    assert e.closed_trades[-1]["exit_reason"] == "MANUAL_EXIT"
    ok, _ = e.manual_exit(pid, "all")
    assert not ok


def test_half_refused_for_single_lot():
    e = _engine()
    pid = _open(e, "BBB", lots=1)
    ok, msg = e.manual_exit(pid, "half")
    assert not ok and "1 lot" in msg
    assert e.positions[pid]["status"] == "OPEN"


def test_group_exits():
    e = _engine()
    win = _open(e, "WIN")
    lose = _open(e, "LOSE")
    old = _open(e, "OLD")
    e.positions[win].update(current_price=110.0, unrealized_pnl=500.0)
    e.positions[lose].update(current_price=95.0, unrealized_pnl=-250.0)
    e.positions[old]["opened_at"] = datetime.now(timezone.utc) - timedelta(days=3)
    assert e.manual_exit_group("profit") == 1 and e.positions[win]["status"] == "CLOSED"
    assert e.manual_exit_group("carried") == 1 and e.positions[old]["status"] == "CLOSED"
    assert e.manual_exit_group("loss") == 1 and e.positions[lose]["status"] == "CLOSED"
    assert e.manual_exit_group("all") == 0


def test_exit_endpoints():
    client = TestClient(app)
    pid = _open(paper_engine, "APIX")
    r = client.post(f"/api/v1/paper/positions/{pid}/exit?portion=half")
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/paper/positions/{pid}/exit?portion=all")
    assert r.status_code == 200
    r = client.post(f"/api/v1/paper/positions/{pid}/exit?portion=all")
    assert r.status_code == 400
    assert client.post("/api/v1/paper/exit-group?which=nope").status_code == 400
    assert client.post("/api/v1/paper/exit-group?which=today").status_code == 200


def test_set_target_and_stop_then_exit_at_them():
    e = _engine()
    pid = _open(e, "TGT")
    _tick(e, "TGT", 105.0)
    ok, msg = e.set_exit_levels(pid, target=150.0, stop_loss=101.0)
    assert ok, msg
    pos = e.positions[pid]
    assert pos["target_1"] == 150.0 and pos["stop_loss"] == 101.0 and pos["manual_levels"]
    # old 20% target (~121) no longer exits
    _tick(e, "TGT", 125.0)
    assert pos["status"] == "OPEN"
    _tick(e, "TGT", 151.0)
    assert pos["status"] == "CLOSED" and e.closed_trades[-1]["exit_reason"] == "TARGET"


def test_rejects_levels_on_wrong_side_and_no_target():
    e = _engine()
    pid = _open(e, "BAD")
    _tick(e, "BAD", 110.0)
    ok, msg = e.set_exit_levels(pid, target=105.0)
    assert not ok and "already reached" in msg
    ok, msg = e.set_exit_levels(pid, stop_loss=112.0)
    assert not ok and "already hit" in msg
    ok, _ = e.set_exit_levels(pid, no_target=True, stop_loss=100.0)
    assert ok
    _tick(e, "BAD", 500.0)
    assert e.positions[pid]["status"] == "OPEN"
    _tick(e, "BAD", 99.0)
    assert e.positions[pid]["status"] == "CLOSED"


def test_levels_endpoint():
    client = TestClient(app)
    pid = _open(paper_engine, "APIL")
    r = client.post(f"/api/v1/paper/positions/{pid}/levels", json={"target": 300.0, "stop_loss": 50.0})
    assert r.status_code == 200, r.text
    pos = [p for p in client.get("/api/v1/paper/positions").json() if p["id"] == pid][0]
    assert pos["target_1"] == 300.0 and pos["manual_levels"] and pos["has_target"]
    r = client.post(f"/api/v1/paper/positions/{pid}/levels", json={"no_target": True})
    pos = [p for p in client.get("/api/v1/paper/positions").json() if p["id"] == pid][0]
    assert pos["has_target"] is False
    paper_engine.manual_exit(pid, "all")
