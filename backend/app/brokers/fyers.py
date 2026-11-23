"""Fyers API v3: OAuth login (auth_code -> access_token), quotes by NSE:SYMBOL-EQ."""

import hashlib
import secrets
from datetime import datetime
from typing import Dict, List
from urllib.parse import urlencode

import httpx

from app.brokers.base import IST, BrokerConnector, BrokerError, BrokerQuote, SessionExpired, pct
from app.brokers.store import jwt_expiry, next_boundary

API = "https://api-t1.fyers.in"
INDEX = {"NIFTY": "NSE:NIFTY50-INDEX", "BANKNIFTY": "NSE:NIFTYBANK-INDEX", "FINNIFTY": "NSE:FINNIFTY-INDEX"}


class FyersConnector(BrokerConnector):
    id = "fyers"
    name = "Fyers"
    login_kind = "oauth"
    app_fields = [{"key": "app_id", "label": "App ID (e.g. XXXX-100)", "secret": False},
                  {"key": "secret_key", "label": "Secret key", "secret": True}]
    docs_url = "https://myapi.fyers.in/dashboard"
    batch_size = 50
    min_interval = 0.5

    def _headers(self) -> dict:
        s = self.session() or {}
        return {"Authorization": f"{self.app().get('app_id')}:{s.get('access_token')}"}

    def login_url(self) -> str:
        app_id = self.app().get("app_id")
        if not app_id:
            return ""
        return f"{API}/api/v3/generate-authcode?" + urlencode({
            "client_id": app_id, "redirect_uri": self.redirect_uri, "response_type": "code",
            "state": secrets.token_urlsafe(8)})

    async def complete_login(self, params: Dict[str, str]) -> dict:
        code = params.get("auth_code")
        if not code or params.get("s") not in (None, "ok"):
            raise BrokerError(f"login cancelled ({params.get('message') or params.get('s') or 'no auth_code'})")
        a = self.app()
        app_hash = hashlib.sha256(f"{a['app_id']}:{a['secret_key']}".encode()).hexdigest()
        async with httpx.AsyncClient(timeout=15) as c:
            resp = await c.post(f"{API}/api/v3/validate-authcode",
                                json={"grant_type": "authorization_code", "appIdHash": app_hash, "code": code})
        data = self.check(resp)
        token = data.get("access_token")
        if data.get("s") != "ok" or not token:
            raise BrokerError(data.get("message") or "no access token in Fyers' reply")
        expires = jwt_expiry(token) or next_boundary(datetime.now(IST), 6)
        self.store.save_session(self.id, token, expires)
        prof = await self.profile()
        self.store.save_session(self.id, token, expires, **prof)
        return prof

    async def profile(self) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/api/v3/profile", headers=self._headers())
        d = self.check(resp).get("data") or {}
        return {"user_name": d.get("name"), "user_id": d.get("fy_id")}

    async def _fetch(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        keys = {INDEX.get(s, f"NSE:{s}-EQ"): s for s in symbols}
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/data/quotes", headers=self._headers(), params={"symbols": ",".join(keys)})
        data = self.check(resp)
        if data.get("s") != "ok":
            if data.get("code") in (-8, -15, -16, -17):     # token expired / invalid
                raise SessionExpired(data.get("message") or "token rejected")
            raise BrokerError(data.get("message") or "quote error")
        out = {}
        for row in data.get("d") or []:
            sym = keys.get(row.get("n"))
            v = row.get("v") or {}
            if not sym or row.get("s") != "ok" or not v.get("lp"):
                continue
            ltp, prev = float(v["lp"]), float(v.get("prev_close_price") or 0)
            out[sym] = BrokerQuote(sym, ltp, float(v.get("open_price") or 0), float(v.get("high_price") or 0),
                                   float(v.get("low_price") or 0), prev, int(v.get("volume") or 0),
                                   float(v.get("atp") or 0), float(v.get("chp") or pct(ltp, prev)))
        return out
