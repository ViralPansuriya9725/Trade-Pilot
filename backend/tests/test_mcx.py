import asyncio
from datetime import datetime

import pytest
import pytz

import app.paper_trading.mcx as mcx
from app.paper_trading.manual import rank

IST = pytz.timezone("Asia/Kolkata")
EXP = int(IST.localize(datetime(2026, 12, 16, 23, 30)).timestamp() * 1000)
FUT_EXP = int(IST.localize(datetime(2026, 12, 18, 23, 30)).timestamp() * 1000)


def opt(key, strike, typ):
    return {"segment": "MCX_FO", "instrument_type": typ, "underlying_symbol": "CRUDEOIL", "instrument_key": key,
            "strike_price": strike, "expiry": EXP, "lot_size": 100, "qty_multiplier": 100.0,
            "price_quote_unit": "BBL", "underlying_key": "MCX_FO|FUT1"}


ROWS = [{"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "CRUDEOIL", "instrument_key": "MCX_FO|FUT1",
         "strike_price": 0, "expiry": FUT_EXP, "lot_size": 100, "qty_multiplier": 100.0, "price_quote_unit": "BBL"}]
for k in (5300, 5350, 5400, 5450, 5500):
    ROWS += [opt(f"MCX_FO|C{k}", k, "CE"), opt(f"MCX_FO|P{k}", k, "PE")]
ROWS.append({"segment": "MCX_FO", "instrument_type": "CE", "underlying_symbol": "WHEAT", "instrument_key": "X",
             "strike_price": 1, "expiry": EXP})                   # not a listed commodity: ignored


@pytest.fixture(autouse=True)
def master(monkeypatch):
    m = mcx.McxMaster()
    m.load_rows(ROWS)
    monkeypatch.setattr(mcx, "mcx_master", m)

    async def fake_quotes(token, keys):
        prices = {"MCX_FO|FUT1": 5412.0}
        for k in (5300, 5350, 5400, 5450, 5500):
            prices[f"MCX_FO|C{k}"] = max(5, 5412 - k + 60)
            prices[f"MCX_FO|P{k}"] = max(5, k - 5412 + 60)
        return {k: {"ltp": float(prices[k]), "prev_close": float(prices[k]) - 2, "oi": 100, "volume": 10} for k in keys if k in prices}
    monkeypatch.setattr(mcx, "fetch_quotes", fake_quotes)
    return m


def test_master_groups_options_and_ignores_unlisted():
    now = IST.localize(datetime(2026, 11, 24, 10, 0))
    assert mcx.mcx_master.expiries("CRUDEOIL", now) == ["2026-12-16"]
    assert "WHEAT" not in mcx.mcx_master.options
    assert mcx.mcx_master.near_future("CRUDEOIL", now)["key"] == "MCX_FO|FUT1"
    assert [r["symbol"] for r in rank([{"symbol": s, "name": n} for s, n in mcx.COMMODITIES.items()], "gold", 5)] == ["GOLD", "GOLDM"]


def test_mcx_hours():
    assert mcx.market_open(IST.localize(datetime(2026, 11, 24, 21, 0)))       # evening session
    assert not mcx.market_open(IST.localize(datetime(2026, 11, 24, 23, 45)))  # after 23:30 in winter
    assert mcx.market_open(IST.localize(datetime(2026, 6, 24, 23, 45)))       # summer: until 23:55
    assert not mcx.market_open(IST.localize(datetime(2026, 11, 28, 12, 0)))   # Saturday


class Auth:
    def get_token(self):
        return "t"


class WS:
    keys = []

    async def subscribe(self, keys, mode="full"):
        self.keys += keys


class Provider:
    auth, ws = Auth(), WS()

    async def get_ltp_by_key(self, key):
        return 72.0


class Settings:
    OPTION_TRAIL_SL_PCT, OPTION_TRAIL_START_PCT = 10.0, 10.0


def test_board_centres_on_future_price():
    b = asyncio.run(mcx.option_board(Provider(), "crudeoil", around=1, now=IST.localize(datetime(2026, 11, 24, 10, 0))))
    assert b["exchange"] == "MCX" and b["spot"] == 5412.0 and b["atm"] == 5400 and b["lot_size"] == 100 and b["unit"] == "BBL"
    assert [s["strike"] for s in b["strikes"]] == [5350, 5400, 5450]
    assert b["strikes"][1]["ce"]["ltp"] == 72.0 and b["strikes"][1]["pe"]["key"] == "MCX_FO|P5400"


def test_buy_sizes_lot_in_units_and_marks_mcx():
    from app.paper_trading.engine import PaperTradingEngine
    eng = PaperTradingEngine(initial_capital=1_000_000, history_path=None)
    eng.open_path = None
    res = asyncio.run(mcx.buy_option(Provider(), eng, "CRUDEOIL", "2026-12-16", 5400, "CE", 2, 20, 40, True, Settings(),
                                     now=IST.localize(datetime(2026, 11, 24, 20, 0))))
    pos = eng.positions[res["position_id"]]
    assert res["symbol"] == "CRUDEOIL 16DEC 5400 CE" and res["quantity"] == 200          # 2 lots x 100 barrels
    assert pos["exchange"] == "MCX" and pos["instrument_key"] == "MCX_FO|C5400" and pos["entry_spot"] == 5412.0
    assert res["stop_loss"] == round(72 * 0.8, 2) and pos["strategy"] == "MANUAL"
    with pytest.raises(ValueError, match="MCX is closed"):
        asyncio.run(mcx.buy_option(Provider(), eng, "CRUDEOIL", "2026-12-16", 5400, "CE", 1, 20, 40, True, Settings(),
                                   now=IST.localize(datetime(2026, 11, 24, 23, 50))))
