"""Best in Business panel: reading short WhatsApp calls. What a trade then does is tested in test_arjun_calls."""

import re
from datetime import date

import pytest

from app.paper_trading.bib_calls import BibCalls, range_top
from tests.test_arjun_calls import NOW, FakePrices, T

LINE = "BUY NIFTY 25400 PE at 150, SL 130, target 180, time 10:15"


class Prices(FakePrices):
    near = {}                                     # expiry id -> price around the call

    def expiries(self, sym, strike, side, when):
        return [] if sym == "NOSUCH" else [(date(2026, 12, 29), "dec"), (date(2027, 1, 25), "jan")]

    def price_near(self, cid, when, now):
        return self.near.get(cid)


def book(bars=()):
    b = BibCalls(None)
    b.prices = Prices(list(bars))
    return b


def add(b, text, at="2026-12-24 10:15"):
    return b.add(text, at=T(at), now=NOW)


@pytest.mark.parametrize("text,above", [
    (LINE, False), ("*BUY NIFTY 25400 PE* @ 150\nSL: 130\nTGT 180/200/220", False),
    ("Nifty 50 25400 put above 150 sl-130 target 1: 180 target 2: 200", True),
    ("BUY NIFTY 29 DEC 25400 PE ABOVE 150 STOPLOSS 130 TARGETS 180, 200", True),
    ("[10:15 AM, 12/24/2026] Some One: BUY NIFTY 25400 PE at 150\nSL 130\nTarget 180", False),
    ("[10:15, 24/12/2026] Some One: BUY NIFTY 25400 PE at 150 SL 130 Target 180", False),
    ("24/12/26, 10:15 - Some One: BUY NIFTY 25400 PE at 150 SL 130 Target 180", False)])
def test_reads_a_call(text, above):
    b = book()
    assert add(b, text)["added"] == 1, b.messages
    e = b.events()[0]
    assert (e["key"], e["price"], e["stop"], e["target"]) == (("NIFTY", 29, "DEC", 25400.0, "PE"), 150, 130, 180)
    assert e["above"] is above and e["when"] == T("2026-12-24 10:15")


def test_short_updates_find_their_call():
    b = book([("10:16", 151, 152, 149, 150), ("10:31", 160, 160, 159, 160), ("10:41", 161, 161, 161, 161)])
    add(b, LINE)
    assert add(b, "SL NIFTY 25400 PE to 145", "2026-12-24 10:30")["added"] == 1
    assert b.rows(NOW)[0]["stop_loss"] == 145
    assert add(b, "Exit NIFTY 25400 PE now", "2026-12-24 10:40")["added"] == 1
    r = b.rows(NOW)[0]
    assert (r["status"], r["buy_price"], r["price"]) == ("CLOSED", 151, 161)


@pytest.mark.parametrize("text,word", [
    ("BUY NIFTY 25400 PE at 150 target 180", "missing"),
    ("NIFTY 25400 PE 160 running SL 150", "not clear"), ("BUY NIFTY 25400 PE at 150-900 SL 130 target 980", "range"),
    ("BUY NIFTY 25400 PE above 150-155 SL 130 target 180", "range"),
    ("SELL NIFTY 25400 PE at 150 SL 170 target 100", "sell call"), ("BUY NOSUCH 100 CE at 5 SL 3 target 9", "no such option"),
    ("Move SL to 150", "names no contract"), ("Exit now", "names no contract"), ("Exit NIFTY 25400 PE", "no earlier call"),
    ("BUY NIFTY 25400 PE or NIFTY 25500 PE at 150 SL 130 target 180", "several contracts")])
def test_unclear_messages_are_reported_and_not_saved(text, word):
    b = book()
    res = add(b, text)
    assert res["added"] == 0 and word in res["problems"][0] and not b.messages


def test_part_exit_and_chat_are_not_trades():
    b = book()
    add(b, LINE)
    assert "part exits" in add(b, "Book half profit NIFTY 25400 PE", "2026-12-24 10:30")["problems"][0]
    assert add(b, "Good morning everyone")["ignored"] == 1 and add(b, "NIFTY 25400 PE is flying")["ignored"] == 1


def test_a_date_that_fits_two_ways_is_refused():
    with pytest.raises(ValueError, match="two different dates"):
        book().add("[10:15, 12/11/2026] Some One: " + LINE, now=NOW)


def test_above_waits_for_the_price_and_only_that_day():
    call = "BUY NIFTY 25400 PE above 150 SL 130 target 180"
    low = ("10:16", 120, 125, 119, 121)
    b = book([low, ("10:20", 148, 151, 147, 150)])
    add(b, call)
    assert (b.rows(NOW)[0]["status"], b.rows(NOW)[0]["buy_price"]) == ("OPEN", 150)
    b = book([low])
    add(b, call)
    assert b.rows(NOW)[0]["status"] == "WAITING"
    later = b.rows(T("2026-12-28 10:00"))[0]
    assert later["status"] == "SKIPPED" and "never traded" in later["reason"]


def test_kept_apart_from_arjun_options():
    from app.paper_trading.arjun_calls import arjun_calls
    from app.paper_trading.bib_calls import DATA_DIR, bib_calls
    assert bib_calls is not arjun_calls and DATA_DIR.name == "bib_calls"


@pytest.mark.parametrize("bar,status,price", [
    (("10:16", 120, 152, 119, 151), "OPEN", 151),            # was below the stop before the purchase, not after
    (("10:16", 120, 152, 119, 125), "CLOSED", 130),          # fell back through the stop
    (("10:16", 148, 152, 129, 150), "CLOSED", 130)])         # unclear order inside the minute: the stop is assumed
