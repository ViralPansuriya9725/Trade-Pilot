"""Zerodha Kite Connect v3: OAuth-style login (request_token -> access_token), quotes by NSE:SYMBOL."""

import hashlib
from datetime import datetime
from typing import Dict, List
from urllib.parse import urlencode

import httpx

from app.brokers.base import IST, BrokerConnector, BrokerError, BrokerQuote, pct
from app.brokers.store import next_boundary

API = "https://api.kite.trade"
LOGIN = "https://kite.zerodha.com/connect/login"
INDEX = {"NIFTY": "NSE:NIFTY 50", "BANKNIFTY": "NSE:NIFTY BANK", "FINNIFTY": "NSE:NIFTY FIN SERVICE"}


class ZerodhaConnector(BrokerConnector):
    id = "zerodha"
    name = "Zerodha (Kite)"
    login_kind = "oauth"
    app_fields = [{"key": "api_key", "label": "API key", "secret": False},
                  {"key": "api_secret", "label": "API secret", "secret": True}]
    docs_url = "https://developers.kite.trade/apps"
    batch_size = 500
    min_interval = 1.0

    def _headers(self) -> dict:
        s = self.session() or {}
        return {"X-Kite-Version": "3", "Authorization": f"token {self.app().get('api_key')}:{s.get('access_token')}"}

    def login_url(self) -> str:
        key = self.app().get("api_key")
        return f"{LOGIN}?{urlencode({'v': 3, 'api_key': key})}" if key else ""

    async def complete_login(self, params: Dict[str, str]) -> dict:
        token = params.get("request_token")
        if params.get("status") not in (None, "success") or not token:
            raise BrokerError(f"login cancelled ({params.get('status') or 'no request_token'})")
        a = self.app()
        checksum = hashlib.sha256(f"{a['api_key']}{token}{a['api_secret']}".encode()).hexdigest()
        async with httpx.AsyncClient(timeout=15) as c:
            resp = await c.post(f"{API}/session/token", headers={"X-Kite-Version": "3"},
                                data={"api_key": a["api_key"], "request_token": token, "checksum": checksum})
        data = self.check(resp).get("data") or {}
        if not data.get("access_token"):
            raise BrokerError("no access token in Zerodha's reply")
        # Kite tokens are valid until 06:00 the next morning
        self.store.save_session(self.id, data["access_token"], next_boundary(datetime.now(IST), 6),
                                user_name=data.get("user_name"), user_id=data.get("user_id"))
        return {"user_name": data.get("user_name")}

    async def profile(self) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/user/profile", headers=self._headers())
        d = self.check(resp).get("data") or {}
        return {"user_name": d.get("user_name"), "user_id": d.get("user_id")}

    async def _fetch(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        keys = {INDEX.get(s, f"NSE:{s}"): s for s in symbols}
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/quote", headers=self._headers(), params=[("i", k) for k in keys])
        data = self.check(resp).get("data") or {}
        out = {}
        for key, q in data.items():
            sym = keys.get(key)
            if not sym or not q.get("last_price"):
                continue
            ohlc = q.get("ohlc") or {}
            prev = float(ohlc.get("close") or 0)
            ltp = float(q["last_price"])
            out[sym] = BrokerQuote(sym, ltp, float(ohlc.get("open") or 0), float(ohlc.get("high") or 0),
                                   float(ohlc.get("low") or 0), prev, int(q.get("volume") or 0),
                                   float(q.get("average_price") or 0), pct(ltp, prev))
        return out


# ---------------------------------------------------------------- real orders (Live Trading)
import csv as _csv
import io as _io
import time as _time
from typing import Optional as _Opt

INSTRUMENT_TTL = 12 * 3600


class KiteOrders:
    """Order side of Kite Connect, used only when Live Trading is switched on."""

    def __init__(self, connector: "ZerodhaConnector"):
        self.c = connector
        self.name = connector.id                  # "zerodha" or "zerodha2"
        self._inst: Dict[str, dict] = {}          # exchange -> {"at": t, "map": {(name, expiry, strike, type): row}}

    @property
    def connected(self) -> bool:
        return self.c.connected

    async def find(self, pos: dict) -> dict:
        """Kite contract for a TradePilot option position. MCX orders are in lots (per_lot = 1)."""
        from app.paper_trading.position_chart import parse_option_symbol
        opt = parse_option_symbol(pos["symbol"])
        if not pos.get("is_option") or not opt or not pos.get("expiry"):
            raise BrokerError("only option positions can be traded live")
        underlying, strike, kind = opt
        exchange = "MCX" if pos.get("exchange") == "MCX" else "NFO"
        inst = await self.find_option(pos.get("underlying") or underlying, pos["expiry"][:10], strike, kind, exchange)
        if not inst:
            raise BrokerError(f"{pos['symbol']} not found in Zerodha's {exchange} contracts")
        return {"symbol": inst["tradingsymbol"], "exchange": inst["exchange"], "tick": inst["tick"],
                "per_lot": 1 if exchange == "MCX" else None}

    async def _load(self, exchange: str) -> dict:
        cached = self._inst.get(exchange)
        if cached and _time.monotonic() - cached["at"] < INSTRUMENT_TTL:
            return cached["map"]
        async with httpx.AsyncClient(timeout=60) as cl:
            resp = await cl.get(f"{API}/instruments/{exchange}", headers=self.c._headers())
        if resp.status_code in (401, 403):
            from app.brokers.base import SessionExpired
            raise SessionExpired(f"HTTP {resp.status_code}")
        resp.raise_for_status()
        m = {}
        for r in _csv.DictReader(_io.StringIO(resp.text)):
            if r.get("instrument_type") not in ("CE", "PE") or not r.get("expiry"):
                continue
            key = (r["name"].strip().upper(), r["expiry"], round(float(r["strike"]), 2), r["instrument_type"])
            m[key] = {"tradingsymbol": r["tradingsymbol"], "exchange": r.get("exchange") or exchange,
                      "tick": float(r.get("tick_size") or 0.05), "lot": int(float(r.get("lot_size") or 1))}
        self._inst[exchange] = {"at": _time.monotonic(), "map": m}
        return m

    async def find_option(self, underlying: str, expiry: str, strike: float, opt_type: str, exchange: str) -> _Opt[dict]:
        m = await self._load(exchange)
        return m.get((underlying.upper(), expiry, round(float(strike), 2), opt_type.upper()))

    async def place(self, tradingsymbol: str, exchange: str, side: str, quantity: int, price: float,
                    intraday: bool = False) -> str:
        form = {"tradingsymbol": tradingsymbol, "exchange": exchange, "transaction_type": side, "order_type": "LIMIT",
                "quantity": str(quantity), "price": f"{price:.2f}", "product": "MIS" if intraday else "NRML",
                "validity": "DAY",
                "tag": "TradePilot"}
        async with httpx.AsyncClient(timeout=15) as cl:
            resp = await cl.post(f"{API}/orders/regular", headers=self.c._headers(), data=form)
        data = self.c.check(resp)
        oid = (data.get("data") or {}).get("order_id")
        if not oid:
            raise BrokerError(data.get("message") or "Zerodha returned no order id")
        return str(oid)

    async def status(self, order_id: str) -> dict:
        async with httpx.AsyncClient(timeout=10) as cl:
            resp = await cl.get(f"{API}/orders/{order_id}", headers=self.c._headers())
        hist = self.c.check(resp).get("data") or []
        last = hist[-1] if hist else {}
        return {"status": (last.get("status") or "UNKNOWN").upper(), "filled": int(last.get("filled_quantity") or 0),
                "avg_price": float(last.get("average_price") or 0), "message": last.get("status_message") or ""}

    async def cancel(self, order_id: str) -> None:
        async with httpx.AsyncClient(timeout=10) as cl:
            resp = await cl.delete(f"{API}/orders/regular/{order_id}", headers=self.c._headers())
        self.c.check(resp)


class Zerodha2Connector(ZerodhaConnector):
    """A second Zerodha account (another client ID) with its own Kite Connect app and login.
    Each Kite Connect app logs in one account, so the 2nd account needs its own app with this
    Redirect URL: http://127.0.0.1:8000/api/v1/brokers/zerodha2/callback"""
    id = "zerodha2"
    name = "Zerodha (2nd account)"
