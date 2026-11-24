from app.options.most_active import add_moneyness, build_row, nearest_expiry, rank


def _c(under, typ, strike, key, lot=500, exp=2000):
    return {"key": key, "underlying": under, "type": typ, "strike": strike, "expiry_ms": exp, "lot_size": lot,
            "symbol": f"{under} {strike} {typ}"}


def test_nearest_expiry_skips_past():
    cs = [_c("A", "CE", 1, "k1", exp=1000), _c("A", "CE", 1, "k2", exp=3000), _c("A", "PE", 1, "k3", exp=2000)]
    assert nearest_expiry(cs, 1500) == 2000
    assert nearest_expiry(cs, 5000) is None


def test_build_row_lots_turnover_and_buyers():
    r = build_row(_c("SBIN", "CE", 800, "k"), {"volume": 5000, "last_price": 12, "net_change": 2,
                                               "average_price": 11, "oi": 10000,
                                               "total_buy_quantity": 300, "total_sell_quantity": 100})
    assert r["lots"] == 10 and r["oi_lots"] == 20
    assert r["turnover"] == 55000
    assert r["change_pct"] == 20.0
    assert r["buy_pct"] == 75.0
    assert build_row(_c("SBIN", "CE", 800, "k"), {"volume": 0, "last_price": 12}) is None


def test_rank_splits_calls_and_puts():
    # volume ranks by lots: 30 lots beats 10 lots even though it has fewer shares
    rows = [dict(type="CE", volume=9000, lots=10, turnover=5, oi_lots=1),
            dict(type="CE", volume=3000, lots=30, turnover=1, oi_lots=9),
            dict(type="PE", volume=20, lots=20, turnover=8, oi_lots=3)]
    b = rank(rows, "volume", 5)
    assert [r["lots"] for r in b["calls"]] == [30, 10] and len(b["puts"]) == 1
    assert rank(rows, "turnover", 1)["calls"][0]["turnover"] == 5
    assert rank(rows, "oi", 1)["calls"][0]["oi_lots"] == 9
    assert rank(rows, "bogus", 5)["calls"][0]["lots"] == 30


def test_moneyness():
    rows = [dict(underlying="X", type="CE", strike=100), dict(underlying="X", type="CE", strike=90),
            dict(underlying="X", type="PE", strike=90), dict(underlying="Y", type="PE", strike=5)]
    add_moneyness(rows, {"X": 100.5})
    assert [r["moneyness"] for r in rows] == ["ATM", "ITM", "OTM", None]


def test_apply_tick_updates_live_fields():
    from app.options.most_active import apply_tick
    row = build_row(_c("SBIN", "CE", 800, "k"), {"volume": 5000, "last_price": 12, "net_change": 2,
                                                 "average_price": 11, "oi": 10000})
    r = apply_tick(row, {"ltp": 15, "cp": 10, "volume": 7500, "atp": 12, "oi": 12500, "tbq": 100, "tsq": 300})
    assert r["ltp"] == 15 and r["change_pct"] == 50.0
    assert r["lots"] == 15 and r["turnover"] == 90000 and r["oi_lots"] == 25
    assert r["buy_pct"] == 25.0 and r["live"]
    assert row["lots"] == 10                      # original scan row untouched
    # an older tick with less volume never moves volume backwards
    assert apply_tick(row, {"ltp": 13, "volume": 100})["lots"] == 10


def test_leaders_cover_every_ranking():
    from app.options.most_active import leaders
    rows = [dict(key="a", type="CE", lots=9, turnover=1, oi_lots=1),
            dict(key="b", type="CE", lots=1, turnover=9, oi_lots=1),
            dict(key="c", type="CE", lots=1, turnover=1, oi_lots=9),
            dict(key="d", type="CE", lots=0, turnover=0, oi_lots=0),
            dict(key="e", type="PE", lots=5, turnover=5, oi_lots=5)]
    assert set(leaders(rows, 1)) == {"a", "b", "c", "e"}
