"""Finished-trade history: one row per trade, net P&L incl. all charges, survives restarts."""

from app.paper_trading.engine import PaperTradingEngine

NAME = "RELIANCE 23NOV 1370 CE"


def _open(eng):
    ok, msg, pid = eng.execute_signal_entry(
        symbol=NAME, side="BUY", price=20.0, stop_loss=14.0,
        target_1=26.0, target_2=32.0, target_3=38.0,
        lot_size=500, is_option=True, strategy="PDH_BREAKOUT",
    )
    assert ok, msg
    return pid


def test_partial_exits_become_one_history_row_with_net_pnl(tmp_path):
    eng = PaperTradingEngine(1_000_000.0, history_path=tmp_path / "h.jsonl")
    start_balance = eng.current_balance
    pid = _open(eng)                                   # 3 lots
    eng.update_price_tick(NAME, 26.5, 26.5, 26.5)       # T1: 1 lot booked, SL -> entry
    eng.update_price_tick(NAME, 19.0, 19.0, 19.0)       # back below entry: rest stopped at breakeven

    assert len(eng.closed_trades) == 1
    t = eng.closed_trades[0]
    pos = eng.positions[pid]
    assert t["symbol"] == NAME and t["strategy"] == "PDH_BREAKOUT" and t["lots"] == 3
    assert t["quantity"] == 1500 and t["invested"] == round(pos["entry_price"] * 1500, 2)
    assert [e["reason"] for e in t["exits"]] == ["TARGET_1", "STOP_LOSS"]
    assert t["exit_price"] == round((26.0 * 500 + pos["entry_price"] * 1000) / 1500, 2)
    # net P&L includes entry AND exit charges, and matches the cash change exactly
    assert t["net_pnl"] == round(eng.current_balance - start_balance, 2)
    assert t["net_pnl"] > 0 and t["exit_reason"] == "STOP_LOSS"
    assert t["pnl_pct"] == round(t["net_pnl"] / t["invested"] * 100, 2)


def test_history_and_balance_survive_restart(tmp_path):
    path = tmp_path / "h.jsonl"
    eng = PaperTradingEngine(1_000_000.0, history_path=path)
    _open(eng)
    eng.update_price_tick(NAME, 13.0, 13.0, 13.0)       # stop loss: a losing trade
    loss = eng.closed_trades[0]["net_pnl"]
    assert loss < 0

    restarted = PaperTradingEngine(1_000_000.0, history_path=path)
    assert len(restarted.closed_trades) == 1
    assert round(restarted.current_balance, 2) == round(1_000_000.0 + loss, 2)
    s = restarted.history_summary()
    assert s["trades"] == 1 and s["losses"] == 1 and s["net_pnl"] == loss and s["win_rate_pct"] == 0.0


def test_no_history_file_when_no_path():
    eng = PaperTradingEngine(1_000_000.0)
    _open(eng)
    eng.close_all_positions()
    assert len(eng.closed_trades) == 1 and eng.history.path is None


def test_open_positions_carry_forward_across_restart(tmp_path):
    from app.paper_trading.engine import PaperTradingEngine
    hist = tmp_path / "trade_history.jsonl"
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=hist)
    ok, msg, pid = eng.execute_signal_entry(
        symbol="RELIANCE 24NOV 1370 CE", side="BUY", price=20.0, stop_loss=18.0,
        target_1=24.0, target_2=24.0, target_3=24.0, lot_size=500, is_option=True,
        book_full_at_target=True, capital_per_trade=50_000.0, instrument_key="NSE_FO|X",
    )
    assert ok, msg
    eng.set_position_fields(pid, expiry="2026-11-24")
    balance = eng.current_balance

    # "restart": a new engine on the same files picks the position up with the same cash
    eng2 = PaperTradingEngine(initial_capital=1_000_000.0, history_path=hist)
    pos = eng2.positions[pid]
    assert pos["status"] == "OPEN" and pos["quantity"] == 2000 and pos["expiry"] == "2026-11-24"
    assert eng2.current_balance == balance
    # duplicate guard still knows about it
    ok_dup, _, _ = eng2.execute_signal_entry(
        symbol="RELIANCE 24NOV 1370 CE", side="BUY", price=20.0, stop_loss=18.0,
        target_1=24.0, target_2=24.0, target_3=24.0, lot_size=500, is_option=True,
        capital_per_trade=50_000.0,
    )
    assert not ok_dup

    eng2.update_price_tick("RELIANCE 24NOV 1370 CE", 24.5, 24.5, 24.5)   # target next day
    assert pos["status"] == "CLOSED"
    eng3 = PaperTradingEngine(initial_capital=1_000_000.0, history_path=hist)
    assert not eng3.positions and len(eng3.closed_trades) == 1
    assert round(eng3.current_balance, 2) == round(eng2.current_balance, 2)


