"""
MCX commodity options (GOLD, SILVER, CRUDEOIL, NATURALGAS, ...) for manual paper trades.

Contracts come from Upstox's public MCX instrument list (downloaded at most twice a day);
live premiums from Upstox's market-quote API and live feed. Each option is quoted per unit
(per barrel, per 10 g, per kg, ...) and one lot is `qty_multiplier` units, so a lot costs
premium x qty_multiplier: e.g. CRUDEOIL 1 lot = 100 barrels.
"""

import gzip
import json
import logging
import time
from datetime import date, datetime, time as dtime
from typing import Dict, List, Optional

import httpx
import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/MCX.json.gz"
QUOTES_URL = "https://api.upstox.com/v2/market-quote/quotes"
MASTER_TTL = 12 * 3600

COMMODITIES = {
    "CRUDEOIL": "Crude Oil", "CRUDEOILM": "Crude Oil Mini", "GOLD": "Gold", "GOLDM": "Gold Mini",
    "SILVER": "Silver", "SILVERM": "Silver Mini", "NATURALGAS": "Natural Gas", "NATGASMINI": "Natural Gas Mini",
    "COPPER": "Copper", "ZINC": "Zinc", "MCXBULLDEX": "MCX Bullion Index",
}


class AboveLimit(ValueError):
    """A limit buy whose option is dearer than the limit right now: the order keeps waiting."""


def is_mcx(symbol: str) -> bool:
    return symbol.upper() in COMMODITIES


def market_open(now: datetime) -> bool:
    """MCX: weekdays 09:00 to 23:30 (23:55 while the US is on daylight time, roughly mid-March to early November)."""
    now = now.astimezone(IST)
    if now.weekday() >= 5:
        return False
    close = dtime(23, 55) if 4 <= now.month <= 10 else dtime(23, 30)
    return dtime(9, 0) <= now.time() <= close


def _expiry(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000.0, IST)


class McxMaster:
    def __init__(self):
        self.options: Dict[str, Dict[str, list]] = {}   # symbol -> expiry ISO date -> [row]
        self.futures: Dict[str, list] = {}               # symbol -> [row] sorted by expiry
        self.by_key: Dict[str, dict] = {}
        self._loaded = 0.0

    def load_rows(self, rows: List[dict]) -> None:
        options: Dict[str, Dict[str, list]] = {}
        futures: Dict[str, list] = {}
        by_key = {}
        for r in rows:
            sym = r.get("underlying_symbol")
            if sym not in COMMODITIES or r.get("segment") != "MCX_FO" or not r.get("expiry"):
                continue
            exp = _expiry(int(r["expiry"]))
            row = {"key": r["instrument_key"], "type": r.get("instrument_type"), "strike": float(r.get("strike_price") or 0),
                   "expiry_at": exp, "expiry": exp.date().isoformat(), "units": int(float(r.get("qty_multiplier") or r.get("lot_size") or 1)),
                   "unit": r.get("price_quote_unit") or "", "underlying_key": r.get("underlying_key"), "symbol": sym,
                   "lot_size": int(float(r.get("lot_size") or 1)),
                   # Upstox lists MCX tick sizes in paise (10.0 = Rs 0.10)
                   "tick": (float(r.get("tick_size") or 5) / 100.0) if float(r.get("tick_size") or 5) >= 1 else float(r.get("tick_size"))}
            by_key[row["key"]] = row
            if row["type"] == "FUT":
                futures.setdefault(sym, []).append(row)
            elif row["type"] in ("CE", "PE"):
                options.setdefault(sym, {}).setdefault(row["expiry"], []).append(row)
        for v in futures.values():
            v.sort(key=lambda r: r["expiry_at"])
        self.options, self.futures, self.by_key = options, futures, by_key
        self._loaded = time.monotonic()

    async def ensure(self) -> None:
        if self.by_key and time.monotonic() - self._loaded < MASTER_TTL:
            return
        async with httpx.AsyncClient(timeout=60) as c:
            resp = await c.get(MASTER_URL)
        resp.raise_for_status()
        self.load_rows(json.loads(gzip.decompress(resp.content)))
        logger.info("MCX contracts loaded: %d", len(self.by_key))

    def near_future(self, symbol: str, now: datetime) -> Optional[dict]:
        return next((f for f in self.futures.get(symbol, []) if f["expiry_at"] > now), None)

    def expiries(self, symbol: str, now: datetime) -> List[str]:
        out = []
        for exp, rows in sorted(self.options.get(symbol, {}).items()):
            if rows and rows[0]["expiry_at"] > now:
                out.append(exp)
        return out


