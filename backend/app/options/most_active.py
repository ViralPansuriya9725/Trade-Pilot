"""
Most-active stock options: which calls and puts are traded the most right now, with strikes.

Every stock option of the nearest monthly expiry (~10,000 contracts) is read from Upstox's
market-quote API in batches of 500 keys (about 20 requests), then ranked separately for
calls and puts by:

  volume    contracts traded today, in lots (volume / lot size), so huge-lot penny stocks
            don't top the list just because each lot holds more shares
  turnover  premium traded today: volume x average traded price
  oi        open interest in lots (positions still open)

Buyers vs sellers uses the pending order book: total buy qty / (buy + sell qty). Above 50%
means more buyers are waiting than sellers. The scan is cached for SCAN_TTL seconds.
Index options (NIFTY, BANKNIFTY...) are left out so stocks are not drowned by them.
"""

import asyncio
import logging
import time
from datetime import datetime
from typing import Dict, List, Optional

import httpx
import pytz

logger = logging.getLogger(__name__)

IST = pytz.timezone("Asia/Kolkata")
QUOTES_URL = "https://api.upstox.com/v2/market-quote/quotes"
BATCH = 500
SCAN_TTL = 60.0
SORT_KEY = {"volume": "lots", "turnover": "turnover", "oi": "oi_lots"}   # contracts, not shares
SORTS = tuple(SORT_KEY)


def nearest_expiry(contracts: List[dict], now_ms: int) -> Optional[int]:
    """The nearest expiry that has not passed yet (the master's expiry is end-of-day in ms)."""
    upcoming = sorted({c["expiry_ms"] for c in contracts if c["expiry_ms"] >= now_ms})
    return upcoming[0] if upcoming else None


def build_row(c: dict, q: dict) -> Optional[dict]:
    """One option's ranking row from its contract and its Upstox full quote."""
    vol = int(q.get("volume") or 0)
    ltp = float(q.get("last_price") or 0)
    if vol <= 0 or ltp <= 0:
        return None
    net = float(q.get("net_change") or 0)
    prev = ltp - net
    avg = float(q.get("average_price") or 0) or ltp
    buy, sell = float(q.get("total_buy_quantity") or 0), float(q.get("total_sell_quantity") or 0)
    lot = max(1, int(c.get("lot_size") or 1))
    return {
        "underlying": c["underlying"], "type": c["type"], "strike": c["strike"], "symbol": c.get("symbol"),
        "key": c["key"], "ltp": round(ltp, 2), "change_pct": round(net / prev * 100, 2) if prev > 0 else None,
        "volume": vol, "lots": vol // lot, "lot_size": lot, "turnover": round(vol * avg, 2),
        "oi": int(q.get("oi") or 0), "oi_lots": int(q.get("oi") or 0) // lot,
        "buy_pct": round(buy / (buy + sell) * 100, 1) if buy + sell > 0 else None,
    }


def rank(rows: List[dict], sort: str, limit: int) -> Dict[str, List[dict]]:
    key = SORT_KEY.get(sort, "lots")
    out = {}
    for typ, name in (("CE", "calls"), ("PE", "puts")):
        side = [r for r in rows if r["type"] == typ]
        side.sort(key=lambda r: r[key], reverse=True)
        out[name] = side[:limit]
    return out


def add_moneyness(rows: List[dict], spots: Dict[str, float]) -> None:
    """ITM / ATM / OTM against the stock's live price (ATM = within 1% of spot)."""
    for r in rows:
        spot = spots.get(r["underlying"])
        r["spot"] = round(spot, 2) if spot else None
        if not spot:
            r["moneyness"] = None
            continue
        if abs(r["strike"] - spot) / spot <= 0.01:
            r["moneyness"] = "ATM"
        else:
            itm = r["strike"] < spot if r["type"] == "CE" else r["strike"] > spot
            r["moneyness"] = "ITM" if itm else "OTM"


class MostActiveOptions:
    def __init__(self):
        self._rows: List[dict] = []
        self._at: float = 0.0
        self._scanned_at: Optional[datetime] = None
        self._expiry: Optional[str] = None
        self._lock: Optional[asyncio.Lock] = None
        self.last_error: Optional[str] = None

    async def _quotes(self, token: str, keys: List[str]) -> Dict[str, dict]:
        headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
        out: Dict[str, dict] = {}
        async with httpx.AsyncClient(timeout=20.0) as client:
            for i in range(0, len(keys), BATCH):
                resp = await client.get(QUOTES_URL, params={"instrument_key": ",".join(keys[i:i + BATCH])},
                                        headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(f"Upstox market-quote HTTP {resp.status_code}: {resp.text[:150]}")
                for item in (resp.json().get("data") or {}).values():
                    if item.get("instrument_token"):
                        out[item["instrument_token"]] = item
                await asyncio.sleep(0.25)      # stay far below Upstox's rate limit
        return out

    async def _scan(self, provider) -> None:
        token = provider.auth.get_token() if hasattr(provider, "auth") else None
        if not token:
            raise RuntimeError("Upstox is not connected")
        contracts = await provider.instruments.stock_options()
        if not contracts:
            raise RuntimeError("Upstox option contract list not loaded yet")
        exp = nearest_expiry(contracts, int(time.time() * 1000))
        if exp is None:
            raise RuntimeError("no upcoming stock option expiry")
        current = [c for c in contracts if c["expiry_ms"] == exp]
        quotes = await self._quotes(token, [c["key"] for c in current])
        rows = [r for r in (build_row(c, quotes[c["key"]]) for c in current if c["key"] in quotes) if r]
        self._rows = rows
        self._expiry = datetime.fromtimestamp(exp / 1000, IST).strftime("%Y-%m-%d")
        self._at = time.monotonic()
        self._scanned_at = datetime.now(IST)
        self.last_error = None
        logger.info("Most-active options: %d traded of %d contracts (%s)", len(rows), len(current), self._expiry)

    async def get(self, provider, sort: str = "volume", limit: int = 20, refresh: bool = False) -> dict:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if refresh or not self._rows or time.monotonic() - self._at > SCAN_TTL:
                try:
                    await self._scan(provider)
                except Exception as exc:
                    self.last_error = str(exc)
                    logger.warning("Most-active options scan failed: %s", exc)
        board = rank(self._rows, sort, max(1, min(limit, 50)))
        shown = board["calls"] + board["puts"]
        spots: Dict[str, float] = {}
        if shown:
            try:
                quotes = await provider.get_quotes(sorted({r["underlying"] for r in shown}))
                spots = {s: q.ltp for s, q in quotes.items() if q and q.ltp}
            except Exception as exc:
                logger.warning("Most-active options: stock prices failed: %s", exc)
        shown = [dict(r) for r in shown]
        add_moneyness(shown, spots)
        n = len(board["calls"])
        calls_vol = sum(r["lots"] for r in self._rows if r["type"] == "CE")
        puts_vol = sum(r["lots"] for r in self._rows if r["type"] == "PE")
        return {
            "sort": sort if sort in SORTS else "volume", "expiry": self._expiry,
            "scanned_at": self._scanned_at.isoformat() if self._scanned_at else None,
            "contracts_traded": len(self._rows), "calls_lots": calls_vol, "puts_lots": puts_vol,
            "pcr_volume": round(puts_vol / calls_vol, 2) if calls_vol else None,
            "calls": shown[:n], "puts": shown[n:], "error": self.last_error,
        }


most_active_options = MostActiveOptions()
