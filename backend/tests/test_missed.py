"""A signal missed while Upstox had no login is labelled so, not blamed on a stopped app or a sleeping Mac."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytz

from app.strategies.missed import ASLEEP, NO_UPSTOX, NoLogin

IST = pytz.timezone("Asia/Kolkata")


def at(h, m):
    return IST.localize(datetime(2026, 12, 18, h, m))


def provider(token):
    return SimpleNamespace(auth=SimpleNamespace(get_token=lambda: token))


def test_cross_during_no_login_says_upstox():
    n = NoLogin()
    t = at(9, 15)
    while t <= at(10, 45):                   # ticks every 30 s with no login, as on 18 Dec 2026
        assert n.note(provider(None), t)
        t += timedelta(seconds=30)
    assert not n.note(provider("tok"), at(10, 46))
    assert len(n.spans) == 1
    assert n.reason(at(10, 20)) == NO_UPSTOX
    assert n.reason(at(9, 5)) == ASLEEP           # before TradePilot saw anything
    assert n.reason(at(12, 5)) == ASLEEP          # after the login


def test_no_ticks_means_not_running_and_a_new_span_after_a_gap():
    n = NoLogin()
    n.note(provider(""), at(9, 15)); n.note(provider(""), at(11, 0))   # 1h45 apart: the app was not running between
    assert len(n.spans) == 2 and n.reason(at(10, 0)) == ASLEEP
    assert NoLogin().note(SimpleNamespace(), at(9, 15)) is False      # a provider without Upstox login