mcx_master = McxMaster()


async def fetch_quotes(token: Optional[str], keys: List[str]) -> Dict[str, dict]:
    """key -> {ltp, prev_close, oi, volume} from Upstox market quotes (up to 450 keys per call)."""
    if not token or not keys:
        return {}
    out: Dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=10) as c:
        for i in range(0, len(keys), 450):
            chunk = keys[i:i + 450]
            resp = await c.get(QUOTES_URL, params={"instrument_key": ",".join(chunk)},
                               headers={"Accept": "application/json", "Authorization": f"Bearer {token}"})
            if resp.status_code != 200:
                logger.warning("MCX quotes HTTP %s", resp.status_code)
                continue
            for item in (resp.json().get("data") or {}).values():
                key = item.get("instrument_token")
                if not key:
                    continue
                ohlc = item.get("ohlc") or {}
                ltp = float(item.get("last_price") or 0)
                prev = ltp - float(item.get("net_change") or 0) if item.get("net_change") is not None else float(ohlc.get("close") or 0)
                out[key] = {"ltp": ltp, "prev_close": prev, "oi": int(item.get("oi") or 0),
                            "volume": int(item.get("volume") or 0)}
    return out


def _leg(row: Optional[dict], q: Dict[str, dict]) -> dict:
    if not row:
        return {"ltp": 0.0, "change_pct": None, "oi": 0, "volume": 0, "iv": 0.0, "delta": 0.0, "key": None}
    d = q.get(row["key"]) or {}
    ltp, prev = float(d.get("ltp") or 0), float(d.get("prev_close") or 0)
    return {"ltp": round(ltp, 2), "change_pct": round((ltp / prev - 1) * 100, 2) if prev and ltp else None,
            "oi": d.get("oi", 0), "volume": d.get("volume", 0), "iv": 0.0, "delta": 0.0, "key": row["key"]}


async def search_rows(provider, now: Optional[datetime] = None) -> List[dict]:
    """Commodity rows for the search box, priced from the nearest futures contract."""
    now = now or datetime.now(IST)
    try:
        await mcx_master.ensure()
    except Exception as exc:
        logger.warning("MCX contract list unavailable: %s", exc)
        return []
    futs = {s: mcx_master.near_future(s, now) for s in COMMODITIES}
    keys = [f["key"] for f in futs.values() if f]
    q = await fetch_quotes(provider.auth.get_token(), keys) if hasattr(provider, "auth") else {}
    rows = []
    for s, name in COMMODITIES.items():
        f = futs.get(s)
        if not f or not mcx_master.options.get(s):
            continue
        d = q.get(f["key"]) or {}
        ltp, prev = d.get("ltp"), d.get("prev_close")
        rows.append({"symbol": s, "name": f"{name} (MCX)", "kind": "MCX",
                     "ltp": round(ltp, 2) if ltp else None,
                     "change_pct": round((ltp / prev - 1) * 100, 2) if ltp and prev else None})
    return rows


