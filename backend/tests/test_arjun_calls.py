"""Arjun Options panel: reading the channel's messages, and what each paper trade did. No network."""

import asyncio
from datetime import datetime, timedelta

import httpx
import pytest

from app.paper_trading import arjun_calls as ac

T = lambda s: ac.IST.localize(datetime.strptime(s, "%Y-%m-%d %H:%M"))
NOW = T("2026-12-24 15:45")
CALL = "BUY CGPOWER 29 DEC 770 PE at ₹6.5\nTarget 1: ₹10.5\nStoploss: ₹2.5\nLot Size: 850"
C = {"id": "NSE_FO|1", "lot": 850, "expiry": "2026-12-29"}


class FakePrices:
    def __init__(self, bars, day="2026-12-24", fail=False):
        self.rows = [[T(f"{day} {t}"), *v] for t, *v in bars]
        self.fail = fail

    def contract(self, key, when):
        return C if key[0] != "NOSUCH" else None

    def candles(self, cid, day, now):
        if self.fail:
            raise httpx.ConnectError("down")
        return [r for r in self.rows if r[0].date() == day and r[0] <= now]


def book(bars, text=f"@ 2026-12-24 10:00\n{CALL}", **kw):
    b = ac.ArjunCalls(None)
    b.prices = FakePrices(bars, **kw)
    b.result = b.add(text, now=NOW)
    return b


def one(bars, extra="", now=NOW):
    return book(bars, f"@ 2026-12-24 10:00\n{CALL}\n{extra}").rows(now)[0]


def test_buys_the_minute_after_the_call_not_at_the_advertised_price():
    r = one([("10:00", 6.4, 6.5, 6.3, 6.5), ("10:01", 6.7, 6.9, 6.6, 6.8)])
    assert (r["status"], r["buy_price"], r["price"], r["qty"]) == ("OPEN", 6.7, 6.8, 850)
    assert r["pnl"] == pytest.approx(85) and r["net"] == pytest.approx(85 - r["charges"]) and r["charges"] > 40


@pytest.mark.parametrize("bar,price,why", [
    (("10:05", 7, 11, 6, 10), 10.5, "Target"), (("10:05", 11, 12, 11, 12), 11, "Target"),
    (("10:05", 3, 4, 2, 3), 2.5, "Stop loss"), (("10:05", 2, 3, 1, 3), 2, "Stop loss"),
    (("10:05", 6, 11, 2, 6), 2.5, "Stop loss")])
def test_target_stop_gap_and_both_in_one_minute(bar, price, why):
    r = one([("10:01", 6.7, 6.9, 6.6, 6.8), bar])
    assert (r["status"], r["price"], r["reason"]) == ("CLOSED", price, why)


def test_stop_update_and_exit_alert_act_from_the_next_minute():
    bars = [("10:01", 6.7, 6.9, 6.6, 6.8), ("10:03", 6.7, 6.7, 5, 6.7), ("10:04", 6.6, 6.6, 5.9, 6)]
    up = "@ 2026-12-24 10:03\nImportant Update on CGPOWER 29 DEC 770 PE\nWe recommend you to update the Stop Loss to ₹6"
    r = one(bars, up)
    assert (r["price"], r["reason"], r["sold_at"][11:16]) == (6, "Stop loss", "10:04")
    r = one(bars, "@ 2026-12-24 10:03\nExit Alert: CGPOWER 29 DEC 770 PE")
    assert (r["price"], r["reason"]) == (6.6, "Exit alert")


def test_waiting_skipped_expired_and_no_price():
    assert one([("10:00", 6.4, 6.5, 6.3, 6.5)])["status"] == "WAITING"
    assert one([("10:01", 11, 11, 11, 11)])["status"] == "SKIPPED"
    r = one([("10:01", 6.7, 6.9, 6.6, 6.8)], now=T("2026-12-29 15:30"))
    assert (r["status"], r["reason"], r["price"]) == ("CLOSED", "Expired", 6.8)
    assert book([], fail=True).rows(NOW)[0]["status"] == "NO_PRICE"


def test_reads_telegram_copy_and_ignores_the_rest():
    text = ("Arjun - Options by Liquide, [24 Dec 2026 at 10:00:12\u202fAM]:\nBUY NIFTY 50 29TH DEC 25400 PE at ₹1,152\n"
            "Target 1: ₹1,201\nStoploss: ₹1,115\n\nArjun - Options by Liquide, [24.12.2026 12:02]\nLODHA 1200PE\nADD TO WATCHLIST")
    b = book([], text)
    assert b.result == {"added": 1, "already_there": 0, "ignored": 1, "problems": []}
    e = b.events()[0]
    assert e["key"] == ("NIFTY", 29, "DEC", 25400.0, "PE") and e["price"] == 1152 and e["when"] == T("2026-12-24 10:00")
    assert b.add(text, now=NOW)["already_there"] == 1 and len(b.messages) == 1


@pytest.mark.parametrize("text,word", [
    (CALL + "\n" + CALL.replace("770", "780"), "several"), (CALL.replace("CGPOWER", "NOSUCH"), "no such option"),
    (CALL.replace("Stoploss: ₹2.5", ""), "missing"), (CALL.replace("₹2.5", "₹7.5"), "below"),
    ("Exit Alert: CGPOWER 29 DEC 770 PE", "no earlier call"), (f"@ 2026-12-25 10:00\n{CALL}", "future")])
def test_problems_are_reported_and_not_saved(text, word):
    b = ac.ArjunCalls(None)
    b.prices = FakePrices([])
    res = b.add(text, at=T("2026-12-24 10:00"), now=NOW)
    assert res["added"] == 0 and word in res["problems"][0] and not b.messages


def test_same_contract_called_twice_and_remove_takes_its_updates():
    again = f"@ 2026-12-24 11:00\nExit Alert: CGPOWER 29 DEC 770 PE\n@ 2026-12-24 12:00\n{CALL}"
    b = book([("10:01", 6, 6, 6, 6), ("11:01", 7, 7, 7, 7), ("12:01", 8, 8, 8, 8)], f"@ 2026-12-24 10:00\n{CALL}\n{again}")
    new, old = b.rows(NOW)
    assert (old["status"], old["price"], new["status"], new["buy_price"]) == ("CLOSED", 7, "OPEN", 8)
    b.remove(old["id"])
    assert [m["at"][11:16] for m in b.messages] == ["12:00"]


def test_snapshot_uses_the_live_premium_when_logged_in():
    class P:
        class auth:
            get_token = staticmethod(lambda: "t")

        async def get_ltp_by_key(self, key):
            return 7.7

    b = book([("10:01", 6.7, 6.9, 6.6, 6.8)])
    now = T("2026-12-24 10:02")
    s = asyncio.run(b.snapshot(P(), now))
    assert (s["open"][0]["price"], s["open"][0]["price_source"]) == (7.7, "live")
    b._busy = None
    s = asyncio.run(b.snapshot(None, now + timedelta(seconds=5)))
    assert (s["open"][0]["price"], s["open"][0]["price_source"], s["summary"]["open_count"]) == (6.8, "minute", 1)


def test_saved_messages_come_back_after_a_restart(tmp_path):
    a = ac.ArjunCalls(tmp_path)
    a.prices.contract = lambda key, when: C
    a.add(f"@ 2026-12-24 10:00\n{CALL}", now=NOW)
    assert ac.ArjunCalls(tmp_path).messages == a.messages != []


def test_nothing_here_can_place_an_order():
    src = open(ac.__file__).read()
    assert "brokers" not in src and "live_trader" not in src and "execute_signal_entry" not in src