def test_above_stop_in_the_minute_it_buys(bar, status, price):
    b = book([bar])
    add(b, "BUY NIFTY 25400 PE above 150 SL 130 target 180")
    r = b.rows(NOW)[0]
    assert (r["status"], r["buy_price"], r["price"]) == (status, 150, price)


def test_real_sample_without_buy_or_target():
    b = book([("10:16", 112, 300, 100, 290), ("10:20", 290, 291, 60, 65)])
    text = "Sensex 82200 ce 110 sl 70"
    assert add(b, text)["added"] == 1 and add(b, text)["already_there"] == 1
    e, r = b.events()[0], b.rows(NOW)[0]
    assert (e["key"][0], e["key"][3:], e["price"], e["stop"], e["target"]) == ("SENSEX", (82200.0, "CE"), 110, 70, None)
    assert (r["buy_price"], r["price"], r["reason"]) == (112, 70, "Stop loss")          # 300 is no target
    res = add(b, "Sensex 82200 ce 150 sl 110", "2026-12-24 10:18")                      # a new call, or a moved stop?
    assert res["added"] == 0 and "not clear" in res["problems"][0]
    assert add(b, "BUY Sensex 82200 ce 150 sl 110", "2026-12-24 10:18")["added"] == 1


def test_a_week_old_index_call_does_not_get_the_next_weeks_contract():
    b = book()
    b.prices.expiries = lambda *a: [(date(2026, 12, 31), "x")]
    text = "Sensex 82200 ce 110 sl 70"
    assert "probably expired" in b.add(text, at=T("2026-12-24 10:15"), now=T("2026-12-25 11:00"))["problems"][0]
    assert b.add(text, at=T("2026-12-24 10:15"), now=NOW)["added"] == 1                 # the same day it is fine


def test_a_price_far_from_the_call_is_not_bought():
    b = book([("10:16", 750, 750, 738, 745)])
    add(b, "Sensex 82200 ce 110 sl 70")
    r = b.rows(NOW)[0]
    assert r["status"] == "SKIPPED" and "far from the call" in r["reason"]


@pytest.mark.parametrize("text,top", [("155-60", 160), ("155-160", 160), ("155 to 160", 160), ("98/102", 102), ("1195-205", 1205)])
def test_price_ranges(text, top):
    low, rest = re.match(r"(\d+)(.*)", text).groups()
    assert range_top(low, rest.upper()) == top


def test_real_range_sample_takes_the_month_whose_price_fits():
    b = book([("10:16", 163, 165, 161, 164), ("10:20", 162, 170, 159, 161), ("10:21", 161, 161, 137, 140)])
    b.prices.near = {"dec": 18, "jan": 159}
    assert add(b, "Bse 4200 ce 155-60 sl 138")["added"] == 1
    e, r = b.events()[0], b.rows(NOW)[0]
    assert (e["key"], e["price"], e["stop"], e["up_to"]) == (("BSE", 25, "JAN", 4200.0, "CE"), 160, 138, True)
    assert (r["buy_price"], r["bought_at"][11:16], r["price"], r["reason"]) == (160, "10:20", 138, "Stop loss")
    assert add(b, "Bse 4200 ce 155-60 sl 138")["already_there"] == 1


def test_a_range_never_reached_is_not_bought():
    b = book([("10:16", 163, 165, 161, 164)])
    add(b, "Bse 4200 ce 155-60 sl 138")
    assert "comes down to 160" in b.rows(NOW)[0]["reason"]
    assert b.rows(T("2026-12-28 10:00"))[0]["reason"] == "never came down to 160 that day"


def rising_then(*after):
    """A steady climb from 09:15 (one minute a step), the call at 10:15, then the given closes."""
    bars = [(f"{9 + (15 + i) // 60:02d}:{(15 + i) % 60:02d}", 100 + i, 101 + i, 99 + i, 100 + i) for i in range(81)]
    for i, px in enumerate(after):
        m = 36 + i
        bars.append((f"10:{m:02d}", px, px, px, px))
    return book(bars)


def test_holds_past_the_target_while_strong_and_sells_when_it_turns_weak():
    call = "BUY NIFTY 25400 PE at 160 SL 100 target 170"
    b = rising_then(182, 183)
    add(b, call)
    r = b.rows(NOW)[0]
    assert (r["status"], r["buy_price"]) == ("OPEN", 161) and 155 < r["exit_line"] < 165        # 170 did not sell it
    b = rising_then(165, 160, 158, 156, 154, 153, 152, 151)
    add(b, call)
    r = b.rows(NOW)[0]
    assert (r["status"], r["reason"], r["sold_at"][11:16], r["price"]) == ("CLOSED", "Turned weak", "10:40", 154)


def test_a_dip_inside_a_five_minute_candle_does_not_sell():
    b = rising_then(150, 150, 185, 186)
    add(b, "BUY NIFTY 25400 PE at 160 SL 100")
    assert b.rows(NOW)[0]["status"] == "OPEN"


def test_the_stop_still_comes_first_and_arjun_keeps_the_channels_target():
    from app.paper_trading.arjun_calls import ArjunCalls
    b = rising_then(95)
    add(b, "BUY NIFTY 25400 PE at 160 SL 100")
    assert (b.rows(NOW)[0]["reason"], b.rows(NOW)[0]["price"]) == ("Stop loss", 95)
    assert ArjunCalls.auto_exit is False and BibCalls.auto_exit is True
