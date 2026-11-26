"""Daily loss stop: net P&L of auto trades opened today (IST); carried-in trades never count."""

from app.paper_trading.engine import PaperTradingEngine


def _trade(pnl, opened, closed, strategy="HV_ORB"):
    return {"strategy": strategy, "net_pnl": pnl, "opened_at": opened, "closed_at": closed}


def _engine(trades, capital=1_000_000.0):
    e = PaperTradingEngine(initial_capital=capital)
    e.closed_trades = list(trades)
    e.current_balance = capital + sum(t["net_pnl"] for t in trades)
    return e


DAY = "2026-11-26"


def test_carried_trades_do_not_count():
    e = _engine([_trade(-38_000, "2026-11-25T09:00:00+00:00", "2026-11-26T04:13:00+00:00")])
    assert e.today_auto_pnl(DAY) == 0.0


def test_wins_net_against_losses_and_manual_left_out():
    e = _engine([
        _trade(-20_000, "2026-11-26T04:00:00+00:00", "2026-11-26T05:00:00+00:00"),
        _trade(+8_000, "2026-11-26T05:00:00+00:00", "2026-11-26T06:00:00+00:00"),
        _trade(-50_000, "2026-11-26T05:00:00+00:00", "2026-11-26T06:00:00+00:00", strategy="MANUAL"),
    ])
    assert e.today_auto_pnl(DAY) == -12_000


def test_ist_day_boundary():
    # opened 00:30 IST on the 26th (= 19:00 UTC on the 25th) belongs to the 26th
    e = _engine([_trade(-5_000, "2026-11-25T19:00:00+00:00", "2026-11-26T04:00:00+00:00")])
    assert e.today_auto_pnl(DAY) == -5_000


def test_stop_trips_at_three_percent_of_day_start_equity(monkeypatch):
    e = _engine([_trade(-29_000, "2026-11-26T04:00:00+00:00", "2026-11-26T05:00:00+00:00")])
    e.risk_manager.max_daily_loss_pct = 3.0
    monkeypatch.setattr(e, "today_auto_pnl", lambda today_iso=None: -29_000.0)
    e.risk_manager.today_pnl = e.today_auto_pnl
    assert e.risk_manager.is_trading_allowed            # 29k < 30k (3% of the 10L day start)
    monkeypatch.setattr(e, "today_auto_pnl", lambda today_iso=None: -30_500.0)
    e.risk_manager.today_pnl = e.today_auto_pnl
    assert not e.risk_manager.is_trading_allowed
    ok, why = e.risk_manager.validate_new_order("X", 0, 1_000_000, 100)
    assert not ok and "circuit" in why.lower()


def test_zero_percent_means_no_daily_stop(monkeypatch):
    e = _engine([])
    e.risk_manager.max_daily_loss_pct = 0.0
    e.risk_manager.today_pnl = lambda: -500_000.0
    assert e.risk_manager.is_trading_allowed
