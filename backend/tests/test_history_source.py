import asyncio
from datetime import datetime, timezone

from app.api.v1 import paper_trading as pt


def trade(sym, strategy, pnl):
    now = datetime.now(timezone.utc).isoformat()
    return {"id": sym, "symbol": sym, "strategy": strategy, "net_pnl": pnl, "invested": 1000.0, "charges": 10.0,
            "opened_at": now, "closed_at": now}


def test_history_splits_manual_and_auto(monkeypatch):
    trades = [trade("A CE", "PDH_BREAKOUT", 500.0), trade("B PE", "MANUAL", -200.0), trade("C CE", "MANUAL", 300.0)]
    monkeypatch.setattr(pt.paper_engine, "closed_trades", trades)
    def pos(strategy, upnl):
        return {"status": "OPEN", "strategy": strategy, "unrealized_pnl": upnl, "symbol": "X CE", "side": "LONG",
                "entry_price": 10.0, "current_price": 10.0, "quantity": 100, "lot_size": 100, "is_option": True,
                "opened_at": datetime.now(timezone.utc)}
    monkeypatch.setattr(pt.paper_engine, "positions", {"p1": pos("MANUAL", 50.0), "p2": pos("HV_ORB", -20.0)})
    out = asyncio.run(pt.get_trade_history(days=0, source="manual"))
    assert [t["symbol"] for t in out["trades"]] and all(t["strategy"] == "MANUAL" for t in out["trades"])
    assert out["summary"]["trades"] == 2 and out["summary"]["net_pnl"] == 100.0
    m, a = out["by_source"]["manual"], out["by_source"]["auto"]
    assert (m["trades"], m["net_pnl"], m["open_count"], m["open_pnl"]) == (2, 100.0, 1, 50.0)
    assert (a["trades"], a["net_pnl"], a["open_count"], a["open_pnl"]) == (1, 500.0, 1, -20.0)
    assert asyncio.run(pt.get_trade_history(days=0, source="auto"))["summary"]["trades"] == 1
    assert asyncio.run(pt.get_trade_history(days=0))["summary"]["trades"] == 3


def test_manual_trades_have_their_own_account(monkeypatch):
    today = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(pt.manual_engine, "closed_trades", [trade("B PE", "MANUAL", -200.0), trade("C CE", "MANUAL", 300.0)])
    monkeypatch.setattr(pt.paper_engine, "closed_trades", [trade("A CE", "PDH_BREAKOUT", 500.0)])

    def pos(strategy, entry, now, qty):
        return {"id": strategy, "status": "OPEN", "strategy": strategy, "symbol": "X CE", "side": "LONG",
                "entry_price": entry, "current_price": now, "quantity": qty, "lot_size": qty, "is_option": True,
                "unrealized_pnl": (now - entry) * qty, "realized_pnl": 0.0, "total_charges": 0.0, "stop_loss": 1.0,
                "target_1": 99.0, "target_2": 99.0, "target_3": 99.0, "opened_at": today}
    monkeypatch.setattr(pt.manual_engine, "positions", {"m": pos("MANUAL", 10.0, 12.0, 100)})
    monkeypatch.setattr(pt.paper_engine, "positions", {"a": pos("HV_ORB", 20.0, 15.0, 100)})
    out = asyncio.run(pt.manual_overview())
    assert out["booked_total"] == 100.0 and out["open_count"] == 1 and out["open_pnl"] == 200.0
    assert out["invested_now"] == 1000.0 and out["worth_now"] == 1200.0 and out["total_pnl"] == 300.0
    assert out["today"]["today_booked"] == 100.0 and out["today"]["today_open_mtm"] == 200.0
    assert out["summary"]["trades"] == 2
    # each panel reads only its own account
    assert [p.strategy for p in asyncio.run(pt.get_paper_positions(account="manual"))] == ["MANUAL"]
    assert [p.strategy for p in asyncio.run(pt.get_paper_positions())] == ["HV_ORB"]
    assert asyncio.run(pt.get_trade_history(days=0, account="manual"))["summary"]["trades"] == 2
    assert asyncio.run(pt.get_trade_history(days=0))["summary"]["trades"] == 1
