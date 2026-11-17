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