def test_eod_keeps_carry_forward_and_closes_only_expiring(monkeypatch):
    import asyncio
    from datetime import datetime
    import pytz
    import app.main as m
    from app.core.config import settings

    IST = pytz.timezone("Asia/Kolkata")
    monkeypatch.setattr(settings, "CARRY_FORWARD", True)
    eng = m.paper_engine
    eng.positions.clear(); eng.risk_manager._active_symbols.clear()
    eng.current_balance = 1_000_000.0
    monkeypatch.setattr(eng, "open_path", None)
    monkeypatch.setattr(eng.history, "path", None)
    ids = {}
    for name, exp in (("A 24NOV 100 CE", "2026-11-24"), ("B 17NOV 100 CE", "2026-11-17"), ("C 10NOV 100 CE", "2026-11-10")):
        ok, msg, pid = eng.execute_signal_entry(
            symbol=name, side="BUY", price=10.0, stop_loss=9.0, target_1=12.0, target_2=12.0,
            target_3=12.0, lot_size=100, is_option=True, book_full_at_target=True, capital_per_trade=50_000.0,
        )
        assert ok, msg
        eng.set_position_fields(pid, expiry=exp)
        ids[name[0]] = pid

    class NoQuotes:
        async def get_ltp_by_key(self, _k):
            return None

    asyncio.run(m._manage_option_positions(NoQuotes(), IST.localize(datetime(2026, 11, 17, 10, 0))))
    assert eng.positions[ids["C"]]["status"] == "CLOSED"            # already expired
    assert eng.positions[ids["B"]]["status"] == "OPEN"
    asyncio.run(m._manage_option_positions(NoQuotes(), IST.localize(datetime(2026, 11, 17, 15, 16))))
    assert eng.positions[ids["B"]]["status"] == "CLOSED"            # expires today -> squared off
    assert eng.positions[ids["A"]]["status"] == "OPEN"              # carried forward overnight


def test_positions_api_flags_carried_forward():
    import asyncio
    from datetime import datetime, timedelta, timezone
    from app.api.v1 import paper_trading as api

    eng = api.paper_engine
    eng.positions.clear(); eng.risk_manager._active_symbols.clear()
    eng.current_balance = 1_000_000.0
    for name in ("OLD 24NOV 100 CE", "NEW 24NOV 100 CE"):
        ok, msg, pid = eng.execute_signal_entry(
            symbol=name, side="BUY", price=10.0, stop_loss=9.0, target_1=12.0, target_2=12.0,
            target_3=12.0, lot_size=100, is_option=True, book_full_at_target=True, capital_per_trade=50_000.0,
        )
        assert ok, msg
        eng.set_position_fields(pid, expiry="2026-11-24")
        if name.startswith("OLD"):
            eng.positions[pid]["opened_at"] = datetime.now(timezone.utc) - timedelta(days=2)

    rows = asyncio.run(api.get_paper_positions())
    assert [r.symbol for r in rows] == ["OLD 24NOV 100 CE", "NEW 24NOV 100 CE"]   # carried first
    assert rows[0].carried_forward and rows[0].days_held == 2 and rows[0].expiry == "2026-11-24"
    assert not rows[1].carried_forward and rows[1].days_held == 0
    summary = eng.get_summary()
    assert summary.carried_count == 1 and summary.carried_invested == round(eng.invested_amount(eng.positions[[k for k, p in eng.positions.items() if p["symbol"].startswith("OLD")][0]]), 2)
    eng.positions.clear(); eng.risk_manager._active_symbols.clear()
