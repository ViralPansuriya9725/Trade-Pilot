from app.paper_trading.engine import PaperTradingEngine


def engine():
    e = PaperTradingEngine(initial_capital=1_000_000, history_path=None)
    e.open_path = None
    return e


def buy(e, sym, strategy, price=100.0):
    ok, msg, pid = e.execute_signal_entry(symbol=sym, side="BUY", price=price, stop_loss=price * 0.8,
                                          target_1=price * 2, target_2=price * 2, target_3=price * 2, lot_size=50,
                                          is_option=True, strategy=strategy, fixed_lots=2)
    assert ok, msg
    return pid


def test_auto_summary_matches_an_account_without_manual_trades():
    only_auto, both = engine(), engine()
    for e in (only_auto, both):
        buy(e, "AAA 25NOV 100 CE", "PDH_BREAKOUT")
        e.update_price_tick("AAA 25NOV 100 CE", 110.0, 110.0, 110.0)
    pid = buy(both, "GOLDM 27NOV 125000 PE", "MANUAL", price=200.0)
    both.update_price_tick("GOLDM 27NOV 125000 PE", 260.0, 260.0, 260.0)     # manual trade in profit
    both.manual_exit(pid)                                                     # ... and booked
    buy(both, "SILVERM 27NOV 150000 CE", "MANUAL", price=300.0)               # another one still open
    both.update_price_tick("SILVERM 27NOV 150000 CE", 250.0, 250.0, 250.0)

    a, b = only_auto.get_summary(), both.get_summary(auto_only=True)
    for f in ("current_equity", "available_balance", "used_margin", "total_invested", "current_value",
              "unrealized_pnl", "open_positions_count", "today_pnl", "today_open_mtm", "today_booked",
              "today_closed_count"):
        assert abs(getattr(a, f) - getattr(b, f)) < 0.01, (f, getattr(a, f), getattr(b, f))
    full = both.get_summary()
    assert full.open_positions_count == 2 and b.open_positions_count == 1          # the combined view still exists


def test_manual_book_has_its_own_10_lakh_and_cash_check():
    from app.core.config import settings
    e = engine()
    auto_before = e.book("AUTO")["free_cash"]
    assert e.book("MANUAL")["capital"] == settings.MANUAL_CAPITAL == 1_000_000
    buy(e, "GOLDM 27NOV 125000 PE", "MANUAL", price=200.0)            # 100 qty x 200 = 20,000 + charges
    m = e.book("MANUAL")
    assert 19_990 < m["used"] < 20_050                                # 100 x ~200 (incl. slippage)
    assert 1_000_000 - 20_150 < m["free_cash"] < 1_000_000 - m["used"]
    assert e.book("AUTO")["free_cash"] == auto_before                  # manual buy doesn't touch the auto account
    # a manual buy bigger than the manual account is refused even though the auto account has cash
    ok, msg, _ = e.execute_signal_entry(symbol="SILVER 28DEC 150000 CE", side="BUY", price=5000.0, stop_loss=4000.0,
                                        target_1=9000, target_2=9000, target_3=9000, lot_size=30, is_option=True,
                                        strategy="MANUAL", fixed_lots=7)          # 7 x 30 x 5000 = 10.5 L
    assert not ok and "manual account" in msg
