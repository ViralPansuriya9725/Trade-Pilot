"""A panel's Close / Resume switch (High Volume BTST uses it)."""

from app.paper_trading.engine import PaperTradingEngine
from app.paper_trading.panel_switch import PanelSwitch


def _open(eng, strategy):
    ok, msg, pid = eng.execute_signal_entry(symbol=f"X {strategy} CE", side="BUY", price=100.0, stop_loss=80.0,
                                            target_1=eng.NO_TARGET, target_2=eng.NO_TARGET, target_3=eng.NO_TARGET,
                                            lot_size=50, is_option=True, strategy=strategy, fixed_lots=1)
    assert ok, msg
    return pid


def test_close_exits_only_the_panels_trades_and_is_kept(tmp_path):
    eng = PaperTradingEngine(initial_capital=1_000_000.0, history_path=tmp_path / "h.jsonl")
    exits = []
    eng.on_exit = lambda pos, qty, reason: exits.append((pos["strategy"], reason))      # what Live Trading hooks into
    _open(eng, "HV_ORB"), _open(eng, "OTHER")
    sw = PanelSwitch(tmp_path / "panel.json", "High Volume BTST")
    msg = sw.halt(eng, lambda p: p.get("strategy") == "HV_ORB")
    assert "1 open trade(s) closed" in msg and not sw.active and exits == [("HV_ORB", "PANEL_CLOSED")]
    assert [p["strategy"] for p in eng.positions.values() if p["status"] == "OPEN"] == ["OTHER"]
    assert PanelSwitch(tmp_path / "panel.json", "x").active is False
    sw.resume()
    assert PanelSwitch(tmp_path / "panel.json", "x").active is True
    assert PanelSwitch(None, "x").active is True


def test_main_skips_new_high_volume_buys_while_closed():
    src = open("app/main.py").read()
    assert "if settings.HV_ORB_ENABLED and hv_panel.active:" in src
