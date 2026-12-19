"""
Manual paper trades from the dashboard: search a stock/index, see its expiries and the call/put
strikes around the money, and paper-buy one at the live premium. Same exits as automatic trades
(stop loss, target, trailing stop, expiry-day close). Paper only: no real orders.
"""

from datetime import datetime, time
from typing import Dict, List, Optional

import pytz

IST = pytz.timezone("Asia/Kolkata")
INDEXES = {"NIFTY": "Nifty 50", "BANKNIFTY": "Nifty Bank", "FINNIFTY": "Nifty Financial Services"}
MARKET_OPEN, MARKET_CLOSE = time(9, 15), time(15, 30)


def market_open(now: datetime) -> bool:
    now = now.astimezone(IST)
    return now.weekday() < 5 and MARKET_OPEN <= now.time() <= MARKET_CLOSE


async def _universe(provider) -> List[dict]:
    rows = [{"symbol": s, "name": n, "kind": "INDEX"} for s, n in INDEXES.items()]
    seen = set(INDEXES)
    insts = []
    if hasattr(provider, "get_fno_universe"):
        insts = await provider.get_fno_universe() or []
    for i in insts:
        if i.symbol not in seen:
            seen.add(i.symbol)
            rows.append({"symbol": i.symbol, "name": i.name, "kind": "STOCK", "lot_size": i.lot_size})
    return rows


def rank(rows: List[dict], q: str, limit: int) -> List[dict]:
    """Symbol starts-with first, then symbol contains, then name contains."""
    q = q.strip().upper()
    if not q:
        return []
    starts, sym_has, name_has = [], [], []
    for r in rows:
        sym, name = r["symbol"].upper(), (r.get("name") or "").upper()
        if sym.startswith(q):
            starts.append(r)
        elif q in sym:
            sym_has.append(r)
        elif q in name:
            name_has.append(r)
    starts.sort(key=lambda r: (len(r["symbol"]), r["symbol"]))
    return (starts + sym_has + name_has)[:limit]


async def search(provider, q: str, limit: int = 8) -> List[dict]:
    from app.paper_trading import mcx
    rows = await _universe(provider) + [{"symbol": s, "name": f"{n} (MCX)", "kind": "MCX"} for s, n in mcx.COMMODITIES.items()]
    hits = rank(rows, q, limit)
    nse_hits = [h for h in hits if h["kind"] != "MCX"]
    if nse_hits:
        quotes = await provider.get_quotes([h["symbol"] for h in nse_hits])
        for h in nse_hits:
            qt = quotes.get(h["symbol"])
            h["ltp"] = round(qt.ltp, 2) if qt else None
            h["change_pct"] = round(qt.change_pct, 2) if qt else None
    if len(nse_hits) < len(hits):
        priced = {r["symbol"]: r for r in await mcx.search_rows(provider)}
        hits = [h if h["kind"] != "MCX" else priced.get(h["symbol"]) for h in hits]
        hits = [h for h in hits if h]
    return hits


async def _underlying_key(provider, symbol: str) -> Optional[str]:
    from app.providers.upstox.instruments import INDEX_KEYS
    if symbol in INDEX_KEYS:
        return str(INDEX_KEYS[symbol]["key"])
    inst = await provider.instruments.find(symbol)
    return inst.id if inst and inst.is_fno_eligible else None


async def _lot_size(provider, symbol: str) -> int:
    lots = getattr(provider.instruments, "_lots", {}) or {}
    if lots.get(symbol):
        return int(lots[symbol])
    inst = await provider.instruments.find(symbol)
    return int(inst.lot_size) if inst else 1


def _leg(leg: dict) -> dict:
    md, gk = leg.get("market_data") or {}, leg.get("option_greeks") or {}
    prev = float(md.get("close_price") or 0)
    ltp = float(md.get("ltp") or 0)
    return {"ltp": round(ltp, 2), "change_pct": round((ltp / prev - 1) * 100, 2) if prev and ltp else None,
            "oi": int(md.get("oi") or 0), "volume": int(md.get("volume") or 0),
            "iv": round(float(gk.get("iv") or 0), 2), "delta": round(float(gk.get("delta") or 0), 2),
            "key": leg.get("instrument_key")}


def compact_chain(raw: List[dict], around: int) -> dict:
    rows = sorted(raw, key=lambda r: float(r.get("strike_price") or 0))
    if not rows:
        return {"spot": None, "atm": None, "strikes": []}
    spot = float(rows[0].get("underlying_spot_price") or 0)
    atm_i = min(range(len(rows)), key=lambda i: abs(float(rows[i].get("strike_price") or 0) - spot))
    lo, hi = max(0, atm_i - around), min(len(rows), atm_i + around + 1)
    out = []
    for r in rows[lo:hi]:
        out.append({"strike": float(r["strike_price"]), "ce": _leg(r.get("call_options") or {}),
                    "pe": _leg(r.get("put_options") or {})})
    return {"spot": round(spot, 2), "atm": float(rows[atm_i]["strike_price"]), "strikes": out}


