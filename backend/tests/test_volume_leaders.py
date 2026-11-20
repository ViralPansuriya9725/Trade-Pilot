from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytz

from app.strategies.volume_leaders import VolumeLeaders, baseline_curve, expected_volume

IST = pytz.timezone("Asia/Kolkata")


def _bars(day, per_bar=100):
    start = IST.localize(datetime(day.year, day.month, day.day, 9, 15))
    return [SimpleNamespace(timestamp=start + timedelta(minutes=5 * i), volume=per_bar) for i in range(75)]


def _past_days(n, end=date(2026, 11, 20)):
    days, d = [], end - timedelta(days=1)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return days


def test_baseline_curve_averages_cumulative_volume_and_ignores_today():
    today = date(2026, 11, 20)
    candles = [c for d in _past_days(10) for c in _bars(d)] + _bars(today, per_bar=99999)
    curve = baseline_curve(candles, today)
    assert curve[0] == 100 and curve[1] == 200 and curve[-1] == 7500


def test_baseline_needs_five_sessions():
    today = date(2026, 11, 20)
    assert baseline_curve([c for d in _past_days(4) for c in _bars(d)], today) is None


def test_expected_volume_interpolates_inside_the_bar():
    curve = [100.0 * (i + 1) for i in range(75)]
    assert expected_volume(curve, IST.localize(datetime(2026, 11, 20, 9, 25))) == 200
    assert expected_volume(curve, IST.localize(datetime(2026, 11, 20, 9, 27, 30))) == 250
    assert expected_volume(curve, IST.localize(datetime(2026, 11, 20, 9, 10))) is None


def test_leaders_split_up_stocks_to_calls_and_down_stocks_to_puts():
    day = date(2026, 11, 20)
    now = IST.localize(datetime(2026, 11, 20, 9, 25))      # normal volume by now = 200
    curve = [100.0 * (i + 1) for i in range(75)]
    vl = VolumeLeaders()
    for s in ("UP", "DOWN", "QUIET"):
        vl.set_baseline(s, day, curve)
    q = lambda ltp, chg, vol: SimpleNamespace(ltp=ltp, change_pct=chg, volume=vol, is_demo=False)
    vl.update_quotes({"UP": q(110, 2.0, 600), "DOWN": q(90, -1.5, 400), "QUIET": q(50, 3.0, 200)})
    levels = {"UP": SimpleNamespace(prev_high=105, prev_low=95), "DOWN": SimpleNamespace(prev_high=100, prev_low=92)}
    out = vl.leaders(now, min_rvol=1.5, limit=20, levels=levels.get)
    assert [r["symbol"] for r in out["calls"]] == ["UP"]
    assert out["calls"][0]["rvol"] == 3.0 and out["calls"][0]["level"] == "Above PDH"
    assert [r["symbol"] for r in out["puts"]] == ["DOWN"]
    assert out["puts"][0]["level"] == "Below PDL"


def test_baselines_are_saved_and_reloaded(tmp_path):
    day = date(2026, 11, 20)
    path = tmp_path / "vb.json"
    vl = VolumeLeaders(cache_path=path)
    vl.set_baseline("AXISBANK", day, [1.0] * 75)
    vl._write_cache(day)
    again = VolumeLeaders(cache_path=path)
    assert again.has_baseline("AXISBANK", day)


def test_time_is_when_the_stock_first_turned_high_volume(tmp_path):
    day = date(2026, 11, 20)
    curve = [100.0 * (i + 1) for i in range(75)]
    vl = VolumeLeaders(cache_path=tmp_path / "vb.json")
    vl.set_baseline("AXISBANK", day, curve)
    vl.update_quotes({"AXISBANK": SimpleNamespace(ltp=100, change_pct=1.0, volume=600, is_demo=False)})
    first = vl.leaders(IST.localize(datetime(2026, 11, 20, 9, 25)), 1.5, 20)
    later = vl.leaders(IST.localize(datetime(2026, 11, 20, 9, 26)), 1.5, 20)
    assert first["calls"][0]["since"] == "09:25:00"
    assert later["calls"][0]["since"] == "09:25:00"
    reloaded = VolumeLeaders(cache_path=tmp_path / "vb.json")
    assert reloaded._first_seen["AXISBANK"] == (day, "09:25:00")
