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