async def option_board(provider, symbol: str, expiry: Optional[str] = None, around: int = 8) -> dict:
    from app.paper_trading import mcx
    symbol = symbol.upper()
    if mcx.is_mcx(symbol):
        return await mcx.option_board(provider, symbol, expiry, around)
    key = await _underlying_key(provider, symbol)
    if not key:
        raise ValueError(f"{symbol} has no options (not in the F&O list)")
    expiries = await provider.options.get_expiries(key)
    now = datetime.now(IST)
    today = now.strftime("%Y-%m-%d")
    # today's expiry is tradable only until the close
    upcoming = [e for e in expiries if e > today or (e == today and now.time() < MARKET_CLOSE)]
    if not upcoming:
        raise ValueError(f"No option expiries found for {symbol} (is Upstox connected?)")
    chosen = expiry if expiry in upcoming else upcoming[0]
    board = compact_chain(await provider.options.get_option_chain(key, chosen), around)
    return dict(board, symbol=symbol, exchange="NSE", unit="", expiry=chosen, expiries=upcoming[:8],
                lot_size=await _lot_size(provider, symbol))


async def buy_option(provider, engine, symbol: str, expiry: str, strike: float, option_type: str, lots: int,
                     sl_pct: float, target_pct: Optional[float], trail: bool, settings,
                     now: Optional[datetime] = None, strategy: str = "MANUAL",
                     capital_per_trade: Optional[float] = None, extra: Optional[dict] = None,
                     max_premium: Optional[float] = None) -> dict:
    """Paper-buy one option at its live premium (none if dearer than max_premium: a limit buy): `lots` lots, or (capital_per_trade) as many whole
    lots as fit in that amount. Returns the new position id and fill details."""
    from app.paper_trading import mcx
    if mcx.is_mcx(symbol):
        return await mcx.buy_option(provider, engine, symbol, expiry, strike, option_type, lots, sl_pct, target_pct,
                                    trail, settings, now=now, extra=extra, max_premium=max_premium)
    now = now or datetime.now(IST)
    if not market_open(now):
        raise ValueError("Market is closed: manual paper buys work 09:15-15:30 on trading days")
    if not getattr(settings, "CARRY_FORWARD", True):
        h, m = (int(x) for x in settings.OPTION_EOD_EXIT.split(":"))
        if now.astimezone(IST).time() >= time(h, m):
            raise ValueError(f"Intraday only: no new buys after {settings.OPTION_EOD_EXIT} (trades square off then)")
    option_type = option_type.upper()
    if option_type not in ("CE", "PE"):
        raise ValueError("option type must be CE or PE")
    if not capital_per_trade and lots < 1:
        raise ValueError("at least 1 lot")
    if not 0 < sl_pct < 100:
        raise ValueError("stop loss % must be between 0 and 100")
    symbol = symbol.upper()
    key = await _underlying_key(provider, symbol)
    if not key:
        raise ValueError(f"{symbol} has no options")
    raw = await provider.options.get_option_chain(key, expiry)
    row = next((r for r in raw if abs(float(r.get("strike_price") or 0) - strike) < 1e-6), None)
    if row is None:
        raise ValueError(f"strike {strike:g} not found for {symbol} {expiry}")
    leg = row.get("call_options" if option_type == "CE" else "put_options") or {}
    premium = float((leg.get("market_data") or {}).get("ltp") or 0)
    inst_key = leg.get("instrument_key")
    if premium <= 0 or not inst_key:
        raise ValueError("no live price for that option right now")
    max_age = getattr(settings, "OPTION_MAX_PRICE_AGE", 0)
    if strategy != "MANUAL" and max_age > 0 and hasattr(provider, "get_last_trade"):
        # automatic buys never use an old price (a manual buy shows its price on screen first)
        fresh, age = await provider.get_last_trade(inst_key)
        if fresh is None or age is None:
            raise ValueError("could not confirm when that option last traded")
        if age > max_age:
            raise ValueError(f"old price: last trade {age / 60:.0f} min ago (limit {max_age // 60} min)")
        premium = fresh
    if max_premium is not None and premium > max_premium:
        raise mcx.AboveLimit(f"premium {premium:.2f} is above the limit {max_premium:.2f}")
    lot_size = await _lot_size(provider, symbol)
    exp_label = datetime.strptime(expiry, "%Y-%m-%d").strftime("%d%b").upper()
    name = f"{symbol} {exp_label} {int(strike) if float(strike).is_integer() else strike} {option_type}"
    sl = round(premium * (1 - sl_pct / 100.0), 2)
    target = round(premium * (1 + target_pct / 100.0), 2) if target_pct else engine.NO_TARGET
    ok, msg, pos_id = engine.execute_signal_entry(
        symbol=name, side="BUY", price=premium, stop_loss=sl, target_1=target, target_2=target, target_3=target,
        lot_size=lot_size, is_option=True, strategy=strategy, instrument_key=inst_key,
        book_full_at_target=True, **({"capital_per_trade": capital_per_trade} if capital_per_trade else {"fixed_lots": lots}), extra=extra)
    if not ok:
        raise ValueError(msg)
    await provider.ws.subscribe([inst_key], mode="full")      # live premium for SL / target tracking
    extra: Dict = {"expiry": expiry, "underlying": symbol, "entry_no": 1,
                   "entry_spot": float(row.get("underlying_spot_price") or 0) or None}
    if trail and settings.OPTION_TRAIL_SL_PCT > 0:
        extra.update(trail_pct=settings.OPTION_TRAIL_SL_PCT, trail_start_pct=settings.OPTION_TRAIL_START_PCT,
                     peak_price=engine.positions[pos_id]["entry_price"])
    engine.set_position_fields(pos_id, **extra)
    pos = engine.positions[pos_id]
    return {"position_id": pos_id, "symbol": name, "quantity": pos["quantity"],
            "lots": pos["quantity"] // max(1, lot_size),
            "fill_price": round(pos["entry_price"], 2), "stop_loss": sl,
            "target": None if not target_pct else target, "message": msg}
