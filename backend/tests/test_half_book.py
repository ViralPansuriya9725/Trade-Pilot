"""Paper Trading Terminal: at +10% book half the lots, the rest at break-even (the entry price)."""
from app.paper_trading.engine import PaperTradingEngine

SYM = "ABC 29DEC 100 CE"


def engine():
    e = PaperTradingEngine(initial_capital=1_000_000, history_path=None)
    e.open_path, e.half_book = None, True
    return e


def buy(e, lots, lot=100, price=100.0):
    ok, msg, pid = e.execute_signal_entry(symbol=SYM, side="BUY", price=price, stop_loss=price * .8, target_1=price * 1.5,
                                          target_2=price * 1.6, target_3=price * 1.7, lot_size=lot, is_option=True,
                                          strategy="PDH_BREAKOUT", fixed_lots=lots, book_full_at_target=True)
    assert ok, msg
    return pid


def tick(e, price):
    e.update_price_tick(SYM, price, price, price)


def test_half_booked_at_ten_percent_then_rest_sold_at_cost():
    e = engine()
    pid = buy(e, 4)
    entry = e.positions[pid]["entry_price"]
    tick(e, entry * 1.09)
    assert e.positions[pid]["quantity"] == 400                              # not yet
    tick(e, entry * 1.11)
    p = e.positions[pid]
    assert p["quantity"] == 200 and p["half_booked"] and p["stop_loss"] == entry
    assert p["partial_exits"][0]["price"] == round(entry * 1.10, 2) and p["partial_exits"][0]["exit_reason"] == "HALF_BOOKED"
    tick(e, entry * 1.15)
    assert p["quantity"] == 200                                             # only once
    tick(e, entry - 0.5)                                                    # back to cost: the rest goes at the entry price
    assert p["status"] != "OPEN" and e.closed_trades[-1]["exit_reason"] == "STOP_LOSS"


def test_odd_lots_book_the_smaller_half_and_one_lot_only_moves_the_stop():
    e = engine()
    three = buy(e, 3)
    tick(e, e.positions[three]["entry_price"] * 1.2)
    assert e.positions[three]["quantity"] == 200                            # 1 of 3 lots booked
    f = engine()
    one = buy(f, 1)
    entry = f.positions[one]["entry_price"]
    tick(f, entry * 1.2)
    p = f.positions[one]
    assert p["status"] == "OPEN" and p["quantity"] == 100 and p["half_booked"] and p["stop_loss"] == entry


def test_main_and_nifty_cross_accounts_only_and_switch_off():
    from app.api.v1 import paper_trading as api
    from app.core.config import settings
    assert api.paper_engine.half_book and api.nifty_xo_engine.half_book and not api.mcx_xo_engine.half_book
    e = engine()
    e.half_book = False
    pid = buy(e, 4)
    tick(e, e.positions[pid]["entry_price"] * 1.2)
    assert e.positions[pid]["quantity"] == 400
    old = settings.HALF_BOOK_ENABLED
    try:
        settings.HALF_BOOK_ENABLED = False
        g = engine()
        gid = buy(g, 4)
        tick(g, g.positions[gid]["entry_price"] * 1.2)
        assert g.positions[gid]["quantity"] == 400
    finally:
        settings.HALF_BOOK_ENABLED = old



def test_terminal_rest_has_no_target_and_trails_never_below_cost():
    from app.api.v1 import paper_trading as api
    from app.core.config import settings
    assert api.paper_engine.half_trail_rest and not api.nifty_xo_engine.half_trail_rest and not api.hv_engine.half_trail_rest
    e = engine()
    e.half_trail_rest = True
    pid = buy(e, 4)
    entry = e.positions[pid]["entry_price"]
    tick(e, entry * 1.11)
    p = e.positions[pid]
    assert p["quantity"] == 200 and p["target_1"] == e.NO_TARGET and p["stop_loss"] == entry
    tick(e, entry * 1.60)                                                   # past the old +50% target: still held
    assert p["status"] == "OPEN" and p["quantity"] == 200
    assert p["stop_loss"] == round(entry * 1.60 * (1 - settings.OPTION_TRAIL_SL_PCT / 100), 2)
    tick(e, entry * 1.40)                                                   # falls back through the trailing stop
    assert p["status"] != "OPEN" and e.closed_trades[-1]["exit_reason"] == "TRAIL_STOP"
    assert e.closed_trades[-1]["net_pnl"] > 0
