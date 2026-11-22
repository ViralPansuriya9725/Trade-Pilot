from datetime import datetime, timezone

import pytz

from app.paper_trading.position_chart import (_bs, option_delta, option_levels, parse_option_symbol, spot_at,
                                              stock_levels)

IST = pytz.timezone("Asia/Kolkata")


def pos(**kw):
    base = {"symbol": "HDFCBANK 25NOV 850 CE", "is_option": True, "entry_price": 20.0, "stop_loss": 16.0,
            "target_1": 28.0, "current_price": 22.0, "has_target": True, "expiry": "2026-11-25",
            "opened_at": datetime(2026, 11, 23, 4, 30, tzinfo=timezone.utc)}
    base.update(kw)
    return base


def by_kind(levels):
    return {l["kind"] + ("~" if l["approx"] else ""): l for l in levels}


def test_parse_option_symbol():
    assert parse_option_symbol("TECHM 23NOV 1740 CE") == ("TECHM", 1740.0, "CE")
    assert parse_option_symbol("M&M 25NOV 3400.5 PE") == ("M&M", 3400.5, "PE")
    assert parse_option_symbol("RELIANCE") is None


def test_option_levels_show_percent_from_buy():
    lv = by_kind(option_levels(pos()))
    assert lv["entry"]["price"] == 20.0 and lv["entry"]["pct"] == 0.0
    assert lv["sl"]["price"] == 16.0 and lv["sl"]["pct"] == -20.0
    assert lv["target"]["price"] == 28.0 and lv["target"]["pct"] == 40.0
    assert lv["ltp"]["pct"] == 10.0
    assert "target" not in by_kind(option_levels(pos(has_target=False)))
    assert by_kind(option_levels(pos(trailing_active=True)))["sl"]["label"] == "Trailing SL"


def test_delta_recovers_from_premium():
    years = 2 / 365
    prem = _bs("CE", 850, 850, years, 0.25)
    d = option_delta("CE", 850, 850, years, prem)
    assert 0.45 < d < 0.6
    dp = option_delta("PE", 850, 850, years, _bs("PE", 850, 850, years, 0.25))
    assert -0.55 < dp < -0.4


def test_stock_levels_convert_option_levels_with_delta():
    lv = by_kind(stock_levels(pos(), entry_spot=850.0, spot_ltp=853.0))
    assert lv["entry"]["price"] == 850.0
    assert lv["sl~"]["price"] < 850 < lv["target~"]["price"]          # call: SL below, target above
    assert lv["ltp"]["pct"] == round((853 / 850 - 1) * 100, 2)
    put = by_kind(stock_levels(pos(symbol="HDFCBANK 25NOV 850 PE"), entry_spot=850.0, spot_ltp=None))
    assert put["sl~"]["price"] > 850 > put["target~"]["price"]        # put: SL above, target below
    stop = by_kind(stock_levels(pos(spot_stop=840.0, stop_loss=0.0), entry_spot=850.0, spot_ltp=None))
    assert stop["sl"]["price"] == 840.0 and not stop["sl"]["approx"] and "sl~" not in stop
    assert stock_levels(pos(), entry_spot=None, spot_ltp=853.0) == []


class Bar:
    def __init__(self, ts, close):
        self.timestamp, self.close = ts, close


def test_spot_at_picks_candle_containing_time():
    bars = [Bar(IST.localize(datetime(2026, 11, 23, 10, m)), 800 + m) for m in range(0, 5)]
    assert spot_at(bars, IST.localize(datetime(2026, 11, 23, 10, 2, 30))) == 802
    assert spot_at(bars, IST.localize(datetime(2026, 11, 23, 9, 0))) is None
