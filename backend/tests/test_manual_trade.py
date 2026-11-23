import asyncio
from datetime import datetime

import pytest
import pytz

from app.paper_trading.manual import buy_option, compact_chain, market_open, rank

IST = pytz.timezone("Asia/Kolkata")
ROWS = [{"symbol": "HDFCBANK", "name": "HDFC BANK LTD"}, {"symbol": "HDFCLIFE", "name": "HDFC LIFE INSURANCE"},
        {"symbol": "HDFCAMC", "name": "HDFC AMC"}, {"symbol": "BANKNIFTY", "name": "Nifty Bank"},
        {"symbol": "SBIN", "name": "STATE BANK OF INDIA"}]


def test_rank_prefers_symbol_prefix_then_name():
    assert [r["symbol"] for r in rank(ROWS, "hdfc", 5)] == ["HDFCAMC", "HDFCBANK", "HDFCLIFE"]
    assert [r["symbol"] for r in rank(ROWS, "bank", 5)] == ["BANKNIFTY", "HDFCBANK", "SBIN"]
    assert rank(ROWS, "  ", 5) == []


def leg(ltp, key):
    return {"instrument_key": key, "market_data": {"ltp": ltp, "close_price": ltp - 1, "oi": 10, "volume": 5},
            "option_greeks": {"iv": 20.0, "delta": 0.5}}


CHAIN = [{"strike_price": k, "underlying_spot_price": 851.0, "call_options": leg(900 - k, f"CE{k}"),
          "put_options": leg(k - 800, f"PE{k}")} for k in range(820, 885, 5)]


def test_compact_chain_centres_on_atm():
    b = compact_chain(CHAIN, around=2)
    assert b["atm"] == 850 and [s["strike"] for s in b["strikes"]] == [840, 845, 850, 855, 860]
    assert b["strikes"][2]["ce"]["ltp"] == 50 and b["strikes"][2]["pe"]["key"] == "PE850"


def test_market_hours():
    assert market_open(IST.localize(datetime(2026, 11, 24, 10, 0)))
    assert not market_open(IST.localize(datetime(2026, 11, 24, 16, 0)))
    assert not market_open(IST.localize(datetime(2026, 11, 28, 10, 0)))   # Saturday


class FakeOptions:
    async def get_option_chain(self, key, expiry):
        return CHAIN


class FakeInstruments:
    _lots = {"HDFCBANK": 550}

    async def find(self, sym):
        class I:
            id, is_fno_eligible, lot_size = "NSE_EQ|X", True, 550
        return I()


class FakeWS:
    subscribed = []

    async def subscribe(self, keys, mode="full"):
        self.subscribed += keys


class FakeProvider:
    options, instruments, ws = FakeOptions(), FakeInstruments(), FakeWS()


class Settings:
    OPTION_TRAIL_SL_PCT, OPTION_TRAIL_START_PCT = 10.0, 10.0


def fresh_engine():
    from app.paper_trading.engine import PaperTradingEngine
    eng = PaperTradingEngine(initial_capital=1_000_000, history_path=None)
    eng.open_path = None
    return eng


def test_manual_buy_fills_paper_option_with_levels():
    paper_engine = fresh_engine()
    now = IST.localize(datetime(2026, 11, 24, 10, 0))
    res = asyncio.run(buy_option(FakeProvider(), paper_engine, "hdfcbank", "2026-11-25", 850, "CE", 2,
                                 20.0, 40.0, True, Settings(), now=now))
    pos = paper_engine.positions[res["position_id"]]
    if True:
        assert res["symbol"] == "HDFCBANK 25NOV 850 CE" and res["quantity"] == 1100 and res["lots"] == 2
        assert res["stop_loss"] == 40.0 and res["target"] == 70.0
        assert pos["strategy"] == "MANUAL" and pos["instrument_key"] == "CE850" and pos["underlying"] == "HDFCBANK"
        assert pos["entry_spot"] == 851.0 and pos["trail_pct"] == 10.0
        assert "CE850" in FakeWS.subscribed


def test_manual_buy_refuses_when_market_closed_or_bad_strike():
    paper_engine = fresh_engine()
    closed = IST.localize(datetime(2026, 11, 24, 16, 0))
    with pytest.raises(ValueError, match="Market is closed"):
        asyncio.run(buy_option(FakeProvider(), paper_engine, "HDFCBANK", "2026-11-25", 850, "CE", 1, 20, 40, True,
                               Settings(), now=closed))
    with pytest.raises(ValueError, match="not found"):
        asyncio.run(buy_option(FakeProvider(), paper_engine, "HDFCBANK", "2026-11-25", 999, "CE", 1, 20, 40, True,
                               Settings(), now=IST.localize(datetime(2026, 11, 24, 10, 0))))
