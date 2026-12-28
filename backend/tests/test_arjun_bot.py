"""Arjun Options calls sent to the Telegram bot: forwarded, pasted or typed with /arjun. No network."""

import asyncio
from datetime import datetime, timedelta

import pytest

from app.notify import telegram as tg
from app.notify.arjun_bot import ArjunBot, looks_like_call, typed_call
from app.paper_trading import arjun_calls as ac

ME = 111
CALL = "BUY CGPOWER 29 DEC 770 PE at ₹6.5\nTarget 1: ₹10.5\nStoploss: ₹2.5\nLot Size: 850"
T = lambda s: ac.IST.localize(datetime.strptime(s, "%Y-%m-%d %H:%M"))
POSTED = T("2026-12-24 12:45")


class FakePrices:
    """Open at 6.7 the minute after the call, 7 since."""

    def contract(self, key, when):
        return {"id": f"X|{key[0]}", "lot": 850, "expiry": "2099-12-29"} if key[0] != "NOSUCH" else None

    def candles(self, cid, day, now):
        t = POSTED + timedelta(minutes=1)
        return [[t, 6.7, 7, 6.6, 7]] if day == t.date() else []


@pytest.fixture
def bot(tmp_path):
    b = tg.TelegramBot(data_dir=tmp_path)
    calls = ac.ArjunCalls(None)
    calls.prices = FakePrices()
    b.arjun = ArjunBot(calls)
    b.out = []
    b.send = lambda text, buttons=None, chat_id=None: b.out.append(text)
    b.state["chat_id"] = ME
    return b


def say(b, text, at=POSTED, chat=ME, **kw):
    n = len(b.out)
    asyncio.run(b.handle({"message": {"chat": {"id": chat}, "text": text, "date": int(at.timestamp()), **kw}}))
    return b.out[-1] if len(b.out) > n else None


def test_forward_keeps_the_time_the_channel_posted_it(bot):
    late = POSTED + timedelta(hours=2)
    fwd = {"forward_origin": {"type": "channel", "date": int(POSTED.timestamp()) + 20}}
    assert "Added 1 message" in say(bot, CALL, late, **fwd)
    assert bot.arjun.calls.messages[0]["at"] == POSTED.isoformat()
    assert "already in the list" in say(bot, CALL, late, **fwd) and len(bot.arjun.calls.messages) == 1


def test_forwarded_text_is_never_a_command(bot, monkeypatch):
    async def boom(*a):
        raise AssertionError("ran a command")
    monkeypatch.setattr(bot, "command", boom)
    for text in ("/exitall", "exitall", "LODHA 1200PE -29 DEC\nADD TO WATCHLIST"):
        assert "Nothing added" in say(bot, text, forward_date=int(POSTED.timestamp()))
    assert "no text" in say(bot, "", forward_date=int(POSTED.timestamp()))


def test_strangers_cannot_add(bot):
    assert say(bot, CALL, chat=999) is None and say(bot, "/arjun", chat=999) is None
    assert bot.arjun.calls.messages == []


def test_typed_call_list_stop_and_exit(bot):
    r = say(bot, "/arjun cgpower 29 dec 770 pe 6.5 sl 2.5 tgt 10.5 12:45", POSTED + timedelta(minutes=30))
    assert "CGPOWER 29 DEC 770 PE" in r and "24 Dec 12:45" in r
    lst = say(bot, "/arjun")
    assert "1. <b>CGPOWER 29 DEC 770 PE</b> · 850 @ 6.7 → 7" in lst and "SL 2.5" in lst
    assert "stop loss to 5" in say(bot, "/arjun sl 1 5", POSTED + timedelta(minutes=40))
    assert "SL 5" in say(bot, "/arjun")
    assert "exit" in say(bot, "/arjun exit 1", POSTED + timedelta(minutes=50))
    assert "Exit alert received" in bot.arjun.calls.rows(datetime.now(ac.IST))[0]["reason"]
    assert "Removed CGPOWER" in say(bot, "/arjun remove 1") and bot.arjun.calls.messages == []


def test_pasted_stop_update_and_exit(bot):
    say(bot, CALL)
    assert "stop loss to 5" in say(bot, "Important Update on CGPOWER 29 DEC 770 PE\nWe recommend you to update the "
                                        "Stop Loss to ₹5", POSTED + timedelta(minutes=5))
    assert "exit" in say(bot, "Exit Alert: CGPOWER 29 DEC 770 PE", POSTED + timedelta(minutes=9))
    assert "no earlier call" in say(bot, "Exit Alert: TCS 29 DEC 3000 PE", POSTED + timedelta(minutes=9))


def test_a_number_means_the_call_that_was_listed(bot):
    say(bot, CALL)
    say(bot, "/arjun")
    say(bot, CALL.replace("CGPOWER", "TCS"), POSTED + timedelta(minutes=5))     # now first in the list
    assert "CGPOWER" in say(bot, "/arjun exit 1", POSTED + timedelta(minutes=9))


@pytest.mark.parametrize("text", ["/arjun CGPOWER 770 PE 6.5 sl 2 tgt 9", "/arjun CGPOWER 29 DEC 770 PE 6.5",
                                  "/arjun CGPOWER 29 DEC 770 PE sl 2.5 tgt 10.5", "/arjun exit 4", "/arjun sl 1",
                                  "/arjun CGPOWER 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5 25:10",
                                  "/arjun CGPOWER 29 DEC 770 PE 6.5 sl 8 tgt 10.5",
                                  "/arjun NOSUCH 29 DEC 770 PE 6.5 sl 2.5 tgt 10.5"])
def test_mistakes_are_answered_and_nothing_is_added(bot, text):
    assert "❌" in say(bot, text) and bot.arjun.calls.messages == []


def test_which_texts_are_calls():
    assert looks_like_call(CALL) and looks_like_call("Buy NIFTY 50 29 Dec 25400 PE at 152")
    assert looks_like_call("Exit Alert: NIFTY50 29 DEC 25400 PE")
    for t in ("/buy NIFTY 25650 CE 2", "buy NIFTY 25650 CE 2", "/pe if nifty < 25600", "hello"):
        assert not looks_like_call(t)
    assert typed_call("NIFTY 50 29 DEC 25400 PE 152 SL: 115 target 1: 201".split(), POSTED)[1] == \
        "BUY NIFTY50 29 DEC 25400 PE at 152\nTarget 1: 201\nStoploss: 115"