async def option_board(provider, symbol: str, expiry: Optional[str] = None, around: int = 8,
                       now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(IST)
    symbol = symbol.upper()
    await mcx_master.ensure()
    expiries = mcx_master.expiries(symbol, now)
    if not expiries:
        raise ValueError(f"No MCX option expiries found for {symbol}")
    chosen = expiry if expiry in expiries else expiries[0]
    rows = mcx_master.options[symbol][chosen]
    fut_key = rows[0]["underlying_key"]
    strikes = sorted({r["strike"] for r in rows})
    q0 = await fetch_quotes(provider.auth.get_token(), [fut_key])
    spot = (q0.get(fut_key) or {}).get("ltp")
    if not spot:
        spot = strikes[len(strikes) // 2]
    atm_i = min(range(len(strikes)), key=lambda i: abs(strikes[i] - spot))
    pick = strikes[max(0, atm_i - around): atm_i + around + 1]
    legs = {(r["strike"], r["type"]): r for r in rows if r["strike"] in pick}
    q = await fetch_quotes(provider.auth.get_token(), [r["key"] for r in legs.values()])
    return {
        "symbol": symbol, "exchange": "MCX", "spot": round(spot, 2) if spot else None, "atm": strikes[atm_i],
        "expiry": chosen, "expiries": expiries[:8], "lot_size": rows[0]["units"], "unit": rows[0]["unit"],
        "strikes": [{"strike": k, "ce": _leg(legs.get((k, "CE")), q), "pe": _leg(legs.get((k, "PE")), q)} for k in pick],
    }


async def buy_option(provider, engine, symbol: str, expiry: str, strike: float, option_type: str, lots: int,
                     sl_pct: float, target_pct: Optional[float], trail: bool, settings,
                     now: Optional[datetime] = None, strategy: str = "MANUAL",
                     capital_per_trade: Optional[float] = None, extra: Optional[dict] = None,
                     max_premium: Optional[float] = None) -> dict:
    """Paper-buy an MCX option: `lots` lots, or (capital_per_trade) as many whole lots as fit in that amount."""
    now = now or datetime.now(IST)
    if not market_open(now):
        raise ValueError("MCX is closed: paper buys work 09:00-23:30 on weekdays")
    if not getattr(settings, "CARRY_FORWARD", True):
        h, m = (int(x) for x in settings.MCX_EOD_EXIT.split(":"))
        if now.astimezone(IST).time() >= dtime(h, m):
            raise ValueError(f"Intraday only: no new MCX buys after {settings.MCX_EOD_EXIT} (trades square off then)")
    symbol, option_type = symbol.upper(), option_type.upper()
    if option_type not in ("CE", "PE"):
        raise ValueError("option type must be CE or PE")
    if not capital_per_trade and lots < 1:
        raise ValueError("at least 1 lot")
    if not 0 < sl_pct < 100:
        raise ValueError("stop loss % must be between 0 and 100")
    await mcx_master.ensure()
    row = next((r for r in mcx_master.options.get(symbol, {}).get(expiry, [])
                if r["type"] == option_type and abs(r["strike"] - strike) < 1e-6), None)
    if row is None:
        raise ValueError(f"{symbol} {expiry} {strike:g} {option_type} not found on MCX")
    premium = await provider.get_ltp_by_key(row["key"])
    max_age = getattr(settings, "MCX_MAX_PRICE_AGE", 0)
    if strategy != "MANUAL" and max_age > 0 and hasattr(provider, "get_last_trade"):
        # automatic buys never use an old price (a manual buy shows its price on screen first)
        fresh, age = await provider.get_last_trade(row["key"])
        if fresh is None or age is None:
            raise ValueError("could not confirm when that option last traded")
        if age > max_age:
            raise ValueError(f"old price: last trade {age / 60:.0f} min ago (limit {max_age // 60} min)")
        premium = fresh
    if not premium or premium <= 0:
        raise ValueError("no live price for that option right now")
    if max_premium is not None and premium > max_premium:
        raise AboveLimit(f"premium {premium:.2f} is above the limit {max_premium:.2f}")
    name = f"{symbol} {date.fromisoformat(expiry).strftime('%d%b').upper()} {int(strike) if float(strike).is_integer() else strike} {option_type}"
    sl = round(premium * (1 - sl_pct / 100.0), 2)
    target = round(premium * (1 + target_pct / 100.0), 2) if target_pct else engine.NO_TARGET
    ok, msg, pos_id = engine.execute_signal_entry(
        symbol=name, side="BUY", price=premium, stop_loss=sl, target_1=target, target_2=target, target_3=target,
        lot_size=row["units"], is_option=True, strategy=strategy, instrument_key=row["key"],
        book_full_at_target=True,
        **({"capital_per_trade": capital_per_trade} if capital_per_trade else {"fixed_lots": lots}), extra=extra)
    if not ok:
        raise ValueError(msg)
    await provider.ws.subscribe([row["key"]], mode="full")
    fut = await fetch_quotes(provider.auth.get_token(), [row["underlying_key"]])
    extra: Dict = {"expiry": expiry, "underlying": symbol, "exchange": "MCX", "entry_no": 1,
                   "entry_spot": (fut.get(row["underlying_key"]) or {}).get("ltp")}
    if trail and settings.OPTION_TRAIL_SL_PCT > 0:
        extra.update(trail_pct=settings.OPTION_TRAIL_SL_PCT, trail_start_pct=settings.OPTION_TRAIL_START_PCT,
                     peak_price=engine.positions[pos_id]["entry_price"])
    engine.set_position_fields(pos_id, **extra)
    pos = engine.positions[pos_id]
    return {"position_id": pos_id, "symbol": name, "quantity": pos["quantity"],
            "lots": pos["quantity"] // max(1, int(row["units"])),
            "fill_price": round(pos["entry_price"], 2), "stop_loss": sl,
            "target": None if not target_pct else target, "message": msg}
