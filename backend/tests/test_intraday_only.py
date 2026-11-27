"""Intraday only (CARRY_FORWARD off): no overnight positions, no buys after the square-off time,
and live orders use the intraday product. Fakes only: no real order is sent."""
import asyncio
from datetime import datetime, timezone

import pytest

from app.paper_trading.engine import opened_before
from app.brokers.base import IST


def test_opened_before_uses_ist_day():
    # 2026-11-25 20:00 UTC is 26 Nov 01:30 IST: same day as 26 Nov, not before it
    assert not opened_before({"opened_at": datetime(2026, 11, 25, 20, 0, tzinfo=timezone.utc)}, "2026-11-26")
    assert opened_before({"opened_at": datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)}, "2026-11-26")
    assert opened_before({"opened_at": "2026-11-25T07:36:55.253713Z"}, "2026-11-26")
    assert not opened_before({}, "2026-11-26")


def test_default_is_intraday_only():
    from app.core.config import Settings
    assert Settings.model_fields["CARRY_FORWARD"].default is False


def test_manual_buy_blocked_after_square_off_time():
    from tests.test_manual_trade import FakeProvider, Settings, fresh_engine
    from app.paper_trading.manual import buy_option

    class Intraday(Settings):
        CARRY_FORWARD, OPTION_EOD_EXIT = False, "15:15"

    late = IST.localize(datetime(2026, 11, 24, 15, 20))
    with pytest.raises(ValueError, match="Intraday only"):
        asyncio.run(buy_option(FakeProvider(), fresh_engine(), "HDFCBANK", "2026-11-25", 850, "CE", 1, 20, 40, True,
                               Intraday(), now=late))
    ok = asyncio.run(buy_option(FakeProvider(), fresh_engine(), "HDFCBANK", "2026-11-25", 850, "CE", 1, 20, 40, True,
                                Intraday(), now=IST.localize(datetime(2026, 11, 24, 15, 0))))
    assert ok["position_id"]


def test_live_orders_use_intraday_product_and_sell_matches_buy(setup, monkeypatch):
    from app.core.config import settings
    from tests.test_live_trading import buy, run, settle
    eng, lt, fake = setup
    monkeypatch.setattr(settings, "CARRY_FORWARD", False)
    lt.update(enabled=True, max_order_value=50000)

    async def go():
        pid = buy(eng)
        await settle()
        assert eng.positions[pid]["live"]["accounts"]["zerodha"]["intraday"] is True
        monkeypatch.setattr(settings, "CARRY_FORWARD", True)   # changing the setting later...
        eng.manual_exit(pid)
        await settle()
    run(go())
    assert fake.products == [True, True]                        # ...the sell still matches its buy


from tests.test_live_trading import setup  # noqa: E402,F401  (fixture)
